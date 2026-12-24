"""Optional loose-coupled bridge to SOLIS Extension System v2 (``solis_ext``).

Zero hard dependency on ``astrbot_plugin_virtual_world``:
- If ``sys.modules.get("solis_ext")`` is absent, runs cleanly in standalone mode.
- When SOLIS is present (even if loaded later or hot-reloaded), attaches a
  ``WorldExtension`` implementing two-step wardrobe actions, location gates,
  ``external_state["outfit"]`` synchronization, weather/scene awareness, and
  EventBus domain events for future economy extensions.
"""

from __future__ import annotations

import asyncio
import sys
import time
from typing import TYPE_CHECKING, Any

from .constants import is_changeable_location, is_home_location

if TYPE_CHECKING:
    from .wardrobe_service import WardrobeService

EXT_ID = "solis_wardrobe"
OUTFIT_SLOT_KEY = "outfit"
OUTFIT_SLOT_LABEL = "今日穿搭"
BUILTIN_PHOTO_ACTION_MAP: dict[str, str] = {
    "selfie": "wardrobe_selfie",
    "leg_photo": "wardrobe_leg_photo",
    "take_photo": "wardrobe_take_photo",
    "photo_with_target": "photo_with_target",
}
CUSTOM_ACTION_PREFIX = "wardrobe_custom_"


def _extract_action_intent(params: dict[str, Any] | None) -> str:
    if not isinstance(params, dict):
        return ""
    for key in ("intent", "scene", "target", "text", "prompt", "description"):
        val = str(params.get(key) or "").strip()
        if val:
            return val
    return ""


async def _load_image_source_bytes(source: str) -> bytes | None:
    """Resolve local file path, file:// URI, data URI, or HTTP(S) image source into raw bytes."""
    import base64
    from pathlib import Path
    from urllib.parse import unquote

    src = str(source or "").strip()
    if not src:
        return None
    if src.startswith("data:image/") and ";base64," in src:
        try:
            return base64.b64decode(src.split(";base64,", 1)[1])
        except Exception:
            return None
    if src.startswith("file://"):
        local = unquote(src[7:])
        if len(local) >= 3 and local[0] == "/" and local[2] == ":":
            local = local[1:]
        p = Path(local)
        if p.is_file():
            return p.read_bytes()
    p = Path(src)
    if p.is_file():
        return p.read_bytes()
    if src.startswith(("http://", "https://")):
        try:
            import aiohttp

            timeout = aiohttp.ClientTimeout(total=12)
            async with aiohttp.ClientSession(timeout=timeout) as sess:
                async with sess.get(src) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        if data and len(data) <= 20 * 1024 * 1024:
                            return data
        except Exception:
            return None
    return None


def _describe_valence_energy(state: Any) -> str:
    if state is None:
        return ""
    parts: list[str] = []
    mood = str(getattr(state, "mood", "") or "").strip()
    try:
        val = float(getattr(state, "valence", 0.5))
    except (TypeError, ValueError):
        val = 0.5
    try:
        energy = float(getattr(state, "energy", 0.6))
    except (TypeError, ValueError):
        energy = 0.6
    storm = bool(getattr(state, "storm", False))

    if storm:
        val_txt = "正在气头上/烦躁低落"
    elif val <= 0.32:
        val_txt = "明显低落/提不起劲"
    elif val <= 0.44:
        val_txt = "略微低落/有点闷"
    elif val < 0.60:
        val_txt = "平静/一般"
    elif val < 0.78:
        val_txt = "比较轻松愉快"
    else:
        val_txt = "很开心/兴致很高"
    parts.append(f"心情：{mood or val_txt}（效价 {val:.2f}，{val_txt}）")

    if energy <= 0.28:
        eng_txt = "很疲惫/困倦"
    elif energy <= 0.45:
        eng_txt = "有些累/精力偏低"
    elif energy < 0.75:
        eng_txt = "精力正常"
    else:
        eng_txt = "精力充沛"
    parts.append(f"精力：{eng_txt}（{energy:.2f}）")
    return "；".join(parts)


def _build_solis_live_context(state: Any, session_id: str = "") -> str:
    """Build a rich, authentic live-state & recent-chat snapshot from SOLIS WorldState."""
    if state is None:
        return ""
    lines: list[str] = []
    ve = _describe_valence_energy(state)
    if ve:
        lines.append(f"- 当前情绪与体力：{ve}")

    st_name = str(getattr(state, "state", "") or "").strip()
    cur_act = getattr(state, "current_action", None)
    act_name = ""
    if isinstance(cur_act, dict):
        act_name = str(cur_act.get("name") or cur_act.get("id") or cur_act.get("label") or "").strip()
    if st_name or act_name:
        lines.append(f"- 当前状态：{st_name or '日常'}" + (f"（手头在做：{act_name}）" if act_name else ""))

    aftermaths = list(getattr(state, "active_aftermaths", None) or [])
    af_labels = [str(a.get("label") or a.get("kind") or "").strip() for a in aftermaths if isinstance(a, dict)]
    af_labels = [x for x in af_labels if x]
    if af_labels:
        lines.append(f"- 事件余波/心绪影响：{'；'.join(af_labels[:3])}")

    rec_events = list(getattr(state, "recent_events", None) or [])[-2:]
    ev_texts = []
    for ev in rec_events:
        if isinstance(ev, dict):
            et = str(ev.get("summary") or ev.get("title") or ev.get("text") or "").strip()
            if et:
                ev_texts.append(et[:80])
    if ev_texts:
        lines.append(f"- 刚刚经历的事件：{' / '.join(ev_texts)}")

    last_r = getattr(state, "last_reasoning", None)
    if isinstance(last_r, dict):
        inner = str(last_r.get("inner") or "").strip()
        rmood = str(last_r.get("mood") or "").strip()
        if inner or rmood:
            lines.append(f"- 刚才的内心想法：{rmood + '；' if rmood else ''}{inner[:140]}")

    recent_chat = list(getattr(state, "recent_chat", None) or [])
    if recent_chat:
        def _collect_chat(strict: bool) -> list[str]:
            out: list[str] = []
            for row in recent_chat[-10:]:
                if not isinstance(row, dict):
                    continue
                row_sid = str(row.get("origin") or row.get("session_id") or "").strip()
                if strict and session_id and row_sid and row_sid != session_id:
                    continue
                txt = str(row.get("text") or row.get("content") or "").strip()
                if not txt:
                    continue
                who = "我" if row.get("is_self") else str(row.get("who_name") or row.get("sender") or row.get("who") or "对方").strip()
                out.append(f"  {who}：{txt[:120]}")
            return out[-6:]

        chat_lines = _collect_chat(strict=True) or _collect_chat(strict=False)
        if chat_lines:
            lines.append("- 最近几句对话（务必延续刚才我说话的语气与情绪）：\n" + "\n".join(chat_lines))

    return "\n".join(lines)


