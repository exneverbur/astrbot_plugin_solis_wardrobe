"""Dynamic Editorial Outfit Reference Sheet (collage) generator via Pillow."""

from __future__ import annotations

import colorsys
import functools
import hashlib
import io
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .constants import GARMENT_COLOR_FAMILIES, slot_map_from_defs
from .media import MediaStore

# Warm Atelier palette matching Lookbook frontend & neutral garment backgrounds
CANVAS_BG = (250, 248, 245)       # #FAF8F5
CARD_BG = (255, 255, 255)         # #FFFFFF
CARD_INNER_BG = (247, 247, 248)   # #F7F7F8
HAIRLINE = (224, 217, 206)        # #E0D9CE
INK_DARK = (28, 25, 23)           # #1C1917
INK_MUTED = (104, 96, 88)         # #686058
ACCENT_BG = (42, 37, 34)          # #2A2522
ACCENT_TEXT = (250, 248, 245)     # #FAF8F5
GOLD_LINE = (154, 123, 86)        # #9A7B56

_PLUGIN_FONTS_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"

_FONT_CANDIDATES_BY_FAMILY: dict[str, tuple[str, ...]] = {
    "sans": (
        # Windows
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\Deng.ttf",
        # macOS
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        # Linux / Docker
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
    ),
    "serif": (
        # Windows
        r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\STSONG.TTF",
        r"C:\Windows\Fonts\msyh.ttc",
        # macOS
        "/System/Library/Fonts/Songti.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        # Linux / Docker
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ),
    "bold": (
        # Windows
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\Dengb.ttf",
        # macOS
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        # Linux / Docker
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ),
}

_CJK_SCAN_KEYWORDS = ("cjk", "noto", "wqy", "sourcehan", "pingfang", "yahei", "simsun", "simhei", "song", "hei", "ukai", "uming", "droidsansfallback")


