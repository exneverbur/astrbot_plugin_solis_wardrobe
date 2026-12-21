"""AstrBot plugin entry point for SOLIS Wardrobe & Photography Extension."""

from __future__ import annotations

import asyncio
import base64
import datetime
import os
from pathlib import Path
from typing import Any

import aiohttp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.event.filter import EventMessageType
from astrbot.api.message_components import Image as MsgImage
from astrbot.api.message_components import Plain
from astrbot.api.star import Context, Star

from .core.card_styles import load_external_card_styles
from .core.constants import PHOTO_MODES, is_changeable_location
from .core.media import MediaStore
from .core.solis_bridge import SolisBridge
from .core.storage import WardrobeStorage
from .core.wardrobe_service import WardrobeService
from .web.api import register_wardrobe_web_apis
from .web.auth import WardrobeAuth

PLUGIN_NAME = "astrbot_plugin_solis_wardrobe"
DATA_DIR_ENV = "SOLIS_WARDROBE_DATA_DIR"


def _resolve_data_dir(plugin_dir: Path) -> Path:
    override = (os.environ.get(DATA_DIR_ENV) or "").strip()
    if override:
        return Path(override)
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        return Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME
    except Exception:
        return plugin_dir / "data"


def _extract_command_body(raw_text: str, cmd_names: tuple[str, ...]) -> str:
    text = " ".join(str(raw_text or "").split()).strip()
    if not text:
        return ""
    stripped = text.lstrip("/")
    for name in cmd_names:
        clean = str(name or "").strip().lstrip("/")
        if clean and (stripped == clean or stripped.startswith(clean + " ")):
            return stripped[len(clean) :].strip()
    parts = stripped.split(None, 1)
    return parts[1].strip() if len(parts) > 1 else ""


