"""Content-addressed media asset manager for wardrobe images."""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
import uuid
from pathlib import Path
from typing import Any, Sequence

from PIL import Image

MAX_IMAGE_BYTES = 15 * 1024 * 1024
ALLOWED_CATEGORIES = ("original", "garments", "collages", "tryon", "photos", "refs")
MEDIA_ID_RE = re.compile(r"^(original|garments|collages|tryon|photos|refs)/([a-f0-9]{16,64})\.(png|jpg|jpeg|webp)$")

_DATA_URL_RE = re.compile(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.+)$", re.DOTALL)

_MIME_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}


def detect_image_ext(raw: bytes) -> str:
    """Inspect magic header bytes to determine a safe image extension."""
    if len(raw) < 12:
        raise ValueError("图片数据不完整或长度过短。")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    # Fallback via Pillow verification for edge variants (e.g., BMP/GIF/TIFF -> normalize to PNG)
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img.verify()
        return "png"
    except Exception as exc:
        raise ValueError("不支持或已损坏的图片格式，请上传 PNG、JPG 或 WEBP 图片。") from exc


def normalize_image_bytes(raw: bytes) -> tuple[bytes, str]:
    """Validate magic bytes and normalize unsupported static containers to PNG."""
    if not raw:
        raise ValueError("图片内容为空。")
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("图片体积超出 15 MB 上限。")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return raw, "png"
    if raw.startswith(b"\xff\xd8\xff"):
        return raw, "jpg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return raw, "webp"
    try:
        with Image.open(io.BytesIO(raw)) as img:
            buf = io.BytesIO()
            img.convert("RGBA").save(buf, format="PNG")
            return buf.getvalue(), "png"
    except Exception as exc:
        raise ValueError("不支持或已损坏的图片格式，请上传 PNG、JPG 或 WEBP 图片。") from exc


def decode_data_url(data_url: str) -> bytes:
    """Decode base64 DataURL or raw base64 string into raw image bytes."""
    text = str(data_url or "").strip()
    if not text:
        raise ValueError("未提供图片数据。")
    m = _DATA_URL_RE.match(text)
    b64 = m.group(2) if m else text
    try:
        return base64.b64decode(b64, validate=True)
    except Exception:
        try:
            return base64.b64decode(b64)
        except Exception as exc:
            raise ValueError("图片 Base64 编码解析失败。") from exc


