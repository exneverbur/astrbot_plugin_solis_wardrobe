"""Core Wardrobe & Photography service orchestration."""

from __future__ import annotations

import asyncio
import datetime
import logging
import json
import random
import re
import time
import uuid
from typing import Any, Awaitable, Callable

from ..providers.image_provider import (
    ImageGenRequest,
    ImageGenResult,
    ImageReference,
    ProviderConfig,
    RelayImageProvider,
    describe_image_via_vision,
)
from .collage import (
    choose_optimal_chroma_screen,
    measure_screen_risks,
    render_tryon_layout,
    portrait_sizes,
    pad_portrait_canvas,
    restore_portrait_details,
    TRYON_LAYOUTS,
    compute_collage_fingerprint,
    crop_portrait_detail_zones,
    denoise_anime_l0_bytes,
    image_work_observer,
    validate_native_portrait,
    extract_dominant_color_family,
    get_rembg_status,
    check_local_cutout_memory,
    keyout_portrait_background_rgba,
    MissingPortraitScreen,
    keyout_portrait_remote_async,
    keyout_portrait_with_rembg,
    merge_ai_person_mask_with_chroma,
    merge_ai_person_mask_with_neutral_backdrop,
    render_outfit_collage_bytes,
    render_portrait_sheet_template_bytes,
    slice_knolling_grid_bytes,
    slice_portrait_sheet_bytes,
)
from .constants import (
    DEFAULT_EXTRACTION_PROMPT,
    DEFAULT_GARMENT_TEXT_PROMPT,
    DEFAULT_SAFETY_ANCHOR_TEMPLATE,
    DEFAULT_SAFETY_REPLACEMENTS,
    DEFAULT_TRYON_PROMPT,
    LEGACY_TRYON_PROMPT,
    PHOTO_MODES,
    POSTER_STYLES,
    PROFILE_ART_STYLE_DEFAULTS,
    TRYON_POSE_VARIATIONS,
    TRYON_SCENE_CONCEPTS,
    apply_slot_assignment,
    is_home_location,
    normalize_photo_presets,
    slot_map_from_defs,
    validate_outfit_slots,
)
from .media import MediaStore
from .storage import WardrobeStorage

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)
_VISION_FILE_REF_RE = re.compile(
    r"(?:\s*\d+\.\s*[A-Za-z0-9_\-./\\]+\.(?:png|jpe?g|webp|gif|bmp)"
    r"|\s*\[[^\]]+\.(?:png|jpe?g|webp|gif)\]"
    r"|\s*(?:file|image|img|ref_?\d+)\.(?:png|jpe?g|webp|gif))",
    re.IGNORECASE,
)


def _clean_vision_caption(raw_text: str) -> str:
    """Strip spurious attachment filename references (e.g. '1. file.png') appended by multimodal gateways."""
    text = str(raw_text or "").strip()
    if not text:
        return ""
    had_cn_period = text.endswith("。")
    cleaned = _VISION_FILE_REF_RE.sub("", text).strip()
    cleaned = re.sub(r"[，,；;、\s]+([。.])$", r"\1", cleaned).strip()
    if had_cn_period and cleaned and not cleaned.endswith(("。", ".", "！", "!", "？", "?")):
        cleaned += "。"
    return cleaned


def _sanitize_prompt_safety(
    text: str,
    safety_cfg: dict[str, Any] | None = None,
) -> str:
    """Normalize ambiguous descriptors in outbound prompts to avoid false-positive safety blocks."""
    out = str(text or "").strip()
    if not out:
        return ""
    cfg = safety_cfg if isinstance(safety_cfg, dict) else {}
    if not cfg.get("enabled"):
        return out
    raw_rules = cfg.get("replacements")
    if isinstance(raw_rules, list):
        pairs: list[tuple[str, str]] = []
        for item in raw_rules:
            if isinstance(item, dict):
                src = str(item.get("from") or "").strip()
                dst = str(item.get("to") or "").strip()
                if src:
                    pairs.append((src, dst))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                src = str(item[0] or "").strip()
                dst = str(item[1] or "").strip()
                if src:
                    pairs.append((src, dst))
    else:
        pairs = [(r["from"], r["to"]) for r in DEFAULT_SAFETY_REPLACEMENTS]
    for src, dst in pairs:
        out = out.replace(src, dst)
    return out


USER_PROMPT_PRECEDENCE_HEADER = (
    "【以下为用户提示（最高优先级：若与上方系统默认约束或规范存在任何冲突，一律以以下用户提示为准）】"
)


def _format_user_prompt_block(entries: list[tuple[str, str]]) -> str:
    """Wrap user-supplied prompts under an explicit highest-precedence header."""
    lines = [
        f"- {str(label).strip()}：{str(text).strip()}"
        for label, text in entries
        if str(text or "").strip()
    ]
    if not lines:
        return ""
    return f"{USER_PROMPT_PRECEDENCE_HEADER}\n" + "\n".join(lines)


def _art_style_medium_hint(profile: dict[str, Any] | None) -> str:
    """Return system medium guidance matching the profile's selected art style."""
    style = str((profile or {}).get("art_style") or "anime").strip()
    key = "realistic" if style == "realistic" else "anime"
    return PROFILE_ART_STYLE_DEFAULTS[key]["medium_hint"]


def _build_identity_anchor(
    profile: dict[str, Any] | None,
    safety_cfg: dict[str, Any] | None = None,
) -> str:
    """Build explicit adult-subject and art-style compliance anchor for outbound image generation."""
    cfg = safety_cfg if isinstance(safety_cfg, dict) else {}
    if not cfg.get("enabled"):
        return ""
    prof = profile or {}
    art_style = str(prof.get("art_style") or "anime").strip()
    gender = str(prof.get("gender") or "female").strip()
    gender_desc = (
        "成年男性（Adult Man）"
        if gender == "male"
        else "成年女性（Adult Woman）"
    )
    style_desc = (
        "三次元真人摄影质感（Photorealistic Photography）"
        if art_style == "realistic"
        else "二次元插画风格（2D Anime Illustration）"
    )
    tmpl = str(cfg.get("anchor_template") or DEFAULT_SAFETY_ANCHOR_TEMPLATE).strip()
    if not tmpl:
        return ""
    return tmpl.replace("{gender_desc}", gender_desc).replace("{style_desc}", style_desc)


def _compose_tryon_prompt(
    *, profile: dict, settings: dict, art_plan: str, item_lines: list[str], extra_note: str,
    layout: str, headshot: bool, surf: bool, backdrop: str, screen_spec: str,
) -> str:
    """One prompt for rendering and history. Never truncate user text to meet a budget."""
    safety = settings.get("safety_prompt") or {}

    def clean(text: str) -> str:
        return _sanitize_prompt_safety(text, safety)

    base = str(settings.get("tryon_prompt") or "").strip()
    if not base or base in (DEFAULT_TRYON_PROMPT, LEGACY_TRYON_PROMPT) or "抠像幕布" not in base or any(
        old in base for old in ("浅暖灰", "学院书架与樱花瓣", "精二")
    ):
        base = DEFAULT_TRYON_PROMPT
    elif backdrop != "chroma":
        base = base.replace("外围四周保持绝对纯净平坦的高饱和单色抠像幕布（颜色严格遵照下方【抠像幕布底色要求】）",
                            "外围按下方背景要求处理")

    # Keep the user's copy, including negations, if the planner echoes it verbatim.
    note = clean(extra_note)
    plan = clean(art_plan)
    if note and (plan == "局部置景：" + note or plan.startswith("局部置景：" + note + "\n")):
        plan = "按用户指定场景" + plan[len("局部置景：" + note):]
    # The matte is an output format, not an artistic preference. Keep its exact
    # color at both ends of the prompt, outside the user's scene description.
    native = backdrop == "native"
    if native:
        screen = "【原生透明背景要求】输出带 Alpha 的 PNG，外围完全透明，不画底色或棋盘格。"
        fill = "透明区域"
    elif backdrop == "neutral":
        screen = "【纯净画室底色要求】均匀浅灰白底（#EAEAEF），无渐变、阴影或彩色幕布。"
        fill = "#EAEAEF 浅灰白纯底"
    else:
        screen = screen_spec
        color = re.search(r"#[0-9A-Fa-f]{6}", screen_spec)
        fill = (color[0] if color else "指定颜色") + " 纯色抠像幕布"
    parts = [
        f"【构图优先】制作可独立抠出的立绘素材，不是满幅场景插画。先用{fill}铺满画布，再在中央绘制前景。",
        screen,
        "无景只画人物；极简、留空或特殊构图按用户要求。其余画微景浮岛，人物与华丽多层次局部主题置景连成一体。"
        f"四角全空（只保留{fill}），左右各留12%、上下各留10%，空间不足整体退镜，不裁顶或截脚。",
        _build_identity_anchor(profile, safety), _art_style_medium_hint(profile), clean(base),
    ]
    if headshot:
        parts.append("图1定全身体态，图2头肩特写定五官与发丝笔触。")
    if layout:
        parts.append(
            f"【空间构图·{TRYON_LAYOUTS[layout]}】末图外围对应{fill}，中央深灰代表人物（高约六成）、浅灰代表主景，灰块换成画面内容，前一张是穿搭拼图。"
            "主景略高于帽顶，顶缘两端完整；底部连同近景自然收口。"
            + ("下方曲线宽面是海浪，不是桥板。" if surf else "")
        )
    parts.extend([
        "本套穿搭清单：\n" + clean("\n".join(item_lines)),
        "【本次专属置景与光影策划】\n" + plan,
        "【前后景关系】需要衬发时，从头顶、左右最外侧飞发至最低发梢都衬在连续实景前，发缝透景，不添贴头背板。",
        "【体态与动作】中长焦，保持头身比与髋膝踝位置，腿部自然收放，不提腰拉腿。双腿默认不交叉，鞋底有支撑。"
        "左右肩各接一臂，肘腕连贯，每侧仅一只手、一个落点。双手撑座时膝上留空，手套只戴在手上，遮挡的手指不必露出。",
        "【面部】保留眼睑、睫毛、虹膜高光与鼻唇明暗，不磨皮。",
    ])
    if str(profile.get("art_style") or "").strip() != "realistic":
        parts.append("【发丝精绘】保留分缝、扎法、长度与卷度，不照描参考图的简化发束。明暗塑造蓬松体积，细线疏密错落、发梢收尖，避免等宽绳状轮廓与塑料高光。")
    preferences = [
        f"- {label}：{value}" for label, value in (
            ("人物外貌特征", clean(profile.get("appearance_text") or "")),
            ("画面风格基调", clean(profile.get("style_prompt") or "")),
            ("用户指定场景与画面偏好", note),
        ) if value
    ]
    if preferences:
        parts.extend(["【用户偏好】人物、服饰和岛内置景以此为最高优先级，不改变外围输出格式。", *preferences])
    if not native:
        parts.append("【前景与底色分离】底色仅用于外围和真镂空，不参与光照反射。边缘与高光尽量避开底色及其相近色，不加描边。半透明材质仍是完整连续的前景，透出后方色彩与结构。光尘、水花附着实景，不散落。")
    parts.append(
        f"【最终输出】四条边、四角及岛外所有空隙必须是连续的{fill}，完整包围人物与置景。"
        "天空、远景、海水、建筑和光影都不得铺到画布边缘。"
        + ("保留真实 Alpha 通道。" if native else "外围每处同一色值，无纹理、渐变或投影。")
    )
    return "\n".join(part for part in parts if part)


def _mime_for_media(media_id: str) -> str:
    low = str(media_id or "").lower()
    if low.endswith(".jpg") or low.endswith(".jpeg"):
        return "image/jpeg"
    if low.endswith(".webp"):
        return "image/webp"
    return "image/png"


def _parse_temperature_c(weather_text: str) -> float | None:
    """Extract temperature in Celsius from SOLIS weather line if present."""
    text = str(weather_text or "")
    matches = re.findall(r"(-?\d+(?:\.\d+)?)\s*(?:℃|°C|度)", text)
    if not matches:
        return None
    nums = [float(x) for x in matches]
    return sum(nums) / len(nums)


def _neutralize_transparency(raw: bytes) -> bytes:
    import io
    from PIL import Image

    with Image.open(io.BytesIO(raw)) as img:
        rgba = img.convert("RGBA")
        canvas = Image.new("RGB", rgba.size, "#EAEAEF")
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        return buf.getvalue()


def _portrait_preview(data: bytes) -> bytes:
    """Keep the entire frame for normalized crop coordinates; matte against ivory."""
    import io
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", image.size, (250, 248, 245))
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=92)
        return buf.getvalue()