async def _extract_target_image_bytes(event: Any) -> bytes | None:
    """Extract attached or quoted (Reply.chain) target image bytes from AstrMessageEvent."""
    message_obj = getattr(event, "message_obj", None)
    chain = list(getattr(message_obj, "message", None) or [])
    candidates: list[Any] = []
    for comp in chain:
        cname = type(comp).__name__
        if cname == "Image":
            candidates.append(comp)
        elif cname == "Reply":
            for inner in list(getattr(comp, "chain", None) or []):
                if type(inner).__name__ == "Image":
                    candidates.append(inner)

    for comp in candidates:
        convert = getattr(comp, "convert_to_file_path", None)
        if callable(convert):
            try:
                fpath = await convert()
                if fpath and Path(fpath).is_file():
                    return Path(fpath).read_bytes()
            except Exception:
                pass
        for attr in ("file", "path"):
            val = str(getattr(comp, attr, "") or "").strip()
            if val.startswith("base64://"):
                try:
                    return base64.b64decode(val[len("base64://") :])
                except Exception:
                    pass
            if val and not val.startswith(("http://", "https://")) and Path(val).is_file():
                try:
                    return Path(val).read_bytes()
                except Exception:
                    pass
        for attr in ("url", "url_image", "image_url", "file"):
            u = str(getattr(comp, attr, "") or "").strip()
            if u.startswith(("http://", "https://")):
                try:
                    async with aiohttp.ClientSession() as session:
                        async with session.get(u, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                            if resp.status < 400:
                                return await resp.read()
                except Exception:
                    pass
    return None


class SolisWardrobePlugin(Star):
    """Dual-mode SOLIS Wardrobe & Photography Extension plugin."""

    def __init__(self, context: Context, config: AstrBotConfig | None = None) -> None:
        super().__init__(context)
        self.config = config if config is not None else {}
        self.logger = logger
        self.plugin_dir = Path(__file__).resolve().parent
        self.data_dir = _resolve_data_dir(self.plugin_dir)

        self.storage = WardrobeStorage(self.data_dir / "wardrobe.db")
        self.media = MediaStore(self.data_dir / "media")
        loaded_styles = load_external_card_styles(self.data_dir / "card_styles", logger=self.logger)
        if loaded_styles:
            self.logger.info(f"[{PLUGIN_NAME}] 已加载自定义分享卡样式：{', '.join(loaded_styles)}")
        runtime_cfg = (self.storage.get_settings().get("runtime") or {})
        max_conc = int(runtime_cfg.get("max_concurrency") or self.config.get("max_concurrency", 2) or 2)
        self.service = WardrobeService(self.storage, self.media, max_concurrency=max_conc)
        self.service.astrbot_vision_callback = self._invoke_astrbot_vision
        self.auth = WardrobeAuth(self.storage, str(self.config.get("web_password") or ""))
        self.solis_bridge = SolisBridge(self.service, logger=self.logger)

        self._web_controller: Any = None
        self._daily_task: asyncio.Task[None] | None = None
        self._last_auto_daily_date = ""

        if bool(self.config.get("web_enabled", True)):
            try:
                register_wardrobe_web_apis(self)
            except Exception as exc:
                self.logger.warning(f"[{PLUGIN_NAME}] Web 接口注册失败：{exc}")

    async def initialize(self) -> None:
        self.solis_bridge.start_watcher()
        self._daily_task = asyncio.create_task(self._standalone_daily_loop())
        self.logger.info(f"[{PLUGIN_NAME}] 换装与影像工坊初始化完成。")

    async def terminate(self) -> None:
        if self._daily_task is not None and not self._daily_task.done():
            self._daily_task.cancel()
        self._daily_task = None
        self.solis_bridge.stop()
        self.storage.close()

    def _enabled(self) -> bool:
        return bool(self.config.get("enabled", True))

    def _session_id(self, event: AstrMessageEvent) -> str:
        return str(getattr(event, "unified_msg_origin", "") or "default")

    def _cmd_aliases(self, key: str, default: str) -> tuple[str, ...]:
        cmds = ((self.storage.get_settings().get("runtime") or {}).get("commands") or {})
        short_key = str(key or "").removeprefix("command_")
        custom = str(cmds.get(short_key) or self.config.get(key) or "").strip().lstrip("/")
        items = [default]
        if custom and custom != default:
            items.insert(0, custom)
        return tuple(items)

    async def _invoke_astrbot_vision(self, provider_id: str, prompt: str, local_image_path: str) -> str:
        """Call an AstrBot-configured multimodal provider for vision description."""
        provider = self.context.get_provider_by_id(str(provider_id or "").strip())
        if provider is None:
            raise RuntimeError(f"未找到指定的 AstrBot 模型供应商：{provider_id}")
        text_chat = getattr(provider, "text_chat", None)
        if not callable(text_chat):
            raise RuntimeError(f"所选供应商「{provider_id}」不支持对话调用。")
        if local_image_path:
            response = await text_chat(
                prompt=prompt,
                image_urls=[local_image_path],
            )
        else:
            response = await text_chat(prompt=prompt)
        return str(getattr(response, "completion_text", "") or "").strip()

    async def _standalone_daily_loop(self) -> None:
        """Auto-refresh daily outfit ONLY when trigger_mode=='scheduled' and SOLIS is not linked."""
        while True:
            try:
                await asyncio.sleep(60.0)
                if not self._enabled():
                    continue
                self.service.maybe_purge_expired_archives()
                if self.solis_bridge.is_linked:
                    continue
                cfg = self.storage.get_settings().get("daily_outfit") or {}
                if cfg.get("trigger_mode") != "scheduled":
                    continue
                now = datetime.datetime.now()
                today = now.date().isoformat()
                if self._last_auto_daily_date == today:
                    continue
                target_hm = str(cfg.get("schedule_time") or "07:30").strip()
                cur_hm = now.strftime("%H:%M")
                if cur_hm >= target_hm:
                    self._last_auto_daily_date = today
                    await self.service.generate_daily_outfit(scope_key="default", outfit_date=today)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.logger.warning(f"[{PLUGIN_NAME}] 独立每日穿搭定时任务异常：{exc}")

    # ---------------- Shared Action Executors ----------------

    async def _exec_photo(
        self,
        event: AstrMessageEvent,
        *,
        mode: str,
        intent: str,
        require_target_img: bool = False,
    ) -> tuple[bool, str, str]:
        sid = self._session_id(event)
        target_bytes = await _extract_target_image_bytes(event)
        if require_target_img and not target_bytes and not intent:
            return False, "", "请附带或引用目标参考图片，或补充合影目标描述。"
        ctx_info = await self.solis_bridge.read_solis_context(sid)
        rec = await self.service.generate_photo(
            mode=mode,
            intent=intent,
            session_id=sid,
            scope_key="default",
            location_text=str(ctx_info.get("location_text") or ""),
            target_image_bytes=target_bytes,
        )
        presets = self.service.get_photo_presets()
        mode_label = (presets.get(mode) or PHOTO_MODES.get(mode) or {}).get("label", "拍照")
        outfit_name = rec.get("outfit_name") or "当前形象"
        return True, rec["file_path"], f"已完成{mode_label}拍摄（穿搭：{outfit_name}）。"

    async def _exec_browse(self, event: AstrMessageEvent) -> str:
        sid = self._session_id(event)
        ctx_info = await self.solis_bridge.read_solis_context(sid)
        place = str(ctx_info.get("location_text") or "")
        scene_hint = "home" if ctx_info.get("is_home") else ("outdoor" if place else "")
        outfits = self.service.list_valid_outfits(scene_filter=scene_hint)
        active = self.storage.get_active_outfit("default")
        active_id = active["id"] if active else ""
        if not outfits:
            return "当前衣橱内尚无已组合完成的完整穿搭，可先前往网页工作台进行搭配或导入初始衣橱。"
        lines = ["当前衣橱可用穿搭清单："]
        for idx, o in enumerate(outfits[:15], 1):
            mark = " [当前穿着]" if o["id"] == active_id else ""
            lines.append(f"{idx}. {o['name']}{mark} —— {o['description']}")
        return "\n".join(lines)

    async def _exec_wear(self, event: AstrMessageEvent, target_text: str) -> tuple[bool, str]:
        sid = self._session_id(event)
        ctx_info = await self.solis_bridge.read_solis_context(sid)
        solis_cfg = self.storage.get_settings().get("solis_sync") or {}
        place = str(ctx_info.get("location_text") or "")
        if self.solis_bridge.is_linked and solis_cfg.get("location_gate", True):
            if place and not is_changeable_location(place):
                return False, f"当前位于「{place}」，不适宜直接更换衣物，请先返回居家房间或前往商场试衣间。"

        query = str(target_text or "").strip()
        if query:
            for o in self.service.list_valid_outfits():
                if query == o["id"] or query in o["name"] or query in o["description"]:
                    active = await self.service.wear_outfit(o["id"], scope_key="default", session_id=sid)
                    return True, f"已更换为「{active['name']}」：{active['description']}"

        active = await self.service.generate_daily_outfit(
            scope_key="default",
            session_id=sid,
            intent=query,
            location_text=place,
            weather_text=str(ctx_info.get("weather_text") or ""),
        )
        return True, f"已更新今日穿搭为「{active['name']}」：{active['description']}"

    async def _exec_try_image(self, event: AstrMessageEvent, intent: str = "") -> tuple[bool, str, str]:
        sid = self._session_id(event)
        ctx_info = await self.solis_bridge.read_solis_context(sid)
        solis_cfg = self.storage.get_settings().get("solis_sync") or {}
        place = str(ctx_info.get("location_text") or "")
        if self.solis_bridge.is_linked and solis_cfg.get("location_gate", True):
            if place and not is_changeable_location(place):
                return False, "", f"当前位于「{place}」，不适宜直接更换衣物，请先返回居家房间或前往商场试衣间。"
        img_bytes = await _extract_target_image_bytes(event)
        if not img_bytes:
            return False, "", "请随消息附带或引用需要试穿的服装图片。"
        res = await self.service.quick_try_image_and_decompose(
            img_bytes,
            scope_key="default",
            session_id=sid,
            location_text=place,
            intent=intent,
        )
        photo = res.get("photo") or {}
        return True, str(photo.get("file_path") or ""), "已按来图即时换装出图；后台正在将该套服饰自动拆解为散件并存入衣橱。"

    # ---------------- AstrBot Commands (Compatible with SOLIS actions) ----------------

    @filter.command("自拍")
    async def cmd_selfie(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        intent = _extract_command_body(event.message_str, self._cmd_aliases("command_selfie", "自拍"))
        try:
            ok, fpath, note = await self._exec_photo(event, mode="selfie", intent=intent)
            if ok:
                yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
            else:
                yield event.plain_result(note)
        except Exception as exc:
            yield event.plain_result(f"自拍生成未成功：{exc}")

    @filter.command("看看腿")
    async def cmd_leg_photo(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        intent = _extract_command_body(event.message_str, self._cmd_aliases("command_leg_photo", "看看腿"))
        try:
            ok, fpath, note = await self._exec_photo(event, mode="leg_photo", intent=intent)
            if ok:
                yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
            else:
                yield event.plain_result(note)
        except Exception as exc:
            yield event.plain_result(f"腿部摄影生成未成功：{exc}")

    @filter.command("看看你")
    async def cmd_take_photo(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        intent = _extract_command_body(event.message_str, self._cmd_aliases("command_take_photo", "看看你"))
        try:
            ok, fpath, note = await self._exec_photo(event, mode="take_photo", intent=intent)
            if ok:
                yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
            else:
                yield event.plain_result(note)
        except Exception as exc:
            yield event.plain_result(f"拍照生成未成功：{exc}")

    @filter.command("合影")
    async def cmd_group_photo(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        intent = _extract_command_body(event.message_str, self._cmd_aliases("command_group_photo", "合影"))
        try:
            ok, fpath, note = await self._exec_photo(
                event, mode="photo_with_target", intent=intent, require_target_img=False
            )
            if ok:
                yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
            else:
                yield event.plain_result(note)
        except Exception as exc:
            yield event.plain_result(f"合影生成未成功：{exc}")

    @filter.command("查看衣橱")
    async def cmd_browse_wardrobe(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        text = await self._exec_browse(event)
        yield event.plain_result(text)

    @filter.command("形象刷新", alias={"换装"})
    async def cmd_change_outfit(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        target = _extract_command_body(
            event.message_str,
            self._cmd_aliases("command_change_outfit", "形象刷新") + ("换装",),
        )
        try:
            if await _extract_target_image_bytes(event):
                ok, fpath, note = await self._exec_try_image(event, target)
                if ok and fpath:
                    yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
                else:
                    yield event.plain_result(note)
                return
            _, note = await self._exec_wear(event, target)
            yield event.plain_result(note)
        except Exception as exc:
            yield event.plain_result(f"更换穿搭未成功：{exc}")

    @filter.command("穿这身", alias={"试穿这身"})
    async def cmd_try_image(self, event: AstrMessageEvent):
        if not self._enabled():
            return
        intent = _extract_command_body(event.message_str, ("穿这身", "试穿这身"))
        try:
            ok, fpath, note = await self._exec_try_image(event, intent)
            if ok and fpath:
                yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
            else:
                yield event.plain_result(note)
        except Exception as exc:
            yield event.plain_result(f"来图试穿未成功：{exc}")

    @filter.event_message_type(EventMessageType.ALL)
    async def _custom_command_alias_router(self, event: AstrMessageEvent):
        """Route user-customized command aliases configured in WebUI."""
        if not self._enabled():
            return
        raw = str(getattr(event, "message_str", "") or "").strip()
        if not raw.startswith("/"):
            return
        word = raw[1:].split(None, 1)[0].strip()
        cmds = ((self.storage.get_settings().get("runtime") or {}).get("commands") or {})
        custom_map = {
            "selfie": ("自拍", self.cmd_selfie),
            "leg_photo": ("看看腿", self.cmd_leg_photo),
            "take_photo": ("看看你", self.cmd_take_photo),
            "group_photo": ("合影", self.cmd_group_photo),
            "browse_wardrobe": ("查看衣橱", self.cmd_browse_wardrobe),
            "change_outfit": ("形象刷新", self.cmd_change_outfit),
        }
        for cmd_key, (default_name, handler) in custom_map.items():
            custom_name = str(cmds.get(cmd_key) or self.config.get(f"command_{cmd_key}") or "").strip().lstrip("/")
            if custom_name and custom_name != default_name and word == custom_name:
                async for res in handler(event):
                    yield res
                event.stop_event()
                return

        parts = raw[1:].split(None, 1)
        body = parts[1].strip() if len(parts) > 1 else ""
        word_low = word.lower()
        for preset_key, cfg in self.service.get_photo_presets().items():
            if cfg.get("builtin") or not cfg.get("enabled", True):
                continue
            label = str(cfg.get("label") or "").strip().lstrip("/")
            if word_low == preset_key.lower() or (label and word == label):
                try:
                    ok, fpath, note = await self._exec_photo(event, mode=preset_key, intent=body)
                    if ok:
                        yield event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
                    else:
                        yield event.plain_result(note)
                except Exception as exc:
                    yield event.plain_result(f"{label or preset_key}生成未成功：{exc}")
                event.stop_event()
                return

    # ---------------- LLM Tools (Standalone & Agent Mode Support) ----------------

    @filter.llm_tool(name="wardrobe_list_outfits")
    async def tool_list_outfits(self, event: AstrMessageEvent) -> str:
        """查看当前衣橱中所有已搭配完成的可用穿搭套装列表。"""
        if not self._enabled():
            return "换装工坊当前处于停用状态。"
        return await self._exec_browse(event)

    @filter.llm_tool(name="wardrobe_wear_outfit")
    async def tool_wear_outfit(self, event: AstrMessageEvent, outfit_name_or_style: str = "") -> str:
        """为角色更换指定的穿搭套装，或在允许自动生成时依据风格描述换装。

        Args:
            outfit_name_or_style(string): 目标穿搭套装名称、ID 或期望穿搭风格描述。
        """
        if not self._enabled():
            return "换装工坊当前处于停用状态。"
        try:
            ok, msg = await self._exec_wear(event, outfit_name_or_style)
            return msg if ok else f"未完成换装：{msg}"
        except Exception as exc:
            return f"更换穿搭失败：{exc}"

    async def _tool_shoot_and_send(
        self, event: AstrMessageEvent, *, mode: str, scene_description: str
    ) -> str:
        if not self._enabled():
            return "换装工坊当前处于停用状态。"
        try:
            ok, fpath, note = await self._exec_photo(event, mode=mode, intent=scene_description)
            if not ok:
                return note
            await event.send(MessageChain([MsgImage.fromFileSystem(fpath)]))
            return f"{note}图片已发送给用户。"
        except Exception as exc:
            return f"拍摄失败：{exc}"

    @filter.llm_tool(name="wardrobe_selfie")
    async def tool_selfie(self, event: AstrMessageEvent, scene_description: str = "") -> str:
        """依据角色当前人设参考图与今日穿搭拼图板拍摄并发送一张自拍照片。

        Args:
            scene_description(string): 画面场景、动作、神情与光线说明。
        """
        return await self._tool_shoot_and_send(event, mode="selfie", scene_description=scene_description)

    @filter.llm_tool(name="wardrobe_leg_photo")
    async def tool_leg_photo(self, event: AstrMessageEvent, scene_description: str = "") -> str:
        """依据角色当前下装、袜类与鞋履穿搭拍摄并发送一张腿部细节写真。

        Args:
            scene_description(string): 姿态、构图视角、环境背景与光线说明。
        """
        return await self._tool_shoot_and_send(event, mode="leg_photo", scene_description=scene_description)

    @filter.llm_tool(name="wardrobe_take_photo")
    async def tool_take_photo(self, event: AstrMessageEvent, scene_description: str = "") -> str:
        """拍摄并发送日常摄影照片，可纯拍景物，或让角色穿着当前穿搭入镜与引用目标图合影。

        Args:
            scene_description(string): 拍摄主体、场景位置、构图方式与光线风格说明。
        """
        return await self._tool_shoot_and_send(event, mode="take_photo", scene_description=scene_description)

    @filter.llm_tool(name="wardrobe_try_image")
    async def tool_try_image(self, event: AstrMessageEvent, scene_description: str = "") -> str:
        """依据对话中附带或引用的整套服装图片为角色试穿拍照，并在后台自动拆解散件存入衣橱。

        Args:
            scene_description(string): 试穿拍照的姿态、光线或画面补充说明。
        """
        if not self._enabled():
            return "换装工坊当前处于停用状态。"
        try:
            ok, fpath, note = await self._exec_try_image(event, scene_description)
            if not ok:
                return note
            if fpath:
                await event.send(MessageChain([MsgImage.fromFileSystem(fpath)]))
            return f"{note}试穿照片已发送给用户。"
        except Exception as exc:
            return f"来图试穿失败：{exc}"

    @filter.llm_tool(name="wardrobe_group_photo")
    async def tool_group_photo(self, event: AstrMessageEvent, scene_description: str = "") -> str:
        """保持角色人设与今日穿搭，与对话附带或引用的目标图片对象拍摄同框合影并发送。

        Args:
            scene_description(string): 合影互动姿态、背景环境与氛围描述。
        """
        return await self._tool_shoot_and_send(
            event, mode="photo_with_target", scene_description=scene_description
        )
