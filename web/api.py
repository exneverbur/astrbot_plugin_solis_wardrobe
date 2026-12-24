"""REST JSON & streaming endpoints for the Wardrobe Editorial WebUI."""

from __future__ import annotations

import asyncio
import base64
import datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from astrbot.api.web import error_response, json_response, request, stream_response

from ..core.collage import (
    delete_rembg_model,
    get_all_rembg_statuses,
    get_rembg_status,
    keyout_portrait_remote_async,
    prepare_rembg_model_async,
)
from ..core.constants import (
    CARD_STYLES,
    CLIMATE_BANDS,
    DEFAULT_SAFETY_ANCHOR_TEMPLATE,
    DEFAULT_SAFETY_REPLACEMENTS,
    GARMENT_COLOR_FAMILIES,
    GARMENT_SLOTS,
    IMAGE_ASPECTS,
    IMAGE_QUALITIES,
    IMAGE_RESOLUTIONS,
    MAX_AUTHOR_NAME_LEN,
    PHOTO_MODES,
    POSTER_STYLES,
    PROFILE_ART_STYLES,
    PROFILE_ART_STYLE_DEFAULTS,
    PROFILE_GENDERS,
    REF_MODES,
    SCENE_TYPES,
    SEASONS,
    sanitize_author_name,
    validate_outfit_slots,
)
from ..core.collage import check_cjk_font_status
from ..core.card_styles import list_card_styles
from ..core.cards import (
    import_card_bytes,
    inspect_card_bytes,
    render_card_preview_layers,
    render_garment_card_bytes,
    render_outfit_card_bytes,
)
from ..core.media import decode_data_url
from ..core.packs import (
    export_wardrobe_pack_bytes,
    import_wardrobe_pack_bytes,
    install_starter_wardrobe,
)
from ..providers.image_provider import ProviderConfig, RelayImageProvider, sanitize_provider_view

if TYPE_CHECKING:
    from ..main import SolisWardrobePlugin

PLUGIN_NAME = "astrbot_plugin_solis_wardrobe"


def _sanitized_settings(raw: dict[str, Any]) -> dict[str, Any]:
    out = dict(raw or {})
    providers = dict(out.get("providers") or {})
    for key in ("photo", "extract", "vision"):
        if key in providers and isinstance(providers[key], dict):
            providers[key] = sanitize_provider_view(providers[key])
    if isinstance(providers.get("photo_pool"), list):
        providers["photo_pool"] = [
            sanitize_provider_view(item) if isinstance(item, dict) else item
            for item in providers["photo_pool"]
        ]
    out["providers"] = providers
    cut = out.get("portrait_cutout")
    if isinstance(cut, dict):
        c_copy = dict(cut)
        raw_ck = str(c_copy.pop("remote_api_key", "") or "")
        c_copy["remote_api_key_configured"] = bool(raw_ck)
        c_copy["remote_api_key_masked"] = (
            f"••••{raw_ck[-4:]}" if len(raw_ck) >= 4 else ("••••" if raw_ck else "")
        )
        out["portrait_cutout"] = c_copy
    return out