class WardrobeService:
    """Unified service for standalone and SOLIS-connected wardrobe workflows."""

    def __init__(
        self,
        storage: WardrobeStorage,
        media: MediaStore,
        *,
        max_concurrency: int = 2,
    ) -> None:
        self.storage = storage
        self.media = media
        self.models_dir = self.media.root_dir.parent / "models"
        self._max_concurrency = max(1, int(max_concurrency))
        self._image_slots = asyncio.Condition()
        self._images_running = 0
        self._image_waiters = []
        self._pixel_slot = asyncio.Lock()
        self._pixel_waiters = []
        self.denoise_samples = self.storage.kv_get("denoise_samples_v1", {})
        self._photo_provider_cache: tuple[str, RelayImageProvider] | None = None
        self._extract_provider_cache: tuple[str, RelayImageProvider] | None = None
        self._session_locks: dict[str, asyncio.Lock] = {}
        self.event_listeners: list[Callable[[str, dict[str, Any]], Awaitable[None] | None]] = []
        self.solis_sync_callback: Callable[[str, dict[str, Any]], Awaitable[int | None]] | None = None
        self.solis_context_callback: Callable[[str], Awaitable[dict[str, Any]]] | None = None
        self.solis_persona_callback: Callable[[str], Awaitable[dict[str, Any]]] | None = None
        self.astrbot_vision_callback: Callable[[str, str, str], Awaitable[str]] | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._recent_shots: list[tuple[str, str]] = []
        self._recent_pose_text: list[str] | None = None
        self._recent_tryon_scenes: list[str] = []
        self._recent_layouts: list[str] = []
        self._last_purge_ts: float = 0.0

    def _start_task(
        self,
        kind: str,
        title: str,
        *,
        stage: str = "准备中",
        detail: str = "",
        progress: int = 12,
    ) -> str:
        tid = f"tsk_{uuid.uuid4().hex[:8]}"
        now = time.time()
        self._tasks[tid] = {
            "id": tid,
            "kind": str(kind),
            "title": str(title),
            "status": "running",
            "progress": max(5, min(99, int(progress))),
            "stage": str(stage),
            "detail": str(detail),
            "error": "",
            "created_at": now,
            "timings_seconds": {},
            "active_steps": {},
            "updated_at": now,
            "finished_at": 0.0,
        }
        if len(self._tasks) > 30:
            finished = sorted(
                (t for t in self._tasks.values() if t["status"] != "running"),
                key=lambda x: x["updated_at"],
            )
            for old in finished[: max(0, len(self._tasks) - 30)]:
                self._tasks.pop(old["id"], None)
        return tid

    def _update_task(
        self,
        tid: str,
        *,
        progress: int | None = None,
        stage: str | None = None,
        detail: str | None = None,
    ) -> None:
        task = self._tasks.get(tid)
        if not task:
            return
        if progress is not None:
            task["progress"] = max(5, min(99, int(progress)))
        if stage is not None:
            task["stage"] = str(stage)
        if detail is not None:
            task["detail"] = str(detail)
        task["updated_at"] = time.time()

    def _finish_task(
        self,
        tid: str,
        *,
        ok: bool = True,
        stage: str = "已完成",
        detail: str = "",
        error: str = "",
    ) -> None:
        task = self._tasks.get(tid)
        if not task:
            return
        now = time.time()
        task["status"] = "done" if ok else "failed"
        task["progress"] = 100 if ok else max(int(task.get("progress") or 10), 10)
        task["stage"] = str(stage if ok else (stage or "执行失败"))
        if detail:
            task["detail"] = str(detail)
        if error:
            task["error"] = str(error)
        task["updated_at"] = now
        task["finished_at"] = now

    def list_tasks(self, limit: int = 12) -> list[dict[str, Any]]:
        running = sorted(
            (dict(t) for t in self._tasks.values() if t["status"] == "running"),
            key=lambda x: x["created_at"],
            reverse=True,
        )
        finished = sorted(
            (dict(t) for t in self._tasks.values() if t["status"] != "running"),
            key=lambda x: x["updated_at"],
            reverse=True,
        )
        items = (running + finished)[: max(1, int(limit))]
        now = time.monotonic()
        for item in items:
            item["elapsed_seconds"] = round((item["finished_at"] or time.time()) - item["created_at"], 1)
            item["timings_seconds"] = dict(item["timings_seconds"])
            item["active_steps"] = {k: round(now - start, 1) for k, start in item["active_steps"].items()} if item["status"] == "running" else {}
            if item["id"] in self._image_waiters:
                item["stage"] = f"等待生图名额 · 排队第 {self._image_waiters.index(item['id']) + 1} 位"
            elif item.get("waiting_for") and item["status"] == "running":
                item["stage"] = "等待本地处理 · " + item["waiting_for"]
                if item["id"] in self._pixel_waiters:
                    item["stage"] += f" · 前方 {self._pixel_waiters.index(item['id']) + 1} 项"
        return items

    async def _timed(self, tid, name, work):
        task = self._tasks[tid]
        timings = task["timings_seconds"]
        active = task["active_steps"]
        started = time.monotonic()
        active[name] = started
        wait_key = name + "等待"
        previous = timings.get(wait_key, 0)
        try:
            return await work
        except asyncio.CancelledError:
            if task["status"] == "running":
                self._finish_task(tid, ok=False, stage="任务已取消")
            raise
        finally:
            active.pop(name, None)
            duration = time.monotonic() - started - (timings.get(wait_key, 0) - previous)
            timings[name] = round(max(0., duration) + timings.get(name, 0), 2)

    async def _local_pixels(self, tid, name, fn, *args, **kwargs):
        task = self._tasks.get(tid)
        if task is None:
            return await asyncio.to_thread(fn, *args, **kwargs)
        loop = asyncio.get_running_loop()
        queued = time.monotonic()
        wait_key = name + "等待"
        active = task["active_steps"]
        timings = task["timings_seconds"]
        closed = False

        def update(state, when):
            if task["status"] != "running" or closed:
                return
            if state == "waiting":
                task["waiting_for"] = name
                active.pop(name, None)
                active[wait_key] = queued
            elif state == "running":
                task.pop("waiting_for", None)
                active.pop(wait_key, None)
                active[name] = when
                timings[wait_key] = round(timings.get(wait_key, 0) + when - queued, 2)
            else:
                active.pop(name, None)

        def observe(state, when):
            if not closed and not loop.is_closed():
                loop.call_soon_threadsafe(update, state, when)

        # Queue before dispatch so a batch cannot occupy every AstrBot executor
        # thread waiting for the memory guard. The worker still owns its RLock.
        self._pixel_waiters.append(tid)
        if self._pixel_slot.locked():
            update("waiting", queued)
        token = image_work_observer.set(observe)
        try:
            async with self._pixel_slot:
                self._pixel_waiters.remove(tid)
                return await asyncio.to_thread(fn, *args, **kwargs)
        finally:
            closed = True
            if tid in self._pixel_waiters:
                self._pixel_waiters.remove(tid)
            image_work_observer.reset(token)
            task.pop("waiting_for", None)
            active.pop(wait_key, None)

    async def _denoise(self, tid, data, level):
        result = await self._timed(tid, "去噪", self._local_pixels(
            tid, "去噪", denoise_anime_l0_bytes, data, level=level,
            preserve_lines=self._tasks[tid]["kind"] in ("tryon", "recut")))
        timing = self._tasks[tid]["timings_seconds"]
        sample = [timing["去噪"], timing.get("去噪等待", 0)]
        self.denoise_samples[level] = (self.denoise_samples.get(level, []) + [sample])[-10:]
        try:
            self.storage.kv_set("denoise_samples_v1", self.denoise_samples)
        except Exception:
            logging.getLogger(__name__).warning("未能保存去噪耗时", exc_info=True)
        return result

    def clear_finished_tasks(self) -> int:
        keys = [k for k, v in self._tasks.items() if v.get("status") != "running"]
        for k in keys:
            self._tasks.pop(k, None)
        return len(keys)

    def _lock_for(self, key: str) -> asyncio.Lock:
        lock = self._session_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[key] = lock
        return lock

    async def _emit(self, topic: str, payload: dict[str, Any]) -> None:
        for fn in list(self.event_listeners):
            try:
                res = fn(topic, payload)
                if hasattr(res, "__await__"):
                    await res
            except Exception:
                pass

    def _safety_cfg(self) -> dict[str, Any]:
        return dict((self.storage.get_settings() or {}).get("safety_prompt") or {})

    def _sanitize_prompt(self, text: str) -> str:
        return _sanitize_prompt_safety(text, self._safety_cfg())

    def _identity_anchor(self, profile: dict[str, Any] | None) -> str:
        return _build_identity_anchor(profile, self._safety_cfg())

    def _photo_pool_configs(self, role: str) -> list[dict[str, Any]]:
        settings = self.storage.get_settings()
        providers = settings.get("providers") or {}
        if role == "extract":
            raw = dict(providers.get("extract") or {})
            if not raw.get("reuse_photo", True):
                return [raw]
        pool = providers.get("photo_pool")
        if isinstance(pool, list) and pool:
            enabled = [dict(x) for x in pool if isinstance(x, dict) and x.get("enabled", True)]
            return enabled if enabled else [dict(x) for x in pool if isinstance(x, dict)][:1]
        return [dict(providers.get("photo") or {})]

    def _provider_for(self, role: str) -> RelayImageProvider:
        raw_list = self._photo_pool_configs(role)
        raw = dict(raw_list[0] if raw_list else {})
        sig = json.dumps(raw, sort_keys=True, ensure_ascii=False)
        cache_attr = "_extract_provider_cache" if role == "extract" else "_photo_provider_cache"
        cached = getattr(self, cache_attr)
        if cached and cached[0] == sig:
            return cached[1]
        raw_runtime = self.storage.get_settings().get("runtime") or {}
        conc = max(1, int(raw_runtime.get("max_concurrency") or self._max_concurrency or 2))
        inst = RelayImageProvider(ProviderConfig.from_dict(raw), max_concurrency=conc)
        setattr(self, cache_attr, (sig, inst))
        return inst

    def _image_limit(self) -> int:
        runtime = self.storage.get_settings().get("runtime") or {}
        return max(1, min(8, int(runtime.get("max_concurrency") or self._max_concurrency)))

    async def notify_image_limit_changed(self) -> None:
        async with self._image_slots:
            self._image_slots.notify_all()

    async def _generate_for_task(self, tid, role, req):
        return await self._timed(tid, "生图", self._generate_image_with_failover(role, req, tid=tid))

    async def _generate_image_with_failover(
        self, role: str, req: ImageGenRequest, *, tid: str = "",
    ) -> ImageGenResult:
        # FIFO across all channels; cancellations must wake the new head.
        ticket = tid or uuid.uuid4().hex
        task = self._tasks.get(tid)
        async with self._image_slots:
            self._image_waiters.append(ticket)
            start = time.monotonic()
            if task:
                task["active_steps"].pop("生图", None)
                task["active_steps"]["生图等待"] = start
            try:
                await self._image_slots.wait_for(lambda: self._image_waiters[0] == ticket and self._images_running < self._image_limit())
                self._images_running += 1
            finally:
                self._image_waiters.remove(ticket)
                self._image_slots.notify_all()
                if task:
                    task["active_steps"].pop("生图等待", None)
                    task["active_steps"]["生图"] = time.monotonic()
                    timings = task["timings_seconds"]
                    timings["生图等待"] = round(timings.get("生图等待", 0) + time.monotonic() - start, 2)
        try:
            return await self._try_image_providers(role, req)
        finally:
            async with self._image_slots:
                self._images_running -= 1
                self._image_slots.notify_all()

    async def _try_image_providers(self, role: str, req: ImageGenRequest) -> ImageGenResult:
        pool = self._photo_pool_configs(role)
        errors: list[str] = []
        last_res: ImageGenResult | None = None
        for idx, cfg in enumerate(pool):
            label = str(cfg.get("name") or cfg.get("model") or f"供应商#{idx + 1}").strip()
            provider = RelayImageProvider(ProviderConfig.from_dict(cfg))
            try:
                res = await provider.generate(req)
            except Exception as exc:
                err_msg = str(exc) or type(exc).__name__
                errors.append(f"[{label}] {err_msg}")
                last_res = ImageGenResult(ok=False, error=err_msg, provider_label=label)
                continue
            if res.ok and res.image_bytes:
                if not res.provider_label:
                    res.provider_label = str(cfg.get("model") or label)
                return res
            errors.append(f"[{label}] {res.error or '生成失败'}")
            last_res = res
        if last_res is not None:
            combined = "；".join(errors) if len(errors) > 1 else (last_res.error or "生图请求失败。")
            return ImageGenResult(
                ok=False,
                error=combined,
                provider_label=last_res.provider_label,
            )
        return ImageGenResult(ok=False, error="尚未配置任何可用的生图供应商。")

    def _vision_cfg(self) -> dict[str, Any]:
        settings = self.storage.get_settings()
        providers = settings.get("providers") or {}
        return dict(providers.get("vision") or {})

    async def _call_vision(self, prompt: str, media_id: str | bytes, *, required: bool = False) -> str:
        """Call explicitly configured multimodal vision model (AstrBot provider or custom OpenAI Vision)."""
        cfg = self._vision_cfg()
        source = str(cfg.get("source") or "astrbot").strip()
        if source == "astrbot":
            pid = str(cfg.get("astrbot_provider_id") or "").strip()
            if not pid:
                if required:
                    raise RuntimeError("尚未配置多模态视觉理解模型，请在「系统配置 → 供应商」中选择支持识图的 AstrBot 模型供应商。")
                return ""
            if self.astrbot_vision_callback is None:
                if required:
                    raise RuntimeError("当前运行环境未挂载 AstrBot 模型调用通道。")
                return ""
            if isinstance(media_id, bytes):
                import tempfile
                from pathlib import Path
                preview = await asyncio.to_thread(_portrait_preview, media_id)
                with tempfile.TemporaryDirectory(prefix="wardrobe-preview-") as folder:
                    path = Path(folder) / "portrait.jpg"
                    path.write_bytes(preview)
                    return await self.astrbot_vision_callback(pid, prompt, str(path))
            local_path = str(self.media.resolve_path(media_id))
            return await self.astrbot_vision_callback(pid, prompt, local_path)

        base_url = str(cfg.get("base_url") or "").strip()
        api_key = str(cfg.get("api_key") or "").strip()
        model = str(cfg.get("model") or "").strip()
        if not base_url or not api_key or not model:
            if required:
                raise RuntimeError("自定义多模态视觉理解接口尚未填写完整，请先补全基地址、密钥与模型标识。")
            return ""
        if isinstance(media_id, bytes):
            import base64
            preview = await asyncio.to_thread(_portrait_preview, media_id)
            data_url = "data:image/jpeg;base64," + base64.b64encode(preview).decode("ascii")
        else:
            data_url = self.media.read_data_url(media_id, thumb_px=768)
        return await describe_image_via_vision(cfg, prompt=prompt, image_data_url=data_url)

    # ---------------- Profile ----------------

    async def infer_profile_appearance(self, media_ids: list[str]) -> str:
        """Analyze character reference photos to summarize appearance prompt."""
        if not media_ids:
            raise ValueError("请先上传至少一张人物参考图片。")
        first = str(media_ids[0])
        prompt = (
            "请以简洁精确的书面中文概括画面中人物的固定外貌特征（发色、发型、瞳色、脸型气质、身材比例及画风基调），"
            "请使用「清秀柔和」「优雅」「成年」等健康合规词汇，避免使用「幼态」「稚嫩」「萝莉」等易触发审核误判的词汇。"
            "不要描述具体穿着与背景环境，也不要输出任何文件名、编号或图片引用标记，控制在 120 字以内，供人物一致性绘画提示词使用。"
        )
        desc = await self._call_vision(prompt, first, required=True)
        desc = self._sanitize_prompt(_clean_vision_caption(desc))
        if not desc:
            raise RuntimeError("多模态视觉模型未返回有效外貌描述，请检查所选供应商是否支持图像输入。")
        return desc

    async def import_solis_persona(self, session_id: str = "") -> dict[str, Any]:
        """Read character persona from connected SOLIS host for profile import."""
        if self.solis_persona_callback is None:
            raise RuntimeError("当前未挂载 SOLIS 人设读取接口。")
        info = await self.solis_persona_callback(str(session_id or ""))
        if not info or not info.get("linked"):
            raise RuntimeError("当前未检测到已连接的 SOLIS 会话，请确认 SOLIS 插件已加载并存在活跃会话。")
        raw = str(info.get("persona_text") or "").strip()
        if not raw:
            raise RuntimeError("未能从 SOLIS 读取到人设文本，请检查 AstrBot 人格配置或会话状态。")
        cleaned_lines = [line.strip() for line in raw.splitlines() if line.strip()]
        compact = "；".join(cleaned_lines)
        if len(compact) > 600:
            compact = compact[:597] + "…"
        raw_gender = str(info.get("gender") or "female").strip()
        return {
            "raw_text": raw,
            "appearance_text": compact,
            "gender": raw_gender if raw_gender in ("female", "male") else "female",
            "session_id": str(info.get("session_id") or ""),
        }

    async def generate_profile_reference(
        self,
        *,
        scope_key: str = "default",
        art_style: str = "",
        gender: str = "",
        appearance_text: str = "",
        style_prompt: str = "",
        negative_prompt: str = "",
        source_media_ids: list[str] | None = None,
        reference_images: list[tuple[bytes, str]] | None = None,
        extra_note: str = "",
        set_as_primary: bool = False,
        save_to_profile: bool = True,
        include_headshot: bool = True,
    ) -> dict[str, Any]:
        """Generate a turnaround and optional paired headshot; preview never edits the profile."""
        req_scope = str(scope_key or "default").strip() or "default"
        profile = self.storage.get_profile(req_scope, resolve_active=(req_scope == "default"))
        eff_style = str(art_style or profile.get("art_style") or "anime").strip()
        if eff_style not in ("anime", "realistic"):
            eff_style = "anime"
        eff_gender = str(gender or profile.get("gender") or "female").strip()
        if eff_gender not in ("female", "male"):
            eff_gender = "female"

        src_image_refs: list[ImageReference] = []
        for img_bytes, img_mime in (reference_images or [])[:3]:
            if img_bytes:
                src_image_refs.append(
                    ImageReference(
                        label="用户上传的人物原始参考图（忠实还原图中角色的画风、五官、发型、身形与下身/局部特征）",
                        raw_bytes=img_bytes,
                        mime=str(img_mime or "image/png"),
                    )
                )
        remaining_slots = max(0, 3 - len(src_image_refs))
        for raw_mid in (source_media_ids or [])[:remaining_slots]:
            smid = str(raw_mid or "").strip()
            if smid and self.media.exists(smid):
                src_image_refs.append(
                    ImageReference(
                        label="人物原始参考图（严格还原图中角色的面部五官、脸型比例、发色挑染、瞳色、发饰配件、下身特征与原图画风质感）",
                        raw_bytes=self.media.read_bytes(smid),
                        mime=_mime_for_media(smid),
                    )
                )

        note_text = str(extra_note or "").strip()
        has_explicit_input = bool(src_image_refs or note_text or appearance_text.strip())
        if src_image_refs or note_text:
            # Independent turnaround mode: never silently pull stale profile text unless explicitly provided
            desc = str(appearance_text or "").strip()
            style = str(style_prompt or "").strip()
            neg = str(negative_prompt or "").strip()
        else:
            desc = str(appearance_text or profile.get("appearance_text") or "").strip()
            style = str(style_prompt or profile.get("style_prompt") or "").strip()
            neg = str(negative_prompt or profile.get("negative_prompt") or "").strip()

        if not src_image_refs and not desc and not note_text:
            raise ValueError("请至少上传一张参考图，或填写人物外貌/补充描述文案。")

        effective_profile = {**profile, "art_style": eff_style, "gender": eff_gender}
        safe_desc = self._sanitize_prompt(desc)
        safe_note = self._sanitize_prompt(note_text)
        safe_style = self._sanitize_prompt(style)
        if src_image_refs and (safe_desc or safe_note):
            mode_hint = "依据参考图与补充描述绘制四视图"
        elif src_image_refs:
            mode_hint = "依据参考图绘制角色四视图"
        else:
            mode_hint = "依据人设绘制角色四视图"

        tid = self._start_task(
            "profile_ref",
            f"生成角色四视图{'与正面头肩图' if include_headshot else ''} · {profile.get('name', '默认形象')}",
            stage=mode_hint,
            progress=25,
        )
        try:
            detail = (
                "保持原有发型轮廓、发色、分缝、扎点与左右发饰位置。用连贯明暗表现发量，"
                "从发根到发尾疏密有别，细束自然交叠收尖，保留微小散发和透光层次，不把卷发概括成等宽硬边带状闭环。"
                "保留虹膜层次、睫毛、柔和肤色过渡和细微高光，不磨皮或过度锐化。"
            )
            prompt_parts: list[str] = []
            if src_image_refs:
                prompt_parts.append(
                    "【以图生四视图一致性约束】如原稿包含局部特写与多视角，以正脸特写确定五官，以全身确定体态与发长；只选同一造型，不混合备选发型，不复制拼版。忠实于原有画风、线条笔触、上色技法、"
                    "头身比例、面部五官神态、发色层次、刘海轮廓、身体/腿部纹案特征及所有发饰配件，"
                    "切勿擅自改变原图画风、拉长身形或替换/新增发饰；将原参考图人物以全身站姿延展补全为正、3/4 侧、正侧、背四个视角。"
                )
            else:
                prompt_parts.append(_art_style_medium_hint(effective_profile))

            prompt_parts.append(
                "生成角色设定四视图全身参考横版展示图（16:9 横幅构图，单一角色多视角设定图 / Character Turnaround Sheet）。"
                "同一画布从左至右依次并排绘制同一位角色的四个完整全身站姿视角，头顶与脚底高度水平对齐：\n"
                "1. 正面全身站姿（清晰五官神态与正视角轮廓）；\n"
                "2. 四分之三微侧身全身站姿（展示立体发丝与发饰佩戴效果）；\n"
                "3. 正侧面全身站姿（清晰展示头身比例与后脑发型轮廓）；\n"
                "4. 背面全身站姿（展示背面长发/发尾及肩背轮廓）。\n\n"
                "固定平视机位与比例，让同一人原地依次转至 0°、45°、90°、180°，不要用镜像代替旋转。四人等距不交叠，头顶脚底留少量边距，充分利用画幅。"
                "四个视角瞳色、脸型、肩宽、腰线、膝高与发尾长度一致，非对称标记始终在角色自身同一侧。双臂自然微离躯干，手指放松，双脚完整着地。"
                "保留膝盖、锁骨和关节处的柔和体积阴影及原有纹理。"
                "统一穿着素雅整洁的日常简约休闲常服（纯白色宽松圆领棉质T恤、浅灰色及膝休闲短裤与白色简约运动鞋），方便后续替换服装；"
                "采用纯净柔和的浅暖灰棚拍纯色背景（#F4F2EE），光线柔和均匀，无多余道具、无文字标签、无字幕、无网格分隔线、无水印。"
            )
            prompt_parts.append(detail)
            user_entries: list[tuple[str, str]] = []
            if safe_desc:
                user_entries.append(("角色外貌与人设特征", safe_desc))
            if safe_note:
                user_entries.append(("补充细节与生成要求", safe_note))
            if safe_style:
                user_entries.append(("画风质感基调", safe_style))
            user_block = _format_user_prompt_block(user_entries)
            if user_block:
                prompt_parts.append(user_block)

            neg_default = (
                "多人不同角色，擅自改变原图画风，头身比失真，"
                "更换或新增未在参考图中出现的发饰，文字标注，视角编号，台词字幕，水印，分隔黑线，复杂背景，裁切头部或脚部，畸变五官"
            )
            eff_neg = neg if (neg and not src_image_refs) else (neg or neg_default)

            async def sheet() -> ImageGenResult:
                return await self._generate_for_task(tid, "photo", ImageGenRequest(
                    prompt="\n\n".join(prompt_parts), negative_prompt=eff_neg,
                    aspect_ratio="16:9", references=src_image_refs,
                ))

            async def headshot(inputs: list[ImageReference]) -> str:
                prompt = "\n\n".join(filter(None, [
                    "生成独立单人正面头肩特写，只画一个人。参考图如含多视角或多款发型，选正面全身对应的发型，优先参照同款正脸特写的五官和笔触。"
                    "眼平正视镜头，头不歪不转，双眼清楚，神情自然。完整保留头顶和发饰，顶部少量留白，下边缘止于肩线，长发自然延伸出下沿，无需展示发尾。"
                    "只露素白圆领衣领与肩部，浅暖灰纯底，柔和均匀布光。忠实还原同一角色的脸型、眼距、瞳色、五官比例和原画质感，不复制原稿排版。",
                    detail, "角色资料（仅参考外貌与画风）：" + "；".join(value for _, value in user_entries) if user_entries else "",
                    "以上描述仅提取与头肩有关的身份和画风细节，不为展示服装、下肢或其他视角而缩小人脸。",
                ]))
                req = ImageGenRequest(prompt=prompt, negative_prompt="，".join(filter(None, [neg, "多人，拼图，全身，侧脸，裁掉头顶，文字，水印"])),
                                      aspect_ratio="1:1", references=inputs)
                # Use an independent FIFO ticket so concurrent requests do not share task timings.
                try:
                    result = await self._timed(tid, "头肩图", self._generate_image_with_failover("photo", req))
                    if result.ok and result.image_bytes:
                        return self.media.save_bytes("refs", result.image_bytes)
                except Exception:
                    logging.getLogger(__name__).warning("正面头肩图生成失败，保留四视图", exc_info=True)
                return ""

            self._update_task(tid, progress=45, stage="绘制角色四视图与正面头肩图" if include_headshot else "绘制角色四视图")
            portrait = ""
            if include_headshot and src_image_refs:
                res, portrait = await asyncio.gather(sheet(), headshot(src_image_refs))
            else:
                res = await sheet()
            if not res.ok:
                raise RuntimeError(res.error or "人物四视图参考图生成失败。")
            mid = self.media.save_bytes("refs", res.image_bytes)
            if include_headshot and not src_image_refs:
                self._update_task(tid, progress=72, stage="依据四视图绘制正面头肩图")
                portrait = await headshot([ImageReference(label="同一角色四视图", raw_bytes=self.media.read_bytes(mid), mime=_mime_for_media(mid))])
            if portrait == mid:
                portrait = ""
            warning = "头肩图未能生成，仅保留四视图。" if include_headshot and not portrait else ""
            result_ids = {"media_id": mid, "headshot_media_id": portrait, "warning": warning}
            if not save_to_profile:
                self._finish_task(tid, ok=True, stage="角色参考图已生成", detail=warning or "等待确认是否加入参考图库")
                return {"profile": profile, **result_ids, "saved_to_profile": False}

            refs = [*list(profile.get("ref_media_ids") or []), mid][-3:]
            primary = mid if set_as_primary else str(profile.get("primary_ref_media_id") or "").strip()
            if not primary or primary not in refs:
                primary = mid
            updated = self.storage.save_profile(
                {
                    **profile,
                    "scope_key": profile.get("scope_key") or req_scope,
                    "art_style": eff_style,
                    "gender": eff_gender,
                    "appearance_text": desc if desc else profile.get("appearance_text", ""),
                    "style_prompt": style if style else profile.get("style_prompt", ""),
                    "negative_prompt": neg if neg else profile.get("negative_prompt", ""),
                    "ref_media_ids": refs,
                    "primary_ref_media_id": primary,
                }, pair=(mid, portrait),
            )
            self._finish_task(tid, ok=True, stage="人物四视图已入库", detail=warning or ("四视图与头肩图已配对保存" if portrait else "角色四视图已保存"))
            return {"profile": updated, **result_ids, "saved_to_profile": True}
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="参考图生成失败", error=str(exc))
            raise

    # ---------------- Garment Extraction & Generation ----------------

    async def _analyze_garment_metadata(self, media_id: str, slot: str, fallback_desc: str = "") -> dict[str, Any]:
        slot_def = slot_map_from_defs(self.storage.get_slot_defs()).get(slot)
        slot_label = slot_def["label_zh"] if slot_def else slot
        prompt = (
            f"请分析这张【{slot_label}】单品图片，并严格返回一行 JSON 对象，包含以下键：\n"
            f"- name: 简短优雅的中文单品名称（6~14字）\n"
            f"- description: 简明书面中文外观描述（材质、颜色、版型、细节，20~45字）\n"
            f"- visual_prompt: 简洁英文视觉提示词片段\n"
            f"- style_tags: 2~3个中文风格标签数组\n"
            f"- seasons: 适用季节数组，仅限 spring/summer/autumn/winter\n"
            f"- temp_min: 最低适用摄氏温度数字\n"
            f"- temp_max: 最高适用摄氏温度数字\n"
            f"- scene_type: home（居家睡衣类）/ outdoor（外出穿着）/ universal（通用）"
        )
        raw_reply = ""
        try:
            raw_reply = await self._call_vision(prompt, media_id, required=False)
        except Exception:
            raw_reply = ""
        parsed: dict[str, Any] = {}
        if raw_reply:
            m = _JSON_BLOCK_RE.search(raw_reply)
            if m:
                try:
                    parsed = json.loads(m.group(0))
                except Exception:
                    parsed = {}
        return {
            "name": str(parsed.get("name") or fallback_desc[:14] or f"新款{slot_label}").strip(),
            "description": str(parsed.get("description") or fallback_desc or f"精裁{slot_label}单品").strip(),
            "visual_prompt": str(parsed.get("visual_prompt") or "").strip(),
            "style_tags": [str(x) for x in (parsed.get("style_tags") or ["日常"])[:4] if str(x).strip()],
            "seasons": [str(x) for x in (parsed.get("seasons") or ["spring", "autumn"]) if x in ("spring", "summer", "autumn", "winter")],
            "temp_min": float(parsed.get("temp_min") if parsed.get("temp_min") is not None else 10.0),
            "temp_max": float(parsed.get("temp_max") if parsed.get("temp_max") is not None else 28.0),
            "scene_type": str(parsed.get("scene_type") or "universal") if parsed.get("scene_type") in ("home", "outdoor", "universal") else "universal",
        }

    async def extract_garment_from_image(
        self,
        *,
        source_media_id: str,
        slot: str,
        name: str = "",
        extra_note: str = "",
        scene_type: str = "universal",
    ) -> dict[str, Any]:
        """Extract clean studio flat-lay garment image from an arbitrary reference photo."""
        slot_norm = str(slot or "").strip().lower()
        smap = slot_map_from_defs(self.storage.get_slot_defs())
        if slot_norm not in smap:
            raise ValueError(f"不支持的服装部位：{slot}")
        slot_def = smap[slot_norm]
        src_bytes = self.media.read_bytes(source_media_id)
        tid = self._start_task("extract", f"单件提衣 · {name.strip() or slot_def['label_zh']}", stage="调用生图提取平铺单品", progress=25)
        try:
            settings = self.storage.get_settings()
            tmpl = str(settings.get("extraction_prompt") or DEFAULT_EXTRACTION_PROMPT)
            prompt = tmpl.format(slot_label=slot_def["label_zh"], slot_en=slot_def["label_en"])
            user_block = _format_user_prompt_block([("补充指定要求", extra_note)])
            if user_block:
                prompt = f"{prompt}\n\n{user_block}"

            res = await self._generate_for_task(tid,
                "extract",
                ImageGenRequest(
                    prompt=prompt,
                    negative_prompt="人体，人脸，手臂，腿部，衣架，文字标注，水印，杂乱背景",
                    aspect_ratio="1:1",
                    references=[
                        ImageReference(
                            label=f"原图（目标部位：{slot_def['label_zh']}）",
                            raw_bytes=src_bytes,
                            mime=_mime_for_media(source_media_id),
                        )
                    ],
                ),
            )
            if not res.ok:
                raise RuntimeError(res.error or "单品提取失败。")

            self._update_task(tid, progress=75, stage="分析单品视觉属性")
            clean_mid = self.media.save_bytes("garments", res.image_bytes)
            fam, hx = extract_dominant_color_family(res.image_bytes)
            meta = await self._analyze_garment_metadata(clean_mid, slot_norm, fallback_desc=extra_note or name)
            saved = self.storage.save_garment(
                {
                    "name": name.strip() or meta["name"],
                    "slot": slot_norm,
                    "media_id": clean_mid,
                    "source_media_id": source_media_id,
                    "description": meta["description"],
                    "visual_prompt": meta["visual_prompt"],
                    "style_tags": meta["style_tags"],
                    "seasons": meta["seasons"],
                    "temp_min": meta["temp_min"],
                    "temp_max": meta["temp_max"],
                    "scene_type": scene_type if scene_type in ("home", "outdoor", "universal") else meta["scene_type"],
                    "ownership_status": "owned",
                    "source": "generated",
                    "color_family": fam,
                    "dominant_hex": hx,
                }
            )
            await self._emit("wardrobe.item.acquired", {"garment": saved, "method": "extract"})
            self._finish_task(tid, ok=True, stage="已完成入库", detail=saved["name"])
            return saved
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="提衣失败", error=str(exc))
            raise

    async def generate_garment_from_text(
        self,
        *,
        slot: str,
        description: str,
        name: str = "",
        scene_type: str = "universal",
        seasons: list[str] | None = None,
        temp_min: float | None = None,
        temp_max: float | None = None,
        source: str = "generated",
        ownership_status: str = "owned",
    ) -> dict[str, Any]:
        """Generate a studio flat-lay garment item directly from text description."""
        slot_norm = str(slot or "").strip().lower()
        smap = slot_map_from_defs(self.storage.get_slot_defs())
        if slot_norm not in smap:
            raise ValueError(f"不支持的服装部位：{slot}")
        desc = str(description or "").strip()
        if not desc:
            raise ValueError("请填写单品描述。")
        slot_def = smap[slot_norm]
        tid = self._start_task("generate_garment", f"文本生成 · {name.strip() or slot_def['label_zh']}", stage="调用生图绘制平铺单品", progress=25)
        try:
            settings = self.storage.get_settings()
            tmpl = str(settings.get("garment_text_prompt") or DEFAULT_GARMENT_TEXT_PROMPT)
            base_prompt = tmpl.format(slot_label=slot_def["label_zh"], slot_en=slot_def["label_en"], description=desc)
            user_block = _format_user_prompt_block([("单品生成描述", desc)])
            prompt = f"{base_prompt}\n\n{user_block}" if user_block else base_prompt

            res = await self._generate_for_task(tid,
                "extract",
                ImageGenRequest(
                    prompt=prompt,
                    negative_prompt="人体，模特，衣架，文字标签，水印",
                    aspect_ratio="1:1",
                ),
            )
            if not res.ok:
                raise RuntimeError(res.error or "单品图像生成失败。")

            self._update_task(tid, progress=75, stage="解析单品结构化标签")
            clean_mid = self.media.save_bytes("garments", res.image_bytes)
            fam, hx = extract_dominant_color_family(res.image_bytes)
            meta = await self._analyze_garment_metadata(clean_mid, slot_norm, fallback_desc=desc)
            saved = self.storage.save_garment(
                {
                    "name": name.strip() or meta["name"],
                    "slot": slot_norm,
                    "media_id": clean_mid,
                    "description": meta["description"] or desc,
                    "visual_prompt": meta["visual_prompt"] or desc,
                    "style_tags": meta["style_tags"],
                    "seasons": seasons or meta["seasons"],
                    "temp_min": temp_min if temp_min is not None else meta["temp_min"],
                    "temp_max": temp_max if temp_max is not None else meta["temp_max"],
                    "scene_type": scene_type if scene_type in ("home", "outdoor", "universal") else meta["scene_type"],
                    "ownership_status": ownership_status,
                    "source": source,
                    "color_family": fam,
                    "dominant_hex": hx,
                }
            )
            await self._emit("wardrobe.item.acquired", {"garment": saved, "method": "text"})
            self._finish_task(tid, ok=True, stage="已完成入库", detail=saved["name"])
            return saved
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="生成失败", error=str(exc))
            raise

    async def decompose_outfit_image(
        self,
        image_bytes: bytes,
        *,
        scope_key: str = "default",
        auto_wear: bool = False,
        session_id: str = "",
        user_hint: str = "",
    ) -> dict[str, Any]:
        """Decompose a full-body / outfit photo into separate garments & save a curated outfit using only 2 AI calls."""
        if not image_bytes:
            raise ValueError("请提供有效服装参考图片。")

        tid = self._start_task("decompose", "整套图双调用智能拆解", stage="视觉识别全身单品清单", progress=15)
        try:
            return await self._decompose_outfit_image_inner(
                tid,
                image_bytes,
                scope_key=scope_key,
                auto_wear=auto_wear,
                session_id=session_id,
                user_hint=user_hint,
            )
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="拆解失败", error=str(exc))
            raise

    async def _decompose_outfit_image_inner(
        self,
        tid: str,
        image_bytes: bytes,
        *,
        scope_key: str,
        auto_wear: bool,
        session_id: str,
        user_hint: str,
    ) -> dict[str, Any]:

        source_mid = self.media.save_bytes("original", image_bytes)
        slot_defs = self.storage.get_slot_defs()
        smap = slot_map_from_defs(slot_defs)
        slot_lines = "\n".join(
            f"- {d['key']}（{d['label_zh']} / {d['label_en']}，结构角色：{d.get('role', 'optional')}）"
            for d in slot_defs
        )
        hint_line = f"\n用户补充说明：{user_hint.strip()}" if str(user_hint or "").strip() else ""

        # Call #1: Single structured Vision LLM call to identify all pieces + full metadata + outfit metadata
        vlm_prompt = (
            "你是一位专业的服装制版师与造型顾问。请仔细观察图片中人物穿着的整套服饰（或平铺穿搭组合），\n"
            "将其拆解为独立可穿着的散件清单，并严格仅返回一行 JSON 对象（不要输出额外说明）。\n\n"
            f"当前支持拆解入库的部位标识如下（必须严格选用下列 key，每个 key 至多出现 1 次）：\n{slot_lines}\n"
            "部位结构规则：若整体是一条连衣裙/连体服，请选用 onepiece 类部位（如 dress），不要同时拆分 top 与 bottom；"
            "若是上下分体套装，则分别输出 top_part 与 bottom_part，再按需补充外套、帽饰、袜类、鞋履、配饰等实际存在且清晰可见的散件。不要凭空编造图中不存在的部位。\n"
            f"{hint_line}\n\n"
            "JSON 结构要求：\n"
            "{\n"
            '  "outfit_name": "简短优雅的中文套装名（4~12字）",\n'
            '  "outfit_description": "整套穿搭氛围与搭配效果简述（20~50字）",\n'
            '  "scene_type": "outdoor 或 home 或 universal",\n'
            '  "seasons": ["spring", "autumn"],\n'
            '  "temp_min": 12,\n'
            '  "temp_max": 25,\n'
            '  "items": [\n'
            "    {\n"
            '      "slot": "部位key",\n'
            '      "name": "单品中文名（6~14字）",\n'
            '      "description": "单品颜色、面料、版型与细节的规范书面中文描述（15~40字）",\n'
            '      "visual_prompt": "concise English studio flat-lay visual description for image generation",\n'
            '      "style_tags": ["标签1", "标签2"]\n'
            "    }\n"
            "  ]\n"
            "}"
        )
        raw_reply = await self._call_vision(vlm_prompt, source_mid, required=True)
        m = _JSON_BLOCK_RE.search(raw_reply or "")
        if not m:
            raise RuntimeError("视觉模型未能按结构化格式识别图中散件，请尝试改用单件提取或更换图片。")
        try:
            parsed = json.loads(m.group(0))
        except Exception as exc:
            raise RuntimeError(f"拆解结果 JSON 解析失败：{exc}") from exc

        return await self._generate_knolling_pieces_and_save(
            tid,
            parsed,
            slot_defs=slot_defs,
            smap=smap,
            scope_key=scope_key,
            auto_wear=auto_wear,
            session_id=session_id,
            source_mid=source_mid,
            source_bytes=image_bytes,
            source_tag="extract",
        )

    async def _call_text_llm(self, prompt: str) -> str:
        """Best-effort text-only structured prompt using configured provider."""
        cfg = self._vision_cfg()
        source = str(cfg.get("source") or "astrbot").strip()
        if source == "astrbot":
            pid = str(cfg.get("astrbot_provider_id") or "").strip()
            if pid and self.astrbot_vision_callback is not None:
                return await self.astrbot_vision_callback(pid, prompt, "")
            return ""
        base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
        api_key = str(cfg.get("api_key") or "").strip()
        model = str(cfg.get("model") or "").strip()
        if not (base_url and api_key and model):
            return ""
        import aiohttp

        endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        body = {"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.4}
        async with aiohttp.ClientSession() as session:
            async with session.post(endpoint, headers=headers, json=body, timeout=aiohttp.ClientTimeout(total=45)) as resp:
                if resp.status >= 400:
                    return ""
                data = await resp.json(content_type=None)
        choices = data.get("choices") or []
        return str(((choices[0] or {}).get("message") or {}).get("content") or "").strip() if choices else ""

    def _fallback_parse_outfit_text(self, description: str, smap: dict[str, dict[str, Any]]) -> dict[str, Any]:
        desc = " ".join(str(description or "").split()).strip()
        is_home = any(k in desc for k in ("居家", "睡衣", "睡裙", "起居", "毛绒", "拖鞋"))
        scene = "home" if is_home else "outdoor"
        is_dress = any(k in desc for k in ("连衣裙", "长裙", "短裙", "娃娃裙", "睡裙")) and not any(
            k in desc for k in ("上衣", "衬衫", "开衫", "裤", "半身裙", "百褶裙")
        )
        items: list[dict[str, Any]] = []
        if is_dress and "dress" in smap:
            items.append({"slot": "dress", "name": f"{desc[:10]}连衣裙", "description": desc, "visual_prompt": desc})
        else:
            if "top" in smap:
                items.append({"slot": "top", "name": "配套主题上衣", "description": f"{desc}中的上衣部分", "visual_prompt": f"upper top garment matching: {desc}"})
            if "bottom" in smap:
                items.append({"slot": "bottom", "name": "配套主题下装", "description": f"{desc}中的下装部分", "visual_prompt": f"bottom skirt or trousers matching: {desc}"})
        if any(k in desc for k in ("外套", "大衣", "风衣", "西装", "开衫")) and "outerwear" in smap:
            items.append({"slot": "outerwear", "name": "配套外套", "description": f"{desc}中的外套", "visual_prompt": f"outerwear coat matching: {desc}"})
        if any(k in desc for k in ("贝雷帽", "帽子", "发箍", "蝴蝶结", "头饰")) and "headwear" in smap:
            items.append({"slot": "headwear", "name": "配套头饰", "description": f"{desc}中的帽饰", "visual_prompt": f"cute headwear accessory matching: {desc}"})
        if any(k in desc for k in ("袜", "丝袜", "小腿袜", "中筒袜")) and "legwear" in smap:
            items.append({"slot": "legwear", "name": "配套袜饰", "description": f"{desc}中的袜饰", "visual_prompt": f"socks matching: {desc}"})
        if "footwear" in smap:
            shoe_name = "居家毛绒拖鞋" if is_home else "配套日常鞋履"
            items.append({"slot": "footwear", "name": shoe_name, "description": f"{desc}中的鞋履", "visual_prompt": f"footwear shoes matching: {desc}"})
        if any(k in desc for k in ("包", "背包", "斜挎包", "围巾", "项链")) and "accessory" in smap:
            items.append({"slot": "accessory", "name": "配套随身包袋", "description": f"{desc}中的包袋配饰", "visual_prompt": f"handbag accessory matching: {desc}"})
        return {
            "outfit_name": desc[:12] or "创意定制套装",
            "outfit_description": desc,
            "scene_type": scene,
            "seasons": ["spring", "autumn"],
            "temp_min": 12.0,
            "temp_max": 24.0,
            "items": items,
        }

    async def generate_outfit_from_text(
        self,
        description: str,
        *,
        scope_key: str = "default",
        auto_wear: bool = False,
        session_id: str = "",
    ) -> dict[str, Any]:
        """Generate a complete coordinated set of garment pieces + outfit from one text prompt in a single grid call."""
        desc = str(description or "").strip()
        if not desc:
            raise ValueError("请输入整套穿搭的风格与单品描述。")

        tid = self._start_task("generate_outfit", "文字生整套散件", stage="构思分部位散件搭配清单", progress=18)
        try:
            slot_defs = self.storage.get_slot_defs()
            smap = slot_map_from_defs(slot_defs)
            slot_lines = "\n".join(
                f"- {d['key']}（{d['label_zh']} / {d['label_en']}，角色：{d.get('role', 'optional')}）"
                for d in slot_defs
            )
            llm_prompt = (
                "你是服装搭配策划师。请依据用户提供的整套穿搭文字需求，规划 3~6 件风格协调、可独立入库的散件单品清单，并严格仅返回一行 JSON 对象：\n"
                f"用户需求：{desc}\n\n"
                f"可用部位 key 列表：\n{slot_lines}\n"
                "结构规则：连身裙装选用 onepiece 类（如 dress），不与 top/bottom 并存；分体穿搭同时包含 top_part 与 bottom_part，按需搭配鞋袜外套配饰。\n\n"
                "JSON 结构：\n"
                "{\n"
                '  "outfit_name": "套装名称（4~12字）",\n'
                '  "outfit_description": "整套穿搭氛围与搭配描述（20~50字）",\n'
                '  "scene_type": "outdoor 或 home 或 universal",\n'
                '  "seasons": ["spring", "autumn"],\n'
                '  "temp_min": 12,\n'
                '  "temp_max": 24,\n'
                '  "items": [\n'
                '    {"slot": "key", "name": "单品中文名", "description": "单品描述", "visual_prompt": "detailed English flat-lay description", "style_tags": ["标签"]}\n'
                "  ]\n"
                "}"
            )
            parsed: dict[str, Any] = {}
            try:
                raw_reply = await self._call_text_llm(llm_prompt)
                m = _JSON_BLOCK_RE.search(raw_reply or "")
                if m:
                    parsed = json.loads(m.group(0))
            except Exception:
                parsed = {}

            if not parsed or not list(parsed.get("items") or []):
                parsed = self._fallback_parse_outfit_text(desc, smap)

            return await self._generate_knolling_pieces_and_save(
                tid,
                parsed,
                slot_defs=slot_defs,
                smap=smap,
                scope_key=scope_key,
                auto_wear=auto_wear,
                session_id=session_id,
                source_mid="",
                source_bytes=None,
                source_tag="generated",
                user_prompt_note=desc,
            )
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="生成失败", error=str(exc))
            raise

    async def _generate_knolling_pieces_and_save(
        self,
        tid: str,
        parsed: dict[str, Any],
        *,
        slot_defs: list[dict[str, Any]],
        smap: dict[str, dict[str, Any]],
        scope_key: str,
        auto_wear: bool,
        session_id: str,
        source_mid: str,
        source_bytes: bytes | None,
        source_tag: str,
        user_prompt_note: str = "",
    ) -> dict[str, Any]:
        raw_items = list(parsed.get("items") or [])
        resolved_slots: dict[str, str] = {}
        item_meta_by_slot: dict[str, dict[str, Any]] = {}
        ordered_slots: list[str] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            sk = str(entry.get("slot") or "").strip().lower()
            if sk not in smap or sk in item_meta_by_slot:
                continue
            prev_keys = set(resolved_slots.keys())
            next_slots = apply_slot_assignment(resolved_slots, sk, f"tmp_{sk}", slot_defs=slot_defs)
            for rk in prev_keys - set(next_slots.keys()):
                item_meta_by_slot.pop(rk, None)
                if rk in ordered_slots:
                    ordered_slots.remove(rk)
            resolved_slots = next_slots
            slot_def = smap[sk]
            item_meta_by_slot[sk] = {
                "slot": sk,
                "name": str(entry.get("name") or f"新款{slot_def['label_zh']}").strip()[:32],
                "description": str(entry.get("description") or f"精选{slot_def['label_zh']}单品").strip(),
                "visual_prompt": str(entry.get("visual_prompt") or entry.get("description") or slot_def["label_en"]).strip(),
                "style_tags": [str(x) for x in (entry.get("style_tags") or ["套装收录"])[:4] if str(x).strip()],
            }
            ordered_slots.append(sk)

        if not ordered_slots:
            raise RuntimeError("未能解析出任何有效服装部位散件。")

        outfit_scene = str(parsed.get("scene_type") or "universal")
        if outfit_scene not in ("home", "outdoor", "universal"):
            outfit_scene = "universal"
        outfit_seasons = [
            str(s) for s in (parsed.get("seasons") or ["spring", "autumn"])
            if s in ("spring", "summer", "autumn", "winter")
        ] or ["spring", "autumn"]
        temp_min = float(parsed.get("temp_min") if parsed.get("temp_min") is not None else 10.0)
        temp_max = float(parsed.get("temp_max") if parsed.get("temp_max") is not None else 26.0)

        self._update_task(
            tid,
            progress=48,
            stage=f"网格平铺生图（{len(ordered_slots)} 件散件）",
            detail=str(parsed.get("outfit_name") or ""),
        )
        pos_labels = [
            ["左上格", "右上格", "左下格", "右下格"],
            ["第1行左格", "第1行中格", "第1行右格", "第2行左格", "第2行中格", "第2行右格"],
        ]
        items_spec = [item_meta_by_slot[sk] for sk in ordered_slots]
        sliced_pieces: list[tuple[str, str, str]] = []  # (media_id, color_family, dominant_hex)

        for chunk_idx in range(0, len(items_spec), 6):
            chunk = items_spec[chunk_idx : chunk_idx + 6]
            n = len(chunk)
            if n <= 4:
                cols, rows, aspect = 2, 2, "1:1"
                coords = pos_labels[0]
            else:
                cols, rows, aspect = 3, 2, "3:2"
                coords = pos_labels[1]
            cell_lines = [
                f"- {coords[i]}：{it['name']}（{smap[it['slot']]['label_zh']} / {it['visual_prompt']}）"
                for i, it in enumerate(chunk)
            ]
            lead = (
                f"严格参照附带原图中的服装款式、色彩、图案印花与材质细节，将以下 {n} 件散件分别拆解并以标准 {cols}列×{rows}行 均匀留白网格平铺展示："
                if source_bytes
                else f"设计一套风格配色高度协调统一的服装搭配，并将以下 {n} 件独立散件以标准 {cols}列×{rows}行 均匀留白网格平铺展示："
            )
            grid_prompt = (
                lead + "\n" + "\n".join(cell_lines)
                + "\n\n构图与质感硬性要求：\n"
                "1. 整个画面采用完全均匀纯净的浅中性灰白背景（#F7F7F8），所有单品各自独立位于对应象限中心，互不遮挡、互不重叠。\n"
                "2. 严禁绘制网格黑线、边框线、虚线，严禁出现任何文字、标签、数字编号、水印。\n"
                "3. 严禁出现人体、脸部、四肢、模特假人或衣架，仅展示干净立体的平铺/隐形剪裁实物散件。"
            )
            user_grid_block = _format_user_prompt_block([("整套穿搭需求", user_prompt_note)])
            if user_grid_block:
                grid_prompt = f"{grid_prompt}\n\n{user_grid_block}"
            refs = (
                [
                    ImageReference(
                        label="整套服装原图（严格按图中对应单品样式拆解提取）",
                        raw_bytes=source_bytes,
                        mime=_mime_for_media(source_mid),
                    )
                ]
                if source_bytes
                else []
            )
            gen_res = await self._generate_for_task(tid,
                "extract",
                ImageGenRequest(
                    prompt=grid_prompt,
                    negative_prompt="网格线，黑框，分隔线，文字，数字，标牌，水印，人体，人脸，手臂，腿部，模特，衣架，杂乱背景",
                    aspect_ratio=aspect,
                    references=refs,
                ),
            )
            if not gen_res.ok:
                raise RuntimeError(gen_res.error or "整套散件平铺生图失败。")
            pieces_bytes = await asyncio.to_thread(slice_knolling_grid_bytes, gen_res.image_bytes, n, cols, rows, output_size=768)
            for pb in pieces_bytes:
                fam, hx = await asyncio.to_thread(extract_dominant_color_family, pb)
                sliced_pieces.append((self.media.save_bytes("garments", pb), fam, hx))

        self._update_task(tid, progress=84, stage="本地切片定色与组装套装")
        saved_garments: list[dict[str, Any]] = []
        real_slots: dict[str, str] = {}
        for item_meta, (piece_mid, fam, hx) in zip(items_spec, sliced_pieces):
            sk = item_meta["slot"]
            g = self.storage.save_garment(
                {
                    "name": item_meta["name"],
                    "slot": sk,
                    "media_id": piece_mid,
                    "source_media_id": source_mid,
                    "description": item_meta["description"],
                    "visual_prompt": item_meta["visual_prompt"],
                    "style_tags": item_meta["style_tags"],
                    "seasons": outfit_seasons,
                    "temp_min": temp_min,
                    "temp_max": temp_max,
                    "scene_type": outfit_scene,
                    "ownership_status": "owned",
                    "source": source_tag,
                    "color_family": fam,
                    "dominant_hex": hx,
                }
            )
            saved_garments.append(g)
            real_slots[sk] = g["id"]
            await self._emit("wardrobe.item.acquired", {"garment": g, "method": source_tag})

        saved_outfit: dict[str, Any] | None = None
        ok_valid, _ = validate_outfit_slots(real_slots, slot_defs=slot_defs)
        if ok_valid:
            saved_outfit = await self.save_outfit_with_collage(
                {
                    "name": str(parsed.get("outfit_name") or "定制组合套装").strip()[:28],
                    "description": str(parsed.get("outfit_description") or "").strip(),
                    "scene_type": outfit_scene,
                    "seasons": outfit_seasons,
                    "temp_min": temp_min,
                    "temp_max": temp_max,
                    "slot_order": [g["slot"] for g in saved_garments],
                    "ref_mode": "both",
                },
                real_slots,
            )
            if auto_wear:
                saved_outfit = await self.wear_outfit(
                    saved_outfit["id"],
                    scope_key=scope_key,
                    session_id=session_id,
                )

        self._finish_task(
            tid,
            ok=True,
            stage="成套入库完成",
            detail=f"收录 {len(saved_garments)} 件" + (f" · {saved_outfit['name']}" if saved_outfit else ""),
        )
        return {
            "source_media_id": source_mid,
            "garments": saved_garments,
            "outfit": saved_outfit,
        }

    def sample_and_fill_garment_color(self, garment: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
        """Compute and persist dominant color family for a garment from its image."""
        if not force and garment.get("color_family"):
            return garment
        mid = str(garment.get("media_id") or "").strip()
        if not mid or not self.media.exists(mid):
            return garment
        try:
            fam, hx = extract_dominant_color_family(self.media.read_bytes(mid))
            return self.storage.save_garment({**garment, "color_family": fam, "dominant_hex": hx})
        except Exception:
            return garment

    def ensure_garment_colors(self) -> int:
        """Backfill missing color_family/dominant_hex for existing wardrobe garments."""
        updated_cnt = 0
        for g in self.storage.list_garments():
            if not g.get("color_family") and g.get("media_id") and self.media.exists(g["media_id"]):
                res = self.sample_and_fill_garment_color(g, force=True)
                if res.get("color_family"):
                    updated_cnt += 1
        return updated_cnt

    async def refine_garment_from_source(self, garment_id: str) -> dict[str, Any]:
        """Single-item fallback refinement using its stored ``source_media_id``."""
        g = self.storage.get_garment(garment_id)
        if g is None:
            raise ValueError("未找到指定单品。")
        source_mid = str(g.get("source_media_id") or "").strip()
        if not source_mid or not self.media.exists(source_mid):
            raise ValueError("该单品无原始整套参考图，无法执行单件原图精修。")
        smap = slot_map_from_defs(self.storage.get_slot_defs())
        slot_norm = str(g.get("slot") or "").strip().lower()
        slot_def = smap.get(slot_norm) or {"label_zh": slot_norm, "label_en": slot_norm.title()}
        src_bytes = self.media.read_bytes(source_mid)
        tid = self._start_task("refine", f"单件精修 · {g.get('name', slot_norm)}", stage="依据原图单独重提单品", progress=30)
        try:
            settings = self.storage.get_settings()
            tmpl = str(settings.get("extraction_prompt") or DEFAULT_EXTRACTION_PROMPT)
            prompt = tmpl.format(slot_label=slot_def["label_zh"], slot_en=slot_def["label_en"])
            cue = f"{g.get('name', '')}：{g.get('description', '')}".strip("：")
            user_block = _format_user_prompt_block([("目标单品细节锚点", cue)])
            if user_block:
                prompt = f"{prompt}\n\n{user_block}"

            res = await self._generate_for_task(tid,
                "extract",
                ImageGenRequest(
                    prompt=prompt,
                    negative_prompt="人体，人脸，手臂，腿部，衣架，文字标注，水印，杂乱背景",
                    aspect_ratio="1:1",
                    references=[
                        ImageReference(
                            label=f"原图（精修提取部位：{slot_def['label_zh']}）",
                            raw_bytes=src_bytes,
                            mime=_mime_for_media(source_mid),
                        )
                    ],
                ),
            )
            if not res.ok:
                raise RuntimeError(res.error or "单件精修重提失败。")

            new_mid = self.media.save_bytes("garments", res.image_bytes)
            fam, hx = extract_dominant_color_family(res.image_bytes)
            updated = self.storage.save_garment({**g, "media_id": new_mid, "color_family": fam, "dominant_hex": hx})
            self.storage.invalidate_collages_for_garment(garment_id)
            self._finish_task(tid, ok=True, stage="精修更新完成", detail=updated["name"])
            return updated
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="精修失败", error=str(exc))
            raise

    async def _bg_decompose_and_wear(
        self,
        image_bytes: bytes,
        *,
        scope_key: str,
        session_id: str,
        user_hint: str,
    ) -> None:
        try:
            await self.decompose_outfit_image(
                image_bytes,
                scope_key=scope_key,
                auto_wear=True,
                session_id=session_id,
                user_hint=user_hint,
            )
        except Exception:
            pass

    async def quick_try_image_and_decompose(
        self,
        image_bytes: bytes,
        *,
        scope_key: str = "default",
        session_id: str = "",
        location_text: str = "",
        intent: str = "",
        target_mime: str = "image/png",
    ) -> dict[str, Any]:
        """Fast foreground try-on shot directly from user outfit photo + async 2-call wardrobe decomposition."""
        if not image_bytes:
            raise ValueError("请随消息附带或引用目标服装图片。")

        tid = self._start_task("quick_try", "来图即时试穿出图", stage="合成穿衣试拍预览", progress=30)
        try:
            profile = self.storage.get_profile(scope_key)
            refs = self._collect_profile_references(profile)
            outfit_src_mid = self.media.save_bytes("original", image_bytes)
            refs.append(
                ImageReference(
                    label="目标试穿服装参考图（严格穿着图中呈现的全套服装、袜饰、鞋履与配饰）",
                    raw_bytes=image_bytes,
                    mime=target_mime,
                )
            )
            prompt_sections = [
                self._identity_anchor(profile),
                _art_style_medium_hint(profile),
                "生成角色自然穿搭试拍照片。严格保持人物参考图中的面容五官、发色发型、身材比例与画风一致，"
                "同时令角色完整穿着服装参考图中的所有服饰、配饰与鞋履。严禁水印或画面文字。",
            ]
            if location_text:
                prompt_sections.append(f"当前所处环境地点：{self._sanitize_prompt(location_text)}")
            user_entries: list[tuple[str, str]] = []
            if profile.get("appearance_text"):
                user_entries.append(("人物外貌基准", self._sanitize_prompt(profile["appearance_text"])))
            if profile.get("style_prompt"):
                user_entries.append(("画风质感要求", self._sanitize_prompt(profile["style_prompt"])))
            if intent:
                user_entries.append(("补充画面与姿态意图", self._sanitize_prompt(intent)))
            user_block = _format_user_prompt_block(user_entries)
            if user_block:
                prompt_sections.append(user_block)

            res = await self._generate_for_task(tid,
                "photo",
                ImageGenRequest(
                    prompt="\n\n".join(s for s in prompt_sections if s),
                    negative_prompt=str(profile.get("negative_prompt") or ""),
                    aspect_ratio="3:4",
                    references=refs,
                ),
            )
            if not res.ok:
                raise RuntimeError(res.error or "快速试穿生图失败。")

            photo_bytes = res.image_bytes
            denoise_cfg = self.storage.get_settings().get("image_denoise") or {}
            d_level = str(denoise_cfg.get("level") or "off").strip().lower()
            if d_level in ("light", "medium", "strong") and bool(denoise_cfg.get("apply_photos", False)):
                try:
                    photo_bytes = await self._denoise(tid, photo_bytes, d_level)
                except Exception:
                    pass
            photo_mid = self.media.save_bytes("photos", photo_bytes)
            active = self.storage.get_active_outfit(scope_key)
            record = self.storage.add_photo(
                session_id=session_id,
                outfit_id=active["id"] if active else "",
                mode="selfie",
                media_id=photo_mid,
                prompt_used="\n\n".join(s for s in prompt_sections if s),
                intent=intent or "来图快速试穿",
                location_text=location_text,
                target_media_id=outfit_src_mid,
                provider_name=res.provider_label or self._provider_for("photo").config.model,
            )
            self.maybe_purge_expired_archives()
            record["file_path"] = str(self.media.resolve_path(photo_mid))

            task = asyncio.create_task(
                self._bg_decompose_and_wear(
                    image_bytes,
                    scope_key=scope_key,
                    session_id=session_id,
                    user_hint=intent,
                )
            )
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
            self._finish_task(tid, ok=True, stage="试拍完成，已入列拆件", detail=record["id"])
            return {"photo": record, "decomposition_task": task}
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="来图试穿失败", error=str(exc))
            raise

    # ---------------- Outfit Collage & Try-On ----------------

    async def build_collage_for_slots(
        self,
        outfit_name: str,
        slot_map: dict[str, str],
        slot_order: list[str] | None = None,
    ) -> tuple[str, str]:
        """Validate slots, render Outfit Reference Sheet in worker thread, and return ``(media_id, fingerprint)``."""
        slot_defs = self.storage.get_slot_defs()
        ok, msg = validate_outfit_slots(slot_map, slot_defs=slot_defs)
        if not ok:
            raise ValueError(msg)
        items: list[dict[str, Any]] = []
        for slot, gid in slot_map.items():
            g = self.storage.get_garment(gid)
            if g is None:
                raise ValueError(f"部位 {slot} 指定的单品不存在或已被删除。")
            if g["slot"] != slot:
                raise ValueError(f"单品「{g['name']}」部位与槽位 {slot} 不符。")
            items.append({"slot": slot, "garment": g})

        fp = compute_collage_fingerprint(outfit_name or "今日穿搭组合", items, slot_order=slot_order)
        png_bytes = await asyncio.to_thread(
            render_outfit_collage_bytes,
            outfit_name or "今日穿搭组合",
            items,
            self.media,
            slot_defs=slot_defs,
            slot_order=slot_order,
        )
        cid = self.media.save_bytes("collages", png_bytes)
        return cid, fp

    async def save_outfit_with_collage(
        self,
        payload: dict[str, Any],
        slots: dict[str, str],
    ) -> dict[str, Any]:
        """Validate completeness, generate dynamic collage, and persist outfit."""
        slot_defs = self.storage.get_slot_defs()
        ok, msg = validate_outfit_slots(slots, slot_defs=slot_defs)
        if not ok:
            raise ValueError(msg)
        name = str(payload.get("name") or "").strip() or "私人定制穿搭"
        slot_order = list(payload.get("slot_order") or [])
        cid, fp = await self.build_collage_for_slots(name, slots, slot_order=slot_order)
        # Auto-derive description if left blank
        desc = str(payload.get("description") or "").strip()
        if not desc:
            parts = []
            for slot, gid in slots.items():
                g = self.storage.get_garment(gid)
                if g:
                    parts.append(g["name"])
            desc = "、".join(parts)
        enriched = dict(payload)
        enriched["name"] = name
        enriched["description"] = desc
        enriched["collage_media_id"] = cid
        enriched["collage_fingerprint"] = fp
        return self.storage.save_outfit(enriched, slots)

    async def ensure_outfit_collage(self, outfit: dict[str, Any]) -> str:
        """Ensure collage image exists on disk for the outfit."""
        cid = str(outfit.get("collage_media_id") or "")
        slot_order = list(outfit.get("slot_order") or [])
        fp = compute_collage_fingerprint(outfit.get("name") or "", outfit.get("items") or [], slot_order=slot_order)
        if cid and outfit.get("collage_fingerprint") == fp and self.media.exists(cid):
            return cid
        cid, fp = await self.build_collage_for_slots(
            outfit.get("name") or "",
            dict(outfit.get("slots") or {}),
            slot_order=slot_order,
        )
        self.storage.update_outfit_media(outfit["id"], collage_media_id=cid, collage_fingerprint=fp)
        outfit["collage_media_id"] = cid
        outfit["collage_fingerprint"] = fp
        return cid

    def _collect_profile_references(self, profile: dict[str, Any], *, use_headshot: bool = True) -> list[ImageReference]:
        refs: list[ImageReference] = []
        primary = str(profile.get("primary_ref_media_id") or "").strip()
        ordered_ids: list[str] = []
        if primary:
            ordered_ids.append(primary)
        portrait = (profile.get("headshots") or {}).get(primary) if use_headshot else None
        if portrait and self.media.exists(primary) and self.media.exists(portrait):
            ordered_ids.append(portrait)
        for mid in profile.get("ref_media_ids") or []:
            if mid and mid not in ordered_ids:
                ordered_ids.append(mid)
        for idx, mid in enumerate(ordered_ids[:2]):
            if self.media.exists(mid):
                label = "角色主形象参考图" if idx == 0 else "角色辅助视角参考图"
                if mid == portrait:
                    label = "角色正面头肩细节参考图"
                refs.append(
                    ImageReference(
                        label=label,
                        raw_bytes=self.media.read_bytes(mid),
                        mime=_mime_for_media(mid),
                    )
                )
        return refs

    async def _collect_outfit_references(self, outfit: dict[str, Any]) -> tuple[list[ImageReference], str]:
        """Collect reference images according to outfit's ``ref_mode`` (collage / tryon_first / both)."""
        ref_mode = str(outfit.get("ref_mode") or "both").strip()
        collage_mid = await self.ensure_outfit_collage(outfit)
        tryon_mid = str(outfit.get("tryon_media_id") or "").strip()
        has_tryon = bool(tryon_mid and self.media.exists(tryon_mid))

        refs: list[ImageReference] = []
        strategy_used = "collage"
        if ref_mode == "tryon_first" and has_tryon:
            refs.append(
                ImageReference(
                    label="角色试穿定妆效果参考图（优先严格遵循该穿着造型）",
                    raw_bytes=self.media.read_bytes(tryon_mid),
                    mime=_mime_for_media(tryon_mid),
                )
            )
            strategy_used = "tryon_first"
        elif ref_mode == "both" and has_tryon:
            refs.append(
                ImageReference(
                    label="角色试穿定妆照（整体上身效果与版型比例参考）",
                    raw_bytes=self.media.read_bytes(tryon_mid),
                    mime=_mime_for_media(tryon_mid),
                )
            )
            refs.append(
                ImageReference(
                    label="套装单品拼图参考板（各部位精准细节与配饰清单）",
                    raw_bytes=self.media.read_bytes(collage_mid),
                    mime=_mime_for_media(collage_mid),
                )
            )
            strategy_used = "both"
        else:
            refs.append(
                ImageReference(
                    label="当前穿搭拼图参考板（按部位标注严格穿着对应单品）",
                    raw_bytes=self.media.read_bytes(collage_mid),
                    mime=_mime_for_media(collage_mid),
                )
            )
        return refs, strategy_used

    @staticmethod
    def _default_poster_meta(outfit: dict[str, Any]) -> dict[str, Any]:
        """Build deterministic poster title & visual theme fallback from outfit metadata."""
        raw_name = re.sub(r"[·•\s\-_（）()【】\[\]「」]", "", str(outfit.get("name") or "").strip())
        theme_zh = raw_name[:5] or "今日风尚"
        scene = str(outfit.get("scene_type") or "universal").strip()
        tags_text = " ".join(str(t) for t in (outfit.get("style_tags") or [])) + " " + str(outfit.get("description") or "")
        if any(k in tags_text for k in ("国风", "新中式", "汉服", "古风", "水墨", "旗袍", "和风", "刺绣")):
            default_style = "oriental_ink"
        elif any(k in tags_text for k in ("机能", "工装", "街头", "极简", "运动", "西装", "通勤")):
            default_style = "editorial_bold"
        else:
            default_style = "romantic_serif"
        theme_en = "QUIET HOME" if scene == "home" else ("DAILY VOGUE" if default_style != "oriental_ink" else "SERENE VERSE")
        accent = "#9A7B56"
        for it in (outfit.get("items") or []):
            hx = str((it.get("garment") or {}).get("dominant_hex") or "").strip()
            if re.match(r"^#[0-9A-Fa-f]{6}$", hx) and hx.upper() not in ("#F3EFEA", "#FFFFFF", "#252324"):
                accent = hx.upper()
                break
        return {
            "theme_zh": theme_zh,
            "theme_en": theme_en,
            "keywords": ["ATELIER", "SIGNATURE"],
            "poster_style": default_style,
            "accent_hex": accent,
        }

    @classmethod
    def normalize_poster_meta(
        cls,
        raw: dict[str, Any] | None,
        outfit: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Sanitize and normalize poster theme fields (1-5 zh chars, clean English, valid style)."""
        base = cls._default_poster_meta(outfit or {})
        src = dict(raw or {})

        raw_zh = re.sub(r"[，。、！？!?,.\s\-_「」『』【】\"']", "", str(src.get("theme_zh") or "").strip())
        theme_zh = raw_zh[:5] if raw_zh else base["theme_zh"]

        raw_en = re.sub(r"[^A-Za-z0-9\s\-&]", "", str(src.get("theme_en") or "").strip()).upper()
        words_en = [w for w in raw_en.split() if w][:4]
        theme_en = " ".join(words_en) if words_en else base["theme_en"]

        raw_kw = src.get("keywords")
        if isinstance(raw_kw, str):
            raw_kw = [x.strip() for x in re.split(r"[,，;/|\s]+", raw_kw) if x.strip()]
        keywords = [
            re.sub(r"[^A-Za-z0-9\-\s]", "", str(x)).strip().upper()
            for x in (raw_kw or [])
            if str(x).strip()
        ]
        keywords = [k for k in keywords if k][:3] or base["keywords"]

        valid_styles = {s["key"] for s in POSTER_STYLES}
        style = str(src.get("poster_style") or "").strip()
        if style not in valid_styles:
            style = base["poster_style"]

        accent = str(src.get("accent_hex") or "").strip().upper()
        if not re.match(r"^#[0-9A-F]{6}$", accent):
            accent = base["accent_hex"]

        return {
            "theme_zh": theme_zh,
            "theme_en": theme_en,
            "keywords": keywords,
            "poster_style": style,
            "accent_hex": accent,
        }

    async def _analyze_portrait_cut_and_poster(
        self,
        media_id: str | bytes,
        outfit: dict[str, Any],
        *,
        reuse_copy: bool = False,
    ) -> tuple[dict[str, list[float]], dict[str, Any]]:
        """Locate crops on the new image; request poster copy only for an untitled outfit."""
        prompt = (
            "【局部细节坐标】识别图中人物三个关键细节区域的归一化坐标框 [x0, y0, x1, y1]（0.0~1.0，左上角为原点）：\n"
            "- face：头部、发型发饰与面部妆容特写范围（略带颈部领口）；\n"
            "- attire：肩部以下至大腿上方的服装主体；\n"
            "- lower：膝盖上下至脚底的腿部、袜类与鞋履完整范围。\n"
        )
        outfit_ctx = f"{outfit.get('name', '')}：{outfit.get('description', '')}".strip("：")
        prompt += f"参考穿搭：{outfit_ctx}。根据这张新图的置景、氛围和光线选择画报风格与配色。\n"
        fields = '{"face":[x0,y0,x1,y1],"attire":[x0,y0,x1,y1],"lower":[x0,y0,x1,y1],'
        if not reuse_copy:
            prompt += (
                "- theme_zh：1~5 个汉字的诗意或时尚主题短名（禁止标点与空格，如「莓云眠」「绣云鹤」「白昼序」「暮色行」）；\n"
                "- theme_en：1~4 个全大写英文主题词（如「CLOUD BERRY」「CELESTIAL CRANE」「VELVET NOON」）；\n"
                '- keywords：2~3 个全大写英文关键词数组（如 ["SOFT","COZY"]）；\n'
            )
            fields += '"theme_zh":"...","theme_en":"...","keywords":["...","..."],'
        prompt += (
            "- poster_style：从 editorial_bold（现代锋锐）、romantic_serif（浪漫复古）、oriental_ink（东方诗意）中选最契合的一项；\n"
            "- accent_hex：与新图主色调协调的十六进制点缀色（如 #E5989B）。\n"
            '仅返回以下字段的合法 JSON：' + fields + '"poster_style":"...","accent_hex":"#..."}'
        )
        boxes: dict[str, list[float]] = {}
        raw_meta: dict[str, Any] = {}
        try:
            raw = await self._call_vision(prompt, media_id, required=False)
            if raw:
                m = _JSON_BLOCK_RE.search(str(raw))
                if m:
                    data = json.loads(m.group(0))
                    if isinstance(data, dict):
                        for key in ("face", "attire", "lower"):
                            val = data.get(key)
                            if isinstance(val, list) and len(val) == 4:
                                boxes[key] = [float(x) for x in val]
                        for mkey in ("theme_zh", "theme_en", "keywords", "poster_style", "accent_hex"):
                            if mkey in data:
                                raw_meta[mkey] = data[mkey]
        except Exception:
            pass
        if reuse_copy:
            # Preserve even manually edited text. Missing/invalid design choices keep the prior style.
            previous = dict(outfit.get("poster_meta") or {})
            style = str(raw_meta.get("poster_style") or "").strip()
            if style in {item["key"] for item in POSTER_STYLES}:
                previous["poster_style"] = style
            color = str(raw_meta.get("accent_hex") or "").strip()
            if re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                previous["accent_hex"] = color.upper()
            return boxes, previous
        return boxes, self.normalize_poster_meta(raw_meta, outfit)

    def _vary_layout(self, layout: str) -> str:
        # Reserve at planning completion, not after the slow image request. Keep
        # explicit directional choices compatible: never mirror a planned scene.
        if not layout:
            return ""
        if self._recent_layouts[-1:] == [layout]:
            alternatives = [key for key in ("center", "wrap", "steps") if key not in self._recent_layouts]
            layout = random.choice(alternatives)
        self._recent_layouts = [*self._recent_layouts[-1:], layout]
        return layout

    _SURF_PLAN = "海面前景：短栈桥下海水横贯前沿、包住木桩，占可见地面三分之一，两道弧浪贴水收拢。"

    def _reserve_shot(self) -> tuple[str, str]:
        # Reserve before awaiting the planner, including concurrent batch requests.
        poses = ("双脚分开自然站稳", "顺步向前、两脚各走一线", "侧身轻倚、双脚平行落地",
                 "顺势转身回望、一脚点地", "坐在有支撑的边缘、双脚自然落下", "侧向迈出小步、重心转移")
        cameras = ("正面平视", "左前方约25°平视", "右前方约25°平视",
                   "正面轻俯约8°", "左前方约15°轻俯约6°", "右前方约15°轻俯约6°")
        pose = random.choice([p for p in poses if all(p != old for old, _ in self._recent_shots)])
        camera = random.choice([c for c in cameras if all(c != old for _, old in self._recent_shots)])
        self._recent_shots = [*self._recent_shots[-3:], (pose, camera)]
        return pose, camera

    async def _plan_tryon_art_direction(
        self,
        outfit: dict[str, Any],
        item_lines: list[str],
        extra_note: str = "",
        *, color_context: str = "",
    ) -> tuple[str, str, str, str]:
        """Plan art direction, scene tag, key color and composition in one request."""
        outfit_name = str(outfit.get("name") or "").strip()
        outfit_desc = str(outfit.get("description") or "").strip()
        scene_type = str(outfit.get("scene_type") or "").strip()
        recent_avoid = list(self._recent_tryon_scenes[-4:])
        note_clean = str(extra_note or "").strip()

        if self._recent_pose_text is None:
            self._recent_pose_text = []
            for photo in self.storage.list_photos(mode="portrait", status="all", limit=16):
                if photo.get("status") == "trash":
                    continue
                match = re.search(r"^人物姿态：(.+)$", photo.get("prompt_used") or "", re.M)
                if match and match[1][:100] not in self._recent_pose_text:
                    self._recent_pose_text.insert(0, match[1][:100])
                    if len(self._recent_pose_text) == 4:
                        break
        pose_hint, camera = self._reserve_shot()
        # 1. Try lightweight text LLM art direction first
        avoid_line = (
            f"最近已用过的置景（本次严禁重复相同元素或构图）：{'、'.join(recent_avoid)}\n"
            if recent_avoid and not note_clean
            else ""
        )
        user_pref_line = (
            f"用户指定的场景/氛围偏好（最高优先级，必须忠实围绕它展开）：{note_clean}\n"
            if note_clean
            else ""
        )
        layout_options = "、".join(f"{key}（{name}）" for key, name in TRYON_LAYOUTS.items())
        planner_prompt = (
            "你是顶尖时装画报美术指导。请为下面这套穿搭策划一个「独一无二、绝不雷同」的全身立绘局部置景与姿态方案。\n"
            f"穿搭名称：{outfit_name}\n"
            f"穿搭说明：{outfit_desc}\n"
            f"适用场景：{scene_type}\n"
            f"人物与色彩参考：{color_context}\n"
            f"单品清单：\n" + "\n".join(item_lines) + "\n"
            + user_pref_line
            + avoid_line
            + f"近四次姿态（仅供避重）：{'；'.join(self._recent_pose_text) or '无'}\n"
            + f"本次动作方向：{pose_hint}；机位：{camera}。优先用户明确指定的动作和机位；仅当坐姿或倚靠缺乏支撑时改为独立站姿。"
            "从骨盆朝向、支撑脚、手部互动改变轮廓，不只换表情或道具。默认双腿不交叉，不以歪头内八作为固定动作。\n"
            "【核心要求】\n"
            "1. 用户指定优先。无景、极简、发后留空或特殊构图用 layout=none、hair_backing 留空。无景只描述留白。\n"
            "2. scene 写独立浮岛：主景顶面与两端完整，建筑用低矮封顶单元，非建筑不加屋顶。道具呼应服饰，地面外沿接一处自然近景，四边收口。仅近景海浪选 surf，其余 normal。\n"
            "3. 按坐高或站高布景，hair_backing 写实景如何从帽顶以上覆盖两侧飞发至最低发梢，发色明暗分离，风向朝内。空拱、网和透明物后须有实景。\n"
            "4. pose 明确重心、双脚和每只手唯一落点。默认坐姿双掌各撑同侧胯外座面、膝上留空；站姿单手互动，另一手放松。scene 不重复动作。\n"
            "5. screen 按人物、衣饰、环境边缘、透光反射及冲突分选色，不改场景配色。选 green(#00FF00)、magenta(#FF00FF)、blue(#0044FF) 中色差最大的；均冲突才用 neutral(#EAEAEF)，注意浅色误删。仅在 screen 写底色。\n"
            f"6. 近期布局：{self._recent_layouts or '无'}，同等适合时避重。layout：{layout_options}。左右按画面，高景在人后。\n"
            "只输出 JSON。用户有指定时原文会另附，保留其限制，策划只补充细节，不复述原文或规则。scene 约80字，hair_backing 约30字，pose 约50字，lighting 约25字。\n"
            '{"tag":"4~8字置景核心标签","hair_backing":"发丝后方的景物及其上下左右覆盖范围、透明物后景","scene":"空间结构、道具与前景氛围","foreground":"surf或normal","pose":"重心、双脚落点、左右手分别在做什么、表情","camera":"仅当用户指定机位时填写该机位，否则留空","lighting":"主光源、轮廓光与冷暖氛围","screen":"仅填一个候选英文值","layout":"仅填英文布局键或none"}'
        )
        try:
            raw = await self._call_text_llm(planner_prompt)
            if raw:
                m = _JSON_BLOCK_RE.search(str(raw))
                if m:
                    data = json.loads(m.group(0))
                    if isinstance(data, dict):
                        sc = str(data.get("scene") or "").strip()
                        po = str(data.get("pose") or "").strip()
                        li = str(data.get("lighting") or "").strip()
                        tg = str(data.get("tag") or sc[:10]).strip()
                        if sc:
                            parts = [f"局部置景：{sc}"]
                            backing = data.get("hair_backing")
                            if isinstance(backing, str) and backing.strip():
                                parts.append(f"发后实体置景：{backing.strip()}")
                            if po or not note_clean:
                                po = po or pose_hint
                                parts.append(f"人物姿态：{po}")
                                self._recent_pose_text = [*self._recent_pose_text[-3:], po[:100]]
                            if po or backing:
                                override = str(data.get("camera") or "").strip()[:60] if note_clean else ""
                                parts.append(f"镜头机位：{override or camera}。")
                            if data.get("foreground") == "surf":
                                parts.append(self._SURF_PLAN)
                            if li:
                                parts.append(f"光影氛围：{li}")
                            screen = data.get("screen")
                            layout = str(data.get("layout") or "").strip().lower()
                            if not isinstance(backing, str) or not backing.strip() or layout == "none":
                                layout = ""
                            elif layout not in TRYON_LAYOUTS:
                                layout = "center"
                            return "\n".join(parts), tg, screen if isinstance(screen, str) else "", layout
        except Exception:
            pass

        # Never overlay an unrelated stock scene on a custom preset if planning failed.
        if note_clean:
            return f"依照用户指定场景与画面偏好构图，完整展示服装和鞋袜。未指定机位时用{camera}。", note_clean[:10], "", ""

        # 2. Choose a compact scene when no user preference or planner output is available
        haystack = f"{outfit_name} {outfit_desc} {scene_type} {note_clean} " + " ".join(item_lines)
        haystack_low = haystack.lower()
        scored: list[tuple[int, dict[str, Any]]] = []
        for concept in TRYON_SCENE_CONCEPTS:
            if concept["key"] in recent_avoid:
                continue
            score = sum(1 for kw in concept["tags"] if kw.lower() in haystack_low)
            scored.append((score, concept))
        if not scored:
            scored = [(0, c) for c in TRYON_SCENE_CONCEPTS]
        max_score = max(s for s, _ in scored)
        pool = [c for s, c in scored if s == max_score] if max_score > 0 else [c for _, c in scored]
        chosen_scene = random.choice(pool)

        chosen_pose = random.choice([p for p in TRYON_POSE_VARIATIONS if p not in self._recent_pose_text])
        self._recent_pose_text = [*self._recent_pose_text[-3:], chosen_pose]

        plan_text = f"局部置景：{chosen_scene['desc']}\n人物姿态：{chosen_pose}\n镜头机位：{camera}"
        if chosen_scene["key"] == "seaside_rail":
            plan_text += "\n" + self._SURF_PLAN
        return plan_text, str(chosen_scene["key"]), "", "center"

    async def _process_portrait(
        self, raw: bytes, settings: dict[str, Any], backdrop: str, tid: str, *, strict: bool = False,
    ) -> bytes:
        """Use the source backdrop, not the newly selected engine, for scene fusion."""
        cutout_cfg = settings.get("portrait_cutout") or {}
        cut_mode = str(cutout_cfg.get("mode") or "chroma").strip().lower()
        preserve_scene = bool(cutout_cfg.get("preserve_scene", True))
        rembg_model = "birefnet-general-lite"
        use_native_transparent = cut_mode == "native_transparent"
        local_ready = cut_mode == "rembg" and get_rembg_status(rembg_model, models_dir=self.models_dir)["model_ready"]
        if strict:
            if use_native_transparent and backdrop != "native":
                raise ValueError("原生透明只能在生图时请求。请先在「立绘与画质」选择其他抠图方式。")
            if cut_mode == "rembg" and not local_ready:
                raise ValueError("请先在「立绘与画质」下载并启用本机 AI 权重。")
            if cut_mode == "remote" and not str(cutout_cfg.get("remote_url") or "").strip():
                raise ValueError("请先配置远程抠图地址。")
            if backdrop == "native" and not use_native_transparent:
                raw = await self._local_pixels(tid, "抠图", _neutralize_transparency, raw)
                backdrop = "neutral"
        cutout_bytes = None
        used_ai_cutout = False
        if use_native_transparent:
            self._update_task(tid, progress=68, stage="检查原生透明通道")
            cutout_bytes = await self._local_pixels(tid, "抠图", validate_native_portrait, raw)
        elif cut_mode == "remote" and str(cutout_cfg.get("remote_url") or "").strip():
            self._update_task(tid, progress=68, stage="调用远程 AI 抠图服务处理中")
            try:
                cutout_bytes = await keyout_portrait_remote_async(
                    raw,
                    protocol=str(cutout_cfg.get("remote_protocol") or "rembg_http"),
                    url=str(cutout_cfg.get("remote_url") or ""),
                    api_key=str(cutout_cfg.get("remote_api_key") or ""),
                    model_name=str(cutout_cfg.get("remote_model") or ""),
                    timeout_seconds=int(cutout_cfg.get("remote_timeout") or 45),
                    proxy=str(cutout_cfg.get("remote_proxy") or ""),
                )
                used_ai_cutout = True
            except MemoryError:
                raise
            except Exception:
                if strict:
                    raise
                logging.getLogger(__name__).warning("立绘 %s 抠图失败，回退幕布抠图", cut_mode, exc_info=True)
                cutout_bytes = None
        elif cut_mode == "rembg" and local_ready:
            self._update_task(tid, progress=68, stage=f"本机 AI 模型（{rembg_model}）抠图中")
            try:
                cutout_bytes = await self._local_pixels(tid, "抠图",
                    keyout_portrait_with_rembg,
                    raw,
                    model_name=rembg_model,
                    models_dir=self.models_dir,
                )
                used_ai_cutout = True
            except MemoryError:
                raise
            except Exception:
                if strict:
                    raise
                logging.getLogger(__name__).warning("立绘 %s 抠图失败，回退幕布抠图", cut_mode, exc_info=True)
                cutout_bytes = None
        # Fuse AI character protection with scenery preservation when preserve_scene is enabled
        if used_ai_cutout and cutout_bytes is not None and preserve_scene:
            self._update_task(tid, progress=74, stage="融合 AI 人物保护与主题置景蒙版")
            try:
                if backdrop == "neutral":
                    cutout_bytes = await self._local_pixels(tid, "抠图",
                        merge_ai_person_mask_with_neutral_backdrop, raw, cutout_bytes
                    )
                elif backdrop == "chroma":
                    cutout_bytes = await self._local_pixels(tid, "抠图",
                        merge_ai_person_mask_with_chroma, raw, cutout_bytes
                    )
            except MemoryError:
                raise
            except Exception:
                if strict:
                    raise
                logging.getLogger(__name__).warning("置景融合失败，保留 AI 蒙版", exc_info=True)
        if cutout_bytes is None:
            self._update_task(tid, progress=68, stage="智能幕布抠图与边缘处理")
            cutout_bytes = await self._local_pixels(tid, "抠图", keyout_portrait_background_rgba, raw)

        return cutout_bytes

    async def _protect_details(self, tid, matte, filtered, boxes):
        if filtered is matte or not isinstance(boxes, dict) or not boxes:
            return filtered
        try:
            return await self._timed(tid, "细节保护", self._local_pixels(
                tid, "细节保护", restore_portrait_details, matte, filtered, boxes))
        except (OSError, ValueError, MemoryError):
            logging.getLogger(__name__).warning("局部细节保护失败，保留去噪成品", exc_info=True)
            return filtered

    async def _frame_portrait(self, tid, pixels, boxes):
        try:
            return await self._timed(tid, "透明留白", self._local_pixels(
                tid, "透明留白", pad_portrait_canvas, pixels, boxes))
        except (OSError, ValueError, MemoryError):
            logging.getLogger(__name__).warning("扩边失败，保留原尺寸立绘", exc_info=True)
            return pixels, boxes

    async def _finish_portrait_pixels(self, cutout_bytes, settings, tid, *, strict=False) -> bytes:
        denoise_cfg = settings.get("image_denoise") or {}
        d_level = str(denoise_cfg.get("level") or "off").strip().lower()
        if d_level in ("light", "medium", "strong") and bool(denoise_cfg.get("apply_tryon", True)):
            if strict:
                self._update_task(tid, progress=77, stage="L0 平滑去噪润色中")
            try:
                cutout_bytes = await self._denoise(tid, cutout_bytes, d_level)
            except MemoryError:
                raise
            except Exception:
                if strict:
                    raise
                logging.getLogger(__name__).warning("立绘去噪失败，保留未去噪结果", exc_info=True)

        return cutout_bytes

    async def recut_portrait(self, photo_id: str, *, allow_remote: bool = False) -> dict[str, Any]:
        """Save a new gallery version; applying it to the outfit remains explicit."""
        async with self._lock_for("portrait:recut"):
            photo = self.storage.get_photo(photo_id)
            if not photo or photo["mode"] != "portrait" or photo["status"] == "trash":
                raise ValueError("立绘不存在或已移入回收站。")
            source = photo["target_media_id"]
            extra = photo.get("extra") or {}
            backdrop = extra.get("source_backdrop")
            if not source or backdrop not in ("native", "neutral", "chroma") or not self.media.exists(source):
                raise ValueError("该立绘未保留生图原图，无法重新抠图。")
            settings = self.storage.get_settings()
            mode = str(settings["portrait_cutout"].get("mode") or "chroma").strip().lower()
            if mode == "remote" and not allow_remote:
                raise ValueError("使用远程抠图前请确认发送原图。")
            tid = self._start_task("recut", "重新抠图", stage="读取立绘原图", progress=10)
            try:
                raw = await asyncio.to_thread(self.media.read_bytes, source)
                started = time.monotonic()
                matte = await self._timed(tid, "抠图", self._process_portrait(raw, settings, backdrop, tid, strict=True))
                result = await self._finish_portrait_pixels(matte, settings, tid, strict=True)
                boxes = extra.get("source_detail_boxes", extra.get("detail_boxes"))
                pixels = await self._protect_details(tid, matte, result, boxes)
                result, display_boxes = await self._frame_portrait(tid, pixels, boxes)
                mid = self.media.save_bytes("tryon", result)
                existing = self.storage.find_photo_by_media(photo["outfit_id"], mid)
                if existing and existing["status"] == "active" and existing["target_media_id"] == source:
                    self._finish_task(tid, ok=True, stage="已有相同立绘")
                    return {"photo": existing, "reused": True}
                self._update_task(tid, progress=92, stage="裁剪特写并保存新版立绘")
                crops = await self._timed(tid, "裁剪", asyncio.to_thread(crop_portrait_detail_zones, pixels, boxes))
                details = {name: self.media.save_bytes("tryon", data) for name, data in crops.items()}
                current = self.storage.get_photo(photo_id)
                if not current or current["status"] == "trash" or not self.media.exists(source):
                    raise ValueError("源立绘已删除。")
                extra = dict(extra)
                extra.pop("cutout_warning", None)
                version = self.storage.add_photo(
                    session_id="studio", outfit_id=photo["outfit_id"], mode="portrait", media_id=mid,
                    target_media_id=source, prompt_used=photo["prompt_used"], intent=photo["intent"].removeprefix("未抠图原图 · "),
                    location_text=photo["location_text"], provider_name=photo["provider_name"],
                    extra={**extra, "detail_media_ids": details, "recut_mode": mode,
                           "detail_boxes": display_boxes, "source_detail_boxes": boxes,
                           "pixel_sizes": portrait_sizes(raw, result, crops),
                           "timings_seconds": {**self._tasks[tid]["timings_seconds"], "总计": round(time.monotonic() - started, 2)}},
                )
                self._finish_task(tid, ok=True, stage="新版立绘已存入影像志")
                return {"photo": version, "reused": False}
            except Exception as exc:
                if not isinstance(exc, ValueError):
                    logging.getLogger(__name__).error(
                        "重新抠图失败，阶段：%s，异常类型：%s", self._tasks.get(tid, {}).get("stage"), type(exc).__name__,
                    )
                self._finish_task(tid, ok=False, stage="重新抠图失败", error=str(exc))
                raise

    async def generate_tryon_for_outfit(
        self,
        outfit_id: str,
        *,
        scope_key: str = "default",
        extra_note: str = "",
    ) -> dict[str, Any]:
        """Generate a clean 4:3 full-body AI lookbook portrait and crop detail close-ups."""
        outfit = self.storage.get_outfit(outfit_id)
        if outfit is None:
            raise ValueError("指定穿搭不存在。")
        tid = self._start_task("tryon", f"全身立绘 · {outfit['name']}", stage="准备人设与单品拼图板", progress=18)
        started = time.monotonic()
        timings = self._tasks[tid]["timings_seconds"]

        def timed(name, work):
            return self._timed(tid, name, work)

        try:
            profile = self.storage.get_profile(scope_key)
            collage_mid = await self.ensure_outfit_collage(outfit)

            refs: list[ImageReference] = []
            refs.extend(self._collect_profile_references(profile))
            refs.append(
                ImageReference(
                    label="套装单品拼图参考板",
                    raw_bytes=self.media.read_bytes(collage_mid),
                    mime=_mime_for_media(collage_mid),
                )
            )
            settings = self.storage.get_settings()
            # Pick a high-contrast chroma screen color considering BOTH outfit colors and character ref colors
            color_families = {
                str((it.get("garment") or {}).get("color_family") or "").strip().lower()
                for it in (outfit.get("items") or [])
            }
            profile_colors: set[str] = set()
            prim_ref = str(profile.get("primary_ref_media_id") or "").strip()
            if prim_ref and self.media.exists(prim_ref):
                try:
                    pfam, _ = extract_dominant_color_family(self.media.read_bytes(prim_ref))
                    if pfam:
                        profile_colors.add(pfam)
                except Exception:
                    pass
            smap = slot_map_from_defs(self.storage.get_slot_defs())
            item_lines = [
                f"- {(smap.get(it['slot']) or {}).get('label_zh', it['slot'])}：{it['garment']['name']}（{it['garment']['description']}）"
                for it in outfit.get("items") or []
            ]

            self._update_task(tid, progress=30, stage="策划专属立绘置景与光影")
            risks = await asyncio.to_thread(measure_screen_risks, [ref.raw_bytes for ref in refs])
            color_context = json.dumps({
                "实测冲突分（0~100，达到60应避开，另需考虑置景）": risks,
                "人物外貌": profile.get("appearance_text") or "",
                "画面风格": profile.get("style_prompt") or "",
                "参考图主色": sorted(profile_colors),
                "单品主色": [it["garment"].get("dominant_hex") or it["garment"].get("color_family")
                            for it in outfit.get("items") or []],
            }, ensure_ascii=False)
            art_plan, scene_tag, planned_screen, layout = await timed("策划", self._plan_tryon_art_direction(
                outfit, item_lines, extra_note=extra_note, color_context=color_context,
            ))
            screen_key, screen_spec = choose_optimal_chroma_screen(
                color_families, profile_colors, planned_screen=planned_screen, measured_risks=risks,
            )
            layout = self._vary_layout(layout)
            if scene_tag:
                self._recent_tryon_scenes.append(scene_tag)
                if len(self._recent_tryon_scenes) > 6:
                    self._recent_tryon_scenes = self._recent_tryon_scenes[-6:]

            cutout_cfg = settings.get("portrait_cutout") or {}
            cut_mode = str(cutout_cfg.get("mode") or "chroma").strip().lower()
            rembg_model = "birefnet-general-lite"
            use_native_transparent = cut_mode == "native_transparent"
            ready_local_ai = (
                cut_mode == "rembg"
                and get_rembg_status(rembg_model, models_dir=self.models_dir).get("model_ready")
            )

            use_neutral_studio_bg = ready_local_ai or (not use_native_transparent and screen_key == "neutral")
            if ready_local_ai:
                check_local_cutout_memory()
            backdrop = "native" if use_native_transparent else "neutral" if use_neutral_studio_bg else "chroma"
            headshot = len(refs) >= 2 and refs[1].label == "角色正面头肩细节参考图"
            surf = self._SURF_PLAN in art_plan
            if layout:
                guide_screen = "" if use_native_transparent else ("neutral" if use_neutral_studio_bg else screen_key)
                guide = render_tryon_layout(layout, guide_screen, surf=surf)
                refs.append(ImageReference(label="空间占位示意，仅参考构图", raw_bytes=guide))
            prompt = _compose_tryon_prompt(
                profile=profile, settings=settings, art_plan=art_plan, item_lines=item_lines, extra_note=extra_note,
                layout=layout, headshot=headshot, surf=surf, backdrop=backdrop, screen_spec=screen_spec,
            )
            self._update_task(tid, progress=48, stage="生图模型绘制主题画报立绘中")
            # Respect user's explicit default_quality; otherwise request high quality for full-body lookbook portraits
            photo_cfg_default_q = str(((settings.get("providers") or {}).get("photo") or {}).get("default_quality") or "").strip()
            tryon_quality = photo_cfg_default_q or "high"
            res = await self._generate_for_task(tid,
                "photo",
                ImageGenRequest(
                    prompt=prompt,
                    negative_prompt=(
                        str(profile.get("negative_prompt") or "")
                        + "，第三只手，重复手掌，多余袖口，多余或重复肢体，断腕，悬空手掌，多指，粘连指，反折指，手指穿模，背景渐变，环境反光染色，灰白棋盘格，多格拼图，分屏，画中画，虚线边框，英文标题文字，英文水印，分割黑线，场景贴边裁切"
                    ),
                    aspect_ratio="4:3",
                    quality=tryon_quality,
                    transparent_bg=use_native_transparent,
                    references=refs,
                ),
            )
            if not res.ok:
                raise RuntimeError(res.error or "试穿照生成失败。")
            try:
                matte = await timed("抠图", self._process_portrait(res.image_bytes, settings, backdrop, tid))
            except MissingPortraitScreen as exc:
                # Preserve the paid generation, but never replace the active transparent lookbook.
                source_mid = self.media.save_bytes("tryon", res.image_bytes)
                self.storage.add_photo(
                    session_id="studio", outfit_id=outfit_id, mode="portrait",
                    media_id=source_mid, target_media_id=source_mid,
                    prompt_used=prompt, intent="未抠图原图 · " + str(scene_tag or outfit["name"]),
                    location_text="立绘影棚", provider_name=res.provider_label,
                    extra={"source_backdrop": backdrop, "requested_screen": screen_key,
                           "pixel_sizes": portrait_sizes(res.image_bytes), "image_request": getattr(res, "request_info", {}),
                           "cutout_warning": str(exc), "scene_tag": scene_tag, "layout": layout},
                )
                raise ValueError(f"{exc}原图已保存到影像志，当前套装立绘未更换。") from exc
            current = self.storage.get_outfit(outfit_id) or outfit
            previous = current.get("poster_meta") or {}
            reuse = all(str(previous.get(key) or "").strip() for key in ("theme_zh", "theme_en"))
            denoise = settings.get("image_denoise") or {}
            smoothing = denoise.get("level") in ("light", "medium", "strong") and denoise.get("apply_tryon", True)
            self._update_task(tid, progress=77, stage=("并行去噪与识别特写、风格和配色" if smoothing else "识别特写、风格和配色"))
            # L0 preserves geometry and alpha. Analyze the clean matte while processing full-size pixels.
            analysis = asyncio.create_task(timed("视觉", self._analyze_portrait_cut_and_poster(matte, current, reuse_copy=reuse)))
            try:
                cutout_bytes = await self._finish_portrait_pixels(matte, settings, tid)
                if not analysis.done():
                    self._update_task(tid, progress=84, stage="等待视觉模型返回特写与画报设计")
                boxes, poster_meta = await analysis
            finally:
                if not analysis.done():
                    analysis.cancel()
                await asyncio.gather(analysis, return_exceptions=True)
            pixels = await self._protect_details(tid, matte, cutout_bytes, boxes)
            cutout_bytes, display_boxes = await self._frame_portrait(tid, pixels, boxes)
            self._update_task(tid, progress=92, stage="裁剪全分辨率特写并保存立绘")
            source_mid = self.media.save_bytes("tryon", res.image_bytes)
            full_mid = self.media.save_bytes("tryon", cutout_bytes)
            slices = await timed("裁剪", asyncio.to_thread(crop_portrait_detail_zones, pixels, boxes))
            detail_mids: dict[str, str] = {}
            for zone in ("face", "attire", "lower"):
                z_bytes = slices.get(zone)
                if z_bytes:
                    detail_mids[zone] = self.media.save_bytes("tryon", z_bytes)
            # Backfill previous portrait into Gallery before overwriting so earlier portraits are never lost
            prev_tryon_mid = str(outfit.get("tryon_media_id") or "").strip()
            if prev_tryon_mid and not self.storage.find_photo_by_media(outfit_id, prev_tryon_mid, mode="portrait"):
                prev_pm = dict(outfit.get("poster_meta") or {})
                self.storage.add_photo(
                    session_id="studio",
                    outfit_id=outfit_id,
                    mode="portrait",
                    media_id=prev_tryon_mid,
                    intent=str(prev_pm.get("theme_zh") or outfit.get("name") or "历史立绘"),
                    location_text="立绘影棚",
                    extra={
                        "detail_media_ids": dict(outfit.get("detail_media_ids") or {}),
                        "poster_meta": prev_pm,
                    },
                )

            updated = self.storage.update_outfit_media(
                outfit_id,
                tryon_media_id=full_mid,
                detail_media_ids=detail_mids,
                poster_meta=poster_meta,
            )
            # Archive the newly generated portrait into the Gallery (影像志)
            portrait_intent = str(
                scene_tag or extra_note or poster_meta.get("theme_zh") or outfit.get("name") or "套装立绘"
            ).strip()
            self.storage.add_photo(
                session_id="studio",
                outfit_id=outfit_id,
                mode="portrait",
                media_id=full_mid,
                target_media_id=source_mid,
                prompt_used=prompt,
                intent=portrait_intent,
                location_text="立绘影棚",
                provider_name=res.provider_label or self._provider_for("photo").config.model,
                extra={
                    "detail_media_ids": detail_mids,
                    "poster_meta": poster_meta,
                    "scene_tag": scene_tag,
                    "layout": layout,
                    "source_backdrop": backdrop,
                    "requested_screen": screen_key if backdrop == "chroma" else backdrop,
                    "timings_seconds": {**timings, "总计": round(time.monotonic() - started, 2)},
                    "detail_boxes": display_boxes, "source_detail_boxes": boxes,
                    "pixel_sizes": portrait_sizes(res.image_bytes, cutout_bytes, slices),
                    "image_request": getattr(res, "request_info", {}),
                },
            )
            self._finish_task(
                tid,
                ok=True,
                stage="专属立绘与主题画报就绪",
                detail=f"{poster_meta.get('theme_zh', outfit['name'])} · {poster_meta.get('theme_en', '')}".strip(" ·"),
            )
            return updated or outfit
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="立绘生成失败", error=str(exc))
            raise
        finally:
            logging.getLogger(__name__).info("立绘耗时 %s 总计 %.2fs（去噪/视觉并行）%s", tid, time.monotonic() - started, timings)

    async def infer_outfit_metadata(
        self,
        slots: dict[str, str],
        *,
        slot_order: list[str] | None = None,
        name_hint: str = "",
    ) -> dict[str, Any]:
        """Use the configured vision model on the collage sheet to auto-fill outfit metadata."""
        tid = self._start_task("vision_outfit", "视觉自动填写套装信息", stage="合成拼图参考板", progress=25)
        try:
            collage_mid, _ = await self.build_collage_for_slots(
                name_hint.strip() or "搭配草稿",
                slots,
                slot_order=slot_order,
            )
            smap = slot_map_from_defs(self.storage.get_slot_defs())
            piece_lines = []
            for sk, gid in slots.items():
                g = self.storage.get_garment(gid)
                if g:
                    label = (smap.get(sk) or {}).get("label_zh", sk)
                    piece_lines.append(f"- {label}：{g['name']}（{g.get('description') or ''}）")
            self._update_task(tid, progress=55, stage="视觉模型构思套装命名与参数")
            prompt = (
                "你是一位富有审美品味的时尚编辑。请观察附带的穿搭单品拼图参考板并结合以下单品信息，\n"
                "为这套穿搭拟定套装名称、叙事描述与适用穿衣参数，并严格仅返回一行 JSON 对象：\n"
                + "\n".join(piece_lines)
                + "\n\nJSON 格式要求：\n"
                "{\n"
                '  "name": "典雅清新的中文套装名称（4~12字）",\n'
                '  "description": "规范优美的书面中文穿搭描述（点明配色、剪裁与氛围，25~55字）",\n'
                '  "scene_type": "home 或 outdoor 或 universal",\n'
                '  "seasons": ["spring", "autumn"],\n'
                '  "temp_min": 12,\n'
                '  "temp_max": 24\n'
                "}"
            )
            raw_reply = await self._call_vision(prompt, collage_mid, required=True)
            m = _JSON_BLOCK_RE.search(raw_reply or "")
            if not m:
                raise RuntimeError("视觉模型未返回可解析的套装结构化 JSON。")
            parsed = json.loads(m.group(0))
            scene = str(parsed.get("scene_type") or "universal")
            if scene not in ("home", "outdoor", "universal"):
                scene = "universal"
            seasons = [
                str(s) for s in (parsed.get("seasons") or ["spring", "autumn"])
                if s in ("spring", "summer", "autumn", "winter")
            ] or ["spring", "autumn"]
            tmin = float(parsed.get("temp_min") if parsed.get("temp_min") is not None else 10.0)
            tmax = float(parsed.get("temp_max") if parsed.get("temp_max") is not None else 26.0)
            result = {
                "name": str(parsed.get("name") or name_hint or "精选日常套装").strip()[:32],
                "description": str(parsed.get("description") or "").strip(),
                "scene_type": scene,
                "seasons": seasons,
                "temp_min": min(tmin, tmax),
                "temp_max": max(tmin, tmax),
                "collage_media_id": collage_mid,
            }
            self._finish_task(tid, ok=True, stage="已自动填充套装信息", detail=result["name"])
            return result
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="视觉填写失败", error=str(exc))
            raise

    # ---------------- Outfit Activation & SOLIS Sync ----------------

    def summarize_outfit_text(self, outfit: dict[str, Any]) -> str:
        """Build a concise, natural text summary suitable for SOLIS external_state slot."""
        name = str(outfit.get("name") or "").strip()
        items = outfit.get("items") or []
        names = [str((it.get("garment") or {}).get("name") or "") for it in items if (it.get("garment") or {}).get("name")]
        desc = str(outfit.get("description") or "").strip()
        gift_notes = []
        for it in items:
            g = it.get("garment") or {}
            if str(g.get("gifted_by") or "").strip():
                gift_notes.append(f"{g['name']}由 {g['gifted_by']} 赠送")
        summary = f"「{name}」"
        if names:
            summary += f"（{' + '.join(names)}）"
        if desc and desc not in "、".join(names):
            summary += f"：{desc}"
        if gift_notes:
            summary += f"；其中{'、'.join(gift_notes)}"
        return summary

    async def wear_outfit(
        self,
        outfit_id: str,
        *,
        scope_key: str = "default",
        session_id: str = "",
        outfit_date: str = "",
    ) -> dict[str, Any]:
        """Set active outfit, increment wear stats, sync SOLIS state slot, and emit event."""
        today = outfit_date or datetime.date.today().isoformat()
        active = self.storage.set_active_outfit(scope_key, outfit_id, outfit_date=today)
        if active is None:
            raise ValueError("指定穿搭不存在。")
        target_session = session_id or ("" if scope_key == "default" else scope_key)
        synced_sessions = 0
        if self.solis_sync_callback is not None:
            try:
                res = await self.solis_sync_callback(target_session, active)
                if isinstance(res, int):
                    synced_sessions = res
            except Exception:
                pass
        active["solis_synced_sessions"] = synced_sessions
        gifted_by_list = [
            str((it.get("garment") or {}).get("gifted_by") or "")
            for it in active.get("items") or []
            if str((it.get("garment") or {}).get("gifted_by") or "").strip()
        ]
        await self._emit(
            "wardrobe.outfit.changed",
            {
                "session_id": target_session or scope_key,
                "outfit_id": active["id"],
                "outfit_name": active["name"],
                "item_ids": [it["garment"]["id"] for it in active.get("items") or []],
                "gifted_by_list": gifted_by_list,
                "summary": self.summarize_outfit_text(active),
            },
        )
        return active

    # ---------------- Daily / Smart Outfit Selection & Auto-Generation ----------------

    def list_valid_outfits(
        self,
        *,
        scene_filter: str = "",
        temperature_c: float | None = None,
    ) -> list[dict[str, Any]]:
        """List valid outfits sorted by scene & weather suitability."""
        all_outfits = self.storage.list_outfits()
        slot_defs = self.storage.get_slot_defs()
        valid: list[tuple[int, dict[str, Any]]] = []
        for out in all_outfits:
            slots = dict(out.get("slots") or {})
            ok, _ = validate_outfit_slots(slots, slot_defs=slot_defs)
            if not ok:
                continue
            score = 0
            st = str(out.get("scene_type") or "universal")
            if scene_filter:
                if st == scene_filter:
                    score += 30
                elif st == "universal":
                    score += 10
                else:
                    score -= 10
            if temperature_c is not None:
                tmin = float(out.get("temp_min") if out.get("temp_min") is not None else -10.0)
                tmax = float(out.get("temp_max") if out.get("temp_max") is not None else 40.0)
                if tmin <= temperature_c <= tmax:
                    score += 20
                else:
                    score -= 25
            if out.get("favorite"):
                score += 5
            valid.append((score, out))
        valid.sort(key=lambda pair: (pair[0], pair[1].get("updated_at", 0.0)), reverse=True)
        return [pair[1] for pair in valid]

    async def generate_daily_outfit(
        self,
        *,
        scope_key: str = "default",
        session_id: str = "",
        intent: str = "",
        location_text: str = "",
        weather_text: str = "",
        force_scene: str = "",
    ) -> dict[str, Any]:
        """Select or assemble today's outfit respecting weather, scene, anti-repeat, and auto-generation fallback."""
        async with self._lock_for(f"daily:{scope_key}"):
            settings = self.storage.get_settings()
            daily_cfg = settings.get("daily_outfit") or {}
            solis_cfg = settings.get("solis_sync") or {}

            # Determine target scene (home vs outdoor)
            target_scene = force_scene
            if not target_scene and solis_cfg.get("scene_aware", True) and location_text:
                if is_home_location(location_text, home_locations=solis_cfg.get("home_locations")):
                    target_scene = "home"
                else:
                    target_scene = "outdoor"

            temp_c = _parse_temperature_c(weather_text) if solis_cfg.get("weather_aware", True) else None
            avoid_days = max(0, int(daily_cfg.get("avoid_repeat_days", 3)))
            cutoff = time.time() - avoid_days * 86400

            candidates = [
                o for o in self.list_valid_outfits(scene_filter=target_scene, temperature_c=temp_c)
                if o.get("in_daily_pool", True)
            ]
            # 1) Try matching by explicit intent name/description first
            if intent:
                for o in candidates:
                    if intent in o["name"] or intent in o["description"]:
                        return await self.wear_outfit(o["id"], scope_key=scope_key, session_id=session_id)

            # 2) Filter out recently worn outfits if alternatives exist
            fresh = [o for o in candidates if float(o.get("last_worn_at") or 0.0) < cutoff]
            pool = fresh or candidates
            if pool:
                chosen = random.choice(pool[: min(4, len(pool))])
                return await self.wear_outfit(chosen["id"], scope_key=scope_key, session_id=session_id)

            # 3) Compose from owned garments if possible
            owned = self.storage.list_garments(ownership_status="owned")
            if owned:
                composed = await self._compose_outfit_from_garments(
                    owned,
                    target_scene=target_scene or "universal",
                    temp_c=temp_c,
                    intent=intent,
                    default_ref_mode=str(daily_cfg.get("default_ref_mode") or "both"),
                )
                if composed is not None:
                    return await self.wear_outfit(composed["id"], scope_key=scope_key, session_id=session_id)

            # 4) Wardrobe insufficient fallback: auto-generate new garments if enabled (default True)
            if not daily_cfg.get("auto_generate_when_empty", True):
                raise RuntimeError("衣橱内暂无符合当前条件的完整穿搭，且已关闭自动生成兜底。")

            return await self._auto_generate_outfit(
                scope_key=scope_key,
                session_id=session_id,
                intent=intent,
                target_scene=target_scene or "universal",
                temp_c=temp_c,
                default_ref_mode=str(daily_cfg.get("default_ref_mode") or "both"),
            )

    async def _compose_outfit_from_garments(
        self,
        garments: list[dict[str, Any]],
        *,
        target_scene: str,
        temp_c: float | None,
        intent: str,
        default_ref_mode: str,
    ) -> dict[str, Any] | None:
        def _fit(g: dict[str, Any]) -> bool:
            if temp_c is not None and not (g["temp_min"] <= temp_c <= g["temp_max"]):
                return False
            if target_scene and g["scene_type"] not in (target_scene, "universal"):
                return False
            return True

        filtered = [g for g in garments if _fit(g)] or garments
        by_slot: dict[str, list[dict[str, Any]]] = {}
        for g in filtered:
            by_slot.setdefault(g["slot"], []).append(g)

        slots: dict[str, str] = {}
        if by_slot.get("top") and by_slot.get("bottom"):
            slots["top"] = random.choice(by_slot["top"])["id"]
            slots["bottom"] = random.choice(by_slot["bottom"])["id"]
        elif by_slot.get("dress"):
            slots["dress"] = random.choice(by_slot["dress"])["id"]
        else:
            return None

        for opt in ("outerwear", "legwear", "footwear", "headwear"):
            if opt == "outerwear" and temp_c is not None and temp_c > 22.0:
                continue
            if by_slot.get(opt):
                slots[opt] = random.choice(by_slot[opt])["id"]

        today_str = datetime.date.today().strftime("%m月%d日")
        name = f"{today_str}随心搭配" if not intent else intent[:14]
        return await self.save_outfit_with_collage(
            {
                "name": name,
                "scene_type": target_scene or "universal",
                "ref_mode": default_ref_mode,
                "in_daily_pool": True,
            },
            slots,
        )

    async def _auto_generate_outfit(
        self,
        *,
        scope_key: str,
        session_id: str,
        intent: str,
        target_scene: str,
        temp_c: float | None,
        default_ref_mode: str,
    ) -> dict[str, Any]:
        theme = intent or ("舒适温柔家居风" if target_scene == "home" else "日系清透日常外出风")
        temp_desc = f"（适宜 {int(temp_c)}℃ 左右穿着）" if temp_c is not None else ""
        top = await self.generate_garment_from_text(
            slot="top",
            description=f"{theme}上衣单品{temp_desc}",
            scene_type=target_scene,
        )
        bottom = await self.generate_garment_from_text(
            slot="bottom",
            description=f"与上衣协调的{theme}下装单品{temp_desc}",
            scene_type=target_scene,
        )
        shoes = await self.generate_garment_from_text(
            slot="footwear",
            description=f"配套{theme}鞋履",
            scene_type=target_scene,
        )
        slots = {"top": top["id"], "bottom": bottom["id"], "footwear": shoes["id"]}
        saved = await self.save_outfit_with_collage(
            {
                "name": f"自动定制 · {theme[:10]}",
                "description": f"{top['name']}搭配{bottom['name']}与{shoes['name']}。",
                "scene_type": target_scene,
                "ref_mode": default_ref_mode,
            },
            slots,
        )
        return await self.wear_outfit(saved["id"], scope_key=scope_key, session_id=session_id)

    # ---------------- Photography Pipeline ----------------

    def get_photo_presets(self) -> dict[str, dict[str, Any]]:
        """Return merged built-in and custom photography presets."""
        settings = self.storage.get_settings()
        return normalize_photo_presets(settings.get("photo_presets"))

    async def generate_photo(
        self,
        *,
        mode: str,
        intent: str = "",
        session_id: str = "",
        scope_key: str = "default",
        location_text: str = "",
        target_image_bytes: bytes | None = None,
        target_mime: str = "image/png",
        include_self: bool | None = None,
    ) -> dict[str, Any]:
        """Generate built-in or custom photography preset shot and archive in gallery."""
        presets = self.get_photo_presets()
        if mode not in presets:
            raise ValueError(f"未知拍照模式：{mode}")
        preset = dict(presets[mode])
        if not preset.get("enabled", True):
            raise RuntimeError(f"摄影模式「{preset.get('label') or mode}」当前已禁用，请在预设配置中开启后再试。")

        mode_label = str(preset.get("label") or mode)
        tid = self._start_task("photo", f"{mode_label}拍摄", stage="整理人物与穿搭参考图", progress=20)
        try:
            async with self._lock_for(f"photo:{session_id or scope_key}"):
                profile = self.storage.get_profile(scope_key)
                active_outfit = self.storage.get_active_outfit(scope_key)

                # Pull live SOLIS context if bridged and location not explicitly passed
                if not location_text and self.solis_context_callback is not None and session_id:
                    try:
                        ctx_info = await self.solis_context_callback(session_id)
                        location_text = str(ctx_info.get("location_text") or "")
                    except Exception:
                        pass

                # Determine whether persona & outfit appear in frame
                if mode == "take_photo" and include_self is None and not target_image_bytes:
                    # If scene description does not mention self ("我"/"自"/"合影"), allow pure scenery shot
                    text_check = str(intent or "")
                    has_self_cue = any(k in text_check for k in ("我", "自己", "合影", "同框", "穿着", "入镜"))
                    include_self = has_self_cue or (active_outfit is not None and not text_check)
                elif include_self is None:
                    include_self = True

                refs: list[ImageReference] = []
                strategy_used = "none"
                if include_self:
                    prof_refs = self._collect_profile_references(profile, use_headshot=mode != "leg_photo")
                    if mode == "leg_photo":
                        # Always attach profile refs so lower-body details (e.g. leg tattoos/markings) are preserved
                        for pr in prof_refs:
                            refs.append(
                                ImageReference(
                                    label="角色设定参考图（严格参考图中人物的腿部/下身特征、皮肤质感、纹案/印记与画风，本次严禁画出人脸与头部）",
                                    raw_bytes=pr.raw_bytes,
                                    mime=pr.mime,
                                )
                            )
                    else:
                        refs.extend(prof_refs)
                    if active_outfit is not None:
                        outfit_refs, strategy_used = await self._collect_outfit_references(active_outfit)
                        refs.extend(outfit_refs)

                target_mid = ""
                if target_image_bytes:
                    target_mid = self.media.save_bytes("original", target_image_bytes)
                    refs.append(
                        ImageReference(
                            label="合影目标物或参考场景图",
                            raw_bytes=target_image_bytes,
                            mime=target_mime,
                        )
                    )

                prompt_sections: list[str] = []
                if include_self:
                    prompt_sections.append(self._identity_anchor(profile))
                    prompt_sections.append(_art_style_medium_hint(profile))
                prompt_sections.append(self._sanitize_prompt(preset.get("system_prompt") or ""))
                if include_self and active_outfit is not None:
                    piece_details = [
                        f"{(it.get('garment') or {}).get('name', '')}（{(it.get('garment') or {}).get('description', '')}）"
                        for it in (active_outfit.get("items") or [])
                        if (it.get("garment") or {}).get("description")
                    ]
                    outfit_prompt = f"当前穿着服装：{self._sanitize_prompt(self.summarize_outfit_text(active_outfit))}"
                    if piece_details:
                        outfit_prompt += "\n【单品配色与细节强约束（务必严格还原，勿篡改配色与袖型）】\n- " + "\n- ".join(
                            self._sanitize_prompt(d) for d in piece_details
                        )
                    prompt_sections.append(outfit_prompt)
                    if strategy_used in ("tryon_first", "both"):
                        prompt_sections.append(
                            "【参考图剥离约束】若服装参考图中包含人物身侧或脚下的微景浮岛布景道具，请仅还原人物外貌与全身服饰鞋袜，"
                            "严格置入当前真实生活环境，切勿把浮岛道具或立绘舞台带入照片背景。"
                        )
                if location_text:
                    prompt_sections.append(f"当前所处环境地点：{self._sanitize_prompt(location_text)}")

                user_entries: list[tuple[str, str]] = []
                if include_self and profile.get("appearance_text"):
                    if mode == "leg_photo":
                        user_entries.append(
                            (
                                "人物设定参考（仅采纳与画风、肤色及下身/腿部纹案特征相关的部分，严格忽略脸部与头部）",
                                self._sanitize_prompt(profile["appearance_text"]),
                            )
                        )
                    else:
                        user_entries.append(("人物外貌基准", self._sanitize_prompt(profile["appearance_text"])))
                if profile.get("style_prompt"):
                    user_entries.append(("画风质感要求", self._sanitize_prompt(profile["style_prompt"])))
                if intent:
                    user_entries.append(("本次拍摄具体画面内容", self._sanitize_prompt(intent)))
                user_block = _format_user_prompt_block(user_entries)
                if user_block:
                    prompt_sections.append(user_block)

                self._update_task(tid, progress=50, stage="生图模型渲染摄影作品")
                provider = self._provider_for("photo")
                aspect = str(
                    preset.get("aspect_ratio")
                    or provider.config.default_aspect
                    or "3:4"
                )
                resolution = str(preset.get("resolution") or "").strip().upper()
                quality = str(preset.get("quality") or "").strip()
                if not resolution and quality.upper() in ("1K", "2K", "4K"):
                    resolution = quality.upper()
                    quality = ""
                neg_prompt = str(profile.get("negative_prompt") or "").strip()
                if mode == "leg_photo":
                    extra_neg = "人脸，脸部，头部，眼睛，头发，自拍，上半身特写，镜子，镜面反射，对镜自拍，第三人称远景，他人手臂"
                    neg_prompt = f"{neg_prompt}，{extra_neg}" if neg_prompt else extra_neg
                res = await self._generate_for_task(tid,
                    "photo",
                    ImageGenRequest(
                        prompt="\n\n".join(s for s in prompt_sections if s),
                        negative_prompt=neg_prompt,
                        aspect_ratio=aspect,
                        resolution=resolution,
                        quality=quality,
                        references=refs,
                    ),
                )
                if not res.ok:
                    raise RuntimeError(res.error or "照片生成失败。")

                photo_bytes = res.image_bytes
                denoise_cfg = self.storage.get_settings().get("image_denoise") or {}
                d_level = str(denoise_cfg.get("level") or "off").strip().lower()
                if d_level in ("light", "medium", "strong") and bool(denoise_cfg.get("apply_photos", False)):
                    self._update_task(tid, progress=84, stage="L0 平滑去噪润色中")
                    try:
                        photo_bytes = await self._denoise(tid, photo_bytes, d_level)
                    except Exception:
                        pass
                photo_mid = self.media.save_bytes("photos", photo_bytes)
                record = self.storage.add_photo(
                    session_id=session_id,
                    outfit_id=active_outfit["id"] if active_outfit else "",
                    mode=mode,
                    media_id=photo_mid,
                    prompt_used="\n\n".join(s for s in prompt_sections if s),
                    intent=intent,
                    location_text=location_text,
                    target_media_id=target_mid,
                    provider_name=res.provider_label or provider.config.model,
                )
                self.maybe_purge_expired_archives()
                record["ref_strategy"] = strategy_used
                record["file_path"] = str(self.media.resolve_path(photo_mid))

                await self._emit(
                    "wardrobe.photo.generated",
                    {
                        "session_id": session_id,
                        "photo_id": record["id"],
                        "mode": mode,
                        "outfit_id": record["outfit_id"],
                        "provider": record["provider_name"],
                    },
                )
                self._finish_task(tid, ok=True, stage="摄影成片已归档", detail=record["id"])
                return record
        except Exception as exc:
            self._finish_task(tid, ok=False, stage="拍摄失败", error=str(exc))
            raise

    # ---------------- Economy System Extension Service Interface ----------------

    def list_catalog(
        self,
        *,
        slot: str = "",
        ownership_status: str = "",
        scene_type: str = "",
    ) -> list[dict[str, Any]]:
        """Public catalog query for future economy/shop extensions."""
        return self.storage.list_garments(
            slot=slot,
            ownership_status=ownership_status,
            scene_type=scene_type,
        )

    def has_item(self, item_id: str) -> bool:
        g = self.storage.get_garment(item_id)
        return bool(g is not None and g.get("ownership_status") in ("owned", "gifted"))

    async def grant_item(
        self,
        item_id: str,
        *,
        source: str = "shop",
        gifted_by: str = "",
    ) -> dict[str, Any]:
        """Grant ownership of a catalog garment (shop purchase or gift delivery)."""
        status = "gifted" if gifted_by else "owned"
        updated = self.storage.update_garment_ownership(
            item_id,
            ownership_status=status,
            source=source,
            gifted_by=gifted_by or None,
        )
        if updated is None:
            raise ValueError(f"未找到商品或单品：{item_id}")
        await self._emit(
            "wardrobe.item.acquired",
            {"garment": updated, "method": source, "gifted_by": gifted_by},
        )
        return updated

    def revoke_item(self, item_id: str) -> dict[str, Any]:
        """Revoke ownership back to locked status (refund / recall)."""
        updated = self.storage.update_garment_ownership(
            item_id,
            ownership_status="locked",
        )
        if updated is None:
            raise ValueError(f"未找到商品或单品：{item_id}")
        return updated

    def register_shop_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Register or upsert a locked store catalog garment from an economy extension."""
        item = dict(payload or {})
        item.setdefault("ownership_status", "locked")
        item.setdefault("source", "shop")
        return self.storage.save_garment(item)

    # ---------------- Photo Archive & Disk Purge Lifecycle ----------------

    def purge_expired_archives(self) -> dict[str, int]:
        """Permanently purge archived & trashed photos past retention days and delete unreferenced files."""
        runtime = (self.storage.get_settings().get("runtime") or {})
        try:
            days = max(1.0, float(runtime.get("archive_retention_days") or 14))
        except (TypeError, ValueError):
            days = 14.0
        res_arch = self.storage.purge_photos(status="archived", older_than_days=days)
        res_trash = self.storage.purge_photos(status="trash", older_than_days=days)
        mids = [*res_arch.get("media_ids", []), *res_trash.get("media_ids", [])]
        disk_res = {"removed_files": 0, "freed_bytes": 0}
        if mids:
            disk_res = self.media.delete_unreferenced(mids, self.storage.referenced_media_ids())
        self._last_purge_ts = time.time()
        return {
            "deleted_records": int(res_arch.get("deleted", 0)) + int(res_trash.get("deleted", 0)),
            **disk_res,
        }

    def maybe_purge_expired_archives(self, *, min_interval_seconds: float = 3600.0) -> dict[str, int] | None:
        now = time.time()
        if (now - self._last_purge_ts) < min_interval_seconds:
            return None
        return self.purge_expired_archives()

    def manual_purge_photos(
        self,
        *,
        photo_ids: list[str] | None = None,
        status: str = "",
    ) -> dict[str, int]:
        """Immediately purge selected or archived/trashed photos and reclaim local disk files."""
        res = self.storage.purge_photos(photo_ids=photo_ids, status=status)
        mids = list(res.get("media_ids") or [])
        disk_res = {"removed_files": 0, "freed_bytes": 0}
        if mids:
            disk_res = self.media.delete_unreferenced(mids, self.storage.referenced_media_ids())
        return {
            "deleted_records": int(res.get("deleted", 0)),
            **disk_res,
        }
