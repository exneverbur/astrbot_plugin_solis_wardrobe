"""Card Style Registry for Collectible Garment & Outfit Cards.

Built-in card templates are registered statically via ``@register_card_style(...)``.
Community card templates can be placed in ``<data_dir>/card_styles/`` as declarative
JSON descriptors (``*.json`` or ``<style_dir>/style.json``) with optional local PNG/JPG/WebP
background/foreground layers — zero Python code execution.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont, ImageOps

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


_STYLE_ID_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _resolve_color_rgba(
    raw: Any,
    ctx: CardRenderContext,
    fallback: tuple[int, int, int, int] = (0, 0, 0, 0),
) -> tuple[int, int, int, int]:
    """Parse ``#RRGGBB``, ``#RRGGBBAA``, ``[r,g,b(,a)]``, ``accent(:alpha)``, or ``swatch:N(:alpha)``."""
    if raw is None or raw == "":
        return fallback
    if isinstance(raw, (list, tuple)):
        if len(raw) >= 3:
            try:
                r = max(0, min(255, int(raw[0])))
                g = max(0, min(255, int(raw[1])))
                b = max(0, min(255, int(raw[2])))
                a = max(0, min(255, int(raw[3]))) if len(raw) >= 4 else 255
                return (r, g, b, a)
            except (TypeError, ValueError):
                return fallback
        return fallback
    s = str(raw).strip()
    if not s or s.lower() == "transparent":
        return (0, 0, 0, 0)
    low = s.lower()
    if low.startswith("accent"):
        parts = low.split(":")
        alpha = 255
        if len(parts) >= 2:
            try:
                alpha = max(0, min(255, int(parts[1])))
            except ValueError:
                alpha = 255
        r, g, b = ctx.accent_rgb
        return (r, g, b, alpha)
    if low.startswith("swatch:"):
        parts = low.split(":")
        idx = 0
        alpha = 255
        try:
            idx = max(0, int(parts[1]))
        except (IndexError, ValueError):
            idx = 0
        if len(parts) >= 3:
            try:
                alpha = max(0, min(255, int(parts[2])))
            except ValueError:
                alpha = 255
        hex_c = ctx.swatches[idx] if idx < len(ctx.swatches) else (ctx.swatches[0] if ctx.swatches else "#9A7B56")
        r, g, b = ctx.parse_hex_rgb(hex_c)
        return (r, g, b, alpha)
    h = s.lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)
        except ValueError:
            return fallback
    if len(h) == 8:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), int(h[6:8], 16))
        except ValueError:
            return fallback
    return fallback


def _safe_asset_path(base_dir: Path, rel_path: str) -> Path | None:
    """Resolve a relative asset path strictly inside ``base_dir`` (prevents path traversal)."""
    rel = str(rel_path or "").strip()
    if not rel:
        return None
    try:
        root = base_dir.resolve()
        candidate = (root / rel).resolve()
        if not candidate.is_relative_to(root):
            return None
        if candidate.is_file() and candidate.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            return candidate
    except Exception:
        return None
    return None


def _draw_linear_gradient(
    img: Image.Image,
    c1: tuple[int, int, int, int],
    c2: tuple[int, int, int, int],
    direction: str = "vertical",
) -> None:
    w, h = img.size
    draw = ImageDraw.Draw(img)
    if str(direction or "").lower() == "horizontal":
        span = max(1, w - 1)
        for x in range(w):
            t = x / span
            col = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(4))
            draw.line([(x, 0), (x, h)], fill=col)
    else:
        span = max(1, h - 1)
        for y in range(h):
            t = y / span
            col = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(4))
            draw.line([(0, y), (w, y)], fill=col)


def _format_card_template_text(raw: str, ctx: CardRenderContext) -> str:
    credits_parts = [
        p
        for p in (
            f"BY {ctx.author_name}" if ctx.author_name else "",
            f"MODEL {ctx.model_name}" if ctx.model_name else "",
        )
        if p
    ]
    mapping = {
        "{title}": str(ctx.title or ""),
        "{subtitle}": str(ctx.subtitle or ""),
        "{kind_label}": str(ctx.kind_label or ""),
        "{author}": str(ctx.author_name or ""),
        "{model}": str(ctx.model_name or ""),
        "{credits}": " / ".join(credits_parts),
    }
    out = str(raw or "")
    for k, v in mapping.items():
        if k in out:
            out = out.replace(k, v)
    return out


