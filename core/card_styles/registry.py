"""Pluggable Card Style Registry for Collectible Garment & Outfit Cards.

Developers can add custom card templates without modifying plugin source code by
dropping a Python file into ``<plugin_data_dir>/card_styles/*.py`` and decorating
a layer-builder function with ``@register_card_style(...)``.
"""

from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

from ..collage import _load_font, resolve_cjk_font_path

CARD_W = 900
CARD_H = 1350


@dataclass
class CardRenderContext:
    """Self-contained drawing context passed to every card style renderer."""

    kind_label: str  # "LOOKBOOK" (outfit) | "GARMENT" (single garment)
    title: str
    subtitle: str
    swatches: list[str]
    is_portrait: bool
    author_name: str
    model_name: str
    card_w: int = CARD_W
    card_h: int = CARD_H

    @property
    def is_garment(self) -> bool:
        return self.kind_label == "GARMENT"

    @property
    def accent_rgb(self) -> tuple[int, int, int]:
        return self.parse_hex_rgb(self.swatches[0] if self.swatches else "#9A7B56")

    @staticmethod
    def parse_hex_rgb(hex_color: str, fallback: tuple[int, int, int] = (154, 123, 86)) -> tuple[int, int, int]:
        h = str(hex_color or "").strip().lstrip("#")
        if len(h) == 6:
            try:
                return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
            except ValueError:
                pass
        return fallback

    @staticmethod
    def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        return _load_font(size)

    @staticmethod
    def load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        path = resolve_cjk_font_path("bold")
        if path:
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
        return _load_font(size)

    @staticmethod
    def load_serif_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        path = resolve_cjk_font_path("serif")
        if path:
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
        return _load_font(size)

    @staticmethod
    def ellipsis_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> str:
        clean = " ".join(str(text or "").split())
        if not clean:
            return ""
        if draw.textbbox((0, 0), clean, font=font)[2] <= max_width:
            return clean
        out = clean
        while out and draw.textbbox((0, 0), out + "…", font=font)[2] > max_width:
            out = out[:-1]
        return (out or "") + "…"


CardLayerRenderer = Callable[[CardRenderContext], tuple[Image.Image, Image.Image, float, int]]


@dataclass(frozen=True)
class CardStyleSpec:
    """Metadata and renderer for a registered collectible card style."""

    id: str
    name: str
    render: CardLayerRenderer
    target: str = "both"  # "both" | "outfit" | "garment"
    description: str = ""
    author: str = "Official"
    builtin: bool = False
    order: int = 100

    def supports(self, kind: str) -> bool:
        k = str(kind or "").strip().lower()
        if not k or self.target == "both":
            return True
        if k in ("lookbook", "outfit"):
            return self.target == "outfit"
        if k == "garment":
            return self.target == "garment"
        return True

    def to_meta(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "target": self.target,
            "description": self.description,
            "author": self.author,
            "builtin": self.builtin,
            "order": self.order,
        }


_REGISTRY: dict[str, CardStyleSpec] = {}


def register_card_style(
    style_id: str,
    name: str,
    *,
    target: str = "both",
    description: str = "",
    author: str = "Community",
    builtin: bool = False,
    order: int = 100,
) -> Callable[[CardLayerRenderer], CardLayerRenderer]:
    """Decorator registering a custom card style renderer."""
    clean_id = str(style_id or "").strip()
    if not clean_id:
        raise ValueError("style_id must not be empty")
    clean_target = str(target or "both").strip().lower()
    if clean_target not in ("both", "outfit", "garment"):
        clean_target = "both"

    def decorator(fn: CardLayerRenderer) -> CardLayerRenderer:
        _REGISTRY[clean_id] = CardStyleSpec(
            id=clean_id,
            name=str(name or clean_id).strip(),
            render=fn,
            target=clean_target,
            description=str(description or "").strip(),
            author=str(author or "Community").strip(),
            builtin=bool(builtin),
            order=int(order),
        )
        return fn

    return decorator


def get_card_style(style_id: str, kind: str = "") -> CardStyleSpec | None:
    key = str(style_id or "").strip()
    spec = _REGISTRY.get(key)
    if spec is not None and spec.supports(kind):
        return spec
    return None


def list_card_styles(kind: str = "") -> list[dict[str, Any]]:
    items = [spec for spec in _REGISTRY.values() if spec.supports(kind)]
    items.sort(key=lambda s: (0 if s.builtin else 1, s.order, s.id))
    return [s.to_meta() for s in items]


def unregister_card_style(style_id: str) -> None:
    _REGISTRY.pop(str(style_id or "").strip(), None)


def load_external_card_styles(styles_dir: Path, logger: Any = None) -> list[str]:
    """Safely discover and import external ``*.py`` card style scripts from ``styles_dir``."""
    loaded: list[str] = []
    try:
        styles_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        return loaded
    for py_file in sorted(styles_dir.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        mod_name = f"solis_wardrobe_ext_card_style_{py_file.stem}"
        try:
            before_ids = set(_REGISTRY.keys())
            spec = importlib.util.spec_from_file_location(mod_name, str(py_file))
            if spec is None or spec.loader is None:
                continue
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)
            after_ids = set(_REGISTRY.keys())
            added = sorted(after_ids - before_ids)
            loaded.extend(added or [py_file.stem])
        except Exception as exc:
            if logger is not None:
                try:
                    logger.warning(f"[solis_wardrobe] 加载自定义卡面脚本 {py_file.name} 失败：{exc}")
                except Exception:
                    pass
    return loaded