class SolisBridge:
    """Manages optional registration and runtime synchronization with SOLIS."""

    def __init__(self, service: "WardrobeService", logger: Any = None) -> None:
        self.service = service
        self.logger = logger
        self.ext: Any = None
        self._attached = False
        self._bus_ref: Any = None
        self._watch_task: asyncio.Task[None] | None = None
        self._inflight_tasks: dict[str, dict[str, dict[str, Any]]] = {}

        service.solis_sync_callback = self.sync_outfit_to_solis
        service.solis_context_callback = self.read_solis_context
        service.solis_persona_callback = self.read_solis_persona
        service.event_listeners.append(self._on_service_event)

    @property
    def is_linked(self) -> bool:
        bus = sys.modules.get("solis_ext")
        if bus is None or self.ext is None:
            return False
        host_fn = getattr(bus, "host", None)
        return callable(host_fn) and host_fn() is not None

    def try_attach(self) -> bool:
        """Attach extension to ``solis_ext`` bus if SOLIS is loaded."""
        bus = sys.modules.get("solis_ext")
        if bus is None:
            return False
        if self._attached and self._bus_ref is bus:
            return True

        WorldExtension = getattr(bus, "WorldExtension", None)
        action = getattr(bus, "action", None)
        on_event = getattr(bus, "on_event", None)
        if WorldExtension is None or action is None:
            return False

        bridge = self
        service = self.service

        class WardrobeWorldExtension(WorldExtension):
            ext_id = EXT_ID
            title = "虚拟世界: 魔法衣橱"
            version = "1.0.0"
            description = (
                "提供模块化衣橱搭配、动态穿搭拼图参考、分场景摄影预设、"
                "居家/外出与天气联动选衣及换衣地点门禁。"
            )

            def on_attach(self, sdk) -> None:
                super().on_attach(sdk)
                bridge._log("已挂载至 SOLIS 扩展总线。")

            def on_detach(self) -> None:
                super().on_detach()
                bridge._log("已从 SOLIS 扩展总线卸载。")

            def prompt_block(self, ctx) -> str:
                # 严禁在同步钩子内重入修改状态；仅作轻量只读提示。
                scope = str(getattr(ctx, "session_id", "") or "default")
                active = service.storage.get_active_outfit(scope) or service.storage.get_active_outfit("default")
                lines: list[str] = []
                if active:
                    ext_state = getattr(ctx.state, "external_state", None) or {}
                    if OUTFIT_SLOT_KEY not in ext_state:
                        lines.append(f"【今日穿搭】{service.summarize_outfit_text(active)}")
                    gifts = [
                        f"{it['garment']['name']}（由 {it['garment']['gifted_by']} 赠送）"
                        for it in active.get("items") or []
                        if str((it.get("garment") or {}).get("gifted_by") or "").strip()
                    ]
                    if gifts:
                        lines.append(f"【服饰纪念】当前穿着含他人赠送单品：{'、'.join(gifts)}。")
                inflight_text = bridge._inflight_summary(scope)
                if inflight_text:
                    lines.append(
                        f"【后台进行中】你刚刚触发的「{inflight_text}」仍在处理发送中（尚未发出），"
                        "请自然接话回应对方，切勿再次重复触发拍照或换衣动作。"
                    )
                lines.append("【来图试穿】对方发来服装图片想看你穿时，即使衣橱里还没有这套衣服，也可直接调用「试穿来图穿搭」试穿。")
                return "\n".join(lines)

            def gate_global_action(self, ctx) -> str:
                # 拦截 SOLIS 内置「change_clothes」；扩展自身的 wardrobe_wear / wardrobe_try_image
                # 若已通过 allowed_nodes 交给 SOLIS 自动寻路回家，则不在此硬拦。
                aid = str(getattr(ctx.action, "id", "") or "")
                if aid not in ("change_clothes", "wardrobe_wear", "wardrobe_try_image"):
                    return ""
                cfg = service.storage.get_settings().get("solis_sync") or {}
                if not cfg.get("location_gate", True):
                    return ""
                if aid in ("wardrobe_wear", "wardrobe_try_image"):
                    allowed = list(getattr(ctx.action, "allowed_nodes", None) or [])
                    if allowed:
                        return ""
                place = ctx.sdk.place_text(ctx.state) if ctx.sdk else ""
                node_id = str(getattr(ctx.state, "node_id", "") or "")
                _, can_change = bridge._location_flags(place, node_id, sdk=ctx.sdk)
                if place and not can_change:
                    return f"当前位于「{place}」，不适宜直接更换衣物，请先返回居家地点或商场试衣间。"
                return ""

            def hidden_actions(self, ctx) -> set[str]:
                # 接管并隐藏 SOLIS 原生摄影与旧换衣动作，并动态隐藏用户已禁用的摄影动作
                hidden = {"selfie", "leg_photo", "take_photo", "change_clothes"}
                try:
                    for m_key, cfg in service.get_photo_presets().items():
                        if not cfg.get("enabled", True):
                            aid = BUILTIN_PHOTO_ACTION_MAP.get(m_key) or f"{CUSTOM_ACTION_PREFIX}{m_key}"
                            hidden.add(aid)
                except Exception:
                    pass
                return hidden

            def collect_actions(self):
                specs = super().collect_actions()
                # 为换衣动作注入 SOLIS 住所区域与允许换衣节点，使她不在家时可由 SOLIS 自动寻路走回家再换装
                cfg = (service.storage.get_settings() or {}).get("solis_sync") or {}
                if cfg.get("location_gate", True):
                    allowed_nodes = bridge._allowed_change_node_ids(getattr(self, "sdk", None))
                    if allowed_nodes:
                        for wear_aid in ("wardrobe_wear", "wardrobe_try_image"):
                            wspec = specs.get(wear_aid)
                            if wspec is not None and isinstance(getattr(wspec, "definition", None), dict):
                                wspec.definition["allowed_nodes"] = list(allowed_nodes)
                spec_cls = getattr(bus, "ActionSpec", None)
                if spec_cls is None and specs:
                    spec_cls = type(next(iter(specs.values())))
                if spec_cls is None:
                    return specs
                try:
                    presets = service.get_photo_presets()
                except Exception:
                    presets = {}
                for m_key, cfg in presets.items():
                    if cfg.get("builtin", False) or m_key in BUILTIN_PHOTO_ACTION_MAP:
                        continue
                    aid = f"{CUSTOM_ACTION_PREFIX}{m_key}"
                    label = str(cfg.get("label") or m_key)
                    action_desc = str(cfg.get("action_description") or "").strip()
                    if not action_desc:
                        action_desc = (
                            f"拍摄一张「{label}」主题的照片发给对方（会自动保持你此刻的穿搭）。"
                            "在参数 intent 里把画面写具体：动作姿态、场景环境、光线和氛围。"
                            "出图需要一点时间，聊天里先用自己的话自然带过，别念参数。"
                        )
                    specs[aid] = spec_cls(
                        id=aid,
                        name=label,
                        description=action_desc,
                        definition={
                            "id": aid,
                            "name": label,
                            "description": action_desc,
                            "cost_minutes": 2,
                        },
                        handler_name="_do_custom_photo_action",
                    )
                return specs

            def _do_custom_photo_action(self, ctx) -> str:
                aid = str(getattr(getattr(ctx, "action", None), "id", "") or "")
                mode_key = aid[len(CUSTOM_ACTION_PREFIX):] if aid.startswith(CUSTOM_ACTION_PREFIX) else aid
                return self._dispatch_photo_action(ctx, mode_key, "自然生活感主题拍照瞬间")

            @action(
                id="wardrobe_browse",
                name="查看可用穿搭",
                description="翻看自己衣橱里已经搭好的完整穿搭，看看今天有哪些可以换。想换衣服但还没定好穿哪套时先用这个看看清单，看完后会立刻把清单交给你挑选换上。",
                cost_minutes=2,
            )
            def do_wardrobe_browse(self, ctx) -> str:
                scope = str(getattr(ctx, "session_id", "") or "default")
                place = ctx.sdk.place_text(ctx.state) if ctx.sdk else ""
                node_id = str(getattr(ctx.state, "node_id", "") or "")
                is_home, _ = bridge._location_flags(place, node_id, sdk=ctx.sdk)
                scene_hint = "home" if is_home else ("outdoor" if place else "")
                outfits = service.list_valid_outfits(scene_filter=scene_hint)
                if not outfits and scene_hint:
                    outfits = service.list_valid_outfits()
                active = service.storage.get_active_outfit(scope) or service.storage.get_active_outfit("default")
                active_id = active["id"] if active else ""
                if not outfits:
                    msg = "衣橱里暂时还没有组合好的完整穿搭。"
                    ctx.note_self(msg)
                    if hasattr(ctx, "followup"):
                        ctx.followup(msg, hint="你刚看了一眼衣橱，里面还没有搭好的套装。用自然口吻告诉对方即可。")
                    return ""
                lines = []
                for idx, o in enumerate(outfits[:12], 1):
                    mark = "（当前穿着）" if o["id"] == active_id else ""
                    lines.append(f"{idx}. {o['name']}{mark}：{o['description']}")
                listing = "衣橱里目前可以穿的套装：\n" + "\n".join(lines)
                ctx.note_self(listing)
                if hasattr(ctx, "followup"):
                    ctx.followup(
                        listing,
                        hint=(
                            "你刚翻看了自己的衣橱（上面是当前可穿的套装清单）。"
                            "如果打算换衣服，现在直接调用更换衣服（wardrobe_wear）并在参数 outfit 里填选中的套装名；"
                            "如果对方还要求拍照，可以在同一轮里接着排拍照动作。"
                            "聊天气氛自然，绝对不要把清单原文念出来。"
                        ),
                    )
                return ""

            @action(
                id="wardrobe_wear",
                name="更换衣服",
                description="换一套衣橱里的衣服（会影响之后拍照时的穿着）。只能在住所或商场试衣间换，不在家时会自动走回家再换；如果已经看中具体哪一套，在参数 outfit 里写上套装名，或者在 intent 里写想穿的风格与场合。若对方要求换某套衣服并拍照，请在同一轮里先排更换衣服（填 outfit 套装名），再排拍照动作；换完后自然提一句，别念参数。",
                cost_minutes=5,
            )
            def do_wardrobe_wear(self, ctx) -> str:
                # 匹配到已有套装时，先同步写入本地 active_outfit 与 external_state，消除同轮“先换衣后拍照”的竞态
                intent = str((ctx.params or {}).get("outfit") or "").strip() or _extract_action_intent(ctx.params)
                scope = str(getattr(ctx, "session_id", "") or "default")
                place = ctx.sdk.place_text(ctx.state) if ctx.sdk else ""
                matched = None
                for o in service.list_valid_outfits():
                    if intent and (intent in o["name"] or o["name"] in intent or intent == o["id"]):
                        matched = o
                        break
                if matched is not None:
                    try:
                        service.storage.set_active_outfit(scope, matched["id"])
                        if scope != "default":
                            service.storage.set_active_outfit("default", matched["id"])
                    except Exception:
                        pass
                    ext_state = dict(getattr(ctx.state, "external_state", None) or {})
                    now_ts = time.time()
                    ext_state[OUTFIT_SLOT_KEY] = {
                        "text": service.summarize_outfit_text(matched),
                        "label": OUTFIT_SLOT_LABEL,
                        "at": now_ts,
                        "expires_at": now_ts + 86400,
                    }
                    ctx.state.external_state = ext_state
                    ctx.bucket["active_outfit_id"] = matched["id"]
                    ctx.remember(f"换上了穿搭「{matched['name']}」", kind="scene", weight=0.45)
                    bridge._schedule_background(
                        service.wear_outfit(matched["id"], scope_key=scope, session_id=scope)
                    )
                    ctx.note_self(f"刚刚已经换上了「{matched['name']}」：{matched['description']}")
                    return ""
                if bridge._has_inflight_kind(scope, "wear"):
                    ctx.note_self("刚刚已经在挑选并更换新穿搭了，正在进行中，不再重复触发。")
                    return ""
                bridge._begin_inflight(scope, "wear_daily", "挑选并更换穿搭", "wear")

                async def _bg_wear() -> None:
                    try:
                        await service.generate_daily_outfit(
                            scope_key=scope,
                            session_id=scope,
                            intent=intent,
                            location_text=place,
                        )
                    finally:
                        bridge._end_inflight(scope, "wear_daily")

                bridge._schedule_background(_bg_wear())
                ctx.note_self("正在按当前地点与天气挑选并换上合适的新穿搭。")
                return ""

            @do_wardrobe_wear.gate
            def _gate_wear(self, ctx) -> str:
                cfg = service.storage.get_settings().get("solis_sync") or {}
                if not cfg.get("location_gate", True):
                    return ""
                # 若动作已通过 allowed_nodes 声明可换衣节点，则放行给 SOLIS remote_action_travel 自动走回家
                allowed = list(getattr(ctx.action, "allowed_nodes", None) or [])
                if allowed:
                    return ""
                place = ctx.sdk.place_text(ctx.state) if ctx.sdk else ""
                node_id = str(getattr(ctx.state, "node_id", "") or "")
                _, can_change = bridge._location_flags(place, node_id, sdk=ctx.sdk)
                if place and not can_change:
                    return f"当前所在地点「{place}」不适宜换装，请在居家地点或商场试衣间进行。"
                return ""

            def _resolve_user_image(self, ctx, session_id: str) -> str:
                params = ctx.params if isinstance(ctx.params, dict) else {}
                for key in ("image_path", "image", "ref", "image_ref"):
                    val = str(params.get(key) or "").strip()
                    if val and not val.startswith("图"):
                        return val
                if ctx.sdk is not None and hasattr(ctx.sdk, "recent_user_image"):
                    try:
                        found = str(ctx.sdk.recent_user_image(ctx.state, session_id) or "").strip()
                        if found:
                            return found
                        found = str(ctx.sdk.recent_user_image(ctx.state, "") or "").strip()
                        if found:
                            return found
                    except Exception:
                        pass
                # 兜底：直接从 state.recent_chat 倒序检索最近一条非本人、非表情包图片
                rows = list(getattr(ctx.state, "recent_chat", None) or [])
                mgr = getattr(ctx.sdk, "_manager", None) if ctx.sdk is not None else None
                engine = mgr._engine() if (mgr is not None and hasattr(mgr, "_engine")) else None
                for item in reversed(rows):
                    if not isinstance(item, dict) or bool(item.get("is_self")):
                        continue
                    if str(item.get("image_kind") or "") == "meme":
                        continue
                    refs = [str(v or "").strip() for v in (item.get("images") or [])]
                    ids = [str(v or "").strip() for v in (item.get("media_ids") or [])]
                    for idx in range(max(len(refs), len(ids)) - 1, -1, -1):
                        ref = refs[idx] if idx < len(refs) else ""
                        mid = ids[idx] if idx < len(ids) else ""
                        if mid and engine is not None and hasattr(engine, "media_file_source"):
                            try:
                                local_src = str(engine.media_file_source(mid) or "").strip()
                                if local_src:
                                    return local_src
                            except Exception:
                                pass
                        if ref:
                            return ref
                return ""

            @action(
                id="wardrobe_try_image",
                name="试穿来图穿搭",
                description="对方发了或引用了一张衣服图片、想看你穿这身时用。只能在家里或商场试衣间试穿；在参数 intent 里写清试穿时的姿态、表情和当下环境。出图需要一点时间，先用自己的话自然应一声（比如「我去试试这身，等我一下」），别提拆件入库或生图流程。",
                cost_minutes=4,
            )
            def do_wardrobe_try_image(self, ctx) -> str:
                intent = _extract_action_intent(ctx.params)
                scope = str(getattr(ctx, "session_id", "") or "default")
                if bridge._has_inflight_kind(scope, "try_image") or bridge._has_inflight_kind(scope, "photo"):
                    ctx.note_self("刚刚已经去试穿拍照了，正在处理发送中，这次不再重复触发。")
                    return ""
                place = ctx.sdk.place_text(ctx.state) if ctx.sdk else ""
                image_path = self._resolve_user_image(ctx, scope)
                bridge._begin_inflight(scope, "try_image", "试穿来图穿搭并拍照", "try_image")
                bridge._schedule_background(
                    bridge._run_background_try_image(
                        image_path=image_path,
                        intent=intent,
                        session_id=scope,
                        location_text=place,
                        sdk=ctx.sdk,
                    )
                )
                ctx.note_self("已经去换参考图里的这身衣服准备拍照，拍好后会自动发出。")
                return ""

            @do_wardrobe_try_image.gate
            def _gate_try_image(self, ctx) -> str:
                return self._gate_wear(ctx)

            def _dispatch_photo_action(self, ctx, mode: str, fallback_intent: str) -> str:
                intent = _extract_action_intent(ctx.params)
                scope = str(getattr(ctx, "session_id", "") or "default")
                preset_label = str(((service.get_photo_presets() or {}).get(mode) or {}).get("label") or mode)
                if bridge._has_inflight_kind(scope, "photo") or bridge._has_inflight_kind(scope, "try_image"):
                    ctx.note_self(f"刚刚那张「{preset_label}」还在后台生成发送中，这次不再重复拍。")
                    return ""
                place = ctx.sdk.place_text(ctx.state) if ctx.sdk else ""
                target_image_source = self._resolve_user_image(ctx, scope) if mode == "photo_with_target" else ""
                include_self: bool | None = None
                params = ctx.params if isinstance(ctx.params, dict) else {}
                if "include_self" in params and params["include_self"] is not None:
                    raw_inc = params["include_self"]
                    if isinstance(raw_inc, bool):
                        include_self = raw_inc
                    elif str(raw_inc).strip().lower() in ("false", "0", "no", "off", "否"):
                        include_self = False
                    elif str(raw_inc).strip().lower() in ("true", "1", "yes", "on", "是"):
                        include_self = True
                bridge._begin_inflight(scope, f"photo:{mode}", preset_label, "photo")
                bridge._schedule_background(
                    bridge._run_background_photo(
                        mode=mode,
                        intent=intent,
                        fallback_intent=fallback_intent,
                        session_id=scope,
                        location_text=place,
                        target_image_source=target_image_source,
                        include_self=include_self,
                        sdk=ctx.sdk,
                    )
                )
                return ""

            @action(
                id="wardrobe_selfie",
                name="自拍",
                description="自己举着手机拍一张自拍发给对方（会自动保持你现在穿的衣服，前置镜头手持自拍视角）。在参数 intent 里把画面写具体：表情、另一只手的小动作、举手机的角度（微俯拍/侧颜/近景半身）、所处环境、光线和氛围，不要写成别人帮你拍的远景。出图需要一点时间，聊天里先用自己的话带过（比如「等我举手机拍一张」），别念参数、别报镜头术语。",
                cost_minutes=2,
            )
            def do_wardrobe_selfie(self, ctx) -> str:
                return self._dispatch_photo_action(ctx, "selfie", "单手举着手机微俯拍自拍，直视镜头自然浅笑")

            @action(
                id="wardrobe_leg_photo",
                name="拍腿",
                description="自己低头第一人称俯拍双腿、下装、袜子与鞋履发给对方（只对亲近的人用，会自动保持你现在穿的下装和鞋袜；不要拍镜子或全身对镜自拍）。在参数 intent 里写清低头看到的坐姿或站姿、周围地面/床沿环境、光线和氛围，姿态自然得体。出图需要一点时间，先用自己的话自然带过，别念参数。",
                cost_minutes=2,
            )
            def do_wardrobe_leg_photo(self, ctx) -> str:
                return self._dispatch_photo_action(ctx, "leg_photo", "坐在柔光床沿低头俯拍双腿与袜饰鞋履细节")

            @action(
                id="wardrobe_take_photo",
                name="拍照",
                description="随手拍一张眼前的风景、物品，或者把自己和当前环境一起拍进去发给对方。在参数 intent 里写清拍什么、在哪儿、光线与氛围；如果只拍纯风景或物品、不让自己入镜，可在参数里传 include_self=false，想让自己入镜时留空或传 true。出图需要一点时间，聊天里先自然提一句正在拍，别念参数。",
                cost_minutes=2,
            )
            def do_wardrobe_take_photo(self, ctx) -> str:
                return self._dispatch_photo_action(ctx, "take_photo", "记录此刻所见或环境互动照")

            @action(
                id="photo_with_target",
                name="与目标物合影",
                description="和对方发来的图片里的东西，或眼前提到的目标事物一起同框合影（会自动保持你现在穿的衣服）。在参数 intent 里写清你和目标物的互动姿势、表情、所处场景与光线。出图需要一点时间，先用自己的话自然应一声，别念参数。",
                cost_minutes=3,
            )
            def do_photo_with_target(self, ctx) -> str:
                return self._dispatch_photo_action(ctx, "photo_with_target", "与眼前事物自然同框合影")

            def panel_data(self, state, sdk) -> dict[str, Any]:
                scope = str(getattr(state, "session_id", "") or "default") if state is not None else "default"
                active = service.storage.get_active_outfit(scope) or service.storage.get_active_outfit("default")
                stats = service.storage.stats()
                place = sdk.place_text(state) if (sdk and state is not None) else ""
                node_id = str(getattr(state, "node_id", "") or "") if state is not None else ""
                _, can_change = bridge._location_flags(place, node_id)
                return {
                    "联动状态": "已连接 SOLIS 主系统",
                    "当前穿着": active["name"] if active else "未设定",
                    "穿搭描述": active["description"] if active else "",
                    "衣橱统计": f"单品 {stats['garments']} 件 · 套装 {stats['outfits']} 套 · 相册 {stats['photos']} 张",
                    "当前地点": place or "未知",
                    "允许换衣": "是" if can_change else "否（需在居家或指定地点）",
                    "工作台入口": "请在 AstrBot 管理后台插件详情页打开「虚拟世界: 魔法衣橱」。",
                }

        self.ext = WardrobeWorldExtension()
        bus.register(self.ext)
        self._bus_ref = bus
        self._attached = True
        return True

    def refresh_actions(self) -> None:
        """Re-register extension onto SOLIS bus after custom photo presets / switches change."""
        if not self.is_linked or self.ext is None or self._bus_ref is None:
            return
        try:
            self._bus_ref.register(self.ext)
        except Exception:
            pass

    def start_watcher(self) -> None:
        """Start lightweight non-blocking watcher so load order never matters."""
        if self.try_attach():
            return
        if self._watch_task is not None and not self._watch_task.done():
            return

        async def _watch() -> None:
            for _ in range(60):
                await asyncio.sleep(2.0)
                if self.try_attach():
                    return

        self._watch_task = asyncio.create_task(_watch())

    def stop(self) -> None:
        if self._watch_task is not None and not self._watch_task.done():
            self._watch_task.cancel()
        self._watch_task = None
        if self._attached and self.ext is not None:
            bus = sys.modules.get("solis_ext")
            if bus is not None and hasattr(bus, "unregister"):
                try:
                    bus.unregister(EXT_ID)
                except Exception:
                    pass
        self._attached = False
        self._bus_ref = None

    async def sync_outfit_to_solis(self, session_id: str, outfit: dict[str, Any]) -> int:
        """Push active outfit into SOLIS ``state.external_state['outfit']`` outside any turn lock."""
        if not self.is_linked or self.ext is None or getattr(self.ext, "sdk", None) is None:
            return 0
        cfg = self.service.storage.get_settings().get("solis_sync") or {}
        if not cfg.get("sync_outfit_slot", True):
            return 0
        sdk = self.ext.sdk
        ttl_min = max(0, int(cfg.get("slot_ttl_minutes", 1440) or 0))
        summary = self.service.summarize_outfit_text(outfit)
        now = time.time()
        expires = now + ttl_min * 60 if ttl_min > 0 else 0.0

        def _mutate(state: Any) -> None:
            if state is None:
                return
            ext_state = dict(getattr(state, "external_state", None) or {})
            ext_state[OUTFIT_SLOT_KEY] = {
                "text": summary,
                "label": OUTFIT_SLOT_LABEL,
                "at": now,
                "expires_at": expires,
            }
            state.external_state = ext_state
            ext_data = dict(getattr(state, "ext_data", None) or {})
            bucket = dict(ext_data.get(EXT_ID) or {})
            bucket["active_outfit_id"] = outfit["id"]
            bucket["active_outfit_name"] = outfit["name"]
            bucket["updated_at"] = now
            ext_data[EXT_ID] = bucket
            state.ext_data = ext_data

        targets = [session_id] if session_id else []
        if not targets:
            for item in sdk.sessions() or []:
                sid = str((item or {}).get("session_id") or "").strip()
                if sid:
                    targets.append(sid)
        synced = 0
        for sid in targets:
            try:
                await sdk.update_state(sid, _mutate)
                synced += 1
            except Exception:
                pass
        return synced

    def _location_flags(self, place: str, node_id: str = "", *, sdk: Any = None) -> tuple[bool, bool]:
        solis_cfg = (self.service.storage.get_settings() or {}).get("solis_sync") or {}
        home_rules = solis_cfg.get("home_locations") or []
        change_rules = solis_cfg.get("changeable_locations") or []
        eff_sdk = sdk if sdk is not None else (getattr(self.ext, "sdk", None) if self.ext is not None else None)
        solis_home = False
        if eff_sdk is not None and node_id and hasattr(eff_sdk, "is_home_zone"):
            try:
                solis_home = bool(eff_sdk.is_home_zone(node_id))
            except Exception:
                solis_home = False
        is_home = solis_home or is_home_location(place, node_id=node_id, home_locations=home_rules)
        can_change = is_home or is_changeable_location(
            place,
            node_id=node_id,
            custom_locations=change_rules,
            home_locations=home_rules,
        )
        return is_home, can_change

    def _allowed_change_node_ids(self, sdk: Any = None) -> list[str]:
        """Collect all SOLIS node IDs where changing clothes is permitted (home zone + custom/mall nodes)."""
        eff_sdk = sdk if sdk is not None else (getattr(self.ext, "sdk", None) if self.ext is not None else None)
        if eff_sdk is None:
            return []
        picked: list[str] = []
        seen: set[str] = set()
        if hasattr(eff_sdk, "home_node_ids"):
            try:
                for nid in eff_sdk.home_node_ids() or []:
                    clean = str(nid or "").strip()
                    if clean and clean not in seen:
                        seen.add(clean)
                        picked.append(clean)
            except Exception:
                pass
        if hasattr(eff_sdk, "nodes"):
            try:
                for item in eff_sdk.nodes() or []:
                    if not isinstance(item, dict):
                        continue
                    nid = str(item.get("id") or "").strip()
                    name = str(item.get("name") or "").strip()
                    if not nid or nid in seen:
                        continue
                    _, can_change = self._location_flags(name, nid, sdk=eff_sdk)
                    if can_change:
                        seen.add(nid)
                        picked.append(nid)
            except Exception:
                pass
        return picked

    async def read_solis_context(self, session_id: str) -> dict[str, Any]:
        """Read current SOLIS location, nodes, and weather safely."""
        out: dict[str, Any] = {
            "linked": self.is_linked,
            "location_text": "",
            "is_home": False,
            "location_changeable": True,
            "weather_text": "",
            "nodes": [],
        }
        if not self.is_linked or self.ext is None or getattr(self.ext, "sdk", None) is None:
            return out
        sdk = self.ext.sdk
        try:
            if hasattr(sdk, "nodes"):
                out["nodes"] = [
                    {
                        "id": str(n.get("id") or "").strip(),
                        "name": str(n.get("name") or n.get("id") or "").strip(),
                    }
                    for n in (sdk.nodes() or [])
                    if isinstance(n, dict) and (n.get("id") or n.get("name"))
                ]
        except Exception:
            out["nodes"] = []
        if session_id:
            try:
                state = await sdk.get_state(session_id)
                if state is not None:
                    place = sdk.place_text(state)
                    node_id = str(getattr(state, "node_id", "") or "")
                    is_home, can_change = self._location_flags(place, node_id)
                    out["location_text"] = place
                    out["is_home"] = is_home
                    out["location_changeable"] = can_change
            except Exception:
                pass
        # Read shared weather record from SOLIS kv if exposed through manager
        try:
            mgr = getattr(sdk, "_manager", None)
            db = mgr._db() if mgr is not None and hasattr(mgr, "_db") else None
            if db is not None:
                raw_weather = await db.call("kv_get", "weather", {}) if hasattr(db, "call") else db.kv_get("weather", {})
                if isinstance(raw_weather, dict):
                    parts = raw_weather.get("parts") or {}
                    text = str(raw_weather.get("text") or "").strip()
                    if not text and isinstance(parts, dict):
                        text = " ".join(str(v) for v in parts.values() if str(v).strip())
                    out["weather_text"] = text
        except Exception:
            pass
        return out

    @staticmethod
    def _infer_gender_from_persona(text: str, pronoun: str = "") -> str:
        p = str(pronoun or "").strip()
        if p == "他":
            return "male"
        if p == "她":
            return "female"
        src = str(text or "")
        male_hits = sum(
            src.count(k) for k in ("男性", "男生", "男孩", "男子", "少年", "少男", "男主", "他叫", "他是")
        )
        female_hits = sum(
            src.count(k) for k in ("女性", "女生", "女孩", "女子", "少女", "女主", "她叫", "她是")
        )
        if male_hits > female_hits:
            return "male"
        if male_hits == 0 and female_hits == 0 and src.count("他") > src.count("她"):
            return "male"
        return "female"

    async def read_solis_persona(self, session_id: str = "") -> dict[str, Any]:
        """Read current SOLIS character persona text and inferred gender via HostSDK."""
        if not self.is_linked or self.ext is None or getattr(self.ext, "sdk", None) is None:
            return {"linked": False, "persona_text": "", "session_id": "", "gender": "female"}
        sdk = self.ext.sdk
        target_sid = str(session_id or "").strip()
        if not target_sid:
            try:
                sessions = sdk.sessions() or []
                if sessions:
                    target_sid = str((sessions[0] or {}).get("session_id") or "").strip()
            except Exception:
                target_sid = ""
        text = ""
        pronoun = ""
        try:
            state = await sdk.get_state(target_sid) if target_sid else None
            text = str(await sdk.persona_text(state, session_id=target_sid) or "").strip()
            if hasattr(sdk, "pronoun") and state is not None:
                pronoun = str(sdk.pronoun(state) or "").strip()
        except Exception:
            text = ""
        gender = self._infer_gender_from_persona(text, pronoun)
        return {"linked": True, "persona_text": text, "session_id": target_sid, "gender": gender}

    async def _expand_short_intent(
        self,
        *,
        mode: str,
        intent: str,
        fallback_intent: str,
        session_id: str,
        location_text: str,
        sdk: Any,
        has_target_image: bool = False,
    ) -> str:
        raw = str(intent or "").strip()
        if len(raw) >= 8:
            return raw
        if sdk is not None and session_id and hasattr(sdk, "generate"):
            try:
                outfit_desc = ""
                if mode != "try_image":
                    active = (
                        self.service.storage.get_active_outfit(session_id)
                        or self.service.storage.get_active_outfit("default")
                    )
                    outfit_desc = self.service.summarize_outfit_text(active) if active else "日常常服"
                mode_names = {
                    "selfie": "自拍",
                    "leg_photo": "拍腿与鞋袜",
                    "take_photo": "随手拍照",
                    "photo_with_target": "与目标物合影",
                    "try_image": "换衣试穿自拍",
                }
                live_state = None
                if hasattr(sdk, "get_state"):
                    try:
                        live_state = await sdk.get_state(session_id)
                    except Exception:
                        live_state = None
                mood_line = _describe_valence_energy(live_state)
                chat_snippet = ""
                if live_state is not None:
                    rc = list(getattr(live_state, "recent_chat", None) or [])[-4:]
                    c_lines = []
                    for row in rc:
                        if not isinstance(row, dict):
                            continue
                        t = str(row.get("text") or row.get("content") or "").strip()
                        if t:
                            w = "我" if row.get("is_self") else str(row.get("who_name") or row.get("who") or "对方").strip()
                            c_lines.append(f"{w}：{t[:80]}")
                    if c_lines:
                        chat_snippet = "最近对话：\n" + "\n".join(c_lines) + "\n"
                target_hint = "已附带对方发来的目标参考图，请紧扣参考图中的主体与对方对话要求展开合影描述，严禁凭空编造无关道具。\n" if has_target_image else ""
                sys_p = (
                    "你是画面描述补全助手。根据拍摄类型、角色此刻所处地点、穿着、真实情绪状态与最近对话，"
                    "把简短甚至为空的拍摄意图扩展为一句具体自然的中文画面描述（25~60字），"
                    "包含符合当前心情的神态/动作（若情绪低落或疲惫则神情淡淡、略显慵懒，勿强行灿烂大笑）、"
                    "景别、环境与光线氛围。仅输出扩展后的那一句话，不要解释。"
                )
                usr_p = (
                    f"拍摄类型：{mode_names.get(mode, mode)}\n"
                    f"当前地点：{location_text or '室内日常环境'}\n"
                    + (f"今日穿搭：{outfit_desc}\n" if outfit_desc else "")
                    + (f"角色此刻状态：{mood_line}\n" if mood_line else "")
                    + target_hint
                    + chat_snippet
                    + f"原始简短意图：{raw or fallback_intent or '自然生活瞬间'}"
                )
                expanded = str(
                    await sdk.generate(
                        session_id,
                        system_prompt=sys_p,
                        prompt=usr_p,
                        temperature=0.7,
                        slot="helper",
                    )
                    or ""
                ).strip().replace("\n", " ")
                if len(expanded) >= 6:
                    return expanded[:160]
            except Exception:
                pass
        return raw or fallback_intent

    async def _send_post_photo_followup(
        self,
        *,
        mode: str,
        intent: str,
        session_id: str,
        location_text: str,
        sdk: Any,
        file_path: str = "",
    ) -> None:
        if sdk is None or not session_id:
            return
        # 优先直接走 SOLIS 原生主动续说通道（完整人设/口癖/情绪/记忆/看图/原生日志）
        if hasattr(sdk, "followup_say"):
            try:
                active = (
                    self.service.storage.get_active_outfit(session_id)
                    or self.service.storage.get_active_outfit("default")
                )
                outfit_line = self.service.summarize_outfit_text(active) if active else ""
                hint = (
                    "你刚拍好并把这张照片发给了对方（这张成片已经附在上面给你看了）。"
                    "顺着刚才的聊天氛围与你此刻真实的心情自然接一句简短的话，不要念摄影参数或复述画面描述。"
                )
                detail = (
                    f"已发送照片（地点：{location_text or '当前所在处'}"
                    + (f"；穿着：{outfit_line}" if outfit_line else "")
                    + (f"；拍摄内容：{intent}" if intent else "")
                    + "）"
                )
                ok = await sdk.followup_say(
                    session_id,
                    hint=hint,
                    detail=detail,
                    image_path=file_path,
                )
                if ok:
                    return
            except Exception:
                pass
        # 兼容旧版未提供 followup_say 的宿主兜底
        if not hasattr(sdk, "say"):
            return
        reply = ""
        if hasattr(sdk, "generate"):
            try:
                state = await sdk.get_state(session_id) if hasattr(sdk, "get_state") else None
                persona = ""
                if hasattr(sdk, "persona_text"):
                    persona = str(await sdk.persona_text(state, session_id=session_id) or "").strip()
                live_ctx = _build_solis_live_context(state, session_id)
                active = (
                    self.service.storage.get_active_outfit(session_id)
                    or self.service.storage.get_active_outfit("default")
                )
                outfit_line = self.service.summarize_outfit_text(active) if active else ""
                sys_p = (
                    "你刚拍好并把照片发给了对方。请严格以你本人的人格、说话口癖、称呼方式与此刻的真实情绪接一句简短自然的话（1句，8~35字）。\n"
                    "铁律：\n"
                    "1. 情绪与口吻必须和刚才说的话、当下心境完全连贯——若此刻低落、疲惫、烦闷或不情愿，就简短淡淡地带过；"
                    "即使心情轻松，也要用你平时聊天的口语，严禁出现作文腔或 AI 套话（如「仿佛与自然融为一体」「走进梦幻的世界」「心情格外愉悦」「今天真是太有趣了」）。\n"
                    "2. 不要复述画面描述、不要念摄影术语。\n"
                    + (f"\n你的完整人格设定：\n{persona[:3200]}" if persona else "")
                )
                usr_p = (
                    f"当前地点：{location_text or '此刻所在处'}\n"
                    f"当前穿搭：{outfit_line or '平时穿着'}\n"
                    f"刚才拍摄的画面：{intent or mode}\n"
                    + (f"\n你此刻的完整实时状态与对话上下文：\n{live_ctx}" if live_ctx else "")
                )
                reply = str(
                    await sdk.generate(
                        session_id,
                        system_prompt=sys_p,
                        prompt=usr_p,
                        temperature=0.72,
                        slot="llm",
                    )
                    or ""
                ).strip()
            except Exception:
                reply = ""
        if not reply:
            return
        try:
            await sdk.say(session_id, reply)
            if hasattr(sdk, "log_event"):
                await sdk.log_event(
                    session_id,
                    "wardrobe_photo_followup",
                    {"mode": mode, "intent": intent[:120], "reply": reply[:200]},
                )
        except Exception:
            pass

    def _prune_inflight(self, scope: str) -> dict[str, dict[str, Any]]:
        key = str(scope or "default").strip() or "default"
        bucket = self._inflight_tasks.get(key)
        if not bucket:
            return {}
        now = time.time()
        stale = [k for k, v in bucket.items() if now - float(v.get("started_at") or now) > 300.0]
        for k in stale:
            bucket.pop(k, None)
        if not bucket:
            self._inflight_tasks.pop(key, None)
            return {}
        return bucket

    def _begin_inflight(self, scope: str, task_key: str, label: str, kind: str) -> None:
        key = str(scope or "default").strip() or "default"
        bucket = self._inflight_tasks.setdefault(key, {})
        bucket[task_key] = {
            "label": str(label or task_key).strip(),
            "kind": str(kind or "task").strip(),
            "started_at": time.time(),
        }

    def _end_inflight(self, scope: str, task_key: str) -> None:
        key = str(scope or "default").strip() or "default"
        bucket = self._inflight_tasks.get(key)
        if not bucket:
            return
        bucket.pop(task_key, None)
        if not bucket:
            self._inflight_tasks.pop(key, None)

    def _has_inflight_kind(self, scope: str, kind: str) -> bool:
        bucket = self._prune_inflight(scope)
        return any(str(v.get("kind") or "") == kind for v in bucket.values())

    def _inflight_summary(self, scope: str) -> str:
        bucket = self._prune_inflight(scope)
        if not bucket:
            return ""
        now = time.time()
        parts: list[str] = []
        for item in bucket.values():
            lbl = str(item.get("label") or "").strip()
            if not lbl:
                continue
            elapsed = max(1, int(now - float(item.get("started_at") or now)))
            parts.append(f"{lbl}（已进行 {elapsed} 秒）")
        return "、".join(parts)

    async def _run_background_photo(
        self,
        *,
        mode: str,
        intent: str,
        fallback_intent: str = "",
        session_id: str,
        location_text: str,
        target_image_source: str = "",
        include_self: bool | None = None,
        sdk: Any,
    ) -> None:
        scope = str(session_id or "default")
        try:
            target_bytes = await _load_image_source_bytes(target_image_source) if target_image_source else None
            rich_intent = await self._expand_short_intent(
                mode=mode,
                intent=intent,
                fallback_intent=fallback_intent,
                session_id=session_id,
                location_text=location_text,
                sdk=sdk,
                has_target_image=bool(target_bytes),
            )
            rec = await self.service.generate_photo(
                mode=mode,
                intent=rich_intent,
                session_id=session_id,
                scope_key=session_id or "default",
                location_text=location_text,
                target_image_bytes=target_bytes,
                include_self=include_self,
            )
            if sdk is not None and session_id and rec.get("file_path"):
                sent = await sdk.send_image(session_id, rec["file_path"])
                if sent:
                    if hasattr(sdk, "log_event"):
                        await sdk.log_event(
                            session_id,
                            "wardrobe_photo",
                            {
                                "mode": mode,
                                "intent": rich_intent[:140],
                                "has_target_image": bool(target_bytes),
                                "photo_id": rec.get("id", ""),
                            },
                        )
                    await self._send_post_photo_followup(
                        mode=mode,
                        intent=rich_intent,
                        session_id=session_id,
                        location_text=location_text,
                        sdk=sdk,
                        file_path=str(rec.get("file_path") or ""),
                    )
        except Exception as exc:
            self._log(f"后台拍照任务失败：{exc}")
        finally:
            self._end_inflight(scope, f"photo:{mode}")

    async def _run_background_try_image(
        self,
        *,
        image_path: str,
        intent: str,
        session_id: str,
        location_text: str,
        sdk: Any,
    ) -> None:
        try:
            raw = await _load_image_source_bytes(image_path)
            if not raw:
                rich_intent = await self._expand_short_intent(
                    mode="try_image",
                    intent=intent,
                    fallback_intent="穿着新衣服自然微笑展示",
                    session_id=session_id,
                    location_text=location_text,
                    sdk=sdk,
                )
                if rich_intent:
                    await self.service.generate_daily_outfit(
                        scope_key="default",
                        session_id=session_id,
                        intent=rich_intent,
                        location_text=location_text,
                    )
                return
            # 先完整拆件入库并换上新套装，再穿着新套装拍摄自拍（杜绝拆完前穿旧衣出图）
            scope = session_id or "default"
            await self.service.decompose_outfit_image(
                raw,
                scope_key=scope,
                auto_wear=True,
                session_id=session_id,
                user_hint=intent,
            )
            rich_intent = await self._expand_short_intent(
                mode="selfie",
                intent=intent,
                fallback_intent="换上刚拆解好的新套装后自然微笑展示全身穿搭",
                session_id=session_id,
                location_text=location_text,
                sdk=sdk,
            )
            photo = await self.service.generate_photo(
                mode="selfie",
                intent=rich_intent,
                session_id=session_id,
                scope_key=scope,
                location_text=location_text,
            )
            if sdk is not None and session_id and photo.get("file_path"):
                sent = await sdk.send_image(session_id, photo["file_path"])
                if sent:
                    if hasattr(sdk, "log_event"):
                        await sdk.log_event(
                            session_id,
                            "wardrobe_photo",
                            {
                                "mode": "try_image",
                                "intent": rich_intent[:140],
                                "photo_id": photo.get("id", ""),
                            },
                        )
                    await self._send_post_photo_followup(
                        mode="try_image",
                        intent=rich_intent,
                        session_id=session_id,
                        location_text=location_text,
                        sdk=sdk,
                        file_path=str(photo.get("file_path") or ""),
                    )
        except Exception as exc:
            self._log(f"后台来图试穿任务失败：{exc}")
        finally:
            self._end_inflight(str(session_id or "default"), "try_image")

    async def _on_service_event(self, topic: str, payload: dict[str, Any]) -> None:
        """Forward wardrobe domain events onto SOLIS EventBus for future economy extensions."""
        if not self.is_linked:
            return
        bus = sys.modules.get("solis_ext")
        host = bus.host() if (bus and hasattr(bus, "host")) else None
        events = getattr(host, "events", None) if host is not None else None
        if events is None or not hasattr(events, "emit"):
            return
        try:
            await events.emit(
                topic,
                session_id=str(payload.get("session_id") or ""),
                payload=dict(payload),
            )
        except Exception:
            pass

    def _schedule_background(self, coro: Any) -> None:
        try:
            asyncio.create_task(coro)
        except Exception:
            pass

    def _log(self, msg: str) -> None:
        if self.logger is not None:
            try:
                self.logger.info(f"[solis_wardrobe] {msg}")
            except Exception:
                pass
