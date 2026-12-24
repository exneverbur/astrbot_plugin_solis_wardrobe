"""AstrBot plugin entry point for SOLIS Wardrobe & Photography Extension."""

from __future__ import annotations

import asyncio
import base64
import datetime
import os
from pathlib import Path
from typing import Any, Awaitable

import aiohttp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.event.filter import EventMessageType
from astrbot.api.message_components import Image as MsgImage
from astrbot.api.message_components import Plain
from astrbot.api.star import Context, Star, StarTools

from .core.card_styles import load_external_card_styles
from .core.constants import PHOTO_MODES, is_changeable_location
from .core.media import MediaStore
from .core.solis_bridge import SolisBridge
from .core.storage import WardrobeStorage
from .core.wardrobe_service import WardrobeService
from .web.api import register_wardrobe_web_apis
from .web.auth import WardrobeAuth

PLUGIN_NAME = "astrbot_plugin_solis_wardrobe"


def _resolve_data_dir() -> Path:
    """Resolve AstrBot's official plugin data directory (data/plugin_data/astrbot_plugin_solis_wardrobe)."""
    try:
        return Path(StarTools.get_data_dir(PLUGIN_NAME))
    except Exception:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        return Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME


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
        self.data_dir = _resolve_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        styles_dir = self.data_dir / "card_styles"
        styles_dir.mkdir(parents=True, exist_ok=True)
        load_external_card_styles(styles_dir, logger=self.logger)

        self.storage = WardrobeStorage(self.data_dir / "wardrobe.db")
        self.media = MediaStore(self.data_dir / "media")
        runtime_cfg = (self.storage.get_settings().get("runtime") or {})
        max_conc = int(runtime_cfg.get("max_concurrency") or self.config.get("max_concurrency", 2) or 2)
        self.service = WardrobeService(self.storage, self.media, max_concurrency=max_conc)
        self.service.astrbot_vision_callback = self._invoke_astrbot_vision
        self.auth = WardrobeAuth(self.storage, str(self.config.get("web_password") or ""))
        self.solis_bridge = SolisBridge(self.service, logger=self.logger)

        self._web_controller: Any = None
        self._daily_task: asyncio.Task[None] | None = None
        self._last_auto_daily_date = ""
        self._dynamic_custom_tool_names: set[str] = set()

        if bool(self.config.get("web_enabled", True)):
            try:
                register_wardrobe_web_apis(self)
            except Exception as exc:
                self.logger.warning(f"[{PLUGIN_NAME}] Web 接口注册失败：{exc}")

    async def initialize(self) -> None:
        self.solis_bridge.start_watcher()
        self.sync_custom_llm_tools()
        self._daily_task = asyncio.create_task(self._standalone_daily_loop())
        self.logger.info(f"[{PLUGIN_NAME}] 换装与影像工坊初始化完成。")

    async def terminate(self) -> None:
        self._remove_custom_llm_tools()
        if self._daily_task is not None and not self._daily_task.done():
            self._daily_task.cancel()
        self._daily_task = None
        self.solis_bridge.stop()
        self.storage.close()

    def _remove_custom_llm_tools(self) -> None:
        pm = getattr(self.context, "provider_manager", None)
        llm_tools = getattr(pm, "llm_tools", None) if pm is not None else None
        remove_fn = getattr(llm_tools, "remove_func", None) if llm_tools is not None else None
        if not callable(remove_fn):
            self._dynamic_custom_tool_names.clear()
            return
        for name in list(self._dynamic_custom_tool_names):
            try:
                remove_fn(name)
            except Exception:
                pass
        self._dynamic_custom_tool_names.clear()

    def sync_custom_llm_tools(self) -> None:
        """Dynamically register/update/remove AstrBot LLM tools for user-defined custom photo presets."""
        add_tools = getattr(self.context, "add_llm_tools", None)
        if not callable(add_tools):
            return
        try:
            from astrbot.core.agent.tool import FunctionTool
        except Exception:
            return
        presets = self.service.get_photo_presets()
        desired: dict[str, dict[str, Any]] = {}
        for mode_key, cfg in presets.items():
            if not isinstance(cfg, dict):
                continue
            if cfg.get("builtin", False) or mode_key in PHOTO_MODES:
                continue
            if not cfg.get("enabled", True):
                continue
            tool_name = f"wardrobe_custom_{mode_key}"
            desired[tool_name] = {"mode_key": mode_key, "cfg": cfg}

        pm = getattr(self.context, "provider_manager", None)
        llm_tools = getattr(pm, "llm_tools", None) if pm is not None else None
        remove_fn = getattr(llm_tools, "remove_func", None) if llm_tools is not None else None
        if callable(remove_fn):
            for stale_name in list(self._dynamic_custom_tool_names - set(desired.keys())):
                try:
                    remove_fn(stale_name)
                except Exception:
                    pass
                self._dynamic_custom_tool_names.discard(stale_name)

        new_tools: list[Any] = []
        plugin_ref = self
        mod_path = self.__class__.__module__
        for tool_name, info in desired.items():
            mode_key = info["mode_key"]
            cfg = info["cfg"]
            label = str(cfg.get("label") or mode_key).strip()
            action_desc = str(cfg.get("action_description") or "").strip()
            desc = (
                f"拍摄并发送「{label}」主题照片（保持角色人设参考图与今日穿搭）。"
                + (f"适用时机：{action_desc}" if action_desc else "")
            )

            async def _make_handler(
                event: AstrMessageEvent,
                scene_description: str = "",
                _mode: str = mode_key,
            ) -> str:
                return await plugin_ref._tool_shoot_and_send(
                    event, mode=_mode, scene_description=scene_description
                )

            _make_handler.__name__ = tool_name
            _make_handler.__module__ = mod_path
            tool_obj = FunctionTool(
                name=tool_name,
                description=desc,
                parameters={
                    "type": "object",
                    "properties": {
                        "scene_description": {
                            "type": "string",
                            "description": "画面场景、动作姿态、神情与光线氛围说明。",
                        }
                    },
                    "required": [],
                },
                handler=_make_handler,
                handler_module_path=mod_path,
            )
            new_tools.append(tool_obj)

        if new_tools:
            try:
                add_tools(*new_tools)
                self._dynamic_custom_tool_names = set(desired.keys())
            except Exception as exc:
                self.logger.warning(f"[{PLUGIN_NAME}] 动态注册自定义摄影 LLM 工具失败：{exc}")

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

    async def _read_astrbot_persona_prompt(self, event: AstrMessageEvent) -> str:
        """Read the active AstrBot persona system prompt for this session (or default config persona)."""
        umo = self._session_id(event)
        pm = getattr(self.context, "persona_manager", None)
        if pm is None:
            return ""
        # 1. Try conversation-level persona override first
        try:
            cm = getattr(self.context, "conversation_manager", None)
            if cm is not None and callable(getattr(cm, "get_curr_conversation_id", None)):
                cid = await cm.get_curr_conversation_id(umo)
                if cid and callable(getattr(cm, "get_conversation", None)):
                    conv = await cm.get_conversation(umo, cid)
                    pid = str(getattr(conv, "persona_id", "") or "").strip() if conv else ""
                    if pid and pid != "[%NONE]":
                        if callable(getattr(pm, "get_persona_v3_by_id", None)):
                            p = pm.get_persona_v3_by_id(pid)
                            text = str((p.get("prompt") if isinstance(p, dict) else getattr(p, "prompt", "")) or "").strip() if p else ""
                            if text:
                                return text
        except Exception:
            pass
        # 2. Fall back to AstrBot config default persona for this umo
        try:
            getter = getattr(pm, "get_default_persona_v3", None)
            if callable(getter):
                p = await getter(umo)
                text = str((p.get("prompt") if isinstance(p, dict) else getattr(p, "prompt", "")) or "").strip() if p else ""
                if text:
                    return text
        except Exception:
            pass
        # 3. Legacy fallback
        try:
            p = getattr(pm, "selected_default_persona", None)
            if p:
                return str((p.get("prompt") if isinstance(p, dict) else getattr(p, "prompt", "")) or "").strip()
        except Exception:
            pass
        return ""

    async def _generate_standalone_llm_reply(
        self,
        event: AstrMessageEvent,
        *,
        action_desc: str,
        fallback_note: str,
        image_path: str = "",
        starting: bool = False,
    ) -> str:
        """Generate a natural in-character reply using AstrBot's configured LLM & persona when standalone."""
        umo = self._session_id(event)
        sr_cfg = self.storage.get_settings().get("standalone_reply") or {}
        pref_pid = str(sr_cfg.get("provider_id") or "").strip()

        provider = None
        if pref_pid and callable(getattr(self.context, "get_provider_by_id", None)):
            provider = self.context.get_provider_by_id(pref_pid)
        if provider is None:
            async_getter = getattr(self.context, "get_using_provider_async", None)
            if callable(async_getter):
                try:
                    provider = await async_getter(umo)
                except Exception:
                    provider = None
        if provider is None and callable(getattr(self.context, "get_using_provider", None)):
            try:
                provider = self.context.get_using_provider(umo)
            except Exception:
                provider = None
        if provider is None:
            return fallback_note

        text_chat = getattr(provider, "text_chat", None)
        if not callable(text_chat):
            return fallback_note

        persona_prompt = await self._read_astrbot_persona_prompt(event)
        user_msg = str(getattr(event, "message_str", "") or "").strip()
        prompt = f"对方刚才对你发了指令/消息：{user_msg or action_desc}\n"
        if starting:
            prompt += (
                f"你正准备{action_desc}，还没有拍完。用你平时的口吻，像聊天一样回应一句，让对方知道你这就去拍。"
                "只输出一句简短的话，不要说照片已经拍好或发出，不要复述指令、描述系统流程或承诺具体时间。"
            )
        else:
            prompt += (
                f"系统已替你完成以下动作：{action_desc}\n"
                "请完全代入你的人设与日常说话口吻，自然简短地回应对方一句（1~2 句即可，像随手发照片或刚换好衣服时说的话，不要机械播报系统状态）。"
            )
        kwargs: dict[str, Any] = {"prompt": prompt}
        if persona_prompt:
            kwargs["system_prompt"] = persona_prompt
        try:
            if image_path:
                try:
                    resp = await text_chat(**kwargs, image_urls=[image_path])
                except Exception:
                    resp = await text_chat(**kwargs)
            else:
                resp = await text_chat(**kwargs)
            reply = str(getattr(resp, "completion_text", "") or "").strip()
            return reply or fallback_note
        except Exception as exc:
            self.logger.warning(f"[{PLUGIN_NAME}] 独立模式自然语言回复生成失败，回退默认提示：{exc}")
            return fallback_note

    async def _format_command_result(
        self,
        event: AstrMessageEvent,
        *,
        fpath: str = "",
        note: str = "",
        action_desc: str = "",
    ):
        """Format command reply honoring standalone_reply settings when SOLIS is not linked."""
        if not self.solis_bridge.is_linked:
            sr_cfg = self.storage.get_settings().get("standalone_reply") or {}
            reply_enabled = bool(sr_cfg.get("enabled", True))
            use_llm = bool(sr_cfg.get("use_llm", False))
            if not reply_enabled:
                if fpath:
                    return event.chain_result([MsgImage.fromFileSystem(fpath)])
                return None
            if use_llm:
                note = await self._generate_standalone_llm_reply(
                    event,
                    action_desc=action_desc or note,
                    fallback_note=note,
                    image_path=fpath,
                )
        if fpath:
            return event.chain_result([MsgImage.fromFileSystem(fpath), Plain(note)])
        return event.plain_result(note)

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

    async def _announce_photo_start(self, event: AstrMessageEvent, label: str) -> None:
        """Send immediately: command results are only yielded after the image is ready."""
        if self.solis_bridge.is_linked:
            return
        cfg = self.storage.get_settings().get("standalone_reply") or {}
        if not cfg.get("enabled", True):
            return
        note = "好呀，等我一下，我这就拍～"
        if cfg.get("use_llm", False):
            try:
                note = await asyncio.wait_for(
                    self._generate_standalone_llm_reply(
                        event, action_desc=f"拍摄「{label}」", fallback_note=note, starting=True,
                    ), timeout=5,
                )
            except Exception as exc:
                self.logger.warning(f"[{PLUGIN_NAME}] 开拍回复不可用，改用简短提示：{exc}")
        try:
            await asyncio.wait_for(event.send(MessageChain([Plain(note)])), timeout=5)
        except Exception as exc:
            self.logger.warning(f"[{PLUGIN_NAME}] 开拍提示发送失败，继续拍摄：{exc}")

    async def _shoot_with_notice(
        self, event: AstrMessageEvent, label: str, shoot: Awaitable[dict[str, Any]],
    ) -> dict[str, Any]:
        """Start generation immediately; a late announcement must never follow the photo."""
        if not label:
            return await shoot
        notice = asyncio.create_task(self._announce_photo_start(event, label))
        try:
            return await shoot
        finally:
            if not notice.done():
                notice.cancel()
            await asyncio.gather(notice, return_exceptions=True)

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
        preset = self.service.get_photo_presets().get(mode)
        mode_label = (preset or PHOTO_MODES.get(mode) or {}).get("label", "拍照")
        shoot = self.service.generate_photo(
            mode=mode,
            intent=intent,
            session_id=sid,
            scope_key="default",
            location_text=str(ctx_info.get("location_text") or ""),
            target_image_bytes=target_bytes,
        )
        label = mode_label if preset and preset.get("enabled", True) else ""
        rec = await self._shoot_with_notice(event, label, shoot)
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
        shoot = self.service.quick_try_image_and_decompose(
            img_bytes,
            scope_key="default",
            session_id=sid,
            location_text=place,
            intent=intent,
        )
        res = await self._shoot_with_notice(event, "试穿照", shoot)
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
                res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"拍了一张自拍并发送给对方。{note}")
                if res is not None:
                    yield res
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
                res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"拍了一张鞋袜腿部视角照片并发送给对方。{note}")
                if res is not None:
                    yield res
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
                res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"拍了一张全身穿搭照并发送给对方。{note}")
                if res is not None:
                    yield res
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
                res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"拍了一张合影并发送给对方。{note}")
                if res is not None:
                    yield res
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
                    res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"按对方发来的参考图试穿并拍了照片。{note}")
                    if res is not None:
                        yield res
                else:
                    yield event.plain_result(note)
                return
            ok, note = await self._exec_wear(event, target)
            if ok:
                res = await self._format_command_result(event, note=note, action_desc=note)
                if res is not None:
                    yield res
            else:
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
                res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"按对方发来的图片换上并拍了试穿照。{note}")
                if res is not None:
                    yield res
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
                        res = await self._format_command_result(event, fpath=fpath, note=note, action_desc=f"完成了「{label or preset_key}」拍摄并发送给对方。{note}")
                        if res is not None:
                            yield res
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
