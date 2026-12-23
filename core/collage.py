"""Dynamic Editorial Outfit Reference Sheet (collage) generator via Pillow."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import colorsys
import functools
import hashlib
import io
import os
import subprocess
import sys
import threading
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .constants import GARMENT_COLOR_FAMILIES, slot_map_from_defs
from .media import MAX_IMAGE_BYTES, MediaStore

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
    # A connected outer ring seeds all four sides. Visit horizontal runs rather
    # than allocating a Python tuple per background pixel on a 4K canvas.
    stride = w + 4
    pixels = bytearray((h + 4) * stride)
    grid = np.frombuffer(pixels, dtype=np.uint8).reshape(h + 4, stride)
    grid[1:-1, 1:-1] = 1
    grid[2:-2, 2:-2] = cand_bool
    pending = [stride + 1]
    while pending:
        seed = pending.pop()
        if pixels[seed] != 1:
            continue
        left = pixels.rfind(b"\x00", seed - seed % stride, seed) + 1
        right = pixels.find(b"\x00", seed)
        pixels[left:right] = b"\x02" * (right - left)
        for offset in (-stride, stride):
            stop = right + offset
            pos = pixels.find(b"\x01", left + offset, stop)
            while pos >= 0:
                pending.append(pos)
                end = pixels.find(b"\x00", pos, stop)
                if end < 0:
                    break
                pos = pixels.find(b"\x01", end + 1, stop)
    return grid[2:-2, 2:-2] == 2


def _dilate_square(values: np.ndarray, radius: int) -> np.ndarray:
    """Separable max filter for binary masks and 8-bit edge contrast."""
    result = values.copy()
    for axis in (0, 1):
        line = result.swapaxes(0, axis)
        source = line.copy()
        for offset in range(1, radius + 1):
            np.maximum(line[offset:], source[:-offset], out=line[offset:])
            np.maximum(line[:-offset], source[offset:], out=line[:-offset])
    return result


def _filter_small_connected_components(mask: np.ndarray, min_pixels: int) -> np.ndarray:
    """Drop isolated tiny connected regions (e.g. anime pupils, gems, earrings) from interior hole masks."""
    if min_pixels <= 1 or not np.any(mask):
        return mask
    # Label horizontal runs, rather than materializing one Python tuple per pixel.
    h, w = mask.shape
    stride = w + 2
    grid = np.zeros((h + 2, stride), dtype=np.uint8)
    grid[1:-1, 1:-1] = mask
    pixels = bytearray(grid)
    kept = bytearray(len(pixels))
    cursor = 0
    while (seed := pixels.find(b"\x01", cursor)) >= 0:
        pending, runs, count = [seed], [], 0
        cursor = seed + 1
        while pending:
            pos = pending.pop()
            if not pixels[pos]:
                continue
            left = pixels.rfind(b"\x00", 0, pos) + 1
            right = pixels.find(b"\x00", pos)
            pixels[left:right] = bytes(right - left)
            count += right - left
            runs.append((left, right))
            for offset in (-stride, stride):
                end = right + offset
                start = left + offset
                while (neighbor := pixels.find(b"\x01", start, end)) >= 0:
                    pending.append(neighbor)
                    start = pixels.find(b"\x00", neighbor) + 1
        if count >= min_pixels:
            for left, right in runs:
                kept[left:right] = b"\x01" * (right - left)
    return np.frombuffer(kept, dtype=bool).reshape(grid.shape)[1:-1, 1:-1]


# Work is dispatched via asyncio.to_thread. Keep the lock inside the worker so
# cancelling a request cannot start a second allocation while the first runs.
_IMAGE_WORK_LOCK = threading.RLock()
# asyncio.to_thread copies the current task context. A nested call is timed once.
image_work_observer = ContextVar("wardrobe_image_work", default=None)


def _serial_image_work(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        observe = image_work_observer.get()
        if not observe:
            with _IMAGE_WORK_LOCK:
                return fn(*args, **kwargs)
        token = image_work_observer.set(None)
        try:
            if not _IMAGE_WORK_LOCK.acquire(blocking=False):
                observe("waiting", time.monotonic())
                _IMAGE_WORK_LOCK.acquire()
            try:
                observe("running", time.monotonic())
                return fn(*args, **kwargs)
            finally:
                _IMAGE_WORK_LOCK.release()
                observe("finished", time.monotonic())
        finally:
            image_work_observer.reset(token)
    return run


def _available_commit_mb() -> int | None:
    """Windows commit headroom, not free physical RAM or the working set."""
    if sys.platform != "win32":
        return None
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (name, ctypes.c_uint64) for name in (
                "total_phys", "avail_phys", "total_page", "avail_page", "total_va", "avail_va", "extended",
            )
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return status.avail_page // (1024 * 1024)
    return None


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
    model_name: str = "birefnet-general-lite",
    *,
    models_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Check whether lightweight ``onnxruntime`` and the selected ONNX weights are ready (never downloads)."""
    import importlib.util

    clean_model = str(model_name or "birefnet-general-lite").strip() or "birefnet-general-lite"
    if clean_model not in _REMBG_MODEL_URLS:
        raise ValueError("仅支持 BiRefNet General Lite 本地权重")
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


def get_all_rembg_statuses(*, models_dir: Path | str | None = None) -> dict[str, dict[str, Any]]:
    """Return readiness status and target file path for every supported local ONNX cutout model."""
    return {name: get_rembg_status(name, models_dir=models_dir) for name in _REMBG_MODEL_URLS}


def check_local_cutout_memory(*, validate_only: bool = False) -> None:
    """Conservative low-commit guard before spending a generation call or starting ORT."""
    available = _available_commit_mb()
    # BiRefNet Lite peaked at ~6 GiB private commit on Windows. Reserve headroom.
    required = 1024 if validate_only else 7680
    if available is not None and available < required:
        raise MemoryError(f"系统可用提交空间仅 {available} MiB（至少需要 {required} MiB），已暂停本机抠图。请释放内存后重试。")


