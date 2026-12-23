"""Isolated SQLite storage for profiles, garments, outfits, photos, and settings."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Sequence

from .constants import (
    DEFAULT_EXTRACTION_PROMPT,
    DEFAULT_GARMENT_TEXT_PROMPT,
    DEFAULT_SAFETY_ANCHOR_TEMPLATE,
    DEFAULT_SAFETY_REPLACEMENTS,
    DEFAULT_TRYON_PROMPT,
    GARMENT_SLOT_ORDER,
    PHOTO_MODES,
    PROFILE_ART_STYLE_DEFAULTS,
    default_slot_dicts,
    normalize_photo_presets,
    normalize_slot_defs,
    sanitize_author_name,
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "daily_outfit": {
        "trigger_mode": "manual",  # manual | scheduled
        "schedule_time": "07:30",
        "auto_generate_when_empty": True,
        "avoid_repeat_days": 3,
        "default_ref_mode": "both",  # both | tryon_first | collage
    },
    "solis_sync": {
        "sync_outfit_slot": True,
        "weather_aware": True,
        "scene_aware": True,
        "location_gate": True,
        "changeable_locations": [],
        "home_locations": [],
        "slot_ttl_minutes": 1440,
    },
    "photo_presets": {
        mode: dict(cfg) for mode, cfg in PHOTO_MODES.items()
    },
    "extraction_prompt": DEFAULT_EXTRACTION_PROMPT,
    "garment_text_prompt": DEFAULT_GARMENT_TEXT_PROMPT,
    "tryon_prompt": DEFAULT_TRYON_PROMPT,
    "tryon_scene_presets": [],
    "portrait_cutout": {
        "mode": "chroma",  # chroma | native_transparent | rembg | remote
        "preserve_scene": True,
        "rembg_model": "birefnet-general-lite",
        "rembg_proxy": "",
        "remote_protocol": "rembg_http",  # rembg_http | removebg | custom_json
        "remote_url": "",
        "remote_api_key": "",
        "remote_model": "",
        "remote_timeout": 45,
        "remote_proxy": "",
    },
    "image_denoise": {
        "level": "off",  # off | light | medium | strong
        "apply_tryon": True,
        "apply_photos": False,
    },
    "standalone_reply": {
        "enabled": True,
        "use_llm": False,
        "provider_id": "",
    },
    "safety_prompt": {
        "enabled": False,
        "anchor_template": DEFAULT_SAFETY_ANCHOR_TEMPLATE,
        "replacements": [dict(x) for x in DEFAULT_SAFETY_REPLACEMENTS],
    },
    "custom_slots": default_slot_dicts(),
    "runtime": {
        "max_concurrency": 2,
        "max_photos": 500,
        "archive_retention_days": 14,
        "commands": {
            "selfie": "自拍",
            "leg_photo": "看看腿",
            "take_photo": "看看你",
            "group_photo": "合影",
            "browse_wardrobe": "查看衣橱",
            "change_outfit": "形象刷新",
        },
    },
    "card": {
        "author_name": "",
        "show_author_badge": True,
    },
    "providers": {
        "photo": {
            "protocol": "openai_chat_image",  # openai_chat_image | openai_images | gemini_native
            "base_url": "",
            "api_key": "",
            "model": "",
            "timeout_seconds": 120,
            "proxy": "",
            "extra_headers": {},
            "default_aspect": "3:4",
            "default_resolution": "",
            "default_quality": "",
        },
        "photo_pool": [],
        "extract": {
            "reuse_photo": True,
            "protocol": "openai_chat_image",
            "base_url": "",
            "api_key": "",
            "model": "",
            "timeout_seconds": 120,
            "proxy": "",
            "extra_headers": {},
            "default_aspect": "1:1",
        },
        "vision": {
            "source": "astrbot",  # astrbot | custom
            "astrbot_provider_id": "",
            "base_url": "",
            "api_key": "",
            "model": "",
            "timeout_seconds": 60,
            "proxy": "",
        },
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = json.loads(json.dumps(base))
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default


def _normalize_photo_entry(raw: dict[str, Any] | None, idx: int) -> dict[str, Any]:
    src = dict(raw or {})
    pid = str(src.get("id") or f"prov_{idx + 1}").strip() or f"prov_{idx + 1}"
    name = str(src.get("name") or (f"生图供应商 #{idx + 1}" if idx > 0 else "主生图供应商")).strip()
    proto = str(src.get("protocol") or "openai_chat_image").strip()
    if proto not in ("openai_chat_image", "openai_images", "gemini_native"):
        proto = "openai_chat_image"
    try:
        timeout = max(10, int(src.get("timeout_seconds") or 120))
    except (TypeError, ValueError):
        timeout = 120
    raw_res = str(src.get("default_resolution") or "").strip().upper()
    raw_q = str(src.get("default_quality") or "").strip()
    if not raw_res and raw_q.upper() in ("1K", "2K", "4K"):
        raw_res = raw_q.upper()
        raw_q = ""
    return {
        "id": pid,
        "name": name,
        "enabled": bool(src.get("enabled", True)),
        "protocol": proto,
        "base_url": str(src.get("base_url") or "").strip(),
        "api_key": str(src.get("api_key") or "").strip(),
        "model": str(src.get("model") or "").strip(),
        "timeout_seconds": timeout,
        "proxy": str(src.get("proxy") or "").strip(),
        "extra_headers": dict(src.get("extra_headers") or {}),
        "default_aspect": str(src.get("default_aspect") or "3:4").strip() or "3:4",
        "default_resolution": raw_res if raw_res in ("1K", "2K", "4K") else "",
        "default_quality": raw_q,
    }


def normalize_photo_pool(providers_dict: dict[str, Any] | None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Normalize multi-provider ``photo_pool`` and keep legacy ``photo`` synced with top enabled entry."""
    providers = dict(providers_dict or {})
    raw_pool = providers.get("photo_pool")
    legacy_photo = dict(providers.get("photo") or {})
    pool: list[dict[str, Any]] = []
    if isinstance(raw_pool, list) and raw_pool:
        seen_ids: set[str] = set()
        for idx, item in enumerate(raw_pool):
            if not isinstance(item, dict):
                continue
            entry = _normalize_photo_entry(item, idx)
            base_id = entry["id"]
            if base_id in seen_ids:
                entry["id"] = f"{base_id}_{idx + 1}"
            seen_ids.add(entry["id"])
            pool.append(entry)
    if not pool:
        pool = [_normalize_photo_entry({**legacy_photo, "id": "prov_1", "name": "主生图供应商", "enabled": True}, 0)]
    primary = next((e for e in pool if e.get("enabled", True)), pool[0])
    return pool, {k: v for k, v in primary.items() if k not in ("id", "name", "enabled")}