def _render_declarative_layer(
    layer_spec: dict[str, Any],
    ctx: CardRenderContext,
    base_dir: Path,
    *,
    default_fill: tuple[int, int, int, int],
) -> Image.Image:
    w, h = ctx.card_w, ctx.card_h
    fill = _resolve_color_rgba(layer_spec.get("color"), ctx, default_fill)
    canvas = Image.new("RGBA", (w, h), fill)

    grad = layer_spec.get("gradient")
    if isinstance(grad, dict):
        c1 = _resolve_color_rgba(grad.get("from"), ctx, fill)
        c2 = _resolve_color_rgba(grad.get("to"), ctx, c1)
        _draw_linear_gradient(canvas, c1, c2, str(grad.get("direction") or "vertical"))

    bg_img_rel = str(layer_spec.get("image") or "").strip()
    if bg_img_rel:
        asset = _safe_asset_path(base_dir, bg_img_rel)
        if asset is not None:
            try:
                with Image.open(asset) as im:
                    fitted = ImageOps.fit(im.convert("RGBA"), (w, h), method=Image.Resampling.LANCZOS)
                canvas = Image.alpha_composite(canvas, fitted)
            except Exception:
                pass

    elements = layer_spec.get("elements")
    if not isinstance(elements, list):
        return canvas

    draw = ImageDraw.Draw(canvas)
    for elem in elements[:120]:
        if not isinstance(elem, dict):
            continue
        etype = str(elem.get("type") or "").strip().lower()
        if etype in ("rect", "rounded_rect"):
            box = elem.get("box")
            if not (isinstance(box, list) and len(box) == 4):
                continue
            try:
                coords = [int(box[0]), int(box[1]), int(box[2]), int(box[3])]
            except (TypeError, ValueError):
                continue
            efill = _resolve_color_rgba(elem.get("fill"), ctx, (0, 0, 0, 0)) if elem.get("fill") is not None else None
            eout = _resolve_color_rgba(elem.get("outline"), ctx, (0, 0, 0, 0)) if elem.get("outline") is not None else None
            ew = max(1, int(elem.get("width") or 1))
            if etype == "rounded_rect":
                rad = max(0, int(elem.get("radius") or 12))
                draw.rounded_rectangle(coords, radius=rad, fill=efill, outline=eout, width=ew)
            else:
                draw.rectangle(coords, fill=efill, outline=eout, width=ew)
        elif etype == "ellipse":
            box = elem.get("box")
            if not (isinstance(box, list) and len(box) == 4):
                continue
            try:
                coords = [int(box[0]), int(box[1]), int(box[2]), int(box[3])]
            except (TypeError, ValueError):
                continue
            efill = _resolve_color_rgba(elem.get("fill"), ctx, (0, 0, 0, 0)) if elem.get("fill") is not None else None
            eout = _resolve_color_rgba(elem.get("outline"), ctx, (0, 0, 0, 0)) if elem.get("outline") is not None else None
            ew = max(1, int(elem.get("width") or 1))
            draw.ellipse(coords, fill=efill, outline=eout, width=ew)
        elif etype == "line":
            pts = elem.get("points")
            if not (isinstance(pts, list) and len(pts) == 4):
                continue
            try:
                coords = [int(pts[0]), int(pts[1]), int(pts[2]), int(pts[3])]
            except (TypeError, ValueError):
                continue
            efill = _resolve_color_rgba(elem.get("fill"), ctx, (255, 255, 255, 180))
            ew = max(1, int(elem.get("width") or 2))
            draw.line(coords, fill=efill, width=ew)
        elif etype == "image":
            asset = _safe_asset_path(base_dir, str(elem.get("src") or ""))
            if asset is None:
                continue
            box = elem.get("box")
            if isinstance(box, list) and len(box) == 4:
                try:
                    x1, y1, x2, y2 = int(box[0]), int(box[1]), int(box[2]), int(box[3])
                    tw, th = max(1, x2 - x1), max(1, y2 - y1)
                except (TypeError, ValueError):
                    continue
            else:
                try:
                    x1 = int(elem.get("x") or 0)
                    y1 = int(elem.get("y") or 0)
                    tw = max(1, int(elem.get("w") or 120))
                    th = max(1, int(elem.get("h") or 120))
                except (TypeError, ValueError):
                    continue
            try:
                with Image.open(asset) as im:
                    patch = im.convert("RGBA").resize((tw, th), Image.Resampling.LANCZOS)
                opacity = float(elem.get("opacity", 1.0))
                if 0.0 <= opacity < 1.0:
                    alpha_ch = patch.getchannel("A").point(lambda v: int(v * opacity))
                    patch.putalpha(alpha_ch)
                canvas.alpha_composite(patch, (x1, y1))
                draw = ImageDraw.Draw(canvas)
            except Exception:
                pass
        elif etype == "swatches":
            try:
                sx = int(elem.get("x") or 80)
                sy = int(elem.get("y") or 1240)
                rad = max(3, int(elem.get("radius") or 10))
                gap = max(2, int(elem.get("gap") or 28))
                max_c = max(1, min(8, int(elem.get("max_count") or 4)))
            except (TypeError, ValueError):
                continue
            eout = _resolve_color_rgba(elem.get("outline"), ctx, (255, 255, 255, 180)) if elem.get("outline") is not None else None
            for i, sw in enumerate((ctx.swatches or [])[:max_c]):
                r, g, b = ctx.parse_hex_rgb(sw)
                cx = sx + i * gap
                draw.ellipse([cx - rad, sy - rad, cx + rad, sy + rad], fill=(r, g, b, 255), outline=eout, width=1)
        elif etype == "text":
            txt = _format_card_template_text(str(elem.get("text") or ""), ctx).strip()
            if not txt and elem.get("skip_if_empty", True):
                continue
            if elem.get("uppercase"):
                txt = txt.upper()
            max_chars = int(elem.get("max_chars") or 0)
            if max_chars > 0 and len(txt) > max_chars:
                txt = txt[:max_chars]
            size = max(10, min(160, int(elem.get("size") or 24)))
            fkind = str(elem.get("font") or "regular").strip().lower()
            if fkind == "bold":
                font = ctx.load_bold_font(size)
            elif fkind == "serif":
                font = ctx.load_serif_font(size)
            else:
                font = ctx.load_font(size)
            max_w = int(elem.get("max_width") or 0)
            if max_w > 0:
                txt = ctx.ellipsis_text(draw, txt, font, max_w)
            try:
                tx = int(elem.get("x") or 0)
                ty = int(elem.get("y") or 0)
            except (TypeError, ValueError):
                continue
            tfill = _resolve_color_rgba(elem.get("fill"), ctx, (255, 255, 255, 255))
            anchor = str(elem.get("anchor") or "").strip() or None
            if anchor:
                try:
                    draw.text((tx, ty), txt, fill=tfill, font=font, anchor=anchor)
                except Exception:
                    draw.text((tx, ty), txt, fill=tfill, font=font)
            else:
                draw.text((tx, ty), txt, fill=tfill, font=font)

    return canvas