def _scan_bundled_or_linux_cjk_font(family: str) -> str | None:
    if _PLUGIN_FONTS_DIR.is_dir():
        exts = {".ttf", ".otf", ".ttc"}
        files = sorted(p for p in _PLUGIN_FONTS_DIR.iterdir() if p.is_file() and p.suffix.lower() in exts)
        if files:
            want_serif = family == "serif"
            want_bold = family == "bold"
            for p in files:
                low = p.name.lower()
                if want_serif and any(k in low for k in ("serif", "song", "ming")):
                    return str(p)
                if want_bold and any(k in low for k in ("bold", "heavy", "black")):
                    return str(p)
            return str(files[0])
    # Fallback scan for stripped Linux / Docker containers with non-standard CJK font locations
    for root in (Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if not root.is_dir():
            continue
        try:
            for p in root.rglob("*"):
                if p.is_file() and p.suffix.lower() in {".ttf", ".otf", ".ttc"}:
                    low = p.name.lower()
                    if any(kw in low for kw in _CJK_SCAN_KEYWORDS):
                        return str(p)
        except Exception:
            continue
    return None


@functools.lru_cache(maxsize=8)
def resolve_cjk_font_path(family: str = "sans") -> str | None:
    env_font = (os.environ.get("SOLIS_WARDROBE_FONT") or "").strip()
    if env_font and Path(env_font).is_file():
        return env_font
    # Priority 1: plugin bundled / user-dropped assets/fonts/ directory
    if _PLUGIN_FONTS_DIR.is_dir():
        bundled = _scan_bundled_or_linux_cjk_font(family)
        if bundled:
            return bundled
    # Priority 2: standard OS font paths
    for candidate in _FONT_CANDIDATES_BY_FAMILY.get(family, _FONT_CANDIDATES_BY_FAMILY["sans"]):
        if Path(candidate).is_file():
            return candidate
    if family != "sans":
        for candidate in _FONT_CANDIDATES_BY_FAMILY["sans"]:
            if Path(candidate).is_file():
                return candidate
    # Priority 3: recursive Linux font scan
    return _scan_bundled_or_linux_cjk_font(family)


def check_cjk_font_status() -> dict[str, Any]:
    """Report whether CJK TrueType fonts are available for crisp Chinese card & collage rendering."""
    sans = resolve_cjk_font_path("sans") or ""
    serif = resolve_cjk_font_path("serif") or ""
    ok = bool(sans or serif)
    return {
        "ok": ok,
        "sans_path": Path(sans).name if sans else "",
        "serif_path": Path(serif).name if serif else "",
        "hint": ""
        if ok
        else "当前运行环境未检测到中文字体，可将任意 .ttf / .otf / .ttc 中文字体放入插件 assets/fonts/ 目录或配置 SOLIS_WARDROBE_FONT 环境变量后重载生效。",
    }


def _find_font_path() -> str | None:
    return resolve_cjk_font_path("sans")


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = resolve_cjk_font_path("sans")
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _order_items(
    items: Sequence[dict[str, Any]],
    *,
    slot_defs: Sequence[Mapping[str, Any]] | None = None,
    slot_order: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    smap = slot_map_from_defs(slot_defs)
    default_order = {k: idx for idx, k in enumerate(smap.keys())}
    custom_order = {str(k).strip().lower(): idx for idx, k in enumerate(slot_order or ())}

    normalized: list[dict[str, Any]] = []
    for item in items:
        garment = item.get("garment") if isinstance(item.get("garment"), dict) else item
        slot = str(item.get("slot") or garment.get("slot") or "top").lower()
        normalized.append({"slot": slot, "garment": garment})

    normalized.sort(
        key=lambda x: (
            0 if x["slot"] in custom_order else 1,
            custom_order.get(x["slot"], 999),
            default_order.get(x["slot"], 999),
        )
    )
    return normalized


def compute_collage_fingerprint(
    outfit_name: str,
    items: Sequence[dict[str, Any]],
    *,
    slot_order: Sequence[str] | None = None,
) -> str:
    """Deterministic fingerprint for caching outfit collages (order-sensitive when slot_order given)."""
    if slot_order:
        seq = [
            (
                str(it.get("slot") or ""),
                str((it.get("garment") or {}).get("id") or it.get("id") or ""),
                str((it.get("garment") or {}).get("media_id") or it.get("media_id") or ""),
                str((it.get("garment") or {}).get("name") or it.get("name") or ""),
            )
            for it in _order_items(items, slot_order=slot_order)
        ]
    else:
        seq = sorted(
            (
                str(it.get("slot") or ""),
                str((it.get("garment") or {}).get("id") or it.get("id") or ""),
                str((it.get("garment") or {}).get("media_id") or it.get("media_id") or ""),
                str((it.get("garment") or {}).get("name") or it.get("name") or ""),
            )
            for it in items
        )
    payload = f"{outfit_name}|" + "|".join(":".join(row) for row in seq)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _layout_boxes(
    count: int, x0: int, y0: int, width: int, height: int, gap: int
) -> list[tuple[int, int, int, int]]:
    """Compute grid cell bounding boxes dynamically based on garment count."""
    if count <= 0:
        return []
    if count == 1:
        return [(x0, y0, x0 + width, y0 + height)]
    if count == 2:
        col_w = (width - gap) // 2
        return [
            (x0, y0, x0 + col_w, y0 + height),
            (x0 + col_w + gap, y0, x0 + width, y0 + height),
        ]
    if count == 3:
        left_w = int((width - gap) * 0.56)
        right_x = x0 + left_w + gap
        row_h = (height - gap) // 2
        return [
            (x0, y0, x0 + left_w, y0 + height),
            (right_x, y0, x0 + width, y0 + row_h),
            (right_x, y0 + row_h + gap, x0 + width, y0 + height),
        ]
    if count == 4:
        cols, rows = 2, 2
    elif count <= 6:
        cols, rows = 3, 2
    elif count <= 8:
        cols, rows = 4, 2
    else:
        cols = 4
        rows = (count + cols - 1) // cols

    cell_w = (width - gap * (cols - 1)) // cols
    cell_h = (height - gap * (rows - 1)) // rows
    boxes: list[tuple[int, int, int, int]] = []
    for idx in range(count):
        r = idx // cols
        c = idx % cols
        if r == rows - 1:
            rem = count - (rows - 1) * cols
            if 0 < rem < cols:
                span_w = (width - gap * (rem - 1)) // rem
                cx0 = x0 + c * (span_w + gap)
                cy0 = y0 + r * (cell_h + gap)
                boxes.append((cx0, cy0, cx0 + span_w, cy0 + cell_h))
                continue
        cx0 = x0 + c * (cell_w + gap)
        cy0 = y0 + r * (cell_h + gap)
        boxes.append((cx0, cy0, cx0 + cell_w, cy0 + cell_h))
    return boxes


def _truncate_to_width(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    if draw.textlength(clean, font=font) <= max_w:
        return clean
    while len(clean) > 1 and draw.textlength(clean + "…", font=font) > max_w:
        clean = clean[:-1]
    return clean + "…"


def render_outfit_collage_bytes(
    outfit_name: str,
    items: Sequence[dict[str, Any]],
    media_store: MediaStore,
    *,
    slot_defs: Sequence[Mapping[str, Any]] | None = None,
    slot_order: Sequence[str] | None = None,
    width: int = 1200,
    height: int = 960,
) -> bytes:
    """Render an editorial Outfit Reference Sheet PNG respecting configurable slots & drag order."""
    smap = slot_map_from_defs(slot_defs)
    normalized = _order_items(items, slot_defs=slot_defs, slot_order=slot_order)

    canvas = Image.new("RGB", (width, height), CANVAS_BG)
    draw = ImageDraw.Draw(canvas)

    font_title = _load_font(26)
    font_sub = _load_font(15)
    font_badge = _load_font(15)
    font_label = _load_font(17)
    font_desc = _load_font(13)

    margin = 44
    header_h = 84

    draw.text((margin, 24), "OUTFIT REFERENCE SHEET", fill=GOLD_LINE, font=font_sub)
    title_text = _truncate_to_width(draw, outfit_name or "今日穿搭组合", font_title, width - margin * 2 - 220)
    draw.text((margin, 46), title_text, fill=INK_DARK, font=font_title)

    count_label = f"{len(normalized)} PIECES"
    cw = draw.textlength(count_label, font=font_sub)
    draw.text((width - margin - cw, 50), count_label, fill=INK_MUTED, font=font_sub)
    draw.line([(margin, header_h), (width - margin, header_h)], fill=HAIRLINE, width=2)

    grid_top = header_h + 24
    grid_h = height - grid_top - margin
    grid_w = width - margin * 2
    boxes = _layout_boxes(len(normalized), margin, grid_top, grid_w, grid_h, gap=20)

    for entry, box in zip(normalized, boxes):
        x0, y0, x1, y1 = box
        slot = entry["slot"]
        garment = entry["garment"]
        slot_def = smap.get(slot)
        badge_text = f"{slot_def['badge_en']} · {slot_def['label_zh']}" if slot_def else slot.upper()

        draw.rounded_rectangle([x0, y0, x1, y1], radius=14, fill=CARD_BG, outline=HAIRLINE, width=2)

        footer_h = 58
        img_pad = 14
        ix0, iy0 = x0 + img_pad, y0 + img_pad
        ix1, iy1 = x1 - img_pad, y1 - footer_h
        if iy1 > iy0 + 20 and ix1 > ix0 + 20:
            draw.rounded_rectangle([ix0, iy0, ix1, iy1], radius=10, fill=CARD_INNER_BG)
            mid = str(garment.get("media_id") or "").strip()
            if mid and media_store.exists(mid):
                try:
                    raw = media_store.read_bytes(mid)
                    with Image.open(io.BytesIO(raw)) as src:
                        src_rgba = src.convert("RGBA")
                        avail_w = max(24, (ix1 - ix0) - 24)
                        avail_h = max(24, (iy1 - iy0) - 24)
                        src_rgba.thumbnail((avail_w, avail_h), Image.Resampling.LANCZOS)
                        px = ix0 + ((ix1 - ix0) - src_rgba.width) // 2
                        py = iy0 + ((iy1 - iy0) - src_rgba.height) // 2
                        canvas.paste(src_rgba, (px, py), src_rgba)
                except Exception:
                    pass

        tw = draw.textlength(badge_text, font=font_badge)
        pill_x0, pill_y0 = x0 + 22, y0 + 22
        pill_x1, pill_y1 = int(pill_x0 + tw + 20), pill_y0 + 28
        draw.rounded_rectangle([pill_x0, pill_y0, pill_x1, pill_y1], radius=6, fill=ACCENT_BG)
        draw.text((pill_x0 + 10, pill_y0 + 5), badge_text, fill=ACCENT_TEXT, font=font_badge)

        max_text_w = max(60, (x1 - x0) - 28)
        name_line = _truncate_to_width(draw, str(garment.get("name") or ""), font_label, max_text_w)
        desc_line = _truncate_to_width(
            draw,
            str(garment.get("description") or garment.get("visual_prompt") or ""),
            font_desc,
            max_text_w,
        )
        draw.text((x0 + 14, y1 - footer_h + 6), name_line, fill=INK_DARK, font=font_label)
        if desc_line:
            draw.text((x0 + 14, y1 - footer_h + 30), desc_line, fill=INK_MUTED, font=font_desc)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def slice_knolling_grid_bytes(
    grid_bytes: bytes,
    count: int,
    cols: int,
    rows: int,
    *,
    output_size: int = 768,
) -> list[bytes]:
    """Slice a multi-item studio flat-lay grid image into centered square garment PNGs."""
    if count <= 0 or cols <= 0 or rows <= 0:
        return []
    results: list[bytes] = []
    with Image.open(io.BytesIO(grid_bytes)) as raw_img:
        img = raw_img.convert("RGB")
        w, h = img.size
        cell_w = w / float(cols)
        cell_h = h / float(rows)
        limit = min(int(count), cols * rows)
        for idx in range(limit):
            r = idx // cols
            c = idx % cols
            pad_x = max(2, int(cell_w * 0.03))
            pad_y = max(2, int(cell_h * 0.03))
            x0 = min(w - 1, max(0, int(c * cell_w) + pad_x))
            y0 = min(h - 1, max(0, int(r * cell_h) + pad_y))
            x1 = max(x0 + 2, min(w, int((c + 1) * cell_w) - pad_x))
            y1 = max(y0 + 2, min(h, int((r + 1) * cell_h) - pad_y))
            cell = img.crop((x0, y0, x1, y1))

            cw, ch = cell.size
            corners = [
                cell.getpixel((0, 0)),
                cell.getpixel((max(0, cw - 1), 0)),
                cell.getpixel((0, max(0, ch - 1))),
                cell.getpixel((max(0, cw - 1), max(0, ch - 1))),
            ]
            bg_rgb = tuple(sum(pt[i] for pt in corners) // 4 for i in range(3))
            diff = ImageChops.difference(cell, Image.new("RGB", (cw, ch), bg_rgb))
            mask = diff.convert("L").point(lambda v: 255 if v > 16 else 0)
            bbox = mask.getbbox()
            if bbox is not None:
                bx0, by0, bx1, by1 = bbox
                if (bx1 - bx0) >= cw * 0.08 and (by1 - by0) >= ch * 0.08:
                    cell = cell.crop(bbox)

            out = Image.new("RGB", (output_size, output_size), CARD_INNER_BG)
            avail = max(32, int(output_size * 0.84))
            piece = cell.copy()
            piece.thumbnail((avail, avail), Image.Resampling.LANCZOS)
            px = (output_size - piece.width) // 2
            py = (output_size - piece.height) // 2
            out.paste(piece, (px, py))

            buf = io.BytesIO()
            out.save(buf, format="PNG", optimize=True)
            results.append(buf.getvalue())
    return results


# Shared normalized regions (x0, y0, x1, y1) for 4:3 portrait sheet template & slicing
PORTRAIT_SHEET_BOXES: dict[str, tuple[float, float, float, float]] = {
    "full": (0.01, 0.02, 0.67, 0.98),
    "face": (0.695, 0.025, 0.985, 0.325),
    "attire": (0.695, 0.35, 0.985, 0.65),
    "lower": (0.695, 0.675, 0.985, 0.975),
}


def render_portrait_sheet_template_bytes(width: int = 1280, height: int = 960) -> bytes:
    """Render a clean 4:3 visual layout guide (left standing full portrait + 3 stacked right close-up panels)."""
    bg = (245, 242, 236)  # #F5F2EC
    guide_stroke = (176, 166, 152)
    guide_fill = (250, 248, 244)
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    font_title = _load_font(22)
    font_sub = _load_font(16)

    labels = {
        "full": ("FULL BODY STANDING PORTRAIT", "Left 2/3: Complete head-to-toe pose"),
        "face": ("1. FACE & HAIR CLOSE-UP", "Portrait bust / facial details"),
        "attire": ("2. ATTIRE & FABRIC DETAIL", "Torso / garment tailoring close-up"),
        "lower": ("3. LEGS & FOOTWEAR DETAIL", "Hosiery & shoes close-up"),
    }
    for key, (nx0, ny0, nx1, ny1) in PORTRAIT_SHEET_BOXES.items():
        x0, y0 = int(nx0 * width), int(ny0 * height)
        x1, y1 = int(nx1 * width), int(ny1 * height)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=16, fill=guide_fill, outline=guide_stroke, width=3)
        t1, t2 = labels[key]
        cx = (x0 + x1) // 2
        cy = (y0 + y1) // 2
        w1 = draw.textlength(t1, font=font_title)
        w2 = draw.textlength(t2, font=font_sub)
        draw.text((cx - w1 / 2, cy - 22), t1, fill=INK_MUTED, font=font_title)
        draw.text((cx - w2 / 2, cy + 8), t2, fill=guide_stroke, font=font_sub)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def slice_portrait_sheet_bytes(sheet_bytes: bytes) -> dict[str, bytes]:
    """Slice a generated 4:3 portrait lookbook sheet into ``full``, ``face``, ``attire``, ``lower`` PNGs."""
    out: dict[str, bytes] = {}
    with Image.open(io.BytesIO(sheet_bytes)) as raw:
        img = raw.convert("RGB")
        w, h = img.size
        for key, (nx0, ny0, nx1, ny1) in PORTRAIT_SHEET_BOXES.items():
            # Inset 1.5% inside each box to cleanly trim border strokes if generated
            inset_x = (nx1 - nx0) * 0.02
            inset_y = (ny1 - ny0) * 0.02
            x0 = max(0, min(w - 2, int((nx0 + inset_x) * w)))
            y0 = max(0, min(h - 2, int((ny0 + inset_y) * h)))
            x1 = max(x0 + 2, min(w, int((nx1 - inset_x) * w)))
            y1 = max(y0 + 2, min(h, int((ny1 - inset_y) * h)))
            crop = img.crop((x0, y0, x1, y1))
            buf = io.BytesIO()
            crop.save(buf, format="PNG", optimize=True)
            out[key] = buf.getvalue()
    return out


def _edge_connected_bg_mask(cand_bool: np.ndarray) -> np.ndarray:
    """Return boolean mask of pixels in ``cand_bool`` connected (4-way) to image outer border."""
    h, w = cand_bool.shape
    padded = np.zeros((h + 2, w + 2, 3), dtype=np.uint8)
    padded[:, :, :] = 255
    inner = np.where(cand_bool, np.uint8(255), np.uint8(0))
    padded[1:-1, 1:-1, 0] = inner
    padded[1:-1, 1:-1, 1] = inner
    padded[1:-1, 1:-1, 2] = inner
    img_mask = Image.fromarray(padded, mode="RGB")
    ImageDraw.floodfill(img_mask, (0, 0), (0, 128, 0), thresh=10)
    filled = np.asarray(img_mask)
    return filled[1:-1, 1:-1, 1] == 128


def _filter_small_connected_components(mask: np.ndarray, min_pixels: int) -> np.ndarray:
    """Drop isolated tiny connected regions (e.g. anime pupils, gems, earrings) from interior hole masks."""
    if min_pixels <= 1 or not np.any(mask):
        return mask
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if len(ys) < min_pixels:
        return np.zeros_like(mask, dtype=bool)
    visited = np.zeros((h, w), dtype=bool)
    kept = np.zeros((h, w), dtype=bool)
    for start_y, start_x in zip(ys.tolist(), xs.tolist()):
        if visited[start_y, start_x]:
            continue
        stack = [(start_y, start_x)]
        visited[start_y, start_x] = True
        comp: list[tuple[int, int]] = []
        while stack:
            cy, cx = stack.pop()
            comp.append((cy, cx))
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and mask[ny, nx]:
                    visited[ny, nx] = True
                    stack.append((ny, nx))
        if len(comp) >= min_pixels:
            for cy, cx in comp:
                kept[cy, cx] = True
    return kept


_ORT_SESSION_CACHE: dict[str, Any] = {}
_PLUGIN_DATA_NAME = "astrbot_plugin_solis_wardrobe"


def _resolve_models_dir(models_dir: Path | str | None = None) -> Path:
    """Always store local AI cutout weights inside AstrBot's plugin data directory."""
    if models_dir:
        return Path(models_dir)
    try:
        from astrbot.api.star import StarTools

        return Path(StarTools.get_data_dir(_PLUGIN_DATA_NAME)) / "models"
    except Exception:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        return Path(get_astrbot_plugin_data_path()) / _PLUGIN_DATA_NAME / "models"


def get_rembg_status(
    model_name: str = "isnet-anime",
    *,
    models_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Check whether lightweight ``onnxruntime`` and the selected ONNX weights are ready (never downloads)."""
    import importlib.util

    clean_model = str(model_name or "isnet-anime").strip() or "isnet-anime"
    installed = importlib.util.find_spec("onnxruntime") is not None
    base_dir = _resolve_models_dir(models_dir)
    model_path = base_dir / f"{clean_model}.onnx"
    model_ready = bool(installed and model_path.is_file() and model_path.stat().st_size > 1024 * 1024)
    return {
        "installed": installed,
        "model_name": clean_model,
        "model_ready": model_ready,
        "model_path": str(model_path),
    }


def _get_ort_session(
    model_name: str,
    *,
    models_dir: Path | str | None = None,
) -> Any:
    """Load and cache an ``onnxruntime.InferenceSession`` for the selected ONNX cutout model."""
    import onnxruntime as ort  # type: ignore

    status = get_rembg_status(model_name, models_dir=models_dir)
    model_path = Path(status["model_path"])
    if not (model_path.is_file() and model_path.stat().st_size > 1024 * 1024):
        raise FileNotFoundError(f"未找到本地 ONNX 模型权重：{model_path}")
    cache_key = f"{status['model_name']}:{model_path}"
    sess = _ORT_SESSION_CACHE.get(cache_key)
    if sess is not None:
        return sess
    opts = ort.SessionOptions()
    opts.log_severity_level = 3
    sess = ort.InferenceSession(str(model_path), sess_options=opts, providers=["CPUExecutionProvider"])
    _ORT_SESSION_CACHE[cache_key] = sess
    return sess


_REMBG_MODEL_URLS: dict[str, str] = {
    "isnet-anime": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-anime.onnx",
    "u2net": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx",
    "u2netp": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx",
}

_GITHUB_MIRROR_PREFIXES: tuple[str, ...] = (
    "https://gh-proxy.com/",
    "https://ghfast.top/",
    "https://mirror.ghproxy.com/",
)


async def _download_rembg_weights_async(
    model_name: str,
    model_path: Path,
    *,
    proxy: str = "",
    progress_cb: Any = None,
) -> None:
    """Stream-download ONNX weights asynchronously via aiohttp with proxy/mirror fallback and atomic rename."""
    import os
    import uuid
    import aiohttp

    base_url = _REMBG_MODEL_URLS.get(model_name)
    if not base_url:
        return
    model_path.parent.mkdir(parents=True, exist_ok=True)
    proxy_clean = str(proxy or "").strip()

    candidates: list[tuple[str, str, str]] = []
    if proxy_clean:
        candidates.append(("代理直连 GitHub", base_url, proxy_clean))
    candidates.append(("直连 GitHub", base_url, ""))
    for prefix in _GITHUB_MIRROR_PREFIXES:
        candidates.append((f"国内镜像 ({prefix.split('/')[2]})", f"{prefix}{base_url}", ""))

    errors: list[str] = []
    timeout = aiohttp.ClientTimeout(total=600, sock_connect=25, sock_read=45)
    headers = {"User-Agent": "SOLIS-Wardrobe/1.2"}

    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        for label, url, use_proxy in candidates:
            tmp_path = model_path.parent / f".{model_name}.{uuid.uuid4().hex[:8]}.tmp"
            try:
                if callable(progress_cb):
                    progress_cb(55, f"尝试通过 {label} 下载 {model_name}.onnx")
                async with session.get(url, proxy=use_proxy or None) as resp:
                    if resp.status >= 400:
                        raise RuntimeError(f"HTTP {resp.status}")
                    total = int(resp.headers.get("Content-Length") or 0)
                    downloaded = 0
                    last_pct = 55
                    with tmp_path.open("wb") as fh:
                        async for chunk in resp.content.iter_chunked(256 * 1024):
                            if not chunk:
                                continue
                            fh.write(chunk)
                            downloaded += len(chunk)
                            if total > 0 and callable(progress_cb):
                                pct = min(92, 55 + int((downloaded / total) * 37))
                                if pct > last_pct:
                                    last_pct = pct
                                    mb_done = downloaded / (1024 * 1024)
                                    mb_tot = total / (1024 * 1024)
                                    progress_cb(pct, f"正在下载 {model_name}.onnx（{mb_done:.1f} / {mb_tot:.1f} MB）")
                if downloaded < 1024 * 1024:
                    raise RuntimeError(f"下载文件体积异常（仅 {downloaded} 字节）")
                os.replace(tmp_path, model_path)
                return
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
    raise RuntimeError("所有下载线路均失败（" + "；".join(errors[:3]) + "）")


async def prepare_rembg_model_async(
    model_name: str = "isnet-anime",
    *,
    models_dir: Path | str | None = None,
    proxy: str = "",
    force_redownload: bool = False,
    progress_cb: Any = None,
) -> dict[str, Any]:
    """Asynchronously install optional ``onnxruntime`` (if missing) and download ONNX weights after user confirmation."""
    import asyncio
    import importlib
    import shutil
    import sys

    def _report(pct: int, stage: str) -> None:
        if callable(progress_cb):
            try:
                progress_cb(pct, stage)
            except Exception:
                pass

    clean_model = str(model_name or "isnet-anime").strip() or "isnet-anime"
    proxy_clean = str(proxy or "").strip()
    status = get_rembg_status(clean_model, models_dir=models_dir)
    installed_now = False

    if not status["installed"]:
        _report(18, "正在异步安装轻量推理引擎 onnxruntime（约 25MB，不改动 pillow/numpy）")
        pip_base = [sys.executable, "-m", "pip", "install", "--no-input"]
        if proxy_clean:
            pip_base.extend(["--proxy", proxy_clean])
        cmds: list[list[str]] = [
            [*pip_base, "onnxruntime"],
            [*pip_base, "-i", "https://pypi.tuna.tsinghua.edu.cn/simple", "onnxruntime"],
        ]
        uv_bin = shutil.which("uv")
        if uv_bin:
            cmds.append([uv_bin, "pip", "install", "--python", sys.executable, "onnxruntime"])

        last_err = ""
        install_ok = False
        for cmd in cmds:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=300)
                if proc.returncode == 0:
                    install_ok = True
                    installed_now = True
                    break
                text = (err_b or out_b or b"").decode("utf-8", errors="replace").strip()
                tail = text.splitlines()[-4:]
                last_err = " | ".join(line.strip() for line in tail if line.strip())
            except Exception as exc:
                last_err = str(exc)

        importlib.invalidate_caches()
        if not install_ok and not get_rembg_status(clean_model, models_dir=models_dir)["installed"]:
            return {
                **status,
                "ok": False,
                "error": (
                    f"自动安装 onnxruntime 失败：{last_err or '未知错误'}。"
                    "请检查网络、填写代理，或手动执行：pip install onnxruntime"
                ),
            }

    model_path = Path(status["model_path"])
    if force_redownload or not (model_path.is_file() and model_path.stat().st_size > 1024 * 1024):
        _ORT_SESSION_CACHE.pop(f"{clean_model}:{model_path}", None)
        _report(52, f"准备下载 {clean_model}.onnx 权重文件")
        try:
            await _download_rembg_weights_async(
                clean_model, model_path, proxy=proxy_clean, progress_cb=_report
            )
        except Exception as exc:
            updated = get_rembg_status(clean_model, models_dir=models_dir)
            return {
                **updated,
                "ok": False,
                "error": f"权重下载失败：{exc}。可填写代理重试，或手动下载 {clean_model}.onnx 放入 {model_path}",
            }

    _report(94, f"正在加载并校验 {clean_model} 推理会话")
    try:
        importlib.invalidate_caches()
        await asyncio.to_thread(_get_ort_session, clean_model, models_dir=models_dir)
        updated = get_rembg_status(clean_model, models_dir=models_dir)
        _report(100, "本机 AI 抠图已就绪")
        return {**updated, "ok": True, "installed_now": installed_now}
    except Exception as exc:
        updated = get_rembg_status(clean_model, models_dir=models_dir)
        return {**updated, "ok": False, "error": f"初始化本机 AI 抠图模型失败：{exc}"}


def keyout_portrait_with_rembg(
    image_bytes: bytes,
    *,
    model_name: str = "isnet-anime",
    models_dir: Path | str | None = None,
) -> bytes:
    """Lightweight pure-onnxruntime semantic cutout (isnet-anime / u2net / u2netp) without heavy rembg deps."""
    clean_model = str(model_name or "isnet-anime").strip() or "isnet-anime"
    sess = _get_ort_session(clean_model, models_dir=models_dir)
    input_name = sess.get_inputs()[0].name

    with Image.open(io.BytesIO(image_bytes)) as raw:
        rgb_img = raw.convert("RGB")
        orig_w, orig_h = rgb_img.size

        if clean_model == "isnet-anime":
            target_size = (1024, 1024)
            resized = rgb_img.resize(target_size, Image.Resampling.BILINEAR)
            arr = np.asarray(resized, dtype=np.float32) / 255.0
            arr = (arr - 0.5) / 1.0
        else:
            target_size = (320, 320)
            resized = rgb_img.resize(target_size, Image.Resampling.LANCZOS)
            arr = np.asarray(resized, dtype=np.float32)
            mx = float(np.max(arr))
            if mx > 1e-6:
                arr = arr / mx
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            arr = (arr - mean) / std

        tensor = np.transpose(arr, (2, 0, 1))[np.newaxis, :, :, :].astype(np.float32)
        ort_outs = sess.run(None, {input_name: tensor})
        pred = np.asarray(ort_outs[0], dtype=np.float32)
        while pred.ndim > 2:
            pred = pred[0]
        p_min = float(pred.min())
        p_max = float(pred.max())
        norm = (pred - p_min) / max(p_max - p_min, 1e-6)
        mask_img = Image.fromarray((np.clip(norm, 0.0, 1.0) * 255.0).astype(np.uint8), mode="L")
        mask_full = mask_img.resize((orig_w, orig_h), Image.Resampling.LANCZOS)

        rgba = rgb_img.convert("RGBA")
        rgba.putalpha(mask_full)
        buf = io.BytesIO()
        rgba.save(buf, format="PNG", optimize=True)
        return buf.getvalue()


def merge_ai_person_mask_with_chroma(raw_image_bytes: bytes, ai_rgba_bytes: bytes) -> bytes:
    """Fuse AI person alpha (protects eyes/hair/attire 100%) with chroma-key cutout (preserves local themed scenery).

    Outside the AI person silhouette, residual pure-chroma screen pockets (e.g. tiny gaps between leaves,
    window mullions, or flower pots) are aggressively cleared without risking any part of the character.
    """
    chroma_bytes = keyout_portrait_background_rgba(raw_image_bytes)
    with Image.open(io.BytesIO(raw_image_bytes)) as raw_img, \
         Image.open(io.BytesIO(chroma_bytes)) as ch_img, \
         Image.open(io.BytesIO(ai_rgba_bytes)) as ai_img:
        raw_rgba = raw_img.convert("RGBA")
        ch_rgba = ch_img.convert("RGBA")
        if ai_img.size != ch_rgba.size:
            ai_rgba = ai_img.convert("RGBA").resize(ch_rgba.size, Image.Resampling.LANCZOS)
        else:
            ai_rgba = ai_img.convert("RGBA")
        if raw_rgba.size != ch_rgba.size:
            raw_rgba = raw_rgba.resize(ch_rgba.size, Image.Resampling.LANCZOS)

        raw_arr = np.asarray(raw_rgba, dtype=np.uint8)
        ch_arr = np.asarray(ch_rgba, dtype=np.uint8).copy()
        ai_alpha = np.asarray(ai_rgba, dtype=np.uint8)[:, :, 3]

        # Detect border chroma screen color from raw image so we can clean tiny scenery gaps outside AI person
        rgb = raw_arr[:, :, :3].astype(np.float32)
        r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
        border = np.concatenate(
            [
                rgb[:2, :, :].reshape(-1, 3),
                rgb[-2:, :, :].reshape(-1, 3),
                rgb[:, :2, :].reshape(-1, 3),
                rgb[:, -2:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        r0, g0, b0 = np.median(border, axis=0)
        chroma_mode = "neutral"
        if g0 - max(r0, b0) > 36.0:
            chroma_mode = "green"
        elif min(r0, b0) - g0 > 36.0:
            chroma_mode = "magenta"
        elif r0 - max(g0, b0) > 36.0:
            chroma_mode = "red"
        elif b0 - max(r0, g0) > 36.0:
            chroma_mode = "blue"

        if chroma_mode != "neutral":
            if chroma_mode == "green":
                score = g - np.maximum(r, b)
            elif chroma_mode == "magenta":
                score = np.minimum(r, b) - g
            elif chroma_mode == "red":
                score = r - np.maximum(g, b)
            else:
                score = b - np.maximum(r, g)
            dist_bg = np.abs(r - r0) + np.abs(g - g0) + np.abs(b - b0)
            rn, gn, bn = r / 255.0, g / 255.0, b / 255.0
            mx = np.maximum(np.maximum(rn, gn), bn)
            mn = np.minimum(np.minimum(rn, gn), bn)
            df = mx - mn
            sat = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
            hue = np.zeros_like(mx)
            nz = df > 1e-5
            safe_df = np.where(nz, df, 1.0)
            r_max = nz & (mx == rn)
            g_max = nz & (mx == gn) & (~r_max)
            b_max = nz & (~r_max) & (~g_max)
            hue[r_max] = (60.0 * ((gn[r_max] - bn[r_max]) / safe_df[r_max]) + 360.0) % 360.0
            hue[g_max] = (60.0 * ((bn[g_max] - rn[g_max]) / safe_df[g_max]) + 120.0) % 360.0
            hue[b_max] = (60.0 * ((rn[b_max] - gn[b_max]) / safe_df[b_max]) + 240.0) % 360.0

            # Outside the AI person mask, clear ONLY high-purity true chroma backdrop pixels (strict hue + dist_bg)
            # so warm walnut wood, golden sunset lighting, or natural foliage are never chewed up.
            outside_person = ai_alpha < 64
            if chroma_mode == "red":
                pure_red_hue = (hue >= 350.0) | (hue <= 8.0)
                scenery_bg = (
                    outside_person
                    & pure_red_hue
                    & (r > 175.0)
                    & (g < 75.0)
                    & (b < 75.0)
                    & (score > 95.0)
                    & (sat > 0.62)
                    & (dist_bg < 105.0)
                )
            elif chroma_mode == "green":
                pure_green_hue = (hue >= 88.0) & (hue <= 155.0)
                scenery_bg = (
                    outside_person
                    & pure_green_hue
                    & (g > 155.0)
                    & (score > 65.0)
                    & (sat > 0.45)
                    & (dist_bg < 105.0)
                )
            elif chroma_mode == "magenta":
                pure_mag_hue = (hue >= 286.0) & (hue <= 318.0)
                scenery_bg = (
                    outside_person
                    & pure_mag_hue
                    & (score > 75.0)
                    & (sat > 0.48)
                    & (dist_bg < 105.0)
                )
            else:
                pure_blue_hue = (hue >= 210.0) & (hue <= 246.0)
                scenery_bg = (
                    outside_person
                    & pure_blue_hue
                    & (b > 155.0)
                    & (score > 75.0)
                    & (sat > 0.48)
                    & (dist_bg < 105.0)
                )

            if np.any(scenery_bg):
                # Only feather 1px immediate anti-aliased fringe of cleared pockets (never chew wood/leaves)
                ch_arr[scenery_bg, 3] = 0
                halo = (
                    np.asarray(
                        Image.fromarray(scenery_bg.astype(np.uint8) * 255, mode="L").filter(ImageFilter.MaxFilter(3))
                    )
                    > 127
                ) & (~scenery_bg) & outside_person & (score > 45.0) & (sat > 0.42) & (dist_bg < 135.0)
                if np.any(halo):
                    ch_arr[halo, 3] = np.minimum(
                        ch_arr[halo, 3],
                        (np.clip((95.0 - score[halo]) / 50.0, 0.0, 1.0) * 255.0).astype(np.uint8),
                    )

        # 1. Union alpha: keep both cleaned themed scenery (chroma) and full character subject (AI)
        merged_alpha = np.maximum(ch_arr[:, :, 3], ai_alpha)
        # 2. Restore untouched original RGB inside high-confidence AI person interior so pupils/ribbons never despill
        person_interior = ai_alpha >= 200
        ch_arr[person_interior, :3] = raw_arr[person_interior, :3]
        ch_arr[:, :, 3] = merged_alpha

        buf = io.BytesIO()
        Image.fromarray(ch_arr, mode="RGBA").save(buf, format="PNG", optimize=True)
        return buf.getvalue()


def _extract_remote_cutout_bytes(raw_body: bytes, content_type: str) -> bytes:
    """Decode remote cutout HTTP response (binary image or JSON with base64/data_url field) to RGBA PNG."""
    import base64
    import json

    ct = str(content_type or "").lower()
    is_magic_img = (
        raw_body.startswith(b"\x89PNG\r\n\x1a\n")
        or (raw_body[:4] == b"RIFF" and raw_body[8:12] == b"WEBP")
        or raw_body.startswith(b"\xff\xd8\xff")
    )
    img_raw = b""
    if ct.startswith("image/") or is_magic_img:
        img_raw = raw_body
    else:
        try:
            data = json.loads(raw_body.decode("utf-8", errors="replace"))
        except Exception as exc:
            raise RuntimeError(f"远程抠图服务未返回图片或合法 JSON：{exc}") from exc
        if isinstance(data, dict):
            candidates: list[Any] = [
                data.get("image"),
                data.get("data_url"),
                data.get("result"),
                data.get("output"),
                data.get("result_b64"),
            ]
            nested = data.get("data")
            if isinstance(nested, str):
                candidates.append(nested)
            elif isinstance(nested, dict):
                candidates.extend(
                    [nested.get("image"), nested.get("data_url"), nested.get("result"), nested.get("result_b64")]
                )
            for cand in candidates:
                if isinstance(cand, str) and cand.strip():
                    val = cand.strip()
                    if "," in val and val.startswith("data:"):
                        val = val.split(",", 1)[1]
                    try:
                        img_raw = base64.b64decode(val)
                        break
                    except Exception:
                        continue
    if not img_raw:
        raise RuntimeError("远程抠图服务响应中未包含有效的图片数据。")
    with Image.open(io.BytesIO(img_raw)) as img:
        rgba = img.convert("RGBA")
        buf = io.BytesIO()
        rgba.save(buf, format="PNG", optimize=True)
        return buf.getvalue()


async def keyout_portrait_remote_async(
    image_bytes: bytes,
    *,
    protocol: str = "rembg_http",
    url: str = "",
    api_key: str = "",
    model_name: str = "",
    timeout_seconds: int = 45,
    proxy: str = "",
) -> bytes:
    """Call a remote HTTP background-removal service (rembg HTTP / remove.bg / custom JSON) and return RGBA PNG."""
    import base64
    import aiohttp

    endpoint = str(url or "").strip()
    if not endpoint or not (endpoint.startswith("http://") or endpoint.startswith("https://")):
        raise ValueError("请配置以 http:// 或 https:// 开头的远程抠图接口地址。")
    proto = str(protocol or "rembg_http").strip().lower()
    if proto not in ("rembg_http", "removebg", "custom_json"):
        proto = "rembg_http"
    key = str(api_key or "").strip()
    model = str(model_name or "").strip()
    timeout = max(5, min(180, int(timeout_seconds or 45)))
    proxy_url = str(proxy or "").strip() or None

    headers: dict[str, str] = {}
    post_kwargs: dict[str, Any] = {"proxy": proxy_url}

    if proto == "removebg":
        if key:
            headers["X-Api-Key"] = key
        form = aiohttp.FormData()
        form.add_field("image_file", image_bytes, filename="portrait.png", content_type="image/png")
        form.add_field("size", "auto")
        if model:
            form.add_field("type", model)
        post_kwargs["data"] = form
    elif proto == "custom_json":
        headers["Content-Type"] = "application/json"
        if key:
            headers["Authorization"] = f"Bearer {key}"
        b64 = base64.b64encode(image_bytes).decode("ascii")
        body: dict[str, Any] = {"image": f"data:image/png;base64,{b64}"}
        if model:
            body["model"] = model
        post_kwargs["json"] = body
    else:
        # rembg_http (compatible with `rembg s` -> POST /api/remove, multipart `file`)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        form = aiohttp.FormData()
        form.add_field("file", image_bytes, filename="portrait.png", content_type="image/png")
        if model:
            form.add_field("model", model)
        post_kwargs["data"] = form

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
        async with session.post(endpoint, headers=headers, **post_kwargs) as resp:
            raw_body = await resp.read()
            if resp.status >= 400:
                snippet = raw_body.decode("utf-8", errors="replace")[:200].strip()
                raise RuntimeError(f"远程抠图服务返回 HTTP {resp.status}：{snippet or '请求失败'}")
            return _extract_remote_cutout_bytes(raw_body, resp.headers.get("Content-Type", ""))


def keyout_portrait_background_rgba(image_bytes: bytes) -> bytes:
    """Remove solid chroma-key (green/magenta/blue) or neutral studio background into transparent RGBA PNG."""
    with Image.open(io.BytesIO(image_bytes)) as raw:
        rgba = raw.convert("RGBA")
        arr = np.asarray(rgba, dtype=np.uint8).copy()

    h, w, _ = arr.shape
    if h < 8 or w < 8:
        return image_bytes

    # If image already carries significant transparency around border, preserve as-is
    alpha_cur = arr[:, :, 3]
    if float(np.mean(alpha_cur < 24)) > 0.12:
        buf = io.BytesIO()
        Image.fromarray(arr, mode="RGBA").save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    rgb = arr[:, :, :3].astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]

    border = np.concatenate(
        [
            rgb[:2, :, :].reshape(-1, 3),
            rgb[-2:, :, :].reshape(-1, 3),
            rgb[:, :2, :].reshape(-1, 3),
            rgb[:, -2:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    r0, g0, b0 = np.median(border, axis=0)

    chroma_mode = "neutral"
    if g0 - max(r0, b0) > 36.0:
        chroma_mode = "green"
    elif min(r0, b0) - g0 > 36.0:
        chroma_mode = "magenta"
    elif r0 - max(g0, b0) > 36.0:
        chroma_mode = "red"
    elif b0 - max(r0, g0) > 36.0:
        chroma_mode = "blue"

    dist_bg = np.abs(r - r0) + np.abs(g - g0) + np.abs(b - b0)

    if chroma_mode != "neutral":
        if chroma_mode == "green":
            score = g - np.maximum(r, b)
        elif chroma_mode == "magenta":
            score = np.minimum(r, b) - g
        elif chroma_mode == "red":
            score = r - np.maximum(g, b)
        else:
            score = b - np.maximum(r, g)

        # Vectorized HSV computation to catch darkened/shadowed chroma pockets inside hair
        rn, gn, bn = r / 255.0, g / 255.0, b / 255.0
        mx = np.maximum(np.maximum(rn, gn), bn)
        mn = np.minimum(np.minimum(rn, gn), bn)
        df = mx - mn
        sat = np.where(mx > 1e-6, df / np.maximum(mx, 1e-6), 0.0)
        val = mx

        hue = np.zeros_like(mx)
        nonzero = df > 1e-5
        safe_df = np.where(nonzero, df, 1.0)
        r_max = nonzero & (mx == rn)
        g_max = nonzero & (mx == gn) & (~r_max)
        b_max = nonzero & (~r_max) & (~g_max)
        hue[r_max] = (60.0 * ((gn[r_max] - bn[r_max]) / safe_df[r_max]) + 360.0) % 360.0
        hue[g_max] = (60.0 * ((bn[g_max] - rn[g_max]) / safe_df[g_max]) + 120.0) % 360.0
        hue[b_max] = (60.0 * ((rn[b_max] - gn[b_max]) / safe_df[b_max]) + 240.0) % 360.0

        if chroma_mode == "green":
            # Pure green screen hue band ~86..162 deg (protects olive-green foliage, blue hair & warm skin)
            chroma_hue_match = (hue >= 86.0) & (hue <= 162.0) & (sat > 0.32) & (val > 0.16) & (score > 24.0)
        elif chroma_mode == "magenta":
            chroma_hue_match = (hue >= 282.0) & (hue <= 322.0) & (sat > 0.36) & (val > 0.16) & (score > 28.0)
        elif chroma_mode == "red":
            # High-saturation pure red band (~346..360 or 0..12 deg) so warm skin, walnut wood & pastel pink stay opaque
            chroma_hue_match = ((hue >= 346.0) | (hue <= 12.0)) & (sat > 0.52) & (val > 0.18) & (score > 46.0)
        else:
            chroma_hue_match = (hue >= 206.0) & (hue <= 248.0) & (sat > 0.36) & (val > 0.16) & (score > 28.0)

        # Chroma-dominant exterior pixels plus strictly-verified enclosed chroma-screen pockets (between legs / arms).
        # Every screen color requires a strict hue band + saturation guard so natural foliage/wood/petals/stone stay intact.
        if chroma_mode == "red":
            pure_red_band = (hue >= 346.0) | (hue <= 12.0)
            cand = (
                (pure_red_band & (score > 58.0) & (sat > 0.52) & (r > 130.0))
                | ((dist_bg < 64.0) & (score > 20.0))
                | chroma_hue_match
            )
            inner_holes = pure_red_band & (score > 72.0) & (dist_bg < 92.0) & (sat > 0.56)
        elif chroma_mode == "green":
            pure_green_band = (hue >= 86.0) & (hue <= 162.0)
            cand = (
                (pure_green_band & (score > 26.0) & (sat > 0.30))
                | ((dist_bg < 58.0) & (score > 10.0))
                | chroma_hue_match
            )
            inner_holes = (pure_green_band & (score > 52.0) & (dist_bg < 95.0)) | (
                chroma_hue_match & (score > 24.0) & (sat > 0.34)
            )
        elif chroma_mode == "magenta":
            pure_mag_band = (hue >= 282.0) & (hue <= 322.0)
            cand = (
                (pure_mag_band & (score > 34.0) & (sat > 0.36))
                | ((dist_bg < 58.0) & (score > 12.0))
                | chroma_hue_match
            )
            inner_holes = pure_mag_band & (score > 58.0) & (dist_bg < 58.0) & (sat > 0.42)
        else:
            pure_blue_band = (hue >= 206.0) & (hue <= 248.0)
            cand = (
                (pure_blue_band & (score > 34.0) & (sat > 0.36))
                | ((dist_bg < 58.0) & (score > 12.0))
                | chroma_hue_match
            )
            inner_holes = pure_blue_band & (score > 58.0) & (dist_bg < 58.0) & (sat > 0.42)

        ext_bg = _edge_connected_bg_mask(cand)
        inner_only = inner_holes & (~ext_bg)
        min_hole_px = min(380, max(48, int(h * w * 0.00025)))
        if np.any(inner_only):
            inner_holes = _filter_small_connected_components(inner_only, min_hole_px)
        else:
            inner_holes = np.zeros_like(ext_bg, dtype=bool)

        if np.any(inner_holes):
            for _ in range(12):
                grown = (
                    np.asarray(
                        Image.fromarray(inner_holes.astype(np.uint8) * 255, mode="L").filter(ImageFilter.MaxFilter(5))
                    ) > 127
                ) & cand
                if np.array_equal(grown, inner_holes):
                    break
                inner_holes = grown
            full_bg = ext_bg | inner_holes
        else:
            full_bg = ext_bg

        dilated = np.asarray(
            Image.fromarray(full_bg.astype(np.uint8) * 255, mode="L").filter(ImageFilter.MaxFilter(5))
        ) > 127
        halo = dilated & (~full_bg)

        alpha = np.full((h, w), 255.0, dtype=np.float32)
        if chroma_mode == "red":
            alpha[full_bg] = np.clip((58.0 - score[full_bg]) / 20.0, 0.0, 1.0) * 255.0
            alpha[full_bg & (dist_bg < 48.0)] = 0.0
            alpha[full_bg & (score >= 56.0)] = 0.0
            alpha[full_bg & chroma_hue_match] = 0.0
            halo_spill = halo & (sat > 0.45) & (score > 24.0)
            alpha[halo_spill] *= np.clip((64.0 - score[halo_spill]) / 40.0, 0.08, 1.0)

            despill_zone = np.asarray(
                Image.fromarray(full_bg.astype(np.uint8) * 255, mode="L").filter(ImageFilter.MaxFilter(7))
            ) > 127
            despill_mask = despill_zone & (alpha > 0.0) & (sat > 0.42) & (score > 16.0)
            cap = np.maximum(g, b) + 8.0
            r[despill_mask] = np.minimum(r[despill_mask], cap[despill_mask])
        else:
            # Hard clear chroma interior & shadowed HSV pockets, smooth feather across transition score [14..26]
            alpha[full_bg] = np.clip((26.0 - score[full_bg]) / 12.0, 0.0, 1.0) * 255.0
            alpha[full_bg & (dist_bg < 48.0)] = 0.0
            alpha[full_bg & (score >= 24.0)] = 0.0
            alpha[full_bg & chroma_hue_match] = 0.0

            halo_spill = halo & ((score > 8.0) | chroma_hue_match)
            alpha[halo_spill] *= np.clip((26.0 - score[halo_spill]) / 18.0, 0.06, 1.0)

            # Despill edge halo + slight inward fringe + shadowed chroma edge tint to suppress green bounce on hair
            despill_zone = (
                np.asarray(
                    Image.fromarray(full_bg.astype(np.uint8) * 255, mode="L").filter(ImageFilter.MaxFilter(11))
                ) > 127
            ) | (chroma_hue_match & (alpha > 0.0))
            despill_mask = despill_zone & (alpha > 0.0) & ((score > 1.5) | chroma_hue_match)

            if chroma_mode == "green":
                cap = np.maximum(r, b) + 1.0
                g[despill_mask] = np.minimum(g[despill_mask], cap[despill_mask])
            elif chroma_mode == "magenta":
                cap = g + 4.0
                r[despill_mask] = np.minimum(r[despill_mask], cap[despill_mask] + np.maximum(0.0, r[despill_mask] - b[despill_mask]) * 0.25)
                b[despill_mask] = np.minimum(b[despill_mask], cap[despill_mask] + np.maximum(0.0, b[despill_mask] - r[despill_mask]) * 0.25)
            else:
                cap = np.maximum(r, g) + 3.0
                b[despill_mask] = np.minimum(b[despill_mask], cap[despill_mask])

        out_rgb = np.stack([r, g, b], axis=-1)
        out_rgb = np.clip(out_rgb, 0, 255).astype(np.uint8)
        alpha_u8 = np.clip(alpha, 0, 255).astype(np.uint8)
        alpha_u8[alpha_u8 < 12] = 0
        arr[:, :, :3] = out_rgb
        arr[:, :, 3] = alpha_u8
    else:
        # Neutral off-white studio fallback: gradient-guarded exterior floodfill
        gx = np.zeros((h, w), dtype=np.float32)
        gy = np.zeros((h, w), dtype=np.float32)
        gx[:, 1:] = np.sum(np.abs(rgb[:, 1:, :] - rgb[:, :-1, :]), axis=-1)
        gy[1:, :] = np.sum(np.abs(rgb[1:, :, :] - rgb[:-1, :, :]), axis=-1)
        grad = np.maximum(gx, gy)

        cand = (dist_bg < 34.0) & (grad < 26.0)
        ext_bg = _edge_connected_bg_mask(cand)
        dilated = np.asarray(
            Image.fromarray(ext_bg.astype(np.uint8) * 255, mode="L").filter(ImageFilter.MaxFilter(5))
        ) > 127
        halo = dilated & (~ext_bg)

        alpha = np.full((h, w), 255.0, dtype=np.float32)
        alpha[ext_bg] = 0.0
        alpha[halo] = np.clip((dist_bg[halo] - 14.0) / 20.0, 0.0, 1.0) * 255.0
        arr[:, :, 3] = np.clip(alpha, 0, 255).astype(np.uint8)

    out_img = Image.fromarray(arr, mode="RGBA")
    buf = io.BytesIO()
    out_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _detect_foreground_bbox(img: Image.Image) -> tuple[float, float, float, float]:
    """Estimate normalized ``(x0, y0, x1, y1)`` foreground subject bounds using alpha channel or corners."""
    w, h = img.size
    if w < 16 or h < 16:
        return (0.18, 0.04, 0.82, 0.96)
    sw = 160
    sh = max(32, int(round(h * (sw / float(w)))))
    if img.mode == "RGBA":
        a_small = np.asarray(img.getchannel("A").resize((sw, sh), Image.Resampling.BILINEAR))
        if int(a_small.min()) < 24:
            ys, xs = np.where(a_small > 24)
            if xs.size > 0 and ys.size > 0 and (int(ys.max()) - int(ys.min())) >= int(sh * 0.25):
                return (
                    max(0.0, int(xs.min()) / float(sw)),
                    max(0.0, int(ys.min()) / float(sh)),
                    min(1.0, (int(xs.max()) + 1) / float(sw)),
                    min(1.0, (int(ys.max()) + 1) / float(sh)),
                )

    small = img.convert("RGB").resize((sw, sh), Image.Resampling.BILINEAR)
    px = small.load()
    corners = [
        px[1, 1],
        px[sw - 2, 1],
        px[1, sh - 2],
        px[sw - 2, sh - 2],
    ]
    bg_r = sum(c[0] for c in corners) // 4
    bg_g = sum(c[1] for c in corners) // 4
    bg_b = sum(c[2] for c in corners) // 4

    min_x, min_y = sw, sh
    max_x, max_y = -1, -1
    for y in range(sh):
        for x in range(sw):
            r, g, b = px[x, y]
            dist = abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b)
            if dist > 20:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y

    if max_x <= min_x or max_y <= min_y or (max_y - min_y) < int(sh * 0.25):
        return (0.18, 0.04, 0.82, 0.96)
    return (
        max(0.0, min_x / float(sw)),
        max(0.0, min_y / float(sh)),
        min(1.0, (max_x + 1) / float(sw)),
        min(1.0, (max_y + 1) / float(sh)),
    )


def _normalize_box_coords(raw_box: Any) -> tuple[float, float, float, float] | None:
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return None
    try:
        vals = [float(v) for v in raw_box]
    except (TypeError, ValueError):
        return None
    if any(v > 1.01 for v in vals) and all(0.0 <= v <= 1000.0 for v in vals):
        vals = [v / 1000.0 for v in vals]
    x0, y0, x1, y1 = vals
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        return None
    bw, bh = x1 - x0, y1 - y0
    if bw < 0.08 or bh < 0.08 or bw > 0.95 or bh > 0.95:
        return None
    return (x0, y0, x1, y1)


def crop_portrait_detail_zones(
    portrait_bytes: bytes,
    boxes: dict[str, Any] | None = None,
) -> dict[str, bytes]:
    """Crop ``face``, ``attire``, ``lower`` square detail close-ups from a clean standing portrait."""
    out: dict[str, bytes] = {}
    with Image.open(io.BytesIO(portrait_bytes)) as raw:
        rgba = raw.convert("RGBA")
        w, h = rgba.size
        fx0, fy0, fx1, fy1 = _detect_foreground_bbox(rgba)
        # Composite onto warm studio ivory backdrop so transparent cutouts yield clean detail cards
        bg_canvas = Image.new("RGBA", (w, h), (*CANVAS_BG, 255))
        img = Image.alpha_composite(bg_canvas, rgba).convert("RGB")
        fh = max(0.35, fy1 - fy0)
        fw = max(0.24, fx1 - fx0)
        fcx = (fx0 + fx1) * 0.5
        half_w = min(0.45, max(0.22, fw * 0.65))

        fallback_boxes: dict[str, tuple[float, float, float, float]] = {
            "face": (
                max(0.0, fcx - half_w * 0.72),
                max(0.0, fy0 - 0.03 * fh),
                min(1.0, fcx + half_w * 0.72),
                min(1.0, fy0 + 0.27 * fh),
            ),
            "attire": (
                max(0.0, fcx - half_w * 0.95),
                max(0.0, fy0 + 0.20 * fh),
                min(1.0, fcx + half_w * 0.95),
                min(1.0, fy0 + 0.62 * fh),
            ),
            "lower": (
                max(0.0, fcx - half_w * 0.92),
                max(0.0, fy0 + 0.58 * fh),
                min(1.0, fcx + half_w * 0.92),
                min(1.0, fy1 + 0.03 * fh),
            ),
        }

        provided = boxes if isinstance(boxes, dict) else {}
        for zone in ("face", "attire", "lower"):
            nx0, ny0, nx1, ny1 = _normalize_box_coords(provided.get(zone)) or fallback_boxes[zone]
            px0, py0 = int(round(nx0 * w)), int(round(ny0 * h))
            px1, py1 = int(round(nx1 * w)), int(round(ny1 * h))
            bw = max(16, px1 - px0)
            bh = max(16, py1 - py0)
            # Expand to balanced 1:1 square viewport centered on the detected region
            side = min(max(bw, bh), min(w, h))
            cx = (px0 + px1) // 2
            cy = (py0 + py1) // 2
            sx0 = max(0, min(w - side, cx - side // 2))
            sy0 = max(0, min(h - side, cy - side // 2))
            crop = img.crop((sx0, sy0, sx0 + side, sy0 + side))
            buf = io.BytesIO()
            crop.save(buf, format="PNG", optimize=True)
            out[zone] = buf.getvalue()
    return out


def _classify_rgb_pixel(r: int, g: int, b: int) -> tuple[str, float]:
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v < 0.22:
        return "black", 1.0
    if s < 0.13:
        if v >= 0.78:
            return "white", 0.9
        if v >= 0.34:
            return "gray", 0.95
        return "black", 1.0
    deg = h * 360.0
    if deg >= 342.0 or deg < 14.0:
        return ("pink" if (s < 0.48 and v > 0.78) else "red"), 1.35
    if 14.0 <= deg < 42.0:
        if v < 0.68 or (s < 0.56 and v < 0.86):
            return "brown", 1.25
        return "orange", 1.35
    if 42.0 <= deg < 68.0:
        return ("brown" if v < 0.48 else "yellow"), 1.35
    if 68.0 <= deg < 165.0:
        return "green", 1.35
    if 165.0 <= deg < 252.0:
        return "blue", 1.35
    if 252.0 <= deg < 305.0:
        return "purple", 1.35
    return "pink", 1.35


def extract_dominant_color_family(image_bytes: bytes) -> tuple[str, str]:
    """Sample dominant foreground garment color family & hex RGB from an item image."""
    fallback_hex = {c["key"]: c["hex"] for c in GARMENT_COLOR_FAMILIES}
    with Image.open(io.BytesIO(image_bytes)) as raw:
        small = raw.convert("RGBA").resize((64, 64), Image.Resampling.BILINEAR)
        px = small.load()
        bg_samples: list[tuple[int, int, int]] = []
        for cx, cy in ((0, 0), (63, 0), (0, 63), (63, 63), (4, 4), (59, 4), (4, 59), (59, 59)):
            r, g, b, a = px[cx, cy]
            if a > 128:
                bg_samples.append((r, g, b))
        bg_rgb = (
            tuple(sum(pt[i] for pt in bg_samples) // len(bg_samples) for i in range(3))
            if bg_samples
            else (247, 247, 248)
        )

        scores: dict[str, float] = {}
        rgb_sums: dict[str, list[int]] = {}
        rgb_counts: dict[str, int] = {}
        for y in range(4, 60):
            for x in range(4, 60):
                r, g, b, a = px[x, y]
                if a < 100:
                    continue
                if bg_samples and (abs(r - bg_rgb[0]) + abs(g - bg_rgb[1]) + abs(b - bg_rgb[2])) < 26:
                    continue
                fam, weight = _classify_rgb_pixel(r, g, b)
                scores[fam] = scores.get(fam, 0.0) + weight
                acc = rgb_sums.setdefault(fam, [0, 0, 0])
                acc[0] += r
                acc[1] += g
                acc[2] += b
                rgb_counts[fam] = rgb_counts.get(fam, 0) + 1

        if not scores:
            return "white", fallback_hex.get("white", "#F3EFEA")

        best_fam = max(scores.items(), key=lambda kv: kv[1])[0]
        cnt = max(1, rgb_counts.get(best_fam, 1))
        mr, mg, mb = [min(255, max(0, v // cnt)) for v in rgb_sums[best_fam]]
        return best_fam, f"#{mr:02X}{mg:02X}{mb:02X}"


_CHROMA_PENALTY_MATRIX: dict[str, dict[str, int]] = {
    "magenta": {"purple": 100, "pink": 85, "red": 60, "blue": 10},
    "green": {"green": 100, "blue": 30, "yellow": 18},
    "red": {"red": 100, "orange": 75, "pink": 35, "brown": 25},
    "blue": {"blue": 100, "purple": 65, "green": 20},
}

_CHROMA_SPECS_ZH: dict[str, str] = {
    "green": "【抠像幕布底色要求】纯平均匀的亮翠绿幕背景（#00FF00），无阴影、无反光、无渐变。",
    "magenta": "【抠像幕布底色要求】纯平均匀的高饱和品红幕背景（#FF00FF），无阴影、无反光、无渐变。",
    "red": "【抠像幕布底色要求】纯平均匀的高饱和正红幕背景（#FF0000），无阴影、无反光、无渐变。",
    "blue": "【抠像幕布底色要求】纯平均匀的纯钴蓝幕背景（#0044FF），无阴影、无反光、无渐变。",
}

_APPEARANCE_COLOR_CUES: tuple[tuple[str, str], ...] = (
    ("蓝发", "blue"),
    ("深蓝", "blue"),
    ("冰蓝", "blue"),
    ("天蓝", "blue"),
    ("雾蓝", "blue"),
    ("蓝瞳", "blue"),
    ("蓝眼", "blue"),
    ("蓝眸", "blue"),
    ("红发", "red"),
    ("酒红", "red"),
    ("绯红", "red"),
    ("红瞳", "red"),
    ("红眼", "red"),
    ("绯瞳", "red"),
    ("赤瞳", "red"),
    ("粉发", "pink"),
    ("樱粉", "pink"),
    ("粉瞳", "pink"),
    ("粉眼", "pink"),
    ("粉眸", "pink"),
    ("紫发", "purple"),
    ("淡紫", "purple"),
    ("浅紫", "purple"),
    ("紫瞳", "purple"),
    ("紫眼", "purple"),
    ("紫眸", "purple"),
    ("堇色", "purple"),
    ("绿发", "green"),
    ("翠绿", "green"),
    ("绿瞳", "green"),
    ("绿眼", "green"),
    ("碧瞳", "green"),
    ("翠瞳", "green"),
)


def choose_optimal_chroma_screen(
    outfit_colors: Sequence[str] | set[str],
    profile_colors: Sequence[str] | set[str] = (),
    appearance_text: str = "",
) -> tuple[str, str]:
    """Select the lowest-conflict chroma-key backdrop color from outfit + character appearance hues."""
    all_colors = {str(c or "").strip().lower() for c in outfit_colors if str(c or "").strip()}
    for c in profile_colors:
        val = str(c or "").strip().lower()
        if val:
            all_colors.add(val)
    text = str(appearance_text or "").lower()
    for cue, fam in _APPEARANCE_COLOR_CUES:
        if cue in text:
            all_colors.add(fam)

    best_key = "green"
    best_score = 10**9
    # Prefer green first when neutral (furthest from skin/pink/purple pupils), magenta/red when green/blue conflict
    for idx, key in enumerate(("green", "magenta", "red", "blue")):
        penalties = _CHROMA_PENALTY_MATRIX[key]
        score = sum(penalties.get(c, 0) for c in all_colors) * 10 + idx
        if score < best_score:
            best_score = score
            best_key = key
    return best_key, _CHROMA_SPECS_ZH[best_key]