class WardrobeWebController:
    """Handlers registered onto AstrBot Plugin Page Web API."""

    def __init__(self, plugin: "SolisWardrobePlugin") -> None:
        self.plugin = plugin

    def _astrbot_providers(self) -> list[dict[str, str]]:
        """Enumerate AstrBot configured chat/multimodal providers for WebUI dropdown."""
        ctx = getattr(self.plugin, "context", None)
        if ctx is None:
            return []
        raw_list: list[Any] = []
        getter = getattr(ctx, "get_all_providers", None)
        if callable(getter):
            try:
                raw_list = list(getter() or [])
            except Exception:
                raw_list = []
        if not raw_list:
            pm = getattr(ctx, "provider_manager", None)
            raw_list = list(getattr(pm, "provider_insts", None) or [])

        items: list[dict[str, str]] = []
        seen: set[str] = set()
        for p in raw_list:
            pid = ""
            model = ""
            try:
                meta = p.meta() if callable(getattr(p, "meta", None)) else None
                pid = str(getattr(meta, "id", "") or "").strip()
                model = str(getattr(meta, "model", "") or "").strip()
            except Exception:
                pass
            cfg = getattr(p, "provider_config", None)
            if isinstance(cfg, dict):
                pid = pid or str(cfg.get("id") or "").strip()
                model = model or str(cfg.get("model") or "").strip()
            pid = pid or str(getattr(p, "provider_id", "") or "").strip()
            model = model or str(getattr(p, "model_name", "") or "").strip()
            if not pid or pid in seen:
                continue
            seen.add(pid)
            label = f"{pid}（{model}）" if model and model not in pid else pid
            items.append({"id": pid, "model": model, "label": label})
        return items

    def _guard(self, payload: dict[str, Any] | None = None) -> Any:
        token = request.query.get("token", "") or ""
        if not token and isinstance(payload, dict):
            token = str(payload.get("token", "") or "")
        if not token:
            headers = getattr(request, "headers", None) or {}
            auth_hdr = str(headers.get("Authorization") or headers.get("authorization") or "").strip()
            if auth_hdr.lower().startswith("bearer "):
                token = auth_hdr[7:].strip()
            elif headers.get("X-SW-Token"):
                token = str(headers.get("X-SW-Token") or "").strip()
        if self.plugin.auth.check(token):
            return None
        return error_response("请先完成访问验证。", status_code=401)

    # ---------------- Auth ----------------

    async def api_auth_status(self):
        return json_response(
            {
                "ok": True,
                "password_required": self.plugin.auth.has_password(),
                "locked_seconds": self.plugin.auth.locked(),
                "solis_linked": self.plugin.solis_bridge.is_linked,
            }
        )

    async def api_auth_login(self):
        payload = await request.json(default={}) or {}
        wait = self.plugin.auth.locked()
        if wait > 0:
            return error_response(f"验证尝试次数过多，请于 {wait} 秒后重试。", status_code=429)
        if not self.plugin.auth.has_password():
            return json_response({"ok": True, "token": "", "password_required": False})
        if not self.plugin.auth.verify(str(payload.get("password", ""))):
            self.plugin.auth.note_failure()
            return error_response("访问密码校验失败。", status_code=401)
        return json_response(
            {"ok": True, "token": self.plugin.auth.issue_token(), "password_required": True}
        )

    async def api_auth_logout(self):
        payload = await request.json(default={}) or {}
        self.plugin.auth.revoke(str(payload.get("token", "") or ""))
        return json_response({"ok": True})

    async def api_auth_password(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        new_pw = str(payload.get("new_password", "") or "")
        if self.plugin.auth.has_password() and not self.plugin.auth.verify(
            str(payload.get("old_password", ""))
        ):
            return error_response("原密码校验未通过。", status_code=403)
        self.plugin.auth.set_password(new_pw)
        return json_response({"ok": True, "password_required": self.plugin.auth.has_password()})

    # ---------------- Bootstrap & Meta ----------------

    async def api_bootstrap(self):
        guard = self._guard()
        if guard is not None:
            return guard
        scope = str(request.query.get("scope") or "default").strip() or "default"
        svc = self.plugin.service
        svc.maybe_purge_expired_archives()
        active = svc.storage.get_active_outfit(scope)
        solis_ctx = await self.plugin.solis_bridge.read_solis_context(
            "" if scope == "default" else scope
        )
        return json_response(
            {
                "ok": True,
                "schema": {
                    "slots": svc.storage.get_slot_defs(),
                    "scene_types": [{"key": k, "label": v} for k, v in SCENE_TYPES],
                    "seasons": [{"key": k, "label": v} for k, v in SEASONS],
                    "climate_bands": list(CLIMATE_BANDS),
                    "color_families": list(GARMENT_COLOR_FAMILIES),
                    "image_aspects": list(IMAGE_ASPECTS),
                    "image_resolutions": list(IMAGE_RESOLUTIONS),
                    "image_qualities": list(IMAGE_QUALITIES),
                    "profile_art_styles": list(PROFILE_ART_STYLES),
                    "profile_art_style_defaults": {k: dict(v) for k, v in PROFILE_ART_STYLE_DEFAULTS.items()},
                    "profile_genders": list(PROFILE_GENDERS),
                    "poster_styles": list(POSTER_STYLES),
                    "card_styles": [
                        {
                            "key": s["id"],
                            "label": s["name"],
                            "target": s["target"],
                            "description": s["description"],
                            "author": s["author"],
                            "builtin": s["builtin"],
                        }
                        for s in list_card_styles()
                    ] or list(CARD_STYLES),
                    "max_author_len": MAX_AUTHOR_NAME_LEN,
                    "font_status": check_cjk_font_status(),
                    "rembg_status": get_rembg_status(
                        str(((svc.storage.get_settings().get("portrait_cutout") or {}).get("rembg_model")) or "birefnet-general-lite"),
                        models_dir=svc.models_dir,
                    ),
                    "rembg_statuses": get_all_rembg_statuses(models_dir=svc.models_dir),
                    "safety_defaults": {
                        "anchor_template": DEFAULT_SAFETY_ANCHOR_TEMPLATE,
                        "replacements": [dict(x) for x in DEFAULT_SAFETY_REPLACEMENTS],
                    },
                    "ref_modes": [{"key": k, "label": v} for k, v in REF_MODES],
                    "photo_modes": {
                        k: {
                            "label": v["label"],
                            "aspect_ratio": v["aspect_ratio"],
                            "resolution": v.get("resolution", ""),
                            "quality": v.get("quality", ""),
                            "enabled": bool(v.get("enabled", True)),
                            "builtin": bool(v.get("builtin", False)),
                        }
                        for k, v in svc.get_photo_presets().items()
                    },
                },
                "stats": svc.storage.stats(),
                "profile": svc.storage.get_profile(scope),
                "profiles": svc.storage.list_profiles(),
                "active_profile_scope": svc.storage.get_active_profile_scope(),
                "active_outfit": active,
                "solis": solis_ctx,
                "astrbot_providers": self._astrbot_providers(),
                "settings": _sanitized_settings(svc.storage.get_settings()),
            }
        )

    # ---------------- Media ----------------

    async def api_media_upload(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        category = str(payload.get("category") or "original").strip().lower()
        data_url = str(payload.get("data") or "")
        try:
            mid = self.plugin.service.media.save_data_url(category, data_url)
            return json_response({"ok": True, "media_id": mid})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_media_file(self):
        guard = self._guard()
        if guard is not None:
            return guard
        mid = str(request.query.get("id") or "").strip()
        thumb_raw = request.query.get("thumb", "0")
        try:
            thumb_px = max(0, min(1600, int(thumb_raw or 0)))
        except (TypeError, ValueError):
            thumb_px = 0
        try:
            data_url = await asyncio.to_thread(
                self.plugin.service.media.read_data_url, mid, thumb_px=thumb_px
            )
            return json_response({"ok": True, "media_id": mid, "data_url": data_url})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_media_cleanup(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        refs = self.plugin.service.storage.referenced_media_ids()
        res = self.plugin.service.media.cleanup_orphans(refs)
        return json_response({"ok": True, **res})

    async def api_media_assets(self):
        guard = self._guard()
        if guard is not None:
            return guard
        cat = str(request.query.get("category") or "").strip().lower()
        try:
            limit = int(request.query.get("limit") or 60)
        except (TypeError, ValueError):
            limit = 60
        cats = (cat,) if cat in ("refs", "photos", "tryon", "original") else ("refs", "photos", "tryon", "original")
        items = self.plugin.service.media.list_assets(categories=cats, limit=limit)
        return json_response({"ok": True, "items": items})

    # ---------------- Collectible Cards ----------------

    async def api_cards_styles(self):
        guard = self._guard()
        if guard is not None:
            return guard
        kind = str(request.query.get("kind") or "").strip().lower()
        items = [
            {
                "key": s["id"],
                "label": s["name"],
                "target": s["target"],
                "description": s["description"],
                "author": s["author"],
                "builtin": s["builtin"],
            }
            for s in list_card_styles(kind)
        ]
        return json_response({"ok": True, "styles": items or list(CARD_STYLES)})

    async def api_cards_layers(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            svc = self.plugin.service
            kind = str(payload.get("kind") or "garment").strip().lower()
            target_id = str(payload.get("id") or "").strip()
            style = str(payload.get("style") or "style_1").strip()
            visual_mode = str(payload.get("visual_mode") or "tryon").strip()
            title_override = str(payload.get("title") or "").strip()[:36]
            subtitle_override = str(payload.get("subtitle") or "").strip()[:48]
            show_author = bool(payload.get("show_author", True))
            show_model = bool(payload.get("show_model", True))
            author_name = sanitize_author_name(payload.get("author_name"))
            model_name = sanitize_author_name(payload.get("model_name"))
            try:
                feather_px = max(0.0, min(48.0, float(payload.get("feather") or 0.0)))
            except (TypeError, ValueError):
                feather_px = 0.0
            slot_defs = svc.storage.get_slot_defs()
            if kind == "outfit":
                target_obj = svc.storage.get_outfit(target_id)
                if target_obj is None:
                    raise ValueError("未找到指定套装。")
            else:
                target_obj = svc.storage.get_garment(target_id)
                if target_obj is None:
                    raise ValueError("未找到指定单品。")
            eff_author = author_name or str(target_obj.get("author_name") or "")
            layers = await asyncio.to_thread(
                render_card_preview_layers,
                kind=kind,
                target_obj=target_obj,
                media=svc.media,
                style=style,
                visual_mode=visual_mode,
                title_override=title_override,
                subtitle_override=subtitle_override,
                author_name=eff_author,
                show_author=show_author,
                model_name=model_name,
                show_model=show_model,
                feather_px=feather_px,
                slot_defs=slot_defs,
            )
            return json_response({"ok": True, **layers})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_cards_render(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            svc = self.plugin.service
            kind = str(payload.get("kind") or "garment").strip().lower()
            target_id = str(payload.get("id") or "").strip()
            style = str(payload.get("style") or "style_1").strip()
            visual_mode = str(payload.get("visual_mode") or "tryon").strip()
            title_override = str(payload.get("title") or "").strip()[:36]
            subtitle_override = str(payload.get("subtitle") or "").strip()[:48]
            show_author = bool(payload.get("show_author", True))
            show_model = bool(payload.get("show_model", True))
            author_name = sanitize_author_name(payload.get("author_name"))
            model_name = sanitize_author_name(payload.get("model_name"))
            try:
                crop_zoom = max(0.75, min(3.2, float(payload.get("crop_zoom") or 1.0)))
            except (TypeError, ValueError):
                crop_zoom = 1.0
            try:
                crop_x = max(-1.0, min(1.0, float(payload.get("crop_x") or 0.0)))
            except (TypeError, ValueError):
                crop_x = 0.0
            try:
                crop_y = max(-1.0, min(1.0, float(payload.get("crop_y") or 0.0)))
            except (TypeError, ValueError):
                crop_y = 0.0
            try:
                feather_px = max(0.0, min(48.0, float(payload.get("feather") or 0.0)))
            except (TypeError, ValueError):
                feather_px = 0.0
            slot_defs = svc.storage.get_slot_defs()

            if show_author and author_name:
                cur_card_cfg = dict((svc.storage.get_settings().get("card") or {}))
                if cur_card_cfg.get("author_name") != author_name:
                    svc.storage.save_settings({"card": {"author_name": author_name}})

            if kind == "outfit":
                outfit = svc.storage.get_outfit(target_id)
                if outfit is None:
                    raise ValueError("未找到指定套装。")
                eff_author = author_name or str(outfit.get("author_name") or "")
                png_bytes = await asyncio.to_thread(
                    render_outfit_card_bytes,
                    outfit,
                    svc.media,
                    style=style,
                    visual_mode=visual_mode,
                    title_override=title_override,
                    subtitle_override=subtitle_override,
                    author_name=eff_author,
                    show_author=show_author,
                    model_name=model_name,
                    show_model=show_model,
                    crop_zoom=crop_zoom,
                    crop_x=crop_x,
                    crop_y=crop_y,
                    feather_px=feather_px,
                    slot_defs=slot_defs,
                )
                fname = f"outfit_card_{title_override or outfit['name']}.png"
            else:
                garment = svc.storage.get_garment(target_id)
                if garment is None:
                    raise ValueError("未找到指定单品。")
                eff_author = author_name or str(garment.get("author_name") or "")
                png_bytes = await asyncio.to_thread(
                    render_garment_card_bytes,
                    garment,
                    svc.media,
                    style=style,
                    title_override=title_override,
                    subtitle_override=subtitle_override,
                    author_name=eff_author,
                    show_author=show_author,
                    crop_zoom=crop_zoom,
                    crop_x=crop_x,
                    crop_y=crop_y,
                    feather_px=feather_px,
                    slot_defs=slot_defs,
                )
                fname = f"garment_card_{title_override or garment['name']}.png"

            data_url = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
            return json_response({"ok": True, "data_url": data_url, "filename": fname})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_cards_inspect(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            raw = decode_data_url(str(payload.get("data") or ""))
            preview = await asyncio.to_thread(inspect_card_bytes, raw)
            return json_response({"ok": True, "preview": preview})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_cards_import(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            raw = decode_data_url(str(payload.get("data") or ""))
            res = await asyncio.to_thread(import_card_bytes, raw, self.plugin.service.storage, self.plugin.service.media)
            return json_response({"ok": True, **res})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    # ---------------- Profile ----------------

    async def api_profile_get(self):
        guard = self._guard()
        if guard is not None:
            return guard
        scope = str(request.query.get("scope") or "default").strip() or "default"
        st = self.plugin.service.storage
        return json_response(
            {
                "ok": True,
                "profile": st.get_profile(scope),
                "profiles": st.list_profiles(),
                "active_profile_scope": st.get_active_profile_scope(),
            }
        )

    async def api_profile_list(self):
        guard = self._guard()
        if guard is not None:
            return guard
        st = self.plugin.service.storage
        return json_response(
            {
                "ok": True,
                "profiles": st.list_profiles(),
                "active_profile_scope": st.get_active_profile_scope(),
            }
        )

    async def api_profile_save(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        st = self.plugin.service.storage
        # Text edits in an older tab must not roll back a newly confirmed pair.
        if payload.get("preserve_saved_refs") is True:
            scope = str(payload.get("scope_key") or "default").strip()
            current = st.get_profile(scope, resolve_active=False)
            if current.get("scope_key") == scope:
                payload = {**payload, "ref_media_ids": current["ref_media_ids"],
                           "primary_ref_media_id": current["primary_ref_media_id"]}
        saved = st.save_profile(payload)
        if payload.get("activate"):
            st.set_active_profile_scope(saved["scope_key"])
        return json_response(
            {
                "ok": True,
                "profile": saved,
                "profiles": st.list_profiles(),
                "active_profile_scope": st.get_active_profile_scope(),
            }
        )

    async def api_profile_switch(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        scope = str(payload.get("scope_key") or "default").strip() or "default"
        st = self.plugin.service.storage
        try:
            active_scope = st.set_active_profile_scope(scope)
            return json_response(
                {
                    "ok": True,
                    "active_profile_scope": active_scope,
                    "profile": st.get_profile(active_scope, resolve_active=False),
                    "profiles": st.list_profiles(),
                }
            )
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_profile_delete(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        scope = str(payload.get("scope_key") or "").strip()
        if not scope or scope == "default":
            return json_response({"ok": False, "error": "默认基础形象档案不可删除。"})
        st = self.plugin.service.storage
        ok = st.delete_profile(scope)
        active_scope = st.get_active_profile_scope()
        return json_response(
            {
                "ok": ok,
                "active_profile_scope": active_scope,
                "profile": st.get_profile(active_scope, resolve_active=False),
                "profiles": st.list_profiles(),
            }
        )

    async def api_profile_infer(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        mids = list(payload.get("ref_media_ids") or [])
        try:
            text = await self.plugin.service.infer_profile_appearance(mids)
            return json_response({"ok": True, "appearance_text": text})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_profile_import_solis(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            info = await self.plugin.service.import_solis_persona(
                session_id=str(payload.get("session_id") or "")
            )
            return json_response({"ok": True, **info})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_profile_generate_ref(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            ref_images: list[tuple[bytes, str]] = []
            for raw_item in list(payload.get("reference_images") or [])[:3]:
                if isinstance(raw_item, dict):
                    data_url = str(raw_item.get("data") or raw_item.get("data_url") or "").strip()
                    mime = str(raw_item.get("mime") or "").strip()
                else:
                    data_url = str(raw_item or "").strip()
                    mime = ""
                if not data_url:
                    continue
                if not mime and data_url.startswith("data:") and ";" in data_url:
                    mime = data_url[5 : data_url.index(";")].strip()
                ref_bytes = decode_data_url(data_url)
                if ref_bytes:
                    ref_images.append((ref_bytes, mime or "image/png"))
            res = await self.plugin.service.generate_profile_reference(
                scope_key=str(payload.get("scope_key") or "default"),
                art_style=str(payload.get("art_style") or ""),
                gender=str(payload.get("gender") or ""),
                appearance_text=str(payload.get("appearance_text") or ""),
                style_prompt=str(payload.get("style_prompt") or ""),
                negative_prompt=str(payload.get("negative_prompt") or ""),
                source_media_ids=list(payload.get("source_media_ids") or []),
                reference_images=ref_images,
                extra_note=str(payload.get("extra_note") or ""),
                set_as_primary=bool(payload.get("set_as_primary", False)),
                save_to_profile=bool(payload.get("save_to_profile", True)),
                include_headshot=payload.get("include_headshot") is True,
            )
            return json_response({"ok": True, **res})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_profile_apply_ref(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            svc = self.plugin.service
            req_scope = str(payload.get("scope_key") or "default").strip() or "default"
            profile = svc.storage.get_profile(req_scope, resolve_active=(req_scope == "default"))
            media_id = str(payload.get("media_id") or "").strip()
            replace_id = str(payload.get("replace_media_id") or "").strip()
            set_primary = bool(payload.get("set_as_primary", True))
            if not media_id or not svc.media.exists(media_id):
                raise ValueError("未找到要加入的四视图图片资源。")
            portrait = str(payload.get("headshot_media_id") or "").strip()
            if portrait and (not portrait.startswith("refs/") or not svc.media.exists(portrait) or portrait == media_id):
                raise ValueError("正面头肩图无效，请仅加入四视图。")
            if req_scope != "default" and profile.get("scope_key") != req_scope:
                return json_response({"ok": False, "error": "请先保存新角色档案，再收录参考图。"})
            refs = list(profile.get("ref_media_ids") or [])
            if replace_id and replace_id in refs:
                refs = [media_id if x == replace_id else x for x in refs]
            elif media_id not in refs:
                if len(refs) >= 3:
                    return json_response({"ok": False, "error": "人物参考图库已满 3 张，请选择需要替换的图片。"})
                refs.append(media_id)
            deduped: list[str] = []
            for x in refs:
                if x and x not in deduped:
                    deduped.append(x)
            primary = media_id if (set_primary or not profile.get("primary_ref_media_id")) else str(profile.get("primary_ref_media_id") or "")
            updated = svc.storage.save_profile(
                {
                    **profile,
                    "scope_key": profile.get("scope_key") or req_scope,
                    "ref_media_ids": deduped[:3],
                    "primary_ref_media_id": primary,
                }, pair=(media_id, portrait),
            )
            return json_response({"ok": True, "profile": updated})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    # ---------------- Garments ----------------

    async def api_garments_list(self):
        guard = self._guard()
        if guard is not None:
            return guard
        self.plugin.service.ensure_garment_colors()
        items = self.plugin.service.storage.list_garments(
            slot=str(request.query.get("slot") or ""),
            scene_type=str(request.query.get("scene_type") or ""),
            season=str(request.query.get("season") or ""),
            color_family=str(request.query.get("color_family") or ""),
            ownership_status=str(request.query.get("ownership_status") or ""),
            query=str(request.query.get("q") or ""),
        )
        return json_response({"ok": True, "items": items})

    async def api_garments_save(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            if not str(payload.get("media_id") or "").strip():
                raise ValueError("请提供单品图片。")
            saved = self.plugin.service.storage.save_garment(payload)
            saved = self.plugin.service.sample_and_fill_garment_color(saved)
            return json_response({"ok": True, "garment": saved})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_delete(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        ok = self.plugin.service.storage.delete_garment(str(payload.get("id") or ""))
        return json_response({"ok": ok})

    async def api_garments_batch_update(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            ids = [str(x) for x in list(payload.get("ids") or []) if str(x).strip()]
            if not ids:
                raise ValueError("请先选择至少一件单品。")
            scene_type = str(payload.get("scene_type") or "").strip() or None
            raw_seasons = payload.get("seasons")
            seasons = list(raw_seasons) if isinstance(raw_seasons, list) and raw_seasons else None
            temp_min = payload.get("temp_min")
            temp_max = payload.get("temp_max")
            updated = self.plugin.service.storage.batch_update_garments(
                ids,
                scene_type=scene_type,
                seasons=seasons,
                temp_min=float(temp_min) if temp_min is not None else None,
                temp_max=float(temp_max) if temp_max is not None else None,
            )
            return json_response({"ok": True, "updated": updated})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_batch_delete(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            ids = [str(x) for x in list(payload.get("ids") or []) if str(x).strip()]
            if not ids:
                raise ValueError("请先选择至少一件单品。")
            deleted = self.plugin.service.storage.batch_delete_garments(ids)
            return json_response({"ok": True, "deleted": deleted})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_extract(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            saved = await self.plugin.service.extract_garment_from_image(
                source_media_id=str(payload.get("source_media_id") or ""),
                slot=str(payload.get("slot") or "top"),
                name=str(payload.get("name") or ""),
                extra_note=str(payload.get("extra_note") or ""),
                scene_type=str(payload.get("scene_type") or "universal"),
            )
            return json_response({"ok": True, "garment": saved})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_generate(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            saved = await self.plugin.service.generate_garment_from_text(
                slot=str(payload.get("slot") or "top"),
                description=str(payload.get("description") or ""),
                name=str(payload.get("name") or ""),
                scene_type=str(payload.get("scene_type") or "universal"),
                seasons=list(payload.get("seasons") or []) or None,
                temp_min=payload.get("temp_min"),
                temp_max=payload.get("temp_max"),
            )
            return json_response({"ok": True, "garment": saved})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_decompose_outfit(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            svc = self.plugin.service
            src_mid = str(payload.get("source_media_id") or "").strip()
            data_url = str(payload.get("data") or "").strip()
            if src_mid and svc.media.exists(src_mid):
                raw = svc.media.read_bytes(src_mid)
            elif data_url:
                saved_mid = svc.media.save_data_url("original", data_url)
                raw = svc.media.read_bytes(saved_mid)
            else:
                raise ValueError("请先上传整套服装参考图片。")
            result = await svc.decompose_outfit_image(
                raw,
                scope_key=str(payload.get("scope") or "default"),
                auto_wear=bool(payload.get("auto_wear", False)),
                user_hint=str(payload.get("user_hint") or ""),
            )
            return json_response({"ok": True, **result})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_refine(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            updated = await self.plugin.service.refine_garment_from_source(
                str(payload.get("id") or "")
            )
            return json_response({"ok": True, "garment": updated})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_garments_generate_outfit(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            result = await self.plugin.service.generate_outfit_from_text(
                description=str(payload.get("description") or ""),
                scope_key=str(payload.get("scope") or "default"),
                auto_wear=bool(payload.get("auto_wear", False)),
            )
            return json_response({"ok": True, **result})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    # ---------------- Outfits ----------------

    async def api_outfits_list(self):
        guard = self._guard()
        if guard is not None:
            return guard
        scene = str(request.query.get("scene_type") or "")
        items = self.plugin.service.storage.list_outfits(scene_type=scene)
        return json_response({"ok": True, "items": items})

    async def api_outfits_preview_collage(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        slots = dict(payload.get("slots") or {})
        slot_order = list(payload.get("slot_order") or [])
        name = str(payload.get("name") or "搭配预览").strip()
        slot_defs = self.plugin.service.storage.get_slot_defs()
        ok, msg = validate_outfit_slots(slots, slot_defs=slot_defs)
        if not ok:
            return json_response({"ok": False, "valid": False, "error": msg})
        try:
            cid, fp = await self.plugin.service.build_collage_for_slots(name, slots, slot_order=slot_order)
            data_url = self.plugin.service.media.read_data_url(cid)
            return json_response(
                {
                    "ok": True,
                    "valid": True,
                    "collage_media_id": cid,
                    "collage_fingerprint": fp,
                    "data_url": data_url,
                }
            )
        except Exception as exc:
            return json_response({"ok": False, "valid": False, "error": str(exc)})

    async def api_outfits_save(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        slots = dict(payload.get("slots") or {})
        try:
            saved = await self.plugin.service.save_outfit_with_collage(payload, slots)
            return json_response({"ok": True, "outfit": saved})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_outfits_infer_meta(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        slots = dict(payload.get("slots") or {})
        slot_order = list(payload.get("slot_order") or []) or None
        name_hint = str(payload.get("name") or "").strip()
        try:
            meta = await self.plugin.service.infer_outfit_metadata(
                slots, slot_order=slot_order, name_hint=name_hint
            )
            return json_response({"ok": True, "meta": meta})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_tasks_status(self):
        guard = self._guard()
        if guard is not None:
            return guard
        svc = self.plugin.service
        items = svc.list_tasks(limit=12)
        running = sum(1 for it in items if it.get("status") == "running")
        payload: dict[str, Any] = {"ok": True, "running": running, "items": items, "denoise_samples": svc.denoise_samples}
        if any(it.get("kind") == "rembg_setup" for it in items):
            payload["rembg_statuses"] = get_all_rembg_statuses(models_dir=svc.models_dir)
        return json_response(payload)

    async def api_tasks_clear(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        removed = self.plugin.service.clear_finished_tasks()
        items = self.plugin.service.list_tasks(limit=12)
        running = sum(1 for it in items if it.get("status") == "running")
        return json_response({"ok": True, "removed": removed, "running": running, "items": items})

    async def api_outfits_ref_mode(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        oid = str(payload.get("id") or "")
        ref_mode = str(payload.get("ref_mode") or "both")
        if ref_mode not in ("collage", "tryon_first", "both"):
            return json_response({"ok": False, "error": "不支持的参考图策略。"})
        updated = self.plugin.service.storage.update_outfit_media(oid, ref_mode=ref_mode)
        if updated is None:
            return json_response({"ok": False, "error": "未找到对应穿搭。"})
        return json_response({"ok": True, "outfit": updated})

    async def api_outfits_poster_meta(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        oid = str(payload.get("id") or "").strip()
        cur = self.plugin.service.storage.get_outfit(oid)
        if cur is None:
            return json_response({"ok": False, "error": "未找到对应穿搭。"})
        merged = {**(cur.get("poster_meta") or {})}
        for key in ("theme_zh", "theme_en", "keywords", "poster_style", "accent_hex"):
            if key in payload:
                merged[key] = payload[key]
        clean = self.plugin.service.normalize_poster_meta(merged, cur)
        updated = self.plugin.service.storage.update_outfit_poster_meta(oid, clean)
        return json_response({"ok": True, "outfit": updated, "poster_meta": clean})

    async def api_outfits_delete(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        ok = self.plugin.service.storage.delete_outfit(str(payload.get("id") or ""))
        return json_response({"ok": ok})

    async def api_outfits_tryon(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            updated = await self.plugin.service.generate_tryon_for_outfit(
                str(payload.get("id") or ""),
                scope_key=str(payload.get("scope") or "default"),
                extra_note=str(payload.get("extra_note") or ""),
            )
            return json_response({"ok": True, "outfit": updated})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_portraits_recut(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            result = await self.plugin.service.recut_portrait(
                str(payload.get("photo_id") or "").strip(), allow_remote=payload.get("allow_remote") is True,
            )
            return json_response({"ok": True, **result})
        except MemoryError as exc:
            note = str(exc) if str(exc).startswith(("系统可用提交空间", "本机抠图进程")) else "内存不足，请释放内存后重试。"
            return json_response({"ok": False, "error": note})
        except ValueError as exc:
            return json_response({"ok": False, "error": str(exc)})
        except Exception:
            return json_response({"ok": False, "error": "重新抠图失败，请检查抠图引擎与原图。旧版未被覆盖。"})

    async def api_outfits_select_portrait(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            oid = str(payload.get("id") or payload.get("outfit_id") or "").strip()
            pid = str(payload.get("photo_id") or "").strip()
            updated = self.plugin.service.storage.select_outfit_portrait(oid, pid)
            if updated is None:
                return json_response({"ok": False, "error": "未找到对应的套装或历史立绘记录。"})
            return json_response({"ok": True, "outfit": updated})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_outfits_wear(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        try:
            active = await self.plugin.service.wear_outfit(
                str(payload.get("id") or ""),
                scope_key=str(payload.get("scope") or "default"),
            )
            return json_response(
                {
                    "ok": True,
                    "active_outfit": active,
                    "solis_synced_sessions": active.get("solis_synced_sessions", 0),
                }
            )
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    async def api_outfits_daily_generate(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        scope = str(payload.get("scope") or "default")
        solis_ctx = await self.plugin.solis_bridge.read_solis_context(
            "" if scope == "default" else scope
        )
        try:
            active = await self.plugin.service.generate_daily_outfit(
                scope_key=scope,
                intent=str(payload.get("intent") or ""),
                location_text=str(solis_ctx.get("location_text") or ""),
                weather_text=str(solis_ctx.get("weather_text") or ""),
                force_scene=str(payload.get("scene_type") or ""),
            )
            return json_response({"ok": True, "active_outfit": active})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    # ---------------- Photos & Test Shoot ----------------

    async def api_photos_list(self):
        guard = self._guard()
        if guard is not None:
            return guard
        self.plugin.service.maybe_purge_expired_archives()
        st_filter = str(request.query.get("status") or "active").strip().lower()
        oid_filter = str(request.query.get("outfit_id") or "")
        mode_filter = str(request.query.get("mode") or "")
        limit = int(request.query.get("limit") or 200)
        offset = int(request.query.get("offset") or 0)
        items = self.plugin.service.storage.list_photos(
            outfit_id=oid_filter,
            mode=mode_filter,
            status=st_filter,
            limit=limit,
            offset=offset,
        )
        total = self.plugin.service.storage.count_photos(
            outfit_id=oid_filter,
            mode=mode_filter,
            status=st_filter,
        )
        return json_response(
            {
                "ok": True,
                "items": items,
                "total": total,
                "limit": limit,
                "offset": offset,
                "counts": self.plugin.service.storage.photo_counts(),
            }
        )

    async def api_photos_delete(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        ok = self.plugin.service.storage.delete_photo(str(payload.get("id") or ""))
        return json_response(
            {"ok": ok, "counts": self.plugin.service.storage.photo_counts()}
        )

    async def api_photos_restore(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        ok = self.plugin.service.storage.restore_photo(str(payload.get("id") or ""))
        return json_response(
            {"ok": ok, "counts": self.plugin.service.storage.photo_counts()}
        )

    async def api_photos_purge(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        raw_ids = payload.get("ids")
        if raw_ids is None and payload.get("id"):
            raw_ids = [payload.get("id")]
        ids = [str(x) for x in raw_ids] if isinstance(raw_ids, list) else None
        status = str(payload.get("status") or "").strip().lower()
        res = self.plugin.service.manual_purge_photos(photo_ids=ids, status=status)
        return json_response(
            {"ok": True, **res, "counts": self.plugin.service.storage.photo_counts()}
        )

    async def api_photos_test_shoot(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        target_bytes = None
        target_mid = str(payload.get("target_media_id") or "").strip()
        if target_mid and self.plugin.service.media.exists(target_mid):
            target_bytes = self.plugin.service.media.read_bytes(target_mid)
        try:
            rec = await self.plugin.service.generate_photo(
                mode=str(payload.get("mode") or "selfie"),
                intent=str(payload.get("intent") or ""),
                session_id="web_studio",
                scope_key=str(payload.get("scope") or "default"),
                target_image_bytes=target_bytes,
            )
            data_url = self.plugin.service.media.read_data_url(rec["media_id"])
            return json_response({"ok": True, "photo": rec, "data_url": data_url})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    # ---------------- Packs ----------------

    async def api_packs_init_starter(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        res = await asyncio.to_thread(install_starter_wardrobe, self.plugin.service.storage, self.plugin.service.media)
        return json_response({"ok": True, **res})

    async def api_packs_export(self):
        guard = self._guard()
        if guard is not None:
            return guard
        raw_gids = str(request.query.get("garments") or "").strip()
        raw_oids = str(request.query.get("outfits") or "").strip()
        gids = [x for x in raw_gids.split(",") if x] if raw_gids else None
        oids = [x for x in raw_oids.split(",") if x] if raw_oids else None
        blob = await asyncio.to_thread(
            export_wardrobe_pack_bytes,
            self.plugin.service.storage,
            self.plugin.service.media,
            garment_ids=gids,
            outfit_ids=oids,
        )
        fname = f"solis-wardrobe-pack-{datetime.date.today().isoformat()}.zip"
        headers = {
            "Cache-Control": "private, no-store",
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(fname, safe=""),
        }
        return stream_response(iter([blob]), content_type="application/zip", headers=headers)

    async def api_packs_import(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        raw_b64 = str(payload.get("data") or "")
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        try:
            raw_zip = base64.b64decode(raw_b64)
            res = await asyncio.to_thread(
                import_wardrobe_pack_bytes,
                self.plugin.service.storage,
                self.plugin.service.media,
                raw_zip,
            )
            return json_response({"ok": True, **res})
        except Exception as exc:
            return json_response({"ok": False, "error": str(exc)})

    # ---------------- Settings & Providers ----------------

    async def api_settings_get(self):
        guard = self._guard()
        if guard is not None:
            return guard
        raw = self.plugin.service.storage.get_settings()
        return json_response(
            {
                "ok": True,
                "settings": _sanitized_settings(raw),
                "astrbot_providers": self._astrbot_providers(),
                "solis_linked": self.plugin.solis_bridge.is_linked,
            }
        )

    async def api_settings_save(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        patch = payload.get("settings") if isinstance(payload.get("settings"), dict) else payload
        saved = self.plugin.service.storage.save_settings(patch)
        if "max_concurrency" in (patch.get("runtime") or {}):
            await self.plugin.service.notify_image_limit_changed()
        cap = int(((saved.get("runtime") or {}).get("max_photos")) or 500)
        self.plugin.service.storage.enforce_photo_cap(cap)
        self.plugin.solis_bridge.refresh_actions()
        if hasattr(self.plugin, "sync_custom_llm_tools"):
            self.plugin.sync_custom_llm_tools()
        return json_response(
            {
                "ok": True,
                "settings": _sanitized_settings(saved),
                "slots": self.plugin.service.storage.get_slot_defs(),
                "photo_modes": {
                    k: {
                        "label": v["label"],
                        "aspect_ratio": v["aspect_ratio"],
                        "quality": v.get("quality", ""),
                        "enabled": bool(v.get("enabled", True)),
                        "builtin": bool(v.get("builtin", False)),
                    }
                    for k, v in self.plugin.service.get_photo_presets().items()
                },
            }
        )

    def _resolve_submitted_provider_cfg(self, role: str, submitted: dict[str, Any]) -> dict[str, Any]:
        cfg = dict(submitted or {})
        saved_all = self.plugin.service.storage.get_settings().get("providers") or {}
        saved_role = dict(saved_all.get(role) or {})
        pool_id = str(cfg.get("id") or "").strip()
        if role == "photo" and pool_id:
            for item in (saved_all.get("photo_pool") or []):
                if isinstance(item, dict) and str(item.get("id") or "") == pool_id:
                    saved_role = dict(item)
                    break
        sub_key = str(cfg.get("api_key") or "")
        if not sub_key or sub_key == "__KEEP__" or sub_key.startswith("••••"):
            cfg["api_key"] = saved_role.get("api_key", "")
        if cfg.get("reuse_photo") and role == "extract":
            photo_cfg = dict(saved_all.get("photo") or {})
            for k in ("protocol", "base_url", "api_key", "model", "proxy", "timeout_seconds"):
                if not cfg.get(k):
                    cfg[k] = photo_cfg.get(k, "")
        return cfg

    async def api_settings_rembg_prepare(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        model_name = str(payload.get("rembg_model") or "birefnet-general-lite").strip() or "birefnet-general-lite"
        if model_name != "birefnet-general-lite":
            return error_response("本机仅支持 BiRefNet General Lite，请刷新设置页。", status_code=400)
        svc = self.plugin.service
        for it in svc.list_tasks(limit=12):
            if it.get("kind") == "rembg_setup" and it.get("status") == "running":
                return json_response({
                    "ok": True,
                    "started": True,
                    "already_running": True,
                    "task_id": it.get("id") or "",
                    "model_name": model_name,
                })
        saved_cut = svc.storage.get_settings().get("portrait_cutout") or {}
        rembg_proxy = str(
            payload.get("rembg_proxy") if "rembg_proxy" in payload else (saved_cut.get("rembg_proxy") or "")
        ).strip()
        rembg_source = str(
            payload.get("rembg_source") if "rembg_source" in payload else (saved_cut.get("rembg_source") or "auto")
        ).strip().lower() or "auto"
        force_redownload = bool(payload.get("force_redownload", False))
        tid = svc._start_task("rembg_setup", f"配置本机 AI 抠图 · {model_name}", stage="检测依赖环境", progress=10)

        async def _bg_prepare() -> None:
            try:
                res = await prepare_rembg_model_async(
                    model_name,
                    models_dir=svc.models_dir,
                    proxy=rembg_proxy,
                    source=rembg_source,
                    force_redownload=force_redownload,
                    progress_cb=lambda pct, stg: svc._update_task(tid, progress=pct, stage=stg),
                )
                if res.get("ok"):
                    svc.storage.save_settings(
                        {
                            "portrait_cutout": {
                                "mode": "rembg",
                                "rembg_model": model_name,
                                "rembg_proxy": rembg_proxy,
                                "rembg_source": rembg_source,
                            }
                        }
                    )
                    svc._finish_task(tid, ok=True, stage="本机 AI 抠图已启用", detail=model_name)
                else:
                    svc._finish_task(tid, ok=False, stage="配置未完成", error=str(res.get("error") or ""))
            except Exception as exc:
                svc._finish_task(tid, ok=False, stage="配置异常", error=str(exc))

        asyncio.create_task(_bg_prepare())
        return json_response({"ok": True, "started": True, "task_id": tid, "model_name": model_name})

    async def api_settings_rembg_delete(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        model_name = str(payload.get("rembg_model") or "birefnet-general-lite").strip() or "birefnet-general-lite"
        if model_name != "birefnet-general-lite":
            return error_response("本机仅支持 BiRefNet General Lite，请刷新设置页。", status_code=400)
        svc = self.plugin.service
        try:
            res = delete_rembg_model(model_name, models_dir=svc.models_dir)
            res["rembg_statuses"] = get_all_rembg_statuses(models_dir=svc.models_dir)
            return json_response(res)
        except Exception as exc:
            return json_response({"ok": False, "error": f"删除本地权重失败：{exc}"})

    async def api_settings_cutout_test(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        import io as _io
        import time as _time
        from PIL import Image as _Image, ImageDraw as _ImageDraw

        saved_cut = dict((self.plugin.service.storage.get_settings().get("portrait_cutout") or {}))
        submitted = dict(payload.get("config") or payload)
        sub_key = str(submitted.get("remote_api_key") or "")
        if not sub_key or sub_key == "__KEEP__" or sub_key.startswith("••••"):
            api_key = str(saved_cut.get("remote_api_key") or "")
        else:
            api_key = sub_key
        img = _Image.new("RGB", (96, 96), (0, 255, 0))
        _ImageDraw.Draw(img).ellipse((24, 24, 72, 72), fill=(240, 180, 190))
        buf = _io.BytesIO()
        img.save(buf, format="PNG")
        t0 = _time.perf_counter()
        try:
            out_bytes = await keyout_portrait_remote_async(
                buf.getvalue(),
                protocol=str(submitted.get("remote_protocol") or saved_cut.get("remote_protocol") or "rembg_http"),
                url=str(submitted.get("remote_url") or saved_cut.get("remote_url") or ""),
                api_key=api_key,
                model_name=str(submitted.get("remote_model") or saved_cut.get("remote_model") or ""),
                timeout_seconds=int(submitted.get("remote_timeout") or saved_cut.get("remote_timeout") or 45),
                proxy=str(submitted.get("remote_proxy") or saved_cut.get("remote_proxy") or ""),
            )
            ms = int((_time.perf_counter() - t0) * 1000)
            return json_response(
                {"ok": True, "message": f"远程抠图连通正常，成功返回 RGBA 透明图（{len(out_bytes)} B，耗时 {ms} ms）。"}
            )
        except Exception as exc:
            return json_response({"ok": False, "message": str(exc)})

    async def api_providers_test(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        role = str(payload.get("role") or "photo")
        cfg = self._resolve_submitted_provider_cfg(role, dict(payload.get("config") or {}))
        provider = RelayImageProvider(ProviderConfig.from_dict(cfg))
        ok, message = await provider.health_check()
        return json_response({"ok": ok, "message": message})

    async def api_providers_models(self):
        payload = await request.json(default={}) or {}
        guard = self._guard(payload)
        if guard is not None:
            return guard
        role = str(payload.get("role") or "photo")
        cfg = self._resolve_submitted_provider_cfg(role, dict(payload.get("config") or {}))
        provider = RelayImageProvider(ProviderConfig.from_dict(cfg))
        ok, models, message = await provider.list_models()
        return json_response({"ok": ok, "models": models, "message": message})


def register_wardrobe_web_apis(plugin: "SolisWardrobePlugin") -> None:
    ctrl = WardrobeWebController(plugin)
    plugin._web_controller = ctrl
    register = plugin.context.register_web_api
    p = PLUGIN_NAME

    routes: list[tuple[str, Any, list[str], str]] = [
        (f"/{p}/auth/status", ctrl.api_auth_status, ["GET"], "工作台鉴权状态"),
        (f"/{p}/auth/login", ctrl.api_auth_login, ["POST"], "工作台验证登录"),
        (f"/{p}/auth/logout", ctrl.api_auth_logout, ["POST"], "退出验证会话"),
        (f"/{p}/auth/password", ctrl.api_auth_password, ["POST"], "更新访问密码"),
        (f"/{p}/bootstrap", ctrl.api_bootstrap, ["GET"], "工作台初始化数据"),
        (f"/{p}/media/upload", ctrl.api_media_upload, ["POST"], "上传图片资产"),
        (f"/{p}/media/file", ctrl.api_media_file, ["GET"], "读取图片编码"),
        (f"/{p}/media/cleanup", ctrl.api_media_cleanup, ["POST"], "清理孤儿媒体"),
        (f"/{p}/media/assets", ctrl.api_media_assets, ["GET"], "列出历史媒体资产"),
        (f"/{p}/cards/styles", ctrl.api_cards_styles, ["GET"], "列出已注册的分享卡样式"),
        (f"/{p}/cards/layers", ctrl.api_cards_layers, ["POST"], "获取典藏卡分层预览图层"),
        (f"/{p}/cards/render", ctrl.api_cards_render, ["POST"], "生成装扮卡或套装卡"),
        (f"/{p}/cards/inspect", ctrl.api_cards_inspect, ["POST"], "预览装扮卡或套装卡内容"),
        (f"/{p}/cards/import", ctrl.api_cards_import, ["POST"], "导入装扮卡或套装卡"),
        (f"/{p}/profile/get", ctrl.api_profile_get, ["GET"], "读取人物形象档案"),
        (f"/{p}/profile/list", ctrl.api_profile_list, ["GET"], "列出全部人物形象档案"),
        (f"/{p}/profile/save", ctrl.api_profile_save, ["POST"], "保存人物形象档案"),
        (f"/{p}/profile/switch", ctrl.api_profile_switch, ["POST"], "切换启用人物形象档案"),
        (f"/{p}/profile/delete", ctrl.api_profile_delete, ["POST"], "删除自定义形象档案"),
        (f"/{p}/profile/infer", ctrl.api_profile_infer, ["POST"], "反推人物外貌特征"),
        (f"/{p}/profile/import-solis", ctrl.api_profile_import_solis, ["POST"], "导入 SOLIS 人设描述"),
        (f"/{p}/profile/generate-ref", ctrl.api_profile_generate_ref, ["POST"], "根据人设生成人物参考图"),
        (f"/{p}/profile/apply-ref", ctrl.api_profile_apply_ref, ["POST"], "收录或替换人物参考图"),
        (f"/{p}/garments/list", ctrl.api_garments_list, ["GET"], "查询单品衣橱"),
        (f"/{p}/garments/save", ctrl.api_garments_save, ["POST"], "保存单品信息"),
        (f"/{p}/garments/delete", ctrl.api_garments_delete, ["POST"], "删除单品"),
        (f"/{p}/garments/batch-update", ctrl.api_garments_batch_update, ["POST"], "批量修改单品属性"),
        (f"/{p}/garments/batch-delete", ctrl.api_garments_batch_delete, ["POST"], "批量删除单品"),
        (f"/{p}/garments/extract", ctrl.api_garments_extract, ["POST"], "提取图片中的单品"),
        (f"/{p}/garments/decompose-outfit", ctrl.api_garments_decompose_outfit, ["POST"], "整套图一键拆解入库"),
        (f"/{p}/garments/generate-outfit", ctrl.api_garments_generate_outfit, ["POST"], "文字生成整套散件并成套"),
        (f"/{p}/garments/refine", ctrl.api_garments_refine, ["POST"], "依据原图单件精修重提"),
        (f"/{p}/garments/generate", ctrl.api_garments_generate, ["POST"], "文本生成单品图"),
        (f"/{p}/outfits/list", ctrl.api_outfits_list, ["GET"], "查询套装列表"),
        (f"/{p}/outfits/preview-collage", ctrl.api_outfits_preview_collage, ["POST"], "生成实时拼图预览"),
        (f"/{p}/outfits/save", ctrl.api_outfits_save, ["POST"], "保存套装"),
        (f"/{p}/outfits/infer-meta", ctrl.api_outfits_infer_meta, ["POST"], "视觉自动填写套装信息"),
        (f"/{p}/outfits/ref-mode", ctrl.api_outfits_ref_mode, ["POST"], "切换参考图策略"),
        (f"/{p}/outfits/poster-meta", ctrl.api_outfits_poster_meta, ["POST"], "更新画报主题文案与排版风格"),
        (f"/{p}/outfits/delete", ctrl.api_outfits_delete, ["POST"], "删除套装"),
        (f"/{p}/outfits/tryon", ctrl.api_outfits_tryon, ["POST"], "生成试穿定妆照"),
        (f"/{p}/portraits/recut", ctrl.api_portraits_recut, ["POST"], "从保存的生图原图重新抠图"),
        (f"/{p}/outfits/select-portrait", ctrl.api_outfits_select_portrait, ["POST"], "切换套装历史立绘"),
        (f"/{p}/outfits/wear", ctrl.api_outfits_wear, ["POST"], "设为当前穿搭"),
        (f"/{p}/outfits/daily-generate", ctrl.api_outfits_daily_generate, ["POST"], "立即生成今日穿搭"),
        (f"/{p}/tasks/status", ctrl.api_tasks_status, ["GET"], "查询生图与视觉任务进度"),
        (f"/{p}/tasks/clear", ctrl.api_tasks_clear, ["POST"], "清理已结束任务记录"),
        (f"/{p}/photos/list", ctrl.api_photos_list, ["GET"], "查询影像相册"),
        (f"/{p}/photos/delete", ctrl.api_photos_delete, ["POST"], "移入影像回收站"),
        (f"/{p}/photos/restore", ctrl.api_photos_restore, ["POST"], "从归档或回收站恢复影像"),
        (f"/{p}/photos/purge", ctrl.api_photos_purge, ["POST"], "彻底删除影像并清理本地文件"),
        (f"/{p}/photos/test-shoot", ctrl.api_photos_test_shoot, ["POST"], "工作台试拍调试"),
        (f"/{p}/packs/init-starter", ctrl.api_packs_init_starter, ["POST"], "装载初始示例衣橱"),
        (f"/{p}/packs/export", ctrl.api_packs_export, ["GET"], "导出服装包压缩档"),
        (f"/{p}/packs/import", ctrl.api_packs_import, ["POST"], "导入服装包压缩档"),
        (f"/{p}/settings/get", ctrl.api_settings_get, ["GET"], "读取工作台配置"),
        (f"/{p}/settings/save", ctrl.api_settings_save, ["POST"], "保存工作台配置"),
        (f"/{p}/settings/rembg-prepare", ctrl.api_settings_rembg_prepare, ["POST"], "按需下载并启用本地 AI 抠图模型"),
        (f"/{p}/settings/rembg-delete", ctrl.api_settings_rembg_delete, ["POST"], "删除本地缓存的 AI 抠图权重"),
        (f"/{p}/settings/cutout-test", ctrl.api_settings_cutout_test, ["POST"], "测试远程抠图服务连通性"),
        (f"/{p}/providers/test", ctrl.api_providers_test, ["POST"], "测试生图供应商连通性"),
        (f"/{p}/providers/models", ctrl.api_providers_models, ["POST"], "拉取中转供应商模型列表"),
    ]
    for path, handler, methods, desc in routes:
        register(path, handler, methods, desc)