def _build_json_card_renderer(spec_data: dict[str, Any], base_dir: Path) -> CardLayerRenderer:
    bg_spec = spec_data.get("background") if isinstance(spec_data.get("background"), dict) else {}
    fg_spec = spec_data.get("foreground") if isinstance(spec_data.get("foreground"), dict) else {}
    hero_cfg = spec_data.get("hero_fill")
    bias_cfg = spec_data.get("y_bias_px")

    def _render(ctx: CardRenderContext) -> tuple[Image.Image, Image.Image, float, int]:
        bg = _render_declarative_layer(bg_spec, ctx, base_dir, default_fill=(18, 22, 32, 255))
        fg = _render_declarative_layer(fg_spec, ctx, base_dir, default_fill=(0, 0, 0, 0))
        if isinstance(hero_cfg, dict):
            h_fill = float(hero_cfg.get("portrait" if ctx.is_portrait else "garment", 0.90 if ctx.is_portrait else 0.78))
        elif isinstance(hero_cfg, (int, float)):
            h_fill = float(hero_cfg)
        else:
            h_fill = 0.90 if ctx.is_portrait else 0.78
        h_fill = max(0.45, min(1.05, h_fill))

        if isinstance(bias_cfg, dict):
            y_bias = int(bias_cfg.get("portrait" if ctx.is_portrait else "garment", -60))
        elif isinstance(bias_cfg, (int, float)):
            y_bias = int(bias_cfg)
        else:
            y_bias = -60
        return bg, fg, h_fill, y_bias

    return _render


def load_external_card_styles(styles_dir: Path, logger: Any = None) -> list[str]:
    """Load safe declarative JSON (+ optional PNG/JPG/WebP assets) card styles from ``styles_dir``.

    Supports both:
    - ``<styles_dir>/<style_id>.json``
    - ``<styles_dir>/<style_id>/style.json`` (with relative image assets inside that folder)

    Never executes external Python scripts.
    """
    loaded: list[str] = []
    if not styles_dir or not styles_dir.is_dir():
        return loaded

    entries: list[tuple[Path, Path]] = []
    for p in sorted(styles_dir.iterdir()):
        if p.name.startswith(".") or p.name.startswith("_"):
            continue
        if p.is_file() and p.suffix.lower() == ".json":
            entries.append((p, styles_dir))
        elif p.is_dir():
            manifest = p / "style.json"
            if manifest.is_file():
                entries.append((manifest, p))

    for json_path, asset_root in entries:
        try:
            raw = json.loads(json_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
            default_id = asset_root.name if json_path.name == "style.json" else json_path.stem
            style_id = _STYLE_ID_RE.sub("_", str(raw.get("id") or default_id).strip()).strip("_")
            if not style_id:
                continue
            existing = _REGISTRY.get(style_id)
            if existing is not None and existing.builtin:
                continue
            renderer = _build_json_card_renderer(raw, asset_root)
            register_card_style(
                style_id,
                name=str(raw.get("name") or style_id).strip(),
                target=str(raw.get("target") or "both").strip(),
                description=str(raw.get("description") or "").strip(),
                author=str(raw.get("author") or "Community").strip(),
                builtin=False,
                order=int(raw.get("order") or 100),
            )(renderer)
            loaded.append(style_id)
        except Exception as exc:
            if logger is not None:
                logger.warning(f"[solis_wardrobe] 加载外部 JSON 卡面模板失败 ({json_path.name}): {exc}")
    if loaded and logger is not None:
        logger.info(f"[solis_wardrobe] 已加载 {len(loaded)} 个外部声明式卡面模板：{', '.join(loaded)}")
    return loaded