class WardrobeStorage:
    """Thread-safe SQLite repository for all wardrobe data."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._init_schema()

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS kv_store (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                scope_key TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL DEFAULT '默认形象',
                art_style TEXT NOT NULL DEFAULT 'anime',
                gender TEXT NOT NULL DEFAULT 'female',
                appearance_text TEXT NOT NULL DEFAULT '',
                style_prompt TEXT NOT NULL DEFAULT '',
                negative_prompt TEXT NOT NULL DEFAULT '',
                ref_media_ids_json TEXT NOT NULL DEFAULT '[]',
                primary_ref_media_id TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS garments (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                slot TEXT NOT NULL,
                media_id TEXT NOT NULL,
                source_media_id TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                visual_prompt TEXT NOT NULL DEFAULT '',
                style_tags_json TEXT NOT NULL DEFAULT '[]',
                seasons_json TEXT NOT NULL DEFAULT '[]',
                temp_min REAL NOT NULL DEFAULT -10.0,
                temp_max REAL NOT NULL DEFAULT 40.0,
                scene_type TEXT NOT NULL DEFAULT 'universal',
                ownership_status TEXT NOT NULL DEFAULT 'owned',
                source TEXT NOT NULL DEFAULT 'upload',
                price REAL,
                currency TEXT NOT NULL DEFAULT 'coin',
                shop_sku TEXT NOT NULL DEFAULT '',
                gifted_by TEXT NOT NULL DEFAULT '',
                wear_count INTEGER NOT NULL DEFAULT 0,
                last_worn_at REAL NOT NULL DEFAULT 0.0,
                slot_order_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outfits (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                style_tags_json TEXT NOT NULL DEFAULT '[]',
                scene_type TEXT NOT NULL DEFAULT 'universal',
                seasons_json TEXT NOT NULL DEFAULT '[]',
                temp_min REAL NOT NULL DEFAULT -10.0,
                temp_max REAL NOT NULL DEFAULT 40.0,
                collage_media_id TEXT NOT NULL DEFAULT '',
                collage_fingerprint TEXT NOT NULL DEFAULT '',
                tryon_media_id TEXT NOT NULL DEFAULT '',
                ref_mode TEXT NOT NULL DEFAULT 'both',
                favorite INTEGER NOT NULL DEFAULT 0,
                in_daily_pool INTEGER NOT NULL DEFAULT 1,
                wear_count INTEGER NOT NULL DEFAULT 0,
                last_worn_at REAL NOT NULL DEFAULT 0.0,
                slot_order_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS outfit_items (
                outfit_id TEXT NOT NULL REFERENCES outfits(id) ON DELETE CASCADE,
                slot TEXT NOT NULL,
                garment_id TEXT NOT NULL REFERENCES garments(id) ON DELETE CASCADE,
                PRIMARY KEY (outfit_id, slot)
            );

            CREATE TABLE IF NOT EXISTS active_outfits (
                scope_key TEXT PRIMARY KEY,
                outfit_id TEXT NOT NULL REFERENCES outfits(id) ON DELETE CASCADE,
                outfit_date TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS photos (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL DEFAULT '',
                outfit_id TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL,
                media_id TEXT NOT NULL,
                prompt_used TEXT NOT NULL DEFAULT '',
                intent TEXT NOT NULL DEFAULT '',
                location_text TEXT NOT NULL DEFAULT '',
                target_media_id TEXT NOT NULL DEFAULT '',
                provider_name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                archived_at REAL NOT NULL DEFAULT 0.0,
                extra_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_garments_slot ON garments(slot);
            CREATE INDEX IF NOT EXISTS idx_garments_ownership ON garments(ownership_status);
            CREATE INDEX IF NOT EXISTS idx_photos_outfit ON photos(outfit_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_photos_created ON photos(created_at DESC);
            """
        )
        # Idempotent migration for existing databases
        profile_cols = {row[1] for row in self._conn.execute("PRAGMA table_info(profiles)").fetchall()}
        if "headshots_json" not in profile_cols:
            self._conn.execute("ALTER TABLE profiles ADD COLUMN headshots_json TEXT NOT NULL DEFAULT '{}'")
        if "art_style" not in profile_cols:
            self._conn.execute("ALTER TABLE profiles ADD COLUMN art_style TEXT NOT NULL DEFAULT 'anime'")
        if "gender" not in profile_cols:
            self._conn.execute("ALTER TABLE profiles ADD COLUMN gender TEXT NOT NULL DEFAULT 'female'")
        outfit_cols = {row[1] for row in self._conn.execute("PRAGMA table_info(outfits)").fetchall()}
        if "slot_order_json" not in outfit_cols:
            self._conn.execute("ALTER TABLE outfits ADD COLUMN slot_order_json TEXT NOT NULL DEFAULT '[]'")
        if "detail_media_json" not in outfit_cols:
            self._conn.execute("ALTER TABLE outfits ADD COLUMN detail_media_json TEXT NOT NULL DEFAULT '{}'")
        if "poster_meta_json" not in outfit_cols:
            self._conn.execute("ALTER TABLE outfits ADD COLUMN poster_meta_json TEXT NOT NULL DEFAULT '{}'")
        if "author_name" not in outfit_cols:
            self._conn.execute("ALTER TABLE outfits ADD COLUMN author_name TEXT NOT NULL DEFAULT ''")
        garment_cols = {row[1] for row in self._conn.execute("PRAGMA table_info(garments)").fetchall()}
        if "color_family" not in garment_cols:
            self._conn.execute("ALTER TABLE garments ADD COLUMN color_family TEXT NOT NULL DEFAULT ''")
        if "dominant_hex" not in garment_cols:
            self._conn.execute("ALTER TABLE garments ADD COLUMN dominant_hex TEXT NOT NULL DEFAULT ''")
        if "author_name" not in garment_cols:
            self._conn.execute("ALTER TABLE garments ADD COLUMN author_name TEXT NOT NULL DEFAULT ''")
        photo_cols = {row[1] for row in self._conn.execute("PRAGMA table_info(photos)").fetchall()}
        if "status" not in photo_cols:
            self._conn.execute("ALTER TABLE photos ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
        if "archived_at" not in photo_cols:
            self._conn.execute("ALTER TABLE photos ADD COLUMN archived_at REAL NOT NULL DEFAULT 0.0")
        if "extra_json" not in photo_cols:
            self._conn.execute("ALTER TABLE photos ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}'")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_photos_status ON photos(status, created_at DESC)")
        self._conn.execute("UPDATE photos SET status = 'archived' WHERE status = 'trash'")
        self._conn.commit()

    # ---------------- KV & Settings ----------------

    def kv_get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM kv_store WHERE key = ?", (str(key),)
            ).fetchone()
        if row is None:
            return default
        return _json_loads(row["value"], default)

    def kv_set(self, key: str, value: Any) -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO kv_store(key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (str(key), _json_dumps(value), now),
            )
            self._conn.commit()

    def kv_delete(self, key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM kv_store WHERE key = ?", (str(key),))
            self._conn.commit()

    def get_settings(self) -> dict[str, Any]:
        saved = self.kv_get("settings", {})
        if not isinstance(saved, dict):
            saved = {}
        out = _deep_merge(DEFAULT_SETTINGS, saved)
        out["portrait_cutout"] = {**(out.get("portrait_cutout") or {}), "rembg_model": "birefnet-general-lite"}
        out["photo_presets"] = normalize_photo_presets(out.get("photo_presets"))
        provs = dict(out.get("providers") or {})
        pool, primary_photo = normalize_photo_pool(provs)
        provs["photo_pool"] = pool
        provs["photo"] = primary_photo
        out["providers"] = provs
        return out

    def save_settings(self, patch: dict[str, Any], *, mask_preserve: bool = True) -> dict[str, Any]:
        current = self.get_settings()
        merged = _deep_merge(current, patch or {})
        cur_provs = current.get("providers") or {}
        new_provs = merged.get("providers") or {}
        cur_pool_by_id = {
            str(item.get("id") or ""): str(item.get("api_key") or "")
            for item in (cur_provs.get("photo_pool") or [])
            if isinstance(item, dict) and item.get("id")
        }
        cur_photo_key = str((cur_provs.get("photo") or {}).get("api_key") or "")

        if mask_preserve:
            # Keep existing secret keys when client submits masked placeholder or empty preserve marker
            for role in ("photo", "extract", "vision"):
                cur_key = str(cur_provs.get(role, {}).get("api_key") or "")
                new_block = new_provs.get(role) or {}
                submitted = str(new_block.get("api_key") or "")
                if submitted == "__KEEP__" or (submitted.startswith("••••") and cur_key):
                    new_block["api_key"] = cur_key
            cur_cut = current.get("portrait_cutout") or {}
            new_cut = merged.get("portrait_cutout") or {}
            if isinstance(new_cut, dict):
                cur_ck = str(cur_cut.get("remote_api_key") or "")
                sub_ck = str(new_cut.get("remote_api_key") or "")
                if sub_ck == "__KEEP__" or (sub_ck.startswith("••••") and cur_ck):
                    new_cut["remote_api_key"] = cur_ck
                new_cut.pop("remote_api_key_configured", None)
                new_cut.pop("remote_api_key_masked", None)

        if isinstance((patch or {}).get("providers"), dict) and "photo_pool" in (patch or {}).get("providers", {}):
            raw_submitted_pool = (patch.get("providers") or {}).get("photo_pool") or []
            fixed_pool: list[dict[str, Any]] = []
            for idx, item in enumerate(raw_submitted_pool):
                if not isinstance(item, dict):
                    continue
                entry = _normalize_photo_entry(item, idx)
                if mask_preserve:
                    sub_k = str(item.get("api_key") or "")
                    old_k = cur_pool_by_id.get(entry["id"], "") or (cur_photo_key if idx == 0 else "")
                    if sub_k == "__KEEP__" or (sub_k.startswith("••••") and old_k):
                        entry["api_key"] = old_k
                fixed_pool.append(entry)
            new_provs["photo_pool"] = fixed_pool
        elif isinstance((patch or {}).get("providers"), dict) and "photo" in (patch or {}).get("providers", {}):
            # Sync single legacy photo update into first entry of photo_pool
            cur_pool = list(cur_provs.get("photo_pool") or [])
            first = dict(cur_pool[0]) if cur_pool else {"id": "prov_1", "name": "主生图供应商", "enabled": True}
            first.update(dict(new_provs.get("photo") or {}))
            if cur_pool:
                cur_pool[0] = _normalize_photo_entry(first, 0)
            else:
                cur_pool = [_normalize_photo_entry(first, 0)]
            new_provs["photo_pool"] = cur_pool

        pool, primary_photo = normalize_photo_pool(new_provs)
        new_provs["photo_pool"] = pool
        new_provs["photo"] = primary_photo
        merged["providers"] = new_provs

        if "custom_slots" in (patch or {}):
            merged["custom_slots"] = normalize_slot_defs(patch.get("custom_slots"))
        if "photo_presets" in (patch or {}):
            merged["photo_presets"] = normalize_photo_presets(patch.get("photo_presets"))
        else:
            merged["photo_presets"] = normalize_photo_presets(merged.get("photo_presets"))
        card_cfg = dict(merged.get("card") or {})
        card_cfg["author_name"] = sanitize_author_name(card_cfg.get("author_name"))
        card_cfg["show_author_badge"] = bool(card_cfg.get("show_author_badge", True))
        merged["card"] = card_cfg
        self.kv_set("settings", merged)
        return merged

    def get_slot_defs(self) -> list[dict[str, Any]]:
        return normalize_slot_defs(self.get_settings().get("custom_slots"))

    # ---------------- Profiles ----------------

    def _row_to_profile(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        raw_style = str(row["art_style"] or "anime").strip() if "art_style" in keys else "anime"
        raw_gender = str(row["gender"] or "female").strip() if "gender" in keys else "female"
        raw_refs = _json_loads(row["ref_media_ids_json"], [])
        refs: list[str] = []
        for item in raw_refs if isinstance(raw_refs, list) else []:
            mid = str(item or "").strip()
            if mid and mid not in refs:
                refs.append(mid)
        primary = str(row["primary_ref_media_id"] or "").strip()
        if primary and primary in refs:
            refs = [primary, *[x for x in refs if x != primary]]
        elif refs:
            primary = refs[0]
        else:
            primary = ""
        return {
            "id": row["id"],
            "scope_key": row["scope_key"],
            "name": row["name"],
            "art_style": raw_style if raw_style in ("anime", "realistic") else "anime",
            "gender": raw_gender if raw_gender in ("female", "male") else "female",
            "appearance_text": row["appearance_text"],
            "style_prompt": row["style_prompt"],
            "negative_prompt": row["negative_prompt"],
            "ref_media_ids": refs,
            "headshots": _json_loads(row["headshots_json"], {}),
            "primary_ref_media_id": primary,
            "updated_at": float(row["updated_at"]),
        }

    def get_active_profile_scope(self) -> str:
        val = str(self.kv_get("active_profile_scope", "default") or "default").strip()
        return val or "default"

    def set_active_profile_scope(self, scope_key: str) -> str:
        scope = str(scope_key or "default").strip() or "default"
        if scope != "default":
            with self._lock:
                row = self._conn.execute(
                    "SELECT 1 FROM profiles WHERE scope_key = ?", (scope,)
                ).fetchone()
            if row is None:
                raise ValueError(f"未找到指定形象档案：{scope}")
        self.kv_set("active_profile_scope", scope)
        return scope

    def delete_profile(self, scope_key: str) -> bool:
        scope = str(scope_key or "").strip()
        if not scope or scope == "default":
            return False
        with self._lock:
            cur = self._conn.execute("DELETE FROM profiles WHERE scope_key = ?", (scope,))
            self._conn.commit()
            deleted = cur.rowcount > 0
        if deleted and self.get_active_profile_scope() == scope:
            self.kv_set("active_profile_scope", "default")
        return deleted

    def get_profile(self, scope_key: str = "default", *, resolve_active: bool = True) -> dict[str, Any]:
        req_scope = str(scope_key or "default").strip() or "default"
        scope = self.get_active_profile_scope() if (resolve_active and req_scope == "default") else req_scope
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM profiles WHERE scope_key = ?", (scope,)
            ).fetchone()
            if row is None and scope != "default":
                row = self._conn.execute(
                    "SELECT * FROM profiles WHERE scope_key = 'default'"
                ).fetchone()
        if row is not None:
            return self._row_to_profile(row)
        return {
            "id": "profile_default",
            "scope_key": "default",
            "name": "默认形象档案",
            "art_style": "anime",
            "gender": "female",
            "appearance_text": "",
            "style_prompt": PROFILE_ART_STYLE_DEFAULTS["anime"]["style_prompt"],
            "negative_prompt": PROFILE_ART_STYLE_DEFAULTS["anime"]["negative_prompt"],
            "ref_media_ids": [],
            "headshots": {},
            "primary_ref_media_id": "",
            "updated_at": 0.0,
        }

    def list_profiles(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM profiles ORDER BY CASE WHEN scope_key = 'default' THEN 0 ELSE 1 END, updated_at DESC"
            ).fetchall()
        out = [self._row_to_profile(r) for r in rows]
        if not out:
            out.append(self.get_profile("default"))
        return out

    def save_profile(self, payload: dict[str, Any], *, pair: tuple[str, str] | None = None) -> dict[str, Any]:
        scope = str(payload.get("scope_key") or "default").strip() or "default"
        now = time.time()
        refs: list[str] = []
        for item in payload.get("ref_media_ids") or []:
            mid = str(item or "").strip()
            if mid and mid not in refs:
                refs.append(mid)
        primary = str(payload.get("primary_ref_media_id") or "").strip()
        if refs and primary in refs:
            refs = [primary, *[x for x in refs if x != primary]]
        elif refs:
            primary = refs[0]
        else:
            primary = ""
        art_style = str(payload.get("art_style") or "anime").strip()
        if art_style not in ("anime", "realistic"):
            art_style = "anime"
        gender = str(payload.get("gender") or "female").strip()
        if gender not in ("female", "male"):
            gender = "female"
        with self._lock:
            existing = self._conn.execute(
                "SELECT id, headshots_json FROM profiles WHERE scope_key = ?", (scope,)
            ).fetchone()
            # Preserve pairs across ordinary edits; discard only removed sheets.
            pairs = _json_loads(existing["headshots_json"], {}) if existing else {}
            if pair and pair[0] in refs and pair[1] and pair[0] != pair[1]:
                pairs[pair[0]] = pair[1]
            pairs = {mid: pairs[mid] for mid in refs if mid in pairs}
            pid = existing["id"] if existing else f"prof_{uuid.uuid4().hex[:10]}"
            self._conn.execute(
                """
                INSERT INTO profiles(
                    id, scope_key, name, art_style, gender, appearance_text, style_prompt,
                    negative_prompt, ref_media_ids_json, primary_ref_media_id, headshots_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(scope_key) DO UPDATE SET
                    name = excluded.name,
                    art_style = excluded.art_style,
                    gender = excluded.gender,
                    appearance_text = excluded.appearance_text,
                    style_prompt = excluded.style_prompt,
                    negative_prompt = excluded.negative_prompt,
                    ref_media_ids_json = excluded.ref_media_ids_json,
                    primary_ref_media_id = excluded.primary_ref_media_id,
                    headshots_json = excluded.headshots_json,
                    updated_at = excluded.updated_at
                """,
                (
                    pid,
                    scope,
                    str(payload.get("name") or "默认形象档案").strip(),
                    art_style,
                    gender,
                    str(payload.get("appearance_text") or "").strip(),
                    str(payload.get("style_prompt") or "").strip(),
                    str(payload.get("negative_prompt") or "").strip(),
                    _json_dumps(refs),
                    primary,
                    _json_dumps(pairs),
                    now,
                ),
            )
            self._conn.commit()
        return self.get_profile(scope, resolve_active=False)

    # ---------------- Garments ----------------

    def _row_to_garment(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "slot": row["slot"],
            "media_id": row["media_id"],
            "source_media_id": row["source_media_id"],
            "description": row["description"],
            "visual_prompt": row["visual_prompt"],
            "style_tags": _json_loads(row["style_tags_json"], []),
            "seasons": _json_loads(row["seasons_json"], []),
            "temp_min": float(row["temp_min"]),
            "temp_max": float(row["temp_max"]),
            "scene_type": row["scene_type"],
            "ownership_status": row["ownership_status"],
            "source": row["source"],
            "price": row["price"],
            "currency": row["currency"],
            "shop_sku": row["shop_sku"],
            "gifted_by": row["gifted_by"],
            "wear_count": int(row["wear_count"] or 0),
            "last_worn_at": float(row["last_worn_at"] or 0.0),
            "color_family": str(row["color_family"] or "") if "color_family" in row.keys() else "",
            "dominant_hex": str(row["dominant_hex"] or "") if "dominant_hex" in row.keys() else "",
            "author_name": sanitize_author_name(row["author_name"]) if "author_name" in row.keys() else "",
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def list_garments(
        self,
        *,
        slot: str = "",
        scene_type: str = "",
        season: str = "",
        color_family: str = "",
        ownership_status: str = "",
        query: str = "",
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM garments WHERE 1=1"
        params: list[Any] = []
        if slot:
            sql += " AND slot = ?"
            params.append(slot)
        if scene_type:
            sql += " AND scene_type = ?"
            params.append(scene_type)
        if color_family:
            sql += " AND color_family = ?"
            params.append(color_family)
        if ownership_status:
            sql += " AND ownership_status = ?"
            params.append(ownership_status)
        if query:
            sql += " AND (name LIKE ? OR description LIKE ? OR style_tags_json LIKE ?)"
            q = f"%{query}%"
            params.extend([q, q, q])
        sql += " ORDER BY updated_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        items = [self._row_to_garment(r) for r in rows]
        if season:
            items = [it for it in items if not it["seasons"] or season in it["seasons"]]
        return items

    def get_garment(self, garment_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM garments WHERE id = ?", (str(garment_id),)
            ).fetchone()
        return self._row_to_garment(row) if row is not None else None

    def save_garment(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        gid = str(payload.get("id") or "").strip() or f"g_{uuid.uuid4().hex[:12]}"
        style_tags = [str(x).strip() for x in (payload.get("style_tags") or []) if str(x).strip()]
        seasons = [str(x).strip() for x in (payload.get("seasons") or []) if str(x).strip()]
        temp_min = float(payload.get("temp_min") if payload.get("temp_min") is not None else -10.0)
        temp_max = float(payload.get("temp_max") if payload.get("temp_max") is not None else 40.0)
        if temp_min > temp_max:
            temp_min, temp_max = temp_max, temp_min
        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at, wear_count, last_worn_at, author_name FROM garments WHERE id = ?",
                (gid,),
            ).fetchone()
            created_at = float(existing["created_at"]) if existing else float(payload.get("created_at") or now)
            wear_count = int(existing["wear_count"]) if existing else int(payload.get("wear_count") or 0)
            last_worn_at = float(existing["last_worn_at"]) if existing else float(payload.get("last_worn_at") or 0.0)
            author_name = (
                sanitize_author_name(payload.get("author_name"))
                if "author_name" in payload
                else (sanitize_author_name(existing["author_name"]) if existing else "")
            )
            self._conn.execute(
                """
                INSERT INTO garments(
                    id, name, slot, media_id, source_media_id, description, visual_prompt,
                    style_tags_json, seasons_json, temp_min, temp_max, scene_type,
                    ownership_status, source, price, currency, shop_sku, gifted_by,
                    wear_count, last_worn_at, color_family, dominant_hex, author_name, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    slot = excluded.slot,
                    media_id = excluded.media_id,
                    source_media_id = excluded.source_media_id,
                    description = excluded.description,
                    visual_prompt = excluded.visual_prompt,
                    style_tags_json = excluded.style_tags_json,
                    seasons_json = excluded.seasons_json,
                    temp_min = excluded.temp_min,
                    temp_max = excluded.temp_max,
                    scene_type = excluded.scene_type,
                    ownership_status = excluded.ownership_status,
                    source = excluded.source,
                    price = excluded.price,
                    currency = excluded.currency,
                    shop_sku = excluded.shop_sku,
                    gifted_by = excluded.gifted_by,
                    color_family = excluded.color_family,
                    dominant_hex = excluded.dominant_hex,
                    author_name = excluded.author_name,
                    updated_at = excluded.updated_at
                """,
                (
                    gid,
                    str(payload.get("name") or "未命名单品").strip(),
                    str(payload.get("slot") or "top").strip().lower(),
                    str(payload.get("media_id") or "").strip(),
                    str(payload.get("source_media_id") or "").strip(),
                    str(payload.get("description") or "").strip(),
                    str(payload.get("visual_prompt") or "").strip(),
                    _json_dumps(style_tags),
                    _json_dumps(seasons),
                    temp_min,
                    temp_max,
                    str(payload.get("scene_type") or "universal").strip(),
                    str(payload.get("ownership_status") or "owned").strip(),
                    str(payload.get("source") or "upload").strip(),
                    payload.get("price"),
                    str(payload.get("currency") or "coin").strip(),
                    str(payload.get("shop_sku") or "").strip(),
                    str(payload.get("gifted_by") or "").strip(),
                    wear_count,
                    last_worn_at,
                    str(payload.get("color_family") or "").strip().lower(),
                    str(payload.get("dominant_hex") or "").strip(),
                    author_name,
                    created_at,
                    now,
                ),
            )
            self._conn.commit()
        return self.get_garment(gid) or {}

    def delete_garment(self, garment_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM garments WHERE id = ?", (str(garment_id),))
            self._conn.commit()
            return cur.rowcount > 0

    def batch_delete_garments(self, garment_ids: Sequence[str]) -> int:
        clean_ids = [str(x).strip() for x in (garment_ids or ()) if str(x).strip()]
        if not clean_ids:
            return 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._lock:
            cur = self._conn.execute(f"DELETE FROM garments WHERE id IN ({placeholders})", tuple(clean_ids))
            self._conn.commit()
            return int(cur.rowcount or 0)

    def batch_update_garments(
        self,
        garment_ids: Sequence[str],
        *,
        scene_type: str | None = None,
        seasons: Sequence[str] | None = None,
        temp_min: float | None = None,
        temp_max: float | None = None,
    ) -> int:
        clean_ids = [str(x).strip() for x in (garment_ids or ()) if str(x).strip()]
        if not clean_ids:
            return 0
        sets: list[str] = []
        params: list[Any] = []
        if scene_type in ("universal", "home", "outdoor"):
            sets.append("scene_type = ?")
            params.append(scene_type)
        if seasons is not None:
            valid_seasons = [str(s).strip() for s in seasons if str(s).strip() in ("spring", "summer", "autumn", "winter")]
            if valid_seasons:
                sets.append("seasons_json = ?")
                params.append(_json_dumps(valid_seasons))
        if temp_min is not None and temp_max is not None:
            tmin = float(temp_min)
            tmax = float(temp_max)
            if tmax < tmin:
                tmin, tmax = tmax, tmin
            sets.append("temp_min = ?")
            params.append(tmin)
            sets.append("temp_max = ?")
            params.append(tmax)
        if not sets:
            return 0
        sets.append("updated_at = ?")
        params.append(time.time())
        placeholders = ",".join("?" for _ in clean_ids)
        params.extend(clean_ids)
        with self._lock:
            cur = self._conn.execute(
                f"UPDATE garments SET {', '.join(sets)} WHERE id IN ({placeholders})",
                tuple(params),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def update_garment_ownership(
        self,
        garment_id: str,
        *,
        ownership_status: str,
        source: str | None = None,
        gifted_by: str | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock:
            cur = self._conn.execute("SELECT * FROM garments WHERE id = ?", (str(garment_id),)).fetchone()
            if cur is None:
                return None
            self._conn.execute(
                """
                UPDATE garments SET
                    ownership_status = ?,
                    source = COALESCE(?, source),
                    gifted_by = COALESCE(?, gifted_by),
                    updated_at = ?
                WHERE id = ?
                """,
                (ownership_status, source, gifted_by, now, str(garment_id)),
            )
            self._conn.commit()
        return self.get_garment(garment_id)

    # ---------------- Outfits ----------------

    def _load_outfit_items(self, outfit_id: str, slot_order: list[str] | None = None) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT oi.slot, g.*
            FROM outfit_items oi
            JOIN garments g ON g.id = oi.garment_id
            WHERE oi.outfit_id = ?
            """,
            (outfit_id,),
        ).fetchall()
        defs = self.get_slot_defs()
        default_idx = {d["key"]: idx for idx, d in enumerate(defs)}
        custom_idx = {str(k).strip().lower(): idx for idx, k in enumerate(slot_order or ())}
        items = []
        for r in rows:
            g = self._row_to_garment(r)
            items.append({"slot": r["slot"], "garment": g})
        items.sort(
            key=lambda x: (
                0 if x["slot"] in custom_idx else 1,
                custom_idx.get(x["slot"], 999),
                default_idx.get(x["slot"], 999),
            )
        )
        return items

    def _hydrate_outfit(self, row: sqlite3.Row) -> dict[str, Any]:
        slot_order = _json_loads(row["slot_order_json"], []) if "slot_order_json" in row.keys() else []
        detail_media_ids = _json_loads(row["detail_media_json"], {}) if "detail_media_json" in row.keys() else {}
        if not isinstance(detail_media_ids, dict):
            detail_media_ids = {}
        poster_meta = _json_loads(row["poster_meta_json"], {}) if "poster_meta_json" in row.keys() else {}
        if not isinstance(poster_meta, dict):
            poster_meta = {}
        items = self._load_outfit_items(row["id"], slot_order=slot_order)
        slots = {it["slot"]: it["garment"]["id"] for it in items}
        return {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "style_tags": _json_loads(row["style_tags_json"], []),
            "scene_type": row["scene_type"],
            "seasons": _json_loads(row["seasons_json"], []),
            "temp_min": float(row["temp_min"]),
            "temp_max": float(row["temp_max"]),
            "collage_media_id": row["collage_media_id"],
            "collage_fingerprint": row["collage_fingerprint"],
            "tryon_media_id": row["tryon_media_id"],
            "detail_media_ids": detail_media_ids,
            "poster_meta": poster_meta,
            "author_name": sanitize_author_name(row["author_name"]) if "author_name" in row.keys() else "",
            "ref_mode": row["ref_mode"] or "both",
            "favorite": bool(row["favorite"]),
            "in_daily_pool": bool(row["in_daily_pool"]),
            "wear_count": int(row["wear_count"] or 0),
            "last_worn_at": float(row["last_worn_at"] or 0.0),
            "slot_order": slot_order,
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
            "items": items,
            "slots": slots,
        }

    def list_outfits(self, *, scene_type: str = "", in_daily_pool: bool | None = None) -> list[dict[str, Any]]:
        # The active portrait may be archived or outside the recent gallery page.
        sql = """SELECT o.*, (
            SELECT p.extra_json FROM photos p
            WHERE o.tryon_media_id != '' AND p.outfit_id=o.id AND p.media_id=o.tryon_media_id
                AND p.mode='portrait' AND p.status!='trash'
            ORDER BY p.created_at DESC LIMIT 1
        ) AS portrait_extra FROM outfits o WHERE 1=1"""
        params: list[Any] = []
        if scene_type:
            sql += " AND scene_type = ?"
            params.append(scene_type)
        if in_daily_pool is not None:
            sql += " AND in_daily_pool = ?"
            params.append(1 if in_daily_pool else 0)
        sql += " ORDER BY favorite DESC, updated_at DESC"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            outfits = []
            for row in rows:
                outfit = self._hydrate_outfit(row)
                extra = _json_loads(row["portrait_extra"], {})
                if isinstance(extra, dict) and isinstance(extra.get("detail_boxes"), dict):
                    outfit["detail_boxes"] = extra["detail_boxes"]
                outfits.append(outfit)
            return outfits

    def get_outfit(self, outfit_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM outfits WHERE id = ?", (str(outfit_id),)
            ).fetchone()
            return self._hydrate_outfit(row) if row is not None else None

    def save_outfit(self, payload: dict[str, Any], slots: dict[str, str]) -> dict[str, Any]:
        now = time.time()
        oid = str(payload.get("id") or "").strip() or f"out_{uuid.uuid4().hex[:10]}"
        style_tags = [str(x).strip() for x in (payload.get("style_tags") or []) if str(x).strip()]
        seasons = [str(x).strip() for x in (payload.get("seasons") or []) if str(x).strip()]
        temp_min = float(payload.get("temp_min") if payload.get("temp_min") is not None else -10.0)
        temp_max = float(payload.get("temp_max") if payload.get("temp_max") is not None else 40.0)
        if temp_min > temp_max:
            temp_min, temp_max = temp_max, temp_min
        ref_mode = str(payload.get("ref_mode") or "both").strip()
        if ref_mode not in ("collage", "tryon_first", "both"):
            ref_mode = "both"

        slot_order = [str(k).strip().lower() for k in (payload.get("slot_order") or []) if str(k).strip()]
        with self._lock:
            existing = self._conn.execute(
                "SELECT created_at, wear_count, last_worn_at, tryon_media_id, author_name FROM outfits WHERE id = ?",
                (oid,),
            ).fetchone()
            created_at = float(existing["created_at"]) if existing else now
            wear_count = int(existing["wear_count"]) if existing else 0
            last_worn_at = float(existing["last_worn_at"]) if existing else 0.0
            tryon_media_id = str(payload.get("tryon_media_id") if "tryon_media_id" in payload else (existing["tryon_media_id"] if existing else "") or "")
            author_name = (
                sanitize_author_name(payload.get("author_name"))
                if "author_name" in payload
                else (sanitize_author_name(existing["author_name"]) if existing else "")
            )
            self._conn.execute(
                """
                INSERT INTO outfits(
                    id, name, description, style_tags_json, scene_type, seasons_json,
                    temp_min, temp_max, collage_media_id, collage_fingerprint,
                    tryon_media_id, ref_mode, favorite, in_daily_pool,
                    wear_count, last_worn_at, slot_order_json, author_name, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    description = excluded.description,
                    style_tags_json = excluded.style_tags_json,
                    scene_type = excluded.scene_type,
                    seasons_json = excluded.seasons_json,
                    temp_min = excluded.temp_min,
                    temp_max = excluded.temp_max,
                    collage_media_id = excluded.collage_media_id,
                    collage_fingerprint = excluded.collage_fingerprint,
                    tryon_media_id = excluded.tryon_media_id,
                    ref_mode = excluded.ref_mode,
                    favorite = excluded.favorite,
                    in_daily_pool = excluded.in_daily_pool,
                    slot_order_json = excluded.slot_order_json,
                    author_name = excluded.author_name,
                    updated_at = excluded.updated_at
                """,
                (
                    oid,
                    str(payload.get("name") or "未命名穿搭").strip(),
                    str(payload.get("description") or "").strip(),
                    _json_dumps(style_tags),
                    str(payload.get("scene_type") or "universal").strip(),
                    _json_dumps(seasons),
                    temp_min,
                    temp_max,
                    str(payload.get("collage_media_id") or "").strip(),
                    str(payload.get("collage_fingerprint") or "").strip(),
                    tryon_media_id,
                    ref_mode,
                    1 if payload.get("favorite") else 0,
                    1 if payload.get("in_daily_pool", True) else 0,
                    wear_count,
                    last_worn_at,
                    _json_dumps(slot_order),
                    author_name,
                    created_at,
                    now,
                ),
            )
            self._conn.execute("DELETE FROM outfit_items WHERE outfit_id = ?", (oid,))
            for slot, gid in slots.items():
                self._conn.execute(
                    "INSERT INTO outfit_items(outfit_id, slot, garment_id) VALUES (?, ?, ?)",
                    (oid, slot, gid),
                )
            self._conn.commit()
        return self.get_outfit(oid) or {}

    def update_outfit_media(
        self,
        outfit_id: str,
        *,
        collage_media_id: str | None = None,
        collage_fingerprint: str | None = None,
        tryon_media_id: str | None = None,
        detail_media_ids: dict[str, str] | None = None,
        poster_meta: dict[str, Any] | None = None,
        ref_mode: str | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        detail_json = _json_dumps(detail_media_ids) if detail_media_ids is not None else None
        poster_json = _json_dumps(poster_meta) if poster_meta is not None else None
        with self._lock:
            row = self._conn.execute("SELECT id FROM outfits WHERE id = ?", (outfit_id,)).fetchone()
            if row is None:
                return None
            self._conn.execute(
                """
                UPDATE outfits SET
                    collage_media_id = COALESCE(?, collage_media_id),
                    collage_fingerprint = COALESCE(?, collage_fingerprint),
                    tryon_media_id = COALESCE(?, tryon_media_id),
                    detail_media_json = COALESCE(?, detail_media_json),
                    poster_meta_json = COALESCE(?, poster_meta_json),
                    ref_mode = COALESCE(?, ref_mode),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    collage_media_id,
                    collage_fingerprint,
                    tryon_media_id,
                    detail_json,
                    poster_json,
                    ref_mode,
                    now,
                    outfit_id,
                ),
            )
            self._conn.commit()
        return self.get_outfit(outfit_id)

    def update_outfit_poster_meta(
        self, outfit_id: str, patch: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Merge poster theme & styling metadata for an outfit."""
        cur = self.get_outfit(outfit_id)
        if cur is None:
            return None
        merged = dict(cur.get("poster_meta") or {})
        for k, v in dict(patch or {}).items():
            if v is not None:
                merged[k] = v
        return self.update_outfit_media(outfit_id, poster_meta=merged)

    def invalidate_collages_for_garment(self, garment_id: str) -> int:
        gid = str(garment_id or "").strip()
        if not gid:
            return 0
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE outfits SET collage_fingerprint = ''
                WHERE id IN (SELECT outfit_id FROM outfit_items WHERE garment_id = ?)
                """,
                (gid,),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def delete_outfit(self, outfit_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM outfits WHERE id = ?", (str(outfit_id),))
            self._conn.commit()
            return cur.rowcount > 0

    def set_active_outfit(self, scope_key: str, outfit_id: str, outfit_date: str = "") -> dict[str, Any] | None:
        scope = str(scope_key or "default").strip() or "default"
        now = time.time()
        with self._lock:
            row = self._conn.execute("SELECT id FROM outfits WHERE id = ?", (outfit_id,)).fetchone()
            if row is None:
                return None
            self._conn.execute(
                """
                INSERT INTO active_outfits(scope_key, outfit_id, outfit_date, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(scope_key) DO UPDATE SET
                    outfit_id = excluded.outfit_id,
                    outfit_date = excluded.outfit_date,
                    updated_at = excluded.updated_at
                """,
                (scope, outfit_id, outfit_date, now),
            )
            self._conn.execute(
                "UPDATE outfits SET wear_count = wear_count + 1, last_worn_at = ? WHERE id = ?",
                (now, outfit_id),
            )
            self._conn.execute(
                """
                UPDATE garments SET wear_count = wear_count + 1, last_worn_at = ?
                WHERE id IN (SELECT garment_id FROM outfit_items WHERE outfit_id = ?)
                """,
                (now, outfit_id),
            )
            self._conn.commit()
        return self.get_active_outfit(scope)

    def get_active_outfit(self, scope_key: str = "default") -> dict[str, Any] | None:
        scope = str(scope_key or "default").strip() or "default"
        with self._lock:
            row = self._conn.execute(
                "SELECT outfit_id, outfit_date, updated_at FROM active_outfits WHERE scope_key = ?",
                (scope,),
            ).fetchone()
            if row is None and scope != "default":
                row = self._conn.execute(
                    "SELECT outfit_id, outfit_date, updated_at FROM active_outfits WHERE scope_key = 'default'"
                ).fetchone()
            if row is None:
                return None
            outfit = self.get_outfit(row["outfit_id"])
            if outfit is None:
                return None
            outfit["active_date"] = row["outfit_date"]
            outfit["worn_at"] = float(row["updated_at"])
            return outfit

    # ---------------- Photos ----------------

    def add_photo(
        self,
        *,
        session_id: str,
        outfit_id: str,
        mode: str,
        media_id: str,
        prompt_used: str = "",
        intent: str = "",
        location_text: str = "",
        target_media_id: str = "",
        provider_name: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pid = f"ph_{uuid.uuid4().hex[:12]}"
        now = time.time()
        extra_str = _json_dumps(extra if isinstance(extra, dict) else {})
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO photos(
                    id, session_id, outfit_id, mode, media_id, prompt_used,
                    intent, location_text, target_media_id, provider_name,
                    status, archived_at, extra_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 0.0, ?, ?)
                """,
                (
                    pid,
                    str(session_id or ""),
                    str(outfit_id or ""),
                    str(mode or "take_photo"),
                    str(media_id),
                    str(prompt_used or ""),
                    str(intent or ""),
                    str(location_text or ""),
                    str(target_media_id or ""),
                    str(provider_name or ""),
                    extra_str,
                    now,
                ),
            )
            self._conn.commit()
        try:
            cap = int(((self.get_settings().get("runtime") or {}).get("max_photos")) or 500)
        except (TypeError, ValueError):
            cap = 500
        self.enforce_photo_cap(max(1, cap))
        return self.get_photo(pid) or {}

    def find_photo_by_media(
        self,
        outfit_id: str,
        media_id: str,
        mode: str = "portrait",
    ) -> dict[str, Any] | None:
        mid = str(media_id or "").strip()
        if not mid:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.*, COALESCE(o.name, '') AS outfit_name
                FROM photos p
                LEFT JOIN outfits o ON o.id = p.outfit_id
                WHERE p.outfit_id = ? AND p.media_id = ? AND p.mode = ?
                ORDER BY p.created_at DESC
                LIMIT 1
                """,
                (str(outfit_id or ""), mid, str(mode or "portrait")),
            ).fetchone()
        return self._row_to_photo(row) if row is not None else None

    def select_outfit_portrait(self, outfit_id: str, photo_id: str) -> dict[str, Any] | None:
        """Switch an outfit's active portrait (plus its detail crops & poster meta) to a saved portrait photo."""
        oid = str(outfit_id or "").strip()
        pid = str(photo_id or "").strip()
        outfit = self.get_outfit(oid)
        photo = self.get_photo(pid)
        if outfit is None or photo is None:
            return None
        if str(photo.get("mode") or "") != "portrait":
            raise ValueError("仅支持切换类型为「套装立绘」的历史影像。")
        if str(photo.get("outfit_id") or "") != oid:
            raise ValueError("该立绘不属于当前套装。")

        if (photo.get("extra") or {}).get("cutout_warning"):
            raise ValueError("此图是未抠图的原图，不能直接设为透明立绘。")

        # Backfill existing legacy portrait if it wasn't archived in photos yet
        cur_mid = str(outfit.get("tryon_media_id") or "").strip()
        if cur_mid and cur_mid != str(photo.get("media_id") or "") and not self.find_photo_by_media(oid, cur_mid, mode="portrait"):
            cur_pm = dict(outfit.get("poster_meta") or {})
            self.add_photo(
                session_id="studio",
                outfit_id=oid,
                mode="portrait",
                media_id=cur_mid,
                intent=str(cur_pm.get("theme_zh") or outfit.get("name") or "历史立绘"),
                location_text="立绘影棚",
                extra={
                    "detail_media_ids": dict(outfit.get("detail_media_ids") or {}),
                    "poster_meta": cur_pm,
                },
            )

        extra = photo.get("extra") if isinstance(photo.get("extra"), dict) else {}
        detail_mids = extra.get("detail_media_ids") if isinstance(extra.get("detail_media_ids"), dict) else {}
        poster_meta = extra.get("poster_meta") if isinstance(extra.get("poster_meta"), dict) else {}
        return self.update_outfit_media(
            oid,
            tryon_media_id=str(photo["media_id"]),
            detail_media_ids=detail_mids,
            poster_meta=poster_meta if poster_meta else (outfit.get("poster_meta") or {}),
        )

    def enforce_photo_cap(self, max_photos: int = 500) -> int:
        """Archive oldest active photos when total active count exceeds ``max_photos``."""
        cap = max(1, int(max_photos or 500))
        now = time.time()
        with self._lock:
            total = int(
                self._conn.execute("SELECT COUNT(*) FROM photos WHERE status = 'active'").fetchone()[0]
            )
            excess = total - cap
            if excess <= 0:
                return 0
            old_ids = [
                row[0]
                for row in self._conn.execute(
                    """
                    SELECT id FROM photos
                    WHERE status = 'active'
                    ORDER BY created_at ASC, rowid ASC
                    LIMIT ?
                    """,
                    (excess,),
                ).fetchall()
            ]
            if not old_ids:
                return 0
            placeholders = ",".join("?" for _ in old_ids)
            self._conn.execute(
                f"UPDATE photos SET status = 'archived', archived_at = ? WHERE id IN ({placeholders})",
                [now, *old_ids],
            )
            self._conn.commit()
            return len(old_ids)

    def _row_to_photo(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        return {
            "id": row["id"],
            "session_id": row["session_id"],
            "outfit_id": row["outfit_id"],
            "outfit_name": row["outfit_name"] if "outfit_name" in keys else "",
            "mode": row["mode"],
            "media_id": row["media_id"],
            "prompt_used": row["prompt_used"],
            "intent": row["intent"],
            "location_text": row["location_text"],
            "target_media_id": row["target_media_id"],
            "provider_name": row["provider_name"],
            "status": str(row["status"] or "active") if "status" in keys else "active",
            "archived_at": float(row["archived_at"] or 0.0) if "archived_at" in keys else 0.0,
            "extra": _json_loads(row["extra_json"], {}) if "extra_json" in keys else {},
            "created_at": float(row["created_at"]),
        }

    def get_photo(self, photo_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.*, COALESCE(o.name, '') AS outfit_name
                FROM photos p
                LEFT JOIN outfits o ON o.id = p.outfit_id
                WHERE p.id = ?
                """,
                (str(photo_id),),
            ).fetchone()
        return self._row_to_photo(row) if row is not None else None

    def list_photos(
        self,
        *,
        outfit_id: str = "",
        mode: str = "",
        status: str = "active",
        limit: int = 120,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT p.*, COALESCE(o.name, '') AS outfit_name
            FROM photos p
            LEFT JOIN outfits o ON o.id = p.outfit_id
            WHERE 1=1
        """
        params: list[Any] = []
        st = str(status or "active").strip().lower()
        if st == "archived":
            sql += " AND p.status IN ('archived', 'trash')"
        elif st == "active":
            sql += " AND p.status = ?"
            params.append(st)
        elif st == "trash":
            sql += " AND p.status = 'trash'"
        if outfit_id:
            sql += " AND p.outfit_id = ?"
            params.append(str(outfit_id))
        if mode:
            sql += " AND p.mode = ?"
            params.append(str(mode))
        if st in ("archived", "trash"):
            sql += " ORDER BY p.archived_at DESC, p.created_at DESC LIMIT ? OFFSET ?"
        else:
            sql += " ORDER BY p.created_at DESC LIMIT ? OFFSET ?"
        params.extend([max(1, min(1000, int(limit))), max(0, int(offset))])
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._row_to_photo(r) for r in rows]

    def count_photos(
        self,
        *,
        outfit_id: str = "",
        mode: str = "",
        status: str = "active",
    ) -> int:
        sql = "SELECT COUNT(*) FROM photos p WHERE 1=1"
        params: list[Any] = []
        st = str(status or "active").strip().lower()
        if st == "archived":
            sql += " AND p.status IN ('archived', 'trash')"
        elif st == "active":
            sql += " AND p.status = ?"
            params.append(st)
        elif st == "trash":
            sql += " AND p.status = 'trash'"
        if outfit_id:
            sql += " AND p.outfit_id = ?"
            params.append(str(outfit_id))
        if mode:
            sql += " AND p.mode = ?"
            params.append(str(mode))
        with self._lock:
            return int(self._conn.execute(sql, params).fetchone()[0])

    def photo_counts(self) -> dict[str, int]:
        counts = {"active": 0, "archived": 0}
        with self._lock:
            for row in self._conn.execute("SELECT status, COUNT(*) FROM photos GROUP BY status").fetchall():
                key = str(row[0] or "active")
                if key == "trash":
                    counts["archived"] += int(row[1])
                elif key in counts:
                    counts[key] += int(row[1])
        return counts

    def delete_photo(self, photo_id: str) -> bool:
        """Move a manually deleted photo into the archive (retains retention days before permanent purge)."""
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "UPDATE photos SET status = 'archived', archived_at = ? WHERE id = ?",
                (now, str(photo_id)),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def restore_photo(self, photo_id: str) -> bool:
        """Restore an archived or trashed photo back to the active journal."""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE photos SET status = 'active', archived_at = 0.0 WHERE id = ?",
                (str(photo_id),),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def purge_photos(
        self,
        *,
        photo_ids: Sequence[str] | None = None,
        status: str = "",
        older_than_days: float | None = None,
    ) -> dict[str, Any]:
        """Permanently delete matching photo DB rows and return orphaned media IDs for disk cleanup."""
        with self._lock:
            if photo_ids:
                clean_ids = [str(x).strip() for x in photo_ids if str(x or "").strip()]
                if not clean_ids:
                    return {"deleted": 0, "media_ids": []}
                placeholders = ",".join("?" for _ in clean_ids)
                rows = self._conn.execute(
                    f"SELECT id, media_id, target_media_id FROM photos WHERE id IN ({placeholders})",
                    clean_ids,
                ).fetchall()
                if not rows:
                    return {"deleted": 0, "media_ids": []}
                self._conn.execute(f"DELETE FROM photos WHERE id IN ({placeholders})", clean_ids)
                self._conn.commit()
            else:
                st = str(status or "").strip().lower()
                if st not in ("archived", "trash"):
                    return {"deleted": 0, "media_ids": []}
                where = "status IN ('archived', 'trash')" if st == "archived" else "status = ?"
                params: list[Any] = [] if st == "archived" else [st]
                if older_than_days is not None:
                    cutoff = time.time() - max(0.0, float(older_than_days)) * 86400.0
                    where += " AND (CASE WHEN archived_at > 0 THEN archived_at ELSE created_at END) <= ?"
                    params.append(cutoff)
                rows = self._conn.execute(
                    f"SELECT id, media_id, target_media_id FROM photos WHERE {where}",
                    params,
                ).fetchall()
                if not rows:
                    return {"deleted": 0, "media_ids": []}
                self._conn.execute(f"DELETE FROM photos WHERE {where}", params)
                self._conn.commit()
        mids: list[str] = []
        for r in rows:
            if r[1]:
                mids.append(str(r[1]))
            if r[2]:
                mids.append(str(r[2]))
        return {"deleted": len(rows), "media_ids": mids}

    def stats(self) -> dict[str, int]:
        counts = self.photo_counts()
        with self._lock:
            g = self._conn.execute("SELECT COUNT(*) FROM garments").fetchone()[0]
            o = self._conn.execute("SELECT COUNT(*) FROM outfits").fetchone()[0]
        return {
            "garments": int(g),
            "outfits": int(o),
            "photos": counts["active"],
            "photos_archived": counts["archived"],
        }

    def referenced_media_ids(self) -> set[str]:
        """Collect all media IDs referenced across profiles, garments, outfits, and photos."""
        refs: set[str] = set()
        with self._lock:
            for row in self._conn.execute("SELECT ref_media_ids_json, primary_ref_media_id, headshots_json FROM profiles"):
                refs.update(_json_loads(row[2], {}).values())
                for mid in _json_loads(row[0], []):
                    if mid:
                        refs.add(str(mid))
                if row[1]:
                    refs.add(str(row[1]))
            for row in self._conn.execute("SELECT media_id, source_media_id FROM garments"):
                for col in row:
                    if col:
                        refs.add(str(col))
            for row in self._conn.execute("SELECT collage_media_id, tryon_media_id, detail_media_json FROM outfits"):
                if row[0]:
                    refs.add(str(row[0]))
                if row[1]:
                    refs.add(str(row[1]))
                details = _json_loads(row[2], {})
                if isinstance(details, dict):
                    for mid in details.values():
                        if mid:
                            refs.add(str(mid))
            for row in self._conn.execute("SELECT media_id, target_media_id, extra_json FROM photos"):
                if row[0]:
                    refs.add(str(row[0]))
                if row[1]:
                    refs.add(str(row[1]))
                extra = _json_loads(row[2], {})
                if isinstance(extra, dict):
                    details = extra.get("detail_media_ids")
                    if isinstance(details, dict):
                        for mid in details.values():
                            if mid:
                                refs.add(str(mid))
        return refs