@_serial_image_work
def _run_ort_worker(model_path: Path, pixels: bytes = b"") -> bytes:
    """One invocation per inference or model check. Never load ORT in AstrBot."""
    check_local_cutout_memory(validate_only=not pixels)
    worker = Path(__file__).with_name("_ort_worker.py")
    proc = subprocess.run(
        [sys.executable, "-B", str(worker), str(model_path)], input=pixels,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        env={**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
    )
    if proc.returncode:
        message = proc.stderr.decode("utf-8", errors="replace")[-800:]
        if proc.returncode in (137, -9, 0xC0000017, 0xC000012D) or any(
            word in message.lower() for word in ("memoryerror", "bad_alloc", "out of memory", "allocate memory", "1455")
        ):
            raise MemoryError("本机抠图进程内存不足，请释放内存后重试。")
        raise RuntimeError(f"本机推理进程异常退出 ({proc.returncode})：{message}")
    if pixels and len(proc.stdout) != 1024 * 1024:
        raise RuntimeError("本机模型未返回有效蒙版。")
    return proc.stdout


_REMBG_MODEL_URLS: dict[str, str] = {
    "birefnet-general-lite": "https://github.com/danielgatis/rembg/releases/download/v0.0.0/BiRefNet-general-bb_swin_v1_tiny-epoch_232.onnx",
}

_REMBG_DOWNLOAD_SOURCES: dict[str, tuple[str, str]] = {
    "gh_ddlc": ("国内镜像 (gh.ddlc.top)", "https://gh.ddlc.top/"),
    "ghproxy_net": ("国内镜像 (ghproxy.net)", "https://ghproxy.net/"),
    "gh_proxy_com": ("国内镜像 (gh-proxy.com)", "https://gh-proxy.com/"),
}


async def _download_rembg_weights_async(
    model_name: str,
    model_path: Path,
    *,
    proxy: str = "",
    source: str = "auto",
    progress_cb: Any = None,
) -> None:
    """Stream-download ONNX weights asynchronously with IPv4 connector, system-proxy detection, and HTTP Range resume."""
    import asyncio
    import os
    import re
    import socket
    import urllib.request
    import aiohttp

    base_url = _REMBG_MODEL_URLS.get(model_name)
    if not base_url:
        return
    model_path.parent.mkdir(parents=True, exist_ok=True)
    proxy_clean = str(proxy or "").strip()
    if not proxy_clean:
        sys_proxies = urllib.request.getproxies()
        proxy_clean = str(sys_proxies.get("https") or sys_proxies.get("http") or "").strip()

    clean_source = str(source or "auto").strip().lower() or "auto"
    candidates: list[tuple[str, str, str]] = []
    if clean_source == "direct":
        if proxy_clean:
            candidates.append(("代理直连 GitHub", base_url, proxy_clean))
        else:
            candidates.append(("直连 GitHub", base_url, ""))
    elif clean_source in _REMBG_DOWNLOAD_SOURCES:
        label, prefix = _REMBG_DOWNLOAD_SOURCES[clean_source]
        candidates.append((label, f"{prefix}{base_url}", proxy_clean))
    else:
        if proxy_clean:
            candidates.append(("代理直连 GitHub", base_url, proxy_clean))
        candidates.append(("直连 GitHub", base_url, ""))
        for label, prefix in _REMBG_DOWNLOAD_SOURCES.values():
            candidates.append((label, f"{prefix}{base_url}", ""))

    part_path = model_path.parent / f".{model_name}.part"
    errors: list[str] = []
    # total=None: never cap total download duration; sock_read=45 detects stalled TCP streams quickly and resumes via Range
    timeout = aiohttp.ClientTimeout(total=None, connect=20, sock_connect=20, sock_read=45)
    base_headers = {"User-Agent": "SOLIS-Wardrobe/1.2"}
    connector = aiohttp.TCPConnector(family=socket.AF_INET)
    expected_total = 0

    async with aiohttp.ClientSession(timeout=timeout, headers=base_headers, connector=connector, trust_env=True) as session:
        for label, url, use_proxy in candidates:
            max_resumes = 8
            for attempt in range(max_resumes):
                existing = part_path.stat().st_size if part_path.is_file() else 0
                if expected_total > 0 and existing >= expected_total:
                    os.replace(part_path, model_path)
                    return
                try:
                    req_headers: dict[str, str] = {}
                    if existing > 0:
                        req_headers["Range"] = f"bytes={existing}-"
                    if callable(progress_cb):
                        if existing > 0 and expected_total > 0:
                            pct = min(92, 55 + int((existing / expected_total) * 37))
                            progress_cb(
                                pct,
                                f"断点续传 ({label})：{existing / (1024 * 1024):.1f} / {expected_total / (1024 * 1024):.1f} MB",
                            )
                        else:
                            progress_cb(55, f"尝试通过 {label} 下载 {model_name}.onnx")
                    req_kwargs: dict[str, Any] = {"allow_redirects": True, "headers": req_headers}
                    if use_proxy:
                        req_kwargs["proxy"] = use_proxy
                    async with session.get(url, **req_kwargs) as resp:
                        if resp.status == 416 and existing > 1024 * 1024:
                            os.replace(part_path, model_path)
                            return
                        if resp.status >= 400:
                            raise RuntimeError(f"HTTP {resp.status}")

                        if resp.status == 206 and existing > 0:
                            mode = "ab"
                            downloaded = existing
                            cr = resp.headers.get("Content-Range") or ""
                            m_cr = re.search(r"/(\d+)$", cr)
                            if m_cr:
                                expected_total = int(m_cr.group(1))
                            elif not expected_total:
                                cl = int(resp.headers.get("Content-Length") or 0)
                                expected_total = existing + cl if cl > 0 else 0
                        else:
                            mode = "wb"
                            downloaded = 0
                            cl = int(resp.headers.get("Content-Length") or 0)
                            if cl > 0:
                                expected_total = cl

                        last_reported_bytes = downloaded
                        got_new_bytes = 0
                        with part_path.open(mode) as fh:
                            async for chunk in resp.content.iter_chunked(128 * 1024):
                                if not chunk:
                                    continue
                                fh.write(chunk)
                                downloaded += len(chunk)
                                got_new_bytes += len(chunk)
                                if callable(progress_cb) and (
                                    downloaded - last_reported_bytes >= 512 * 1024
                                    or (expected_total > 0 and downloaded >= expected_total)
                                ):
                                    last_reported_bytes = downloaded
                                    mb_done = downloaded / (1024 * 1024)
                                    if expected_total > 0:
                                        pct = min(92, 55 + int((downloaded / expected_total) * 37))
                                        mb_tot = expected_total / (1024 * 1024)
                                        progress_cb(pct, f"正在下载 {model_name}.onnx（{mb_done:.1f} / {mb_tot:.1f} MB）")
                                    else:
                                        progress_cb(70, f"正在下载 {model_name}.onnx（已下载 {mb_done:.1f} MB）")

                    if expected_total > 0 and downloaded < expected_total:
                        # Stream ended early; loop to resume from current offset
                        if got_new_bytes == 0:
                            raise RuntimeError(f"流提前结束（{downloaded}/{expected_total} 字节）")
                        await asyncio.sleep(1.0)
                        continue
                    if downloaded < 1024 * 1024:
                        part_path.unlink(missing_ok=True)
                        raise RuntimeError(f"下载文件体积异常（仅 {downloaded} 字节）")
                    os.replace(part_path, model_path)
                    return
                except Exception as exc:
                    cur_size = part_path.stat().st_size if part_path.is_file() else 0
                    # If we made progress on this attempt, keep resuming on the same mirror; otherwise switch mirror
                    if cur_size > existing and attempt + 1 < max_resumes:
                        if callable(progress_cb):
                            mb_done = cur_size / (1024 * 1024)
                            mb_tot_s = f" / {expected_total / (1024 * 1024):.1f}" if expected_total > 0 else ""
                            progress_cb(
                                min(92, 55 + int((cur_size / expected_total) * 37)) if expected_total > 0 else 65,
                                f"连接抖动，2 秒后自动断点续传（{mb_done:.1f}{mb_tot_s} MB）…",
                            )
                        await asyncio.sleep(2.0)
                        continue
                    errors.append(f"{label}: {exc}")
                    break
    raise RuntimeError("所有下载线路均失败（" + "；".join(errors[:3]) + "）")


async def prepare_rembg_model_async(
    model_name: str = "birefnet-general-lite",
    *,
    models_dir: Path | str | None = None,
    proxy: str = "",
    source: str = "auto",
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

    clean_model = str(model_name or "birefnet-general-lite").strip() or "birefnet-general-lite"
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
        _report(52, f"准备下载 {clean_model}.onnx 权重文件")
        try:
            await _download_rembg_weights_async(
                clean_model, model_path, proxy=proxy_clean, source=source, progress_cb=_report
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
        await asyncio.to_thread(_run_ort_worker, model_path)
        updated = get_rembg_status(clean_model, models_dir=models_dir)
        _report(100, "本机 AI 抠图已就绪")
        return {**updated, "ok": True, "installed_now": installed_now}
    except Exception as exc:
        updated = get_rembg_status(clean_model, models_dir=models_dir)
        return {**updated, "ok": False, "error": f"初始化本机 AI 抠图模型失败：{exc}"}


def delete_rembg_model(
    model_name: str = "birefnet-general-lite",
    *,
    models_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Delete a locally cached ONNX cutout weight file."""
    clean_model = str(model_name or "birefnet-general-lite").strip() or "birefnet-general-lite"
    status = get_rembg_status(clean_model, models_dir=models_dir)
    model_path = Path(status["model_path"])
    deleted = False
    if model_path.is_file():
        model_path.unlink(missing_ok=True)
        deleted = True
    updated = get_rembg_status(clean_model, models_dir=models_dir)
    return {**updated, "ok": True, "deleted": deleted}


@_serial_image_work
def keyout_portrait_with_rembg(
    image_bytes: bytes,
    *,
    model_name: str = "birefnet-general-lite",
    models_dir: Path | str | None = None,
    decontaminate_edges: bool = True,
) -> bytes:
    """Run BiRefNet Lite locally without importing rembg."""
    clean_model = str(model_name or "birefnet-general-lite").strip() or "birefnet-general-lite"
    status = get_rembg_status(clean_model, models_dir=models_dir)
    if not status["model_ready"]:
        raise FileNotFoundError("本机 AI 权重或推理环境未就绪。")

    with Image.open(io.BytesIO(image_bytes)) as raw:
        rgb_img = raw.convert("RGB")
        orig_w, orig_h = rgb_img.size

        target_size = (1024, 1024)
        resized = rgb_img.resize(target_size, Image.Resampling.BILINEAR)
        mask = _run_ort_worker(Path(status["model_path"]), resized.tobytes())
        mask_img = Image.frombytes("L", target_size, mask)
        mask_full = mask_img.resize((orig_w, orig_h), Image.Resampling.LANCZOS)

        out_arr = np.asarray(rgb_img.convert("RGBA"), dtype=np.uint8).copy()
        alpha_u8 = np.asarray(mask_full, dtype=np.uint8).copy()
        alpha_u8[alpha_u8 < 8] = 0

        # Foreground color decontamination: mathematically subtract backdrop tint from semi-transparent edge pixels
        if decontaminate_edges:
            rgb_f = out_arr[:, :, :3]
            border = np.concatenate(
                [
                    rgb_f[:2, :, :].reshape(-1, 3),
                    rgb_f[-2:, :, :].reshape(-1, 3),
                    rgb_f[:, :2, :].reshape(-1, 3),
                    rgb_f[:, -2:, :].reshape(-1, 3),
                ],
                axis=0,
            )
            bg_rgb = np.median(border, axis=0).astype(np.float32)
            edge = (alpha_u8 > 8) & (alpha_u8 < 245)
            if np.any(edge):
                a = np.maximum(alpha_u8[edge].astype(np.float32) / 255.0, 0.22)[:, np.newaxis]
                unmixed = (rgb_f[edge] - (1.0 - a) * bg_rgb[np.newaxis, :]) / a
                out_arr[edge, :3] = np.clip(unmixed, 0.0, 255.0).astype(np.uint8)

        out_arr[:, :, 3] = alpha_u8
        buf = io.BytesIO()
        Image.fromarray(out_arr, mode="RGBA").save(buf, format="PNG", optimize=True)
        return buf.getvalue()


def merge_ai_person_mask_with_chroma(raw_image_bytes: bytes, ai_rgba_bytes: bytes) -> bytes:
    return keyout_portrait_background_rgba(raw_image_bytes, ai_rgba_bytes=ai_rgba_bytes)


def merge_ai_person_mask_with_neutral_backdrop(raw_image_bytes: bytes, ai_rgba_bytes: bytes) -> bytes:
    return keyout_portrait_background_rgba(raw_image_bytes, ai_rgba_bytes=ai_rgba_bytes)


def _neutral_matte(raw_arr: np.ndarray, ai_arr: np.ndarray | None) -> np.ndarray | None:
    """Use the same studio matte with or without a person mask; reject unreliable borders."""
    h, w = raw_arr.shape[:2]
    rgb = raw_arr[:, :, :3]
    ai_alpha = ai_arr[:, :, 3] if ai_arr is not None else np.broadcast_to(np.uint8(0), (h, w))
    border = np.concatenate(
        [
            rgb[:3, :, :].reshape(-1, 3),
            rgb[-3:, :, :].reshape(-1, 3),
            rgb[:, :3, :].reshape(-1, 3),
            rgb[:, -3:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    r0, g0, b0 = np.median(border, axis=0).astype(np.float32)
    border_chroma = float(max(r0, g0, b0) - min(r0, g0, b0))
    border_luma = float(0.299 * r0 + 0.587 * g0 + 0.114 * b0)
    border_dist = np.sqrt(np.sum((border - np.array([r0, g0, b0], dtype=np.float32)) ** 2, axis=1))
    border_uniform_ratio = float(np.mean(border_dist <= 22.0))

    # Only fuse if the outer border really is a uniform neutral/light studio backdrop
    if border_chroma > 30.0 or border_luma < 140.0 or border_uniform_ratio < 0.45:
        return None

    bg = np.array([r0, g0, b0], dtype=np.float32)
    dist = np.empty((h, w), dtype=np.float32)
    contrast = np.empty((h, w), dtype=np.uint8)
    px_chroma = np.empty_like(contrast)
    for y in range(0, h, 128):
        rows = slice(y, y + 128)
        block = rgb[rows]
        delta = block - bg
        dist[rows] = np.sqrt(np.sum(delta * delta, axis=2))
        contrast[rows] = np.max(np.abs(delta), axis=2)
        px_chroma[rows] = np.max(block, axis=2) - np.min(block, axis=2)

    # A pale prop can match the studio color, especially inside glass, lace or
    # a white blouse. Follow the exterior at the measured noise level instead
    # of flooding across white highlights. Keep soft studio shadows at the edge.
    border_noise = np.percentile(border_dist[border_dist <= 22], 95)
    tolerance = float(np.clip(border_noise * 2 + 4, 10, 22))
    exterior = _edge_connected_bg_mask((dist <= tolerance) & (px_chroma < 28) & (ai_alpha < 128))
    shadow = (dist < 44) & (px_chroma < 28) & (ai_alpha < 128) & (rgb.max(axis=2) < bg.max() - 5)
    # Let broad, even shadows through, but do not follow textured white trim.
    flat_shadow = ~_dilate_square(~shadow, 2)
    shadow &= _dilate_square(flat_shadow, 2) | _dilate_square(exterior, 2)
    exterior |= _edge_connected_bg_mask(exterior | shadow) & shadow
    # Only punch an enclosed gap if it contains a flat, screen-colored core.
    # Exact single pixels in textured highlights are not evidence of a hole.
    exact = (dist < 1) & (px_chroma <= 14) & (ai_alpha < 32)
    core = ~_dilate_square(~exact, 3)
    background = exterior | (exact & _dilate_square(core, 3))
    out = raw_arr.copy()
    out[background, 3] = 0

    # Estimate coverage only in a narrow band. For C = a*F + (1-a)*B,
    # |C-B| / |F-B| estimates a, using the local strongest contrast as F.
    # Avoid unmixing very low alpha or amplifying noise on pale objects.
    # Two separable passes keep wide, defocused fringes affordable at 4K.
    near = _dilate_square(background, 3)
    edge = near & ~background & (ai_alpha < 245)
    if np.any(edge):
        # Farther from the outline, taper the correction to avoid carving
        # holes in light details next to a dark outline.
        band = np.asarray(Image.fromarray(background.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(3)))
        strength = np.clip(band[edge].astype(np.float32) / 76, 0, 1)
        peak = _dilate_square(contrast, 3)[edge].astype(np.float32)
        ratio = np.minimum(1.0, contrast[edge] * 1.06 / np.maximum(peak, 1))
        coverage = 1 - strength * (1 - ratio) * np.clip((peak - 35) / 45, 0, 1)
        coverage = np.maximum(coverage, ai_alpha[edge] / 255.0)
        recovered = bg + (rgb[edge] - bg) / np.maximum(coverage[:, None], 0.25)
        out[edge, :3] = np.clip(np.rint(recovered), 0, 255).astype(np.uint8)
        out[edge, 3] = np.rint(coverage * 255).astype(np.uint8)

    # Preserve the model's soft silhouette where it meets the actual backdrop,
    # not over opaque props behind the person. Never add low-confidence haze.
    hair = near & (ai_alpha >= 32) & (ai_alpha < 255) & (dist < 44) & (px_chroma < 28)
    if ai_arr is not None:
        out[hair] = ai_arr[hair]
    return out



_L0_DENOISE_LAMBDAS: dict[str, float] = {
    "light": 0.0015,
    "medium": 0.004,
    "strong": 0.008,
}


@functools.lru_cache(maxsize=6)
def _l0_spectrum(h, w):
    fx = np.zeros((h, w), dtype=np.float32)
    fy = np.zeros_like(fx)
    fx[0, 0], fx[0, -1] = 1., -1.
    fy[0, 0], fy[-1, 0] = 1., -1.
    return np.abs(np.fft.rfft2(fx)) ** 2 + np.abs(np.fft.rfft2(fy)) ** 2


def _has_grain(tile, interior=None):
    # Count weak high-frequency fluctuations away from high contrast outlines.
    if min(tile.shape[:2]) < 32:
        return True
    channel = tile[:, :, 1].astype(np.int16)
    mid = channel[1:-1:2, 1:-1:2]
    residual = abs(4 * mid - channel[:-2:2, 1:-1:2] - channel[2::2, 1:-1:2]
                   - channel[1:-1:2, :-2:2] - channel[1:-1:2, 2::2])
    weak = (residual >= 6) & (residual <= 64)
    if interior is not None:
        visible = interior[1:-1:2, 1:-1:2]
        weak &= visible
        return np.count_nonzero(weak) > np.count_nonzero(visible) * .01
    return np.count_nonzero(weak) > weak.size * .01


def _l0_smooth_rgb_rfft(rgb_u8: np.ndarray, *, lam: float, kappa: float = 2.5, beta_max: float = 2e4) -> np.ndarray:
    """Fast pure-NumPy L0 Gradient Smoothing (Xu et al. 2011) using rfft2 to remove GPT-style anime grain."""
    # Contiguous channel planes let both FFT passes operate on the last two axes.
    s = np.ascontiguousarray(rgb_u8.transpose(2, 0, 1), dtype=np.float32) / 255.0
    _, h, w = s.shape
    denorm_2 = _l0_spectrum(h, w)
    normin1 = np.fft.rfft2(s)

    dx = np.empty_like(s)
    dy = np.empty_like(s)
    normin2 = np.empty_like(s)

    beta = 2.0 * float(lam)
    while beta < beta_max:
        np.subtract(s[:, :, 1:], s[:, :, :-1], out=dx[:, :, :-1])
        dx[:, :, -1] = s[:, :, 0] - s[:, :, -1]
        np.subtract(s[:, 1:], s[:, :-1], out=dy[:, :-1])
        dy[:, -1] = s[:, 0] - s[:, -1]
        np.multiply(dx, dx, out=normin2)
        normin2 += dy * dy
        keep = (normin2[0] + normin2[1] + normin2[2]) >= (lam / beta)
        dx *= keep
        dy *= keep
        normin2[:, :, 0] = dx[:, :, -1] - dx[:, :, 0]
        np.subtract(dx[:, :, :-1], dx[:, :, 1:], out=normin2[:, :, 1:])
        normin2[:, 0] += dy[:, -1] - dy[:, 0]
        normin2[:, 1:] += dy[:, :-1] - dy[:, 1:]
        fs = np.fft.rfft2(normin2)
        fs *= beta
        fs += normin1
        fs /= 1.0 + beta * denorm_2
        s = np.fft.irfft2(fs, s=(h, w), axes=(-2, -1)).astype(np.float32, copy=False)
        beta *= kappa

    return np.clip(s * 255.0, 0.0, 255.0).astype(np.uint8).transpose(1, 2, 0)


def _smooth_tiles(rgb: np.ndarray, lam: float, *, size: int = 512, halo: int = 32,
                  interior: np.ndarray | None = None) -> np.ndarray:
    """Two bounded workers per serialized image. Keep tile boundaries and FFT input identical."""
    h, w = rgb.shape[:2]
    if max(h, w) <= size:
        return _l0_smooth_rgb_rfft(rgb, lam=lam) if _has_grain(rgb, interior) else rgb.copy()
    output = rgb.copy()

    def smooth(origin):
        y, x = origin
        y0, x0 = max(0, y - halo), max(0, x - halo)
        y1, x1 = min(h, y + size), min(w, x + size)
        if interior is not None and not interior[y:y1, x:x1].any():
            return
        if not _has_grain(rgb[y:y1, x:x1], None if interior is None else interior[y:y1, x:x1]):
            return
        tile = _l0_smooth_rgb_rfft(rgb[y0:y1 + halo, x0:x1 + halo], lam=lam)
        output[y:y1, x:x1] = tile[y - y0:y1 - y0, x - x0:x1 - x0]

    origins = ((y, x) for y in range(0, h, size) for x in range(0, w, size))
    available = _available_commit_mb()
    if (available is not None and available < 2048) or (os.cpu_count() or 1) < 4:
        for origin in origins:
            smooth(origin)
    else:
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="wardrobe-l0") as pool:
            list(pool.map(smooth, origins))
    return output


def _encode_portrait_png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", compress_level=4)
    if buf.tell() > MAX_IMAGE_BYTES:
        buf.seek(0)
        buf.truncate()
        image.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


@_serial_image_work
def validate_native_portrait(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as image:
        rgba = image.convert("RGBA")
        histogram = rgba.getchannel("A").histogram()
        if sum(histogram[:24]) < .02 * rgba.width * rgba.height or not sum(histogram[24:]):
            raise RuntimeError("当前生图渠道未返回有效的原生透明立绘，请在「立绘与画质」切换抠图方式。")
        if image.format == "PNG" and image.mode == "RGBA" and len(data) <= MAX_IMAGE_BYTES:
            return data
        return _encode_portrait_png(rgba)


def _preserve_directional_lines(original, smooth, strength):
    """Blend original detail back where nearby gradients share a direction, not in grain."""
    # Small overlapping strips bound temporary buffers even for full-resolution portraits.
    previous_tail = None
    for start in range(0, len(original), 192):
        top = max(0, start - 6)
        block = original[top:start + 198, :, :3]
        gray = np.asarray(Image.fromarray(block).convert("L"), dtype=np.float32)
        if min(gray.shape) < 3:
            continue
        dy, dx = np.gradient(gray)

        def mean(v):
            # A 7x7 local average of the structure tensor, via summed areas.
            table = np.pad(v, ((3, 3), (3, 3)), mode="edge")
            table = np.pad(table, ((1, 0), (1, 0))).cumsum(0, dtype=np.float64).cumsum(1)
            return ((table[7:, 7:] - table[:-7, 7:] - table[7:, :-7] + table[:-7, :-7]) / 49).astype(np.float32)

        xx, yy, xy = mean(dx * dx), mean(dy * dy), mean(dx * dy)
        power = xx + yy
        coherence = np.hypot(xx - yy, 2 * xy) / (power + 1e-6)
        weight = strength * np.clip((coherence - .32) / .48, 0, 1) * np.clip((power - 2) / 22, 0, 1)
        rows = slice(start, start + 192)
        factor = weight[start - top:start - top + 192, :, None]
        # L0 also flattens soft shading without strong oriented gradients. Recover
        # the spatially coherent part of its residual, not isolated pixel noise.
        end = min(start + 192, len(original))
        residual = block.astype(np.int16) - smooth[top:top + len(block), :, :3]
        # The preceding strip has already been updated in place.
        if previous_tail is not None:
            residual[:start - top] = previous_tail
        previous_tail = residual[end - top - 6:end - top].copy()
        local = slice(start - top, end - top)
        diff = residual[local].astype(np.float32)
        encoded = np.clip(residual * 3 + 128, 0, 255).astype(np.uint8)
        low = np.asarray(Image.fromarray(encoded).filter(ImageFilter.GaussianBlur(1.35)))
        tone = (low[local].astype(np.float32) - 128) / 3
        # Never move a channel past its source value or alter a protected edge.
        np.clip(tone, np.minimum(diff, 0), np.maximum(diff, 0), out=tone)
        tone_gain = np.float32(min(.96, strength + .16)) * (original[rows, :, 3:4] == 255)
        correction = diff * factor + tone * (1 - factor) * tone_gain
        smooth[rows] = np.rint(smooth[rows] + correction).astype(np.uint8)


@_serial_image_work
def denoise_anime_l0_bytes(image_bytes: bytes, *, level: str = "medium", preserve_lines: bool = False) -> bytes:
    """Apply edge-preserving L0 gradient smoothing to anime illustrations while preserving RGBA transparency."""
    clean_level = str(level or "off").strip().lower()
    lam = _L0_DENOISE_LAMBDAS.get(clean_level)
    if not lam:
        return image_bytes

    with Image.open(io.BytesIO(image_bytes)) as raw:
        has_alpha = raw.mode in ("RGBA", "LA") or (raw.mode == "P" and "transparency" in raw.info)
        if has_alpha:
            rgba = raw.convert("RGBA")
            arr = np.asarray(rgba, dtype=np.uint8).copy()
            alpha = arr[:, :, 3]
            # Composite onto neutral light backdrop before smoothing to prevent dark halo bleeding across transparent edges
            if np.any(alpha < 250):
                bg = Image.new("RGBA", rgba.size, (246, 243, 238, 255))
                comp_rgb = np.asarray(Image.alpha_composite(bg, rgba).convert("RGB"), dtype=np.uint8)
                interior = _dilate_square(alpha < 250, 2) == 0
                smoothed_rgb = _smooth_tiles(comp_rgb, lam=lam, interior=interior)
                # The composite is only solver input, never straight-alpha RGB.
                # Keep the original edge and its 2px neighborhood to avoid halos.
                np.copyto(smoothed_rgb, arr[:, :, :3], where=~interior[:, :, None])
            else:
                smoothed_rgb = _smooth_tiles(arr[:, :, :3], lam=lam)
            if preserve_lines:
                _preserve_directional_lines(arr, smoothed_rgb, {"light": .85, "medium": .72, "strong": .45}[clean_level])
            arr[:, :, :3] = smoothed_rgb
            arr[:, :, 3] = alpha
            return _encode_portrait_png(Image.fromarray(arr))

        rgb = raw.convert("RGB")
        smoothed = _smooth_tiles(np.asarray(rgb, dtype=np.uint8), lam=lam)
        return _encode_portrait_png(Image.fromarray(smoothed))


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


def _red_screen_spill(rgb: np.ndarray, background: np.ndarray) -> np.ndarray:
    """Follow red matte bleed into hair/lighting, not isolated reds in the subject."""
    r, g, b = rgb.transpose(2, 0, 1)
    # Compression and blue hair turn pure red into crimson or orange. Require
    # both channel margins, and a short path back to an established screen gap.
    possible = (r >= 125) & (r - g > 78) & (r - b > 54) & (g < 90) & (b < 142)
    possible &= (g - b < 29) | (r - g > 125)
    radius = max(8, min(128, min(background.shape) // 20))
    near = np.asarray(Image.fromarray(background.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
    # Gaps behind hair are often disconnected from the edge. Use a high-red
    # core as evidence; never seed from dark burgundy trim or warm highlights.
    core = (r >= 188) & (r - g >= 135) & (r - b >= 100) & (g < 66)
    # A nearly pure screen in a deep slot (e.g. between a skirt and rail)
    # can sit farther than the normal edge band. Keep tiny interior accents.
    deep = core & (r > 214) & (g < 45) & (b < 90) & ~background & (near == 0)
    deep = _filter_small_connected_components(deep, max(48, radius // 2))
    spill = (possible & ~background & core & (near > 0)) | deep
    y, x = np.nonzero(possible & ~background & ~spill & ((near > 0) | _dilate_square(deep, 6)))
    if len(y):
        pad = np.pad(spill | (background & (r > 180)), 1)
        for _ in range(12):
            reached = pad[y, x+1] | pad[y+2, x+1] | pad[y+1, x] | pad[y+1, x+2]
            if not reached.any():
                break
            yy, xx = y[reached], x[reached]
            spill[yy, xx] = True
            pad[yy+1, xx+1] = True
            y, x = y[~reached], x[~reached]
    return spill


def _refine_screen_edge(raw, rgb_out, alpha, background, screen, score, dist):
    """Recover straight RGB and coverage only where nearby foreground explains the mix."""
    # Only revisit the foreground side. Reopening cleared JPEG speckles creates halos.
    rim = np.asarray(Image.fromarray(background.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(3)))
    y, x = np.nonzero((rim > 0) & ~background & (score > 8) & (dist > 30))
    h, w = alpha.shape
    bg = np.asarray(screen, dtype=np.float32)
    for start in range(0, len(y), 65536):
        yy, xx = y[start:start+65536], x[start:start+65536]
        delta = raw[yy, xx, :3].astype(np.float32) - bg
        best = np.full(len(yy), 18**2, dtype=np.float32)
        stable = np.zeros(len(yy), dtype=bool)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, 1), (1, -1), (-1, -1)):
            sy, sx = (yy + 4*dy).clip(0, h-1), (xx + 4*dx).clip(0, w-1)
            fg = raw[sy, sx, :3].astype(np.float32) - bg
            # Do not desaturate solid warm wood that continues into the prop.
            stable |= (rim[sy, sx] == 0) & (np.abs(fg - delta).max(1) <= 6)
            # Project C-B onto F-B. Reject unrelated neighbors and near-screen samples.
            a = (delta * fg).sum(1) / np.maximum((fg * fg).sum(1), 1)
            error = ((delta - a[:, None] * fg)**2).sum(1)
            valid = (~background[sy, sx] & (score[sy, sx] < score[yy, xx] - 10)
                     & (a > .10) & (a < .96) & (error < best))
            best[valid] = error[valid]
            ty, tx = yy[valid], xx[valid]
            rgb_out[ty, tx] = raw[sy[valid], sx[valid], :3]
            alpha[ty, tx] = np.rint(255 * a[valid]).astype(np.uint8)
        ty, tx = yy[stable], xx[stable]
        rgb_out[ty, tx] = raw[ty, tx, :3]
        alpha[ty, tx] = 255


def _screen_masks(rgb: np.ndarray, dist_bg: np.ndarray, chroma_mode: str):
    """Compute HSV only for one strip. Connectivity and feathering stay full-frame."""
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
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

    # Tighter color match for isolated screen pixels between leaves and props.
    if chroma_mode == "red":
        pure_red_hue = (hue >= 350.0) | (hue <= 8.0)
        scenery_bg = (
            pure_red_hue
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
            pure_green_hue
            & (g > 155.0)
            & (score > 65.0)
            & (sat > 0.45)
            & (dist_bg < 105.0)
        )
    elif chroma_mode == "magenta":
        pure_mag_hue = (hue >= 286.0) & (hue <= 318.0)
        scenery_bg = (
            pure_mag_hue
            & (score > 75.0)
            & (sat > 0.48)
            & (dist_bg < 105.0)
        )
    else:
        pure_blue_hue = (hue >= 210.0) & (hue <= 246.0)
        scenery_bg = (
            pure_blue_hue
            & (b > 155.0)
            & (score > 75.0)
            & (sat > 0.48)
            & (dist_bg < 105.0)
        )

    return score, sat, chroma_hue_match, cand, inner_holes, scenery_bg


def _restore_transmission(source, out_rgb, alpha, score, screen, mode):
    """Estimate partial coverage only on broad, bright, mixed screen surfaces."""
    r, g, b = (source[:, :, k] for k in range(3))
    radius = max(16, min(32, min(alpha.shape) // 100))
    if mode == "green":
        key, floor = g, np.minimum(r, b)
    elif mode == "magenta":
        key, floor = np.minimum(r, b), g
    else:
        key, floor = b, np.minimum(r, g)
    mixed = (score > 20) & (key >= 128) & (floor >= 40)
    if np.count_nonzero(mixed) < radius * radius * 2:
        return

    def density(mask, size):
        return np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(size)))

    # Thin spill, shadowed hair gaps and isolated green details are not sheets.
    cores = (density(mixed, radius) > 155) & (density(mixed & (alpha < 64), radius) > 55)
    if not cores.any():
        return
    # Adjacent panes can be separated by opaque ribs or a foreground figure.
    nearby = density(cores, radius * 6) > 0
    cores |= nearby & (density(mixed, radius) > 85)
    zone = density(cores, radius * 2) > 0
    zone &= (score > 0) & (key >= 105) & (floor >= 24)
    if mode != "green":
        # Do not extend into opaque violet clothing or blue hair.
        zone &= (alpha < 200) | (mixed & (score > 45) & (density(mixed, radius) > 150))
    pixels = source[zone, :3].astype(np.float32)
    bg = np.asarray(screen, dtype=np.float32)
    # Solve C = a*F + (1-a)*B, assuming near-neutral transmitted highlights.
    # Use the measured screen, including its nonzero channels (e.g. cobalt).
    axis = bg - bg.mean()
    transmission = np.clip((pixels * axis).sum(1) / max(1., axis @ axis), 0, 0.94)
    transmission = np.minimum(transmission, (pixels / np.maximum(bg, 1)).min(1))
    coverage = 1 - transmission
    fg = (pixels - transmission[:, None] * bg) / coverage[:, None]
    out_rgb[zone] = np.clip(fg, 0, 255).astype(np.uint8)
    alpha[zone] = np.rint(coverage * 255).astype(np.uint8)


def _audit_screen_matte(raw, rgb, alpha, dist, score, exterior):
    """Score two mattes in suspicious regions only, without decoding a second frame."""
    # Screen in isolated foreground crumbs, or solid dark artwork cleared by hue alone.
    # A strong chroma cast on an otherwise bright pixel can be real transmission.
    near_clear = np.asarray(Image.fromarray(alpha).filter(ImageFilter.BoxBlur(3)))
    residue = (alpha > 25) & (dist < 32) & (near_clear < 80)
    dark = (alpha < 8) & (dist > 235) & (score < 55) & (near_clear > 150) & ~exterior
    if dark.any():
        dark &= (raw[:, :, 0] < 105) & (raw[:, :, 1] < 105) & (raw[:, :, 2] < 105)
    if not residue.any() and not dark.any():
        return
    # A conservative alternate keeps dark linework, clears only nearly exact
    # screen fragments. Prefer it only if confidence-weighted mismatch falls.
    suspect = residue | dark
    current = alpha[suspect].astype(np.float32)
    # Compare local continuity and a distance-derived coverage estimate. A
    # nearly solid line next to a gap should not be replaced by a weak guess.
    target = np.clip((dist[suspect] - 12.) * 1.05, 0., 255.)
    alternate = np.where(dark[suspect], 220., 0.)

    def penalty(values):
        return np.abs(values - target) + .35 * np.abs(values - near_clear[suspect])

    improve = penalty(alternate) + 8 < penalty(current)
    alpha[suspect] = np.where(improve, alternate, current).astype(np.uint8)
    restored = dark & (alpha == 220)
    rgb[restored] = raw[restored, :3]


def _repair_matte(raw, rgb, alpha, screen, score, dist):
    """Audit suspect holes against nearby solid colors. Only reopen supported mixtures."""
    solid = (alpha >= 245) & (score < 24)
    # Estimate local strand color by normalized convolution at original resolution.
    radius = min(24, max(6, min(alpha.shape) // 95))
    density = np.asarray(Image.fromarray(solid.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
    suspect = (density >= 5) & (alpha < 48) & (dist > 45) & (score > 12)
    if radius > 6:
        # Residual key tint on the opaque side of an edge (e.g. a hair curl).
        rim = np.asarray(Image.fromarray(alpha).filter(ImageFilter.BoxBlur(5)))
        suspect |= (density >= 45) & (alpha > 220) & (rim < 230) & (score > 16) & (dist > 65)
    if not suspect.any():
        return
    y, x = np.nonzero(suspect)
    bg = np.asarray(screen, dtype=np.float32)
    def local(channel):
        blurred = Image.fromarray(channel).filter(ImageFilter.BoxBlur(radius))
        return np.asarray(blurred)[y, x].astype(np.float32)
    weight = density[y, x].astype(np.float32)
    fg = np.stack([local(np.where(solid, ch, 0)) for ch in raw[:, :, :3].transpose(2, 0, 1)], 1)
    fg *= (255 / np.maximum(weight, 1))[:, None]
    delta = raw[y, x, :3].astype(np.float32) - bg
    axis = fg - bg
    a = np.clip((delta * axis).sum(1) / np.maximum((axis * axis).sum(1), 1), 0, 1)
    # Compare the current matte and a conservative soft alternative by their
    # reconstruction errors on the original screen. Never restore pure holes.
    old = (rgb[y, x].astype(np.float32) - bg) * (alpha[y, x, None] / 255.)
    before = np.abs(delta - old).max(1)
    after = np.abs(delta - a[:, None] * axis).max(1)
    accept = (weight >= 9) & (a > .14) & (a < .98) & (after < 27) & (after + 12 < before)
    # Dark fine strands are often strongly tinted by a lit backdrop. Permit a
    # larger residual only when the local ink is dark and the fit improves.
    accept |= ((weight >= 8) & (fg.max(1) < 155) & (a > .2) & (a < .96)
               & (after < 46) & (after * 2 < before))
    if radius > 6:
        tinted = (alpha[y, x] > 220) & (fg.max(1) < 155) & (a > .36) & (a < .97) & (after < 33)
        accept |= tinted
        # Let thin, tinted extensions continue beyond the first few edge pixels.
        # Require several neighbours, and fade low-confidence support gradually.
        support = (weight >= 5) & (fg.max(1) < 165) & (a > .16) & (after < 55) & (after * 1.5 < before)
        a[support & ~accept] *= np.clip((weight[support & ~accept] - 4) / 14, 0, 1)
        accept |= support
    yy, xx = y[accept], x[accept]
    alpha[yy, xx] = np.rint(255 * a[accept]).astype(np.uint8)
    rgb[yy, xx] = np.clip(fg[accept], 0, 255).astype(np.uint8)


def _recover_mixed_edges(raw, rgb, alpha, screen, score, dist, mode):
    """Recover tinted lines beyond the radius of opaque samples and small gaps in panes."""
    bg = np.asarray(screen, dtype=np.float32)
    # Pixels that really match the screen are holes, even inside a glass frame.
    # Estimate support from the source, not the damaged alpha of a broken curl.
    signal = Image.fromarray((dist > 68).astype(np.uint8) * 255)
    support = np.asarray(signal.filter(ImageFilter.BoxBlur(2)))
    # A dark key-colored pocket surrounded only by opaque hair is not evidence
    # of a strand. Only reopen mixtures within reach of a real screen sample.
    key_near = np.asarray(Image.fromarray((dist < 42).astype(np.uint8) * 255).filter(
        ImageFilter.BoxBlur(min(20, max(4, min(alpha.shape) // 110)))))
    for start in range(0, len(alpha), 128):
        rows = slice(start, start + 128)
        mask = ((score[rows] > 12) & (dist[rows] > 44) & (support[rows] >= 42)
                & (alpha[rows] < 240) & (key_near[rows] > 0))
        y, x = np.nonzero(mask)
        if not len(y):
            continue
        y += start
        pixels = raw[y, x, :3].astype(np.float32)
        r, g, b = pixels.T
        if mode == "magenta":
            excess = np.minimum(r, b) - g
            scale = min(bg[0], bg[2]) - bg[1]
            evidence = g
            attenuation = min(bg[0], bg[2]) - np.minimum(r, b)
        elif mode == "green":
            excess = g - np.maximum(r, b)
            scale = bg[1] - max(bg[0], bg[2])
            evidence = np.minimum(r, b)
            attenuation = bg[1] - g
        else:
            excess = b - np.maximum(r, g)
            scale = bg[2] - max(bg[0], bg[1])
            evidence = r
            attenuation = bg[2] - b
        # Physical bound: transmitted screen cannot contribute more of a channel
        # than is present. This also keeps a dark strand distinct from a pure gap.
        trans = np.clip(excess / max(scale, 1.), 0, 1)
        trans = np.minimum(trans, (pixels / np.maximum(bg, 1)).min(1))
        a = 1 - trans
        old = alpha[y, x].astype(np.float32) / 255
        # Additive glow changes hue without absorbing much of the key light.
        # Fade in only where the measured screen itself gets darker.
        floor = 38 if mode == "magenta" else 25
        confidence = np.clip((attenuation - floor) / 32, 0, 1)
        restore = (a > old + .09) & (a > .15) & (evidence > 12) & (confidence > 0)
        if not restore.any():
            continue
        yy, xx = y[restore], x[restore]
        coverage = a[restore, None]
        fg = (pixels[restore] - (1 - coverage) * bg) / coverage
        # Limit leftover key tint after unmixing a line.
        if mode == "green":
            fg[:, 1] = np.minimum(fg[:, 1], np.maximum(fg[:, 0], fg[:, 2]) + 4)
        elif mode == "magenta":
            fg[:, [0, 2]] -= np.maximum(0, np.minimum(fg[:, 0], fg[:, 2]) - fg[:, 1] - 5)[:, None]
        else:
            fg[:, 2] = np.minimum(fg[:, 2], np.maximum(fg[:, 0], fg[:, 1]) + 4)
        # Blend premultiplied contributions so hidden RGB cannot leak into gaps.
        weight = confidence[restore, None] * coverage
        prior = (1 - confidence[restore, None]) * old[restore, None]
        blended = (weight * fg + prior * rgb[yy, xx]) / (weight + prior)
        rgb[yy, xx] = np.clip(np.rint(blended), 0, 255).astype(np.uint8)
        alpha[yy, xx] = np.rint((weight + prior)[:, 0] * 255).astype(np.uint8)

    del support, signal, key_near
    # Smooth isolated dips inside an otherwise continuous surface. Keep the
    # recovered straight color; do not turn clear gaps into solid paint.
    radius = min(22, max(6, min(alpha.shape) // 135))
    interior = np.asarray(Image.fromarray((alpha < 32).astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
    average = np.asarray(Image.fromarray(alpha).filter(ImageFilter.BoxBlur(radius)))
    dips = ((interior == 0) & (average > 186) & (alpha >= 80) & (score > 15)
            & (dist > 120) & (alpha < np.maximum(average, 14) - 14))
    if dips.any():
        # Estimate the surrounding plane from the less contaminated samples.
        # A uniform semi-transparent pane remains unchanged, not fully opaque.
        clear = Image.fromarray(np.where(score > 12, 0, alpha).astype(np.uint8))
        reference = np.asarray(clear.filter(ImageFilter.BoxBlur(radius)))
        fraction = np.asarray(Image.fromarray((score <= 12).astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
        level = reference[dips].astype(np.float32) * 255 / np.maximum(1, fraction[dips])
        # Feather the correction, not the matte: blurring the matte itself
        # would close real holes and flatten deliberate transparency gradients.
        base = alpha[dips].astype(np.float32)
        mean = average[dips].astype(np.float32)
        support = np.clip((fraction[dips].astype(np.float32) - 40) / 100, 0, 1)
        target = mean + support * np.maximum(0, np.minimum(level, 255) - mean)
        gain = np.clip((mean - 186) / 40, 0, 1) * np.clip((base - 80) / 70, 0, 1)
        gain *= np.clip((score[dips] - 15) / 24, 0, 1) * np.clip((dist[dips] - 120) / 70, 0, 1)
        alpha[dips] = np.rint(base + gain * np.minimum(64, target - base - 7)).astype(np.uint8)


def _despill_cool_lines(rgb, alpha, dist):
    """Reduce green reflections only beside cool ink at a green-screen edge."""
    radius = min(24, max(5, min(alpha.shape) // 100))
    def nearby(mask):
        return np.asarray(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
    r, g, b = rgb.transpose(2, 0, 1)
    ink = (b > r.astype(np.int16) + 14) & (g <= r) & (alpha > 210) & (r < 165)
    support = nearby(ink)
    # Require a real screen boundary and nearby blue/violet linework so green
    # foliage, gold trim and warm glass are not globally desaturated.
    zone = (support >= 24) & (nearby(dist < 65) > 0) & (alpha > 45) & (g > r) & (b >= r.astype(np.int16) - 12)
    excess = g[zone].astype(np.float32) - r[zone]
    gain = np.minimum(1., support[zone] / 52.)
    g[zone] = np.rint(g[zone] - gain * excess).astype(np.uint8)


class MissingPortraitScreen(ValueError):
    """The generated scene has no reliable exterior screen to remove."""


def _check_portrait_screen(border, width, height, color):
    # A median exists even for a full-bleed painting. Require actual support
    # along multiple sides before using that color for edge flood-fill.
    distance = np.max(np.abs(border.astype(np.float32) - np.asarray(color, np.float32)), axis=1)
    # A shadowy full-frame set can look uniform at +/-24. For dark colors
    # require a genuinely flat core before treating the scenery as a screen.
    if max(color) < 128 and np.mean(distance <= 8) < .30:
        raise MissingPortraitScreen("原图边缘是深色景物，未检测到稳定纯色幕布，已停止抠图。")
    matches = distance <= 24
    sides = np.split(matches, (2 * width, 4 * width, 4 * width + 2 * height))
    if matches.mean() < .45 or sum(side.mean() >= .35 for side in sides) < 2:
        raise MissingPortraitScreen("原图四周没有足够的纯色幕布，已停止抠图以免误删景物。")


@_serial_image_work
def keyout_portrait_background_rgba(image_bytes: bytes, *, ai_rgba_bytes: bytes | None = None) -> bytes:
    """Detect the actual screen and refine scenery, optionally protecting the AI silhouette."""
    with Image.open(io.BytesIO(image_bytes)) as raw:
        arr = np.array(raw.convert("RGBA"), dtype=np.uint8)

    h, w, _ = arr.shape
    if h < 8 or w < 8:
        return image_bytes

    # If image already carries significant transparency around border, preserve as-is
    alpha_cur = arr[:, :, 3]
    if float(np.mean(alpha_cur < 24)) > 0.12:
        buf = io.BytesIO()
        Image.fromarray(arr, mode="RGBA").save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    ai_arr = None
    if ai_rgba_bytes is not None:
        with Image.open(io.BytesIO(ai_rgba_bytes)) as ai:
            mask = ai.convert("RGBA")
            if mask.size != (w, h):
                mask = mask.resize((w, h), Image.Resampling.LANCZOS)
            ai_arr = np.asarray(mask)
            del mask
    rgb = arr[:, :, :3]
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
    if ai_arr is None:
        _check_portrait_screen(border, w, h, (r0, g0, b0))

    chroma_mode = "neutral"
    if g0 - max(r0, b0) > 36.0:
        chroma_mode = "green"
    elif min(r0, b0) - g0 > 36.0:
        chroma_mode = "magenta"
    elif r0 - max(g0, b0) > 36.0:
        chroma_mode = "red"
    elif b0 - max(r0, g0) > 36.0:
        chroma_mode = "blue"

    if chroma_mode == "neutral":
        matte = _neutral_matte(arr, ai_arr)
        if matte is not None:
            buf = io.BytesIO()
            Image.fromarray(matte).save(buf, format="PNG", compress_level=3)
            return buf.getvalue()
        if ai_rgba_bytes is not None:
            return ai_rgba_bytes

    rgb = rgb.astype(np.float32)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    r0, g0, b0 = np.float32([r0, g0, b0])
    dist_bg = np.abs(r - r0) + np.abs(g - g0) + np.abs(b - b0)

    if chroma_mode != "neutral":
        score = np.empty((h, w), dtype=np.int16)
        sat = np.empty((h, w), dtype=np.float32)
        chroma_hue_match, cand, inner_holes, strict = [np.empty((h, w), dtype=bool) for _ in range(4)]
        for y in range(0, h, 128):
            rows = slice(y, y + 128)
            (score[rows], sat[rows], chroma_hue_match[rows], cand[rows], inner_holes[rows],
             strict[rows]) = _screen_masks(rgb[rows], dist_bg[rows], chroma_mode)

        ext_bg = _edge_connected_bg_mask(cand)
        inner_only = inner_holes & (~ext_bg)
        min_hole_px = min(380, max(48, int(h * w * 0.00025)))
        if np.any(inner_only):
            inner_holes = _filter_small_connected_components(inner_only, min_hole_px)
            # Tiny enclosed gaps in foliage rarely meet the full-size area cutoff.
            # Only relax it for cores nearly identical to the measured screen.
            # Require nearby exterior screen: deep interior reds may be printed art.
            radius = max(8, min(128, min(h, w) // 20))
            nearby = np.asarray(Image.fromarray(ext_bg.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
            exact = inner_only & ~inner_holes & (dist_bg <= 32) & (nearby > 0)
            inner_holes |= _filter_small_connected_components(exact, 12)
        else:
            inner_holes = np.zeros_like(ext_bg, dtype=bool)

        if np.any(inner_holes):
            for _ in range(12):
                grown = _dilate_square(inner_holes, 2) & cand
                if np.array_equal(grown, inner_holes):
                    break
                inner_holes = grown
            full_bg = ext_bg | inner_holes
        else:
            full_bg = ext_bg

        if chroma_mode == "red":
            red_spill = _red_screen_spill(rgb, full_bg)
        dilated = _dilate_square(full_bg, 2)
        halo = dilated & (~full_bg)

        alpha = np.full((h, w), 255.0, dtype=np.float32)
        if chroma_mode == "red":
            alpha[full_bg] = np.clip((58.0 - score[full_bg]) / 20.0, 0.0, 1.0) * 255.0
            alpha[full_bg & (dist_bg < 48.0)] = 0.0
            alpha[full_bg & (score >= 56.0)] = 0.0
            alpha[full_bg & chroma_hue_match] = 0.0
            halo_spill = halo & (sat > 0.45) & (score > 24.0)
            alpha[halo_spill] *= np.clip((64.0 - score[halo_spill]) / 40.0, 0.08, 1.0)

            despill_zone = _dilate_square(full_bg, 3)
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
                _dilate_square(full_bg, 5)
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

        del cand, inner_holes, inner_only, halo, despill_zone, despill_mask, cap, chroma_hue_match
        out_rgb = np.clip(rgb, 0, 255, out=rgb).astype(np.uint8)
        del rgb, r, g, b
        alpha_u8 = np.clip(alpha, 0, 255).astype(np.uint8)
        alpha_u8[alpha_u8 < 12] = 0
        _refine_screen_edge(arr, out_rgb, alpha_u8, full_bg, (r0, g0, b0), score, dist_bg)
        # With no person mask, avoid punching out small accessories deep inside the subject.
        # Nearby gaps and their one-pixel fringes get the same cleanup as AI fusion.
        if ai_arr is None:
            radius = max(8, min(128, min(h, w) // 20))
            near = np.asarray(Image.fromarray(full_bg.astype(np.uint8) * 255).filter(ImageFilter.BoxBlur(radius)))
            strict &= near > 0
        else:
            ai_alpha = ai_arr[:, :, 3]
            strict &= ai_alpha < 64
        if chroma_mode == "red":
            strict |= red_spill
            # A newly uncovered gap has a mixed fringe too. Suppress its red
            # component without treating the whole warm foreground as matte.
            rim = _dilate_square(red_spill, 2) & ~strict & (score > 32)
            if ai_arr is not None:
                rim &= ai_alpha < 64
            if np.any(rim):
                coverage = np.clip(1 - (score[rim] - 32) / 145, 0, 1)
                alpha_u8[rim] = np.minimum(alpha_u8[rim], np.rint(255 * coverage).astype(np.uint8))
                cap = np.maximum(out_rgb[:, :, 1][rim], out_rgb[:, :, 2][rim]).astype(np.int16) + 28
                out_rgb[:, :, 0][rim] = np.minimum(out_rgb[:, :, 0][rim], cap)
        alpha_u8[strict] = 0
        fringe = _dilate_square(strict, 1)
        fringe &= ~strict & (score > 45) & (sat > 0.42) & (dist_bg < 135)
        if ai_arr is not None:
            fringe &= ai_alpha < 64
        limit = np.clip((95.0 - score[fringe]) * 5.1, 0, 255).astype(np.uint8)
        alpha_u8[fringe] = np.minimum(alpha_u8[fringe], limit)
        if chroma_mode != "red":
            screen = (r0, g0, b0)
            del sat, alpha, fringe, strict, full_bg, dilated
            _restore_transmission(arr, out_rgb, alpha_u8, score, screen, chroma_mode)
            _audit_screen_matte(arr, out_rgb, alpha_u8, dist_bg, score, ext_bg)
            _repair_matte(arr, out_rgb, alpha_u8, screen, score, dist_bg)
            _recover_mixed_edges(arr, out_rgb, alpha_u8, screen, score, dist_bg, chroma_mode)
            if chroma_mode == "green":
                _despill_cool_lines(out_rgb, alpha_u8, dist_bg)
        if ai_arr is not None:
            if chroma_mode == "red":
                np.maximum(alpha_u8, ai_alpha, out=alpha_u8)
                interior = ai_alpha >= 200
            else:
                # A semantic silhouette may span a clear gap. Never paste raw
                # screen RGB back over recovered hair or a translucent surface.
                safe = (score < 12) & (dist_bg > 90)
                np.maximum(alpha_u8, ai_alpha, out=alpha_u8, where=safe)
                interior = (ai_alpha >= 200) & safe
            out_rgb[interior] = arr[interior, :3]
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
    return _encode_portrait_png(out_img)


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


@_serial_image_work
def pad_portrait_canvas(data: bytes, boxes: dict | None) -> tuple[bytes, dict | None]:
    """Keep the source pixels intact; only the gallery/focus coordinates move."""
    with Image.open(io.BytesIO(data)) as image:
        if image.mode != "RGBA":
            return data, boxes
        w, h = image.size
        alpha = image.getchannel("A")
        bounds = alpha.point(lambda a: 255 if a >= 16 else 0).getbbox()
        if not bounds or alpha.getextrema()[0] == 255:
            return data, boxes
        del alpha
        l, t, r, b = bounds
        # A 6% safety floor, not a second 10% border on already well-framed art.
        # Centered expansion keeps the aspect ratio to within one pixel.
        scale = max(0, (6*w - 100*min(l, w-r))/(88*w), (6*h - 100*min(t, h-b))/(88*h))
        if not scale:
            return data, boxes
        dx, dy = int(np.ceil(w*scale)), int(np.ceil(h*scale))
        nw, nh = w+2*dx, h+2*dy
        canvas = Image.new("RGBA", (nw, nh))
        canvas.paste(image, (dx, dy))  # No mask: preserve even fractional alpha exactly.
        encoded = _encode_portrait_png(canvas)
        if len(encoded) > MAX_IMAGE_BYTES:
            return data, boxes
        mapped = {}
        for key, value in (boxes or {}).items():
            box = _normalize_box_coords(value)
            if box:
                x0, y0, x1, y1 = box
                mapped[key] = [(x0*w+dx)/nw, (y0*h+dy)/nh, (x1*w+dx)/nw, (y1*h+dy)/nh]
        return encoded, mapped


def portrait_sizes(source: bytes, result: bytes = b"", crops=None) -> dict:
    """Read headers only. Pixel dimensions are independent of provider quality labels."""
    def size(data):
        with Image.open(io.BytesIO(data)) as image:
            return list(image.size)

    info = {"source": size(source)}
    if result:
        info["result"] = size(result)
        info["crops"] = {key: size(data) for key, data in (crops or {}).items()}
    return info


@_serial_image_work
def restore_portrait_details(matte: bytes, filtered: bytes, boxes: dict) -> bytes:
    """Feather the pre-denoise cutout back into the detected regions, never raw screen RGB."""
    regions = []
    for key, opacity in (("attire", 55), ("lower", 90), ("face", 185)):
        box = _normalize_box_coords(boxes.get(key))
        if box and (box[2]-box[0]) * (box[3]-box[1]) < .42:
            regions.append((box, opacity))
    if not regions or filtered is matte:
        return filtered
    with Image.open(io.BytesIO(matte)) as original, Image.open(io.BytesIO(filtered)) as result:
        if original.size != result.size or original.mode != "RGBA" or result.mode != "RGBA":
            return filtered
        w, h = result.size
        # Build the mask at quarter resolution; only process the occupied rectangle.
        mask = Image.new("L", (max(1, w//4), max(1, h//4)))
        draw = ImageDraw.Draw(mask)
        for (l, t, r, b), value in regions:
            x, y, right, bottom = int(l*mask.width), int(t*mask.height), int(r*mask.width), int(b*mask.height)
            draw.rounded_rectangle((x, y, right, bottom), radius=min(right-x, bottom-y)//4, fill=value)
        mask = mask.filter(ImageFilter.GaussianBlur(max(1, mask.height*.012)))
        bounds = mask.getbbox()
        if not bounds:
            return filtered
        rect = tuple(round(v*n/d) for v, n, d in zip(bounds, (w,h,w,h), mask.size*2))
        patch = original.crop(rect)
        weights = mask.crop(bounds).resize(patch.size, Image.Resampling.BILINEAR)
        # Transparent and partially transparent pixels are already protected by L0.
        weights.paste(0, mask=patch.getchannel("A").point(lambda a: 255 if a < 255 else 0))
        result.paste(patch, rect, weights)
        return _encode_portrait_png(result)


# A bounded crop needs no FFT/model scratch space. Do not queue it behind another denoise.
_CROP_LOCK = threading.Lock()


def crop_portrait_detail_zones(
    portrait_bytes: bytes,
    boxes: dict[str, Any] | None = None,
) -> dict[str, bytes]:
    """Crop ``face``, ``attire``, ``lower`` square detail close-ups from a clean standing portrait."""
    out: dict[str, bytes] = {}
    with _CROP_LOCK, Image.open(io.BytesIO(portrait_bytes)) as raw:
        rgba = raw if raw.mode == "RGBA" else raw.convert("RGBA")
        w, h = rgba.size
        fx0, fy0, fx1, fy1 = _detect_foreground_bbox(rgba)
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
            region = rgba.crop((sx0, sy0, sx0 + side, sy0 + side))
            crop = Image.new("RGB", region.size, CANVAS_BG)
            crop.paste(region, mask=region.getchannel("A"))
            out[zone] = _encode_portrait_png(crop)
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
    "green": {"green": 100, "blue": 3, "yellow": 12},
    "blue": {"blue": 100, "purple": 65, "green": 20},
}

_CHROMA_SPECS_ZH: dict[str, str] = {
    "green": "【抠像幕布底色要求】纯平均匀的亮翠绿幕背景（#00FF00），无阴影、无反光、无渐变。",
    "magenta": "【抠像幕布底色要求】纯平均匀的高饱和品红幕背景（#FF00FF），无阴影、无反光、无渐变。",
    "neutral": "【纯净画室底色要求】浅中性灰白纯底（#EAEAEF）。",
    "blue": "【抠像幕布底色要求】纯平均匀的纯钴蓝幕背景（#0044FF），无阴影、无反光、无渐变。",
}

# Normalized 4:3 blocking sketches. The tall layer must cross the figure,
# even when the visual weight of the scene is on one side.
TRYON_LAYOUTS = {
    "center": "中央高背",
    "left": "左高右低",
    "right": "右高左低",
    "wrap": "两侧环抱",
    "steps": "错层叠置",
}


@functools.lru_cache(maxsize=len(TRYON_LAYOUTS))
def render_tryon_layout(layout: str, screen: str = "", *, surf: bool = False) -> bytes:
    """Draw only depth and occupancy, never a palette, costume or face reference."""
    if layout not in TRYON_LAYOUTS:
        raise ValueError("Unknown portrait layout")
    canvas = Image.new("L", (640, 480), 255)
    draw = ImageDraw.Draw(canvas)
    # All five silhouettes fit inside the same inset, with space above the head.
    if layout in ("left", "right"):
        ridge = [(112, 125), (145, 50), (249, 39), (431, 53), (467, 114), (475, 249)]
    elif layout == "wrap":
        ridge = [(105, 165), (146, 57), (260, 44), (381, 40), (487, 56), (530, 151)]
    elif layout == "steps":
        ridge = [(132, 185), (155, 185), (155, 56), (219, 56), (219, 40),
                 (405, 40), (405, 56), (485, 56), (485, 178), (510, 178)]
    else:
        ridge = [(135, 165), (157, 57), (303, 39), (480, 54), (504, 136)]
    draw.polygon([*ridge, (ridge[-1][0], 370), (ridge[0][0], 370)], fill=188)
    # Show the whole top surface and rim, not a wall continuing off the page.
    rim = [point for point in ridge if point[1] <= 60]
    draw.polygon([*rim, *((x+4, y+13) for x, y in reversed(rim))], fill=225)
    draw.line([(x+4, y+13) for x, y in rim], fill=145, width=4)
    draw.polygon([(91, 363), (178, 323), (451, 319), (548, 368), (536, 412),
                  (430, 437), (273, 445), (141, 426), (99, 404)], fill=133)
    draw.polygon([(91, 363), (178, 310), (451, 310), (548, 368), (464, 403),
                  (297, 420), (145, 399)], fill=216)
    left, right = {"wrap": (140, 160), "steps": (212, 191), "left": (170, 268)}.get(layout, (224, 253))
    for x, top in ((119, left), (436, right)):
        draw.rounded_rectangle((x, top, x + 83, 360), radius=18, fill=151)
        draw.rounded_rectangle((x + 31, top + 48, x + 103, 380), radius=14, fill=115)
    # A continuous volume avoids imposing limb lengths, a waistline or a pose.
    x = 299 if layout in ("left", "right") else 320
    draw.rounded_rectangle((x-69, 102, x+69, 394), radius=62, fill=70)
    if surf:
        # Move the dock back, leaving visible water across the front and both sides.
        # Keep roof clearance and the vertical proportions of the entire guide.
        dock = canvas.resize((544, 408), Image.Resampling.LANCZOS)
        canvas = Image.new("L", (640, 480), 255)
        draw = ImageDraw.Draw(canvas)
        draw.polygon([(67, 361), (113, 310), (285, 299), (532, 314), (574, 357),
                      (560, 398), (508, 431), (402, 446), (293, 437), (204, 449),
                      (100, 418)], fill=166)
        draw.line([(86, 364), (133, 390), (207, 410), (305, 405), (394, 420),
                   (488, 401), (549, 366)], fill=235, width=9)
        canvas.paste(dock, (48, 7), dock.point(lambda v: 255 if v < 249 else 0))
    if layout == "right":
        canvas = canvas.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    buf = io.BytesIO()
    # Match the outer negative space to the actual key; white for native alpha.
    colors = {"green": "#00FF00", "magenta": "#FF00FF", "blue": "#0044FF", "neutral": "#EAEAEF"}
    inset = Image.new("RGB", canvas.size, colors.get(screen, "white"))
    preview = canvas.resize((608, 400), Image.Resampling.LANCZOS)
    inset.paste(preview.convert("RGB"), (16, 40), preview.point(lambda v: 255 if v < 249 else 0))
    inset.save(buf, format="PNG")
    return buf.getvalue()


def measure_screen_risks(references: Sequence[bytes]) -> dict[str, int]:
    """Estimate color overlap on small previews; a large sheet must not drown out a face."""
    risks = {"green": 0, "magenta": 0, "blue": 0}
    for data in references:
        try:
            with Image.open(io.BytesIO(data)) as im:
                im.thumbnail((192, 192), Image.Resampling.BILINEAR)
                rgba = im.convert("RGBA")
                hsv = np.asarray(rgba.convert("RGB").convert("HSV"))
                visible = np.asarray(rgba.getchannel("A")) >= 120
        except (OSError, ValueError):
            continue
        h, sat, value = hsv.transpose(2, 0, 1)
        hue = h.astype(np.float32) * (360 / 255)
        colored = visible & (sat >= 38) & (value > 30)
        total = max(1, np.count_nonzero(visible))
        # Include violet ink on both sides of the blue/magenta boundary:
        # even moderate spill shifts those strands into the keyer's rejection band.
        for key, lo, hi in (("green", 83, 164), ("magenta", 242, 339), ("blue", 199, 274)):
            overlap = colored & (hue >= lo) & (hue <= hi)
            share = np.count_nonzero(overlap) / total
            vivid = np.count_nonzero(overlap & (sat > 105)) / total
            risks[key] = max(risks[key], min(100, int(share * 1600 + vivid * 3800)))
    return risks


def choose_optimal_chroma_screen(
    outfit_colors: Sequence[str] | set[str],
    profile_colors: Sequence[str] | set[str] = (),
    *, planned_screen: str = "", measured_risks: Mapping[str, int] | None = None,
) -> tuple[str, str]:
    """Accept only supported planner choices. Fall back to measured color families, not prose."""
    key = planned_screen.strip().lower() if isinstance(planned_screen, str) else ""
    risk = measured_risks or {}
    if key in _CHROMA_SPECS_ZH and risk.get(key, 0) < 60:
        return key, _CHROMA_SPECS_ZH[key]
    all_colors = {str(c).strip().lower() for c in (*outfit_colors, *profile_colors) if c}
    # Red readily bleeds into skin, brown wood and dark violet hair. Keep it
    # available for old images, but never request it for a new drawing.
    scores = {key: risk.get(key, 0) + sum(_CHROMA_PENALTY_MATRIX[key].get(c, 0) for c in all_colors)
              for key in ("green", "magenta", "blue")}
    best_key = min(scores, key=scores.get)
    if scores[best_key] >= 60:
        best_key = "neutral"
    return best_key, _CHROMA_SPECS_ZH[best_key]