class MediaStore:
    """Manages content-hashed media files inside ``<data_dir>/media/``."""

    def __init__(self, root_dir: Path) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        for cat in ALLOWED_CATEGORIES:
            (self.root_dir / cat).mkdir(parents=True, exist_ok=True)
        self.thumb_dir = self.root_dir / ".thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)

    def save_bytes(self, category: str, raw: bytes) -> str:
        """Persist image bytes under a category and return ``<category>/<sha256_prefix>.<ext>``."""
        cat = str(category or "").strip().lower()
        if cat not in ALLOWED_CATEGORIES:
            raise ValueError(f"非法的媒体目录分类：{category}")
        clean_bytes, ext = normalize_image_bytes(raw)
        digest = hashlib.sha256(clean_bytes).hexdigest()[:32]
        media_id = f"{cat}/{digest}.{ext}"
        target = self.resolve_path(media_id)
        if not target.exists():
            target.write_bytes(clean_bytes)
        return media_id

    def save_data_url(self, category: str, data_url: str) -> str:
        return self.save_bytes(category, decode_data_url(data_url))

    def resolve_path(self, media_id: str) -> Path:
        """Strictly validate ``media_id`` against path traversal before returning a Path."""
        clean = str(media_id or "").strip().replace("\\", "/")
        if not MEDIA_ID_RE.match(clean):
            raise ValueError(f"非法的媒体资源标识：{media_id}")
        candidate = (self.root_dir / clean).resolve()
        if self.root_dir not in candidate.parents:
            raise ValueError("禁止访问媒体目录以外的路径。")
        return candidate

    def exists(self, media_id: str) -> bool:
        try:
            return self.resolve_path(media_id).is_file()
        except ValueError:
            return False

    def read_bytes(self, media_id: str) -> bytes:
        path = self.resolve_path(media_id)
        if not path.is_file():
            raise FileNotFoundError(f"媒体文件不存在：{media_id}")
        return path.read_bytes()

    def read_data_url(self, media_id: str, *, thumb_px: int = 0) -> str:
        """Return ``data:<mime>;base64,...`` for sandboxed WebUI or multimodal APIs."""
        path = self.resolve_path(media_id)
        if not path.is_file():
            raise FileNotFoundError(f"媒体文件不存在：{media_id}")
        ext = path.suffix.lstrip(".").lower()
        if thumb_px and thumb_px > 0:
            thumb_bytes, thumb_mime = self._get_or_create_thumb(media_id, path, int(thumb_px))
            b64 = base64.b64encode(thumb_bytes).decode("ascii")
            return f"data:{thumb_mime};base64,{b64}"
        raw = path.read_bytes()
        mime = _MIME_BY_EXT.get(ext, "image/png")
        b64 = base64.b64encode(raw).decode("ascii")
        return f"data:{mime};base64,{b64}"

    def _get_or_create_thumb(self, media_id: str, source_path: Path, max_px: int) -> tuple[bytes, str]:
        safe_key = hashlib.sha256(f"{media_id}:{max_px}".encode("utf-8")).hexdigest()[:24]
        thumb_path = self.thumb_dir / f"{safe_key}.webp"
        if thumb_path.is_file():
            try:
                cached = thumb_path.read_bytes()
                if len(cached) >= 16 and cached[:4] == b"RIFF" and cached[8:12] == b"WEBP":
                    return cached, "image/webp"
            except OSError:
                pass
            try:
                thumb_path.unlink(missing_ok=True)
            except OSError:
                pass

        with Image.open(source_path) as img:
            copy = img.copy()
            if copy.mode not in ("RGB", "RGBA"):
                copy = copy.convert("RGBA")
            copy.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            try:
                copy.save(buf, format="WEBP", quality=86)
                data = buf.getvalue()
                mime = "image/webp"
            except Exception:
                buf = io.BytesIO()
                copy.save(buf, format="PNG", optimize=True)
                return buf.getvalue(), "image/png"

        # Atomic write via temp file + os.replace to prevent torn reads under concurrency
        tmp_path = self.thumb_dir / f".{safe_key}.{uuid.uuid4().hex[:8]}.tmp"
        try:
            tmp_path.write_bytes(data)
            os.replace(tmp_path, thumb_path)
        except OSError:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        return data, mime

    def list_assets(
        self,
        *,
        categories: Sequence[str] = ("refs", "photos", "tryon", "original"),
        limit: int = 60,
    ) -> list[dict[str, Any]]:
        """List stored image assets ordered from newest to oldest."""
        valid_exts = {".png", ".jpg", ".jpeg", ".webp"}
        rows: list[dict[str, Any]] = []
        for raw_cat in categories:
            cat = str(raw_cat or "").strip().lower()
            if cat not in ALLOWED_CATEGORIES:
                continue
            folder = self.root_dir / cat
            if not folder.is_dir():
                continue
            for file in folder.iterdir():
                if not file.is_file() or file.suffix.lower() not in valid_exts:
                    continue
                try:
                    mtime = float(file.stat().st_mtime)
                except OSError:
                    continue
                rows.append({"media_id": f"{cat}/{file.name}", "category": cat, "updated_at": mtime})
        rows.sort(key=lambda x: x["updated_at"], reverse=True)
        return rows[: max(1, min(int(limit or 60), 200))]

    def cleanup_orphans(self, active_ids: set[str]) -> dict[str, int]:
        """Remove unreferenced files in media folders and rebuild thumb cache."""
        removed = 0
        kept = 0
        for cat in ALLOWED_CATEGORIES:
            folder = self.root_dir / cat
            if not folder.is_dir():
                continue
            for file in folder.iterdir():
                if not file.is_file():
                    continue
                mid = f"{cat}/{file.name}"
                if mid not in active_ids:
                    try:
                        file.unlink()
                        removed += 1
                    except OSError:
                        pass
                else:
                    kept += 1
        # Purge stale thumbs
        for thumb in self.thumb_dir.iterdir():
            if thumb.is_file():
                try:
                    thumb.unlink()
                except OSError:
                    pass
        return {"removed": removed, "kept": kept}

    def delete_unreferenced(
        self,
        candidate_ids: Sequence[str],
        referenced_ids: set[str],
    ) -> dict[str, int]:
        """Physically delete unreferenced candidate image files and matching thumb caches."""
        removed_files = 0
        freed_bytes = 0
        common_thumbs = (120, 180, 240, 280, 320, 360, 480, 520, 640, 720, 768, 960, 1200)
        for mid in {str(x or "").strip() for x in (candidate_ids or ()) if str(x or "").strip()}:
            if mid in referenced_ids:
                continue
            try:
                path = self.resolve_path(mid)
            except ValueError:
                continue
            if path.is_file():
                try:
                    size = path.stat().st_size
                    path.unlink()
                    removed_files += 1
                    freed_bytes += int(size)
                except OSError:
                    pass
            for px in common_thumbs:
                safe_key = hashlib.sha256(f"{mid}:{px}".encode("utf-8")).hexdigest()[:24]
                thumb_path = self.thumb_dir / f"{safe_key}.webp"
                if thumb_path.is_file():
                    try:
                        freed_bytes += int(thumb_path.stat().st_size)
                        thumb_path.unlink()
                    except OSError:
                        pass
        return {"removed_files": removed_files, "freed_bytes": freed_bytes}
