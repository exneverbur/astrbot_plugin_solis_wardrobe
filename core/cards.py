"""Collectible PNG Garment & Outfit Cards with embedded lossless metadata."""

from __future__ import annotations

import base64
import io
import json
import math
import struct
import zlib
from pathlib import Path
from typing import Any, Sequence

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from .card_styles import (
    CARD_H,
    CARD_W,
    CardRenderContext,
    get_card_style,
    list_card_styles,
    register_card_style,
)
from .collage import (
    _load_font,
    compute_collage_fingerprint,
    extract_dominant_color_family,
    render_outfit_collage_bytes,
    resolve_cjk_font_path,
)
from .constants import (
    sanitize_author_name,
    slot_map_from_defs,
    validate_outfit_slots,
)
from .media import MediaStore, normalize_image_bytes
from .storage import WardrobeStorage

CARD_CHUNK_KEY = "SOLIS_WARDROBE_CARD_V1"
CARD_PNG_CHUNK_TYPE = b"sWcd"
CARD_FORMAT_VERSION = 1
MAX_CARD_PAYLOAD_BYTES = 32 * 1024 * 1024
_PNG_SIG = b"\x89PNG\r\n\x1a\n"

_STYLE_ALIASES: dict[str, str] = {
    "style_1": "style_1",
    "style_2": "style_2",
    "style_3": "style_3",
    "style_4": "style_4",
    "style_5": "style_5",
    "style_6": "style_6",
    "gallery_grid": "style_1",
    "velvet_noir": "style_2",
    "atelier_ivory": "style_3",
}

def _load_serif_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = resolve_cjk_font_path("serif")
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    return _load_font(size)


def _load_bold_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = resolve_cjk_font_path("bold")
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    return _load_font(size)


def _parse_hex_rgb(hex_color: str, fallback: tuple[int, int, int] = (154, 123, 86)) -> tuple[int, int, int]:
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except ValueError:
            pass
    return fallback


def _ellipsis_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> str:
    clean = " ".join(str(text or "").split())
    if not clean:
        return ""
    if draw.textbbox((0, 0), clean, font=font)[2] <= max_width:
        return clean
    out = clean
    while out and draw.textbbox((0, 0), out + "…", font=font)[2] > max_width:
        out = out[:-1]
    return (out or "") + "…"


def _trim_transparent_subject(img: Image.Image) -> Image.Image:
    """Auto-trim surrounding transparent margins on cutout portraits so the hero fills the card."""
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    extrema = alpha.getextrema()
    if extrema and extrema[0] < 32:
        mask = alpha.point(lambda a: 255 if a > 12 else 0)
        bbox = mask.getbbox()
        if bbox:
            pad_x = max(4, int((bbox[2] - bbox[0]) * 0.015))
            pad_y = max(4, int((bbox[3] - bbox[1]) * 0.015))
            x0 = max(0, bbox[0] - pad_x)
            y0 = max(0, bbox[1] - pad_y)
            x1 = min(rgba.width, bbox[2] + pad_x)
            y1 = min(rgba.height, bbox[3] + pad_y)
            if x1 - x0 >= 32 and y1 - y0 >= 32:
                return rgba.crop((x0, y0, x1, y1))
    return rgba


def _compute_hero_base_metrics(
    img: Image.Image,
    box_w: int,
    box_h: int,
    *,
    hero_fill: float,
    trim_alpha: bool = True,
) -> tuple[float, float, float]:
    """Compute (fit_scale, base_w, base_h) shared 1:1 between live preview and final PNG render."""
    target_w = max(64, int(box_w * hero_fill))
    target_h = max(64, int(box_h * hero_fill))
    fit_scale = min(target_w / max(1, img.width), target_h / max(1, img.height))
    if trim_alpha and img.width > img.height * 0.92:
        fit_scale *= 1.12
    return fit_scale, img.width * fit_scale, img.height * fit_scale


def _apply_edge_feather(img: Image.Image, feather_px: float) -> Image.Image:
    """Softly feather subject edges inward so cutouts or rectangular boards blend smoothly into card backdrops."""
    r = max(0.0, min(48.0, float(feather_px or 0.0)))
    if r <= 0.25:
        return img
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w < 16 or h < 16:
        return rgba
    eff_r = max(1.0, min(min(w, h) * 0.14, r * (max(w, h) / 900.0)))
    orig_a = rgba.getchannel("A")
    extrema = orig_a.getextrema()
    if extrema and extrema[0] < 245:
        # Transparent cutout: inward-only Gaussian feather (zero outward halo/bleed)
        blurred = orig_a.filter(ImageFilter.GaussianBlur(radius=eff_r))
        inward = blurred.point(lambda v: 0 if v <= 128 else min(255, int((v - 128) * 2)))
        final_a = ImageChops.darker(orig_a, inward)
    else:
        # Opaque rectangular image: inset soft vignette mask on all 4 edges
        inset = max(2, int(round(eff_r * 1.45)))
        mask = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(mask)
        md.rectangle([inset, inset, max(inset + 1, w - inset), max(inset + 1, h - inset)], fill=255)
        soft_mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1.0, eff_r * 0.78)))
        final_a = ImageChops.darker(orig_a, soft_mask)
    out = rgba.copy()
    out.putalpha(final_a)
    return out


def _compose_hero_layer(
    src_bytes: bytes,
    box_w: int,
    box_h: int,
    bg_rgba: tuple[int, int, int, int],
    *,
    hero_fill: float = 0.96,
    y_bias_px: int = 0,
    trim_alpha: bool = True,
    crop_zoom: float = 1.0,
    crop_x: float = 0.0,
    crop_y: float = 0.0,
    feather_px: float = 0.0,
) -> Image.Image:
    """Place hero subject generously into (box_w, box_h) supporting 60fps-matched zoom, pan & edge feathering."""
    zoom = max(0.75, min(3.5, float(crop_zoom or 1.0)))
    ox = max(-1.0, min(1.0, float(crop_x or 0.0)))
    oy = max(-1.0, min(1.0, float(crop_y or 0.0)))

    canvas = Image.new("RGBA", (box_w, box_h), bg_rgba)
    with Image.open(io.BytesIO(src_bytes)) as opened:
        raw_img = ImageOps.exif_transpose(opened).convert("RGBA")
    img = _trim_transparent_subject(raw_img) if trim_alpha else raw_img
    if feather_px > 0:
        img = _apply_edge_feather(img, feather_px)

    fit_scale, _, _ = _compute_hero_base_metrics(img, box_w, box_h, hero_fill=hero_fill, trim_alpha=trim_alpha)

    scale = fit_scale * zoom
    new_w = max(1, int(round(img.width * scale)))
    new_h = max(1, int(round(img.height * scale)))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

    shift_x = int(round(ox * box_w * 0.45))
    shift_y = int(round(oy * box_h * 0.45))
    paste_x = (box_w - new_w) // 2 + shift_x
    paste_y = (box_h - new_h) // 2 + y_bias_px + shift_y
    canvas.alpha_composite(resized, (paste_x, paste_y))
    return canvas


def _b64_png_thumb(raw_bytes: bytes, max_px: int = 320) -> str:
    with Image.open(io.BytesIO(raw_bytes)) as opened:
        img = ImageOps.exif_transpose(opened).convert("RGBA")
        img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="WEBP", quality=82)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _embed_payload_into_png(img: Image.Image, payload: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    png_bytes = buf.getvalue()
    if not png_bytes.startswith(_PNG_SIG):
        raise ValueError("生成 PNG 卡片流失败。")

    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    comp = zlib.compress(encoded, level=6)
    crc = zlib.crc32(CARD_PNG_CHUNK_TYPE + comp) & 0xFFFFFFFF
    custom_chunk = struct.pack(">I", len(comp)) + CARD_PNG_CHUNK_TYPE + comp + struct.pack(">I", crc)

    pos = len(_PNG_SIG)
    total = len(png_bytes)
    while pos + 12 <= total:
        length, ctype = struct.unpack(">I4s", png_bytes[pos : pos + 8])
        next_pos = pos + 12 + length
        if next_pos > total:
            break
        if ctype == b"IEND":
            return png_bytes[:pos] + custom_chunk + png_bytes[pos:]
        pos = next_pos
    raise ValueError("未能定位 PNG 结束标记。")


def extract_card_payload(png_bytes: bytes) -> dict[str, Any]:
    """Extract and validate the hidden card payload from a collectible PNG."""
    if not png_bytes or not png_bytes.startswith(_PNG_SIG):
        raise ValueError("未检测到隐藏装扮数据，请确认图片为未经压缩的原始 PNG 卡片。")

    pos = len(_PNG_SIG)
    total = len(png_bytes)
    found_data: bytes | None = None
    while pos + 12 <= total:
        length, ctype = struct.unpack(">I4s", png_bytes[pos : pos + 8])
        data_start = pos + 8
        data_end = data_start + length
        crc_end = data_end + 4
        if crc_end > total:
            break
        if ctype == CARD_PNG_CHUNK_TYPE:
            chunk_data = png_bytes[data_start:data_end]
            stored_crc = struct.unpack(">I", png_bytes[data_end:crc_end])[0]
            calc_crc = zlib.crc32(ctype + chunk_data) & 0xFFFFFFFF
            if stored_crc != calc_crc:
                raise ValueError("卡片内置数据校验失败，文件可能已损坏。")
            found_data = chunk_data
            break
        if ctype == b"IEND":
            break
        pos = crc_end

    if found_data is None:
        raise ValueError("未检测到隐藏装扮数据，请确认图片为未经压缩的原始 PNG 卡片。")
    try:
        decompressor = zlib.decompressobj()
        raw_json = decompressor.decompress(found_data, MAX_CARD_PAYLOAD_BYTES + 1)
        if len(raw_json) > MAX_CARD_PAYLOAD_BYTES or decompressor.unconsumed_tail:
            raise ValueError("卡片内置数据体积超出安全上限。")
        raw_json += decompressor.flush()
        if len(raw_json) > MAX_CARD_PAYLOAD_BYTES:
            raise ValueError("卡片内置数据体积超出安全上限。")
        data = json.loads(raw_json.decode("utf-8"))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("卡片内置数据已损坏或被篡改，无法解析。") from exc
    if not isinstance(data, dict) or data.get("card_type") not in ("garment", "outfit"):
        raise ValueError("不支持的卡片数据格式。")
    if data.get("format_version") != CARD_FORMAT_VERSION:
        raise ValueError("卡片格式版本与当前插件不兼容。")
    data["author_name"] = sanitize_author_name(data.get("author_name"))
    data["model_name"] = sanitize_author_name(data.get("model_name"))
    return data


def _draw_vertical_scrim(
    w: int,
    h: int,
    rgb: tuple[int, int, int],
    *,
    top_alpha: int = 0,
    bottom_alpha: int = 238,
    start_ratio: float = 0.58,
) -> Image.Image:
    scrim = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(scrim)
    y0 = int(h * start_ratio)
    span = max(1, h - y0)
    for y in range(y0, h, 2):
        t = (y - y0) / span
        a = int(top_alpha + (bottom_alpha - top_alpha) * (t ** 1.45))
        draw.rectangle([0, y, w, y + 2], fill=(*rgb, max(0, min(255, a))))
    return scrim


def _draw_four_point_star(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    outer_r: int,
    inner_r: int,
    fill: tuple[int, int, int, int],
) -> None:
    pts = [
        (cx, cy - outer_r),
        (cx + inner_r, cy - inner_r),
        (cx + outer_r, cy),
        (cx + inner_r, cy + inner_r),
        (cx, cy + outer_r),
        (cx - inner_r, cy + inner_r),
        (cx - outer_r, cy),
        (cx - inner_r, cy - inner_r),
    ]
    draw.polygon(pts, fill=fill)


def _draw_ornate_bracket_pair(
    draw: ImageDraw.ImageDraw,
    x1: int,
    x2: int,
    y: int,
    color: tuple[int, int, int, int],
    *,
    is_top: bool = True,
    center_gap: int = 0,
) -> None:
    """Draw symmetrical ornamental corner brackets & filigree end-caps."""
    d = 1 if is_top else -1
    draw.line([(x1, y + d * 26), (x1, y), (x1 + 30, y)], fill=color, width=3)
    draw.line([(x2, y + d * 26), (x2, y), (x2 - 30, y)], fill=color, width=3)
    draw.ellipse([x1 - 5, y + d * 24 - 5, x1 + 5, y + d * 24 + 5], outline=color, width=2)
    draw.ellipse([x2 - 5, y + d * 24 - 5, x2 + 5, y + d * 24 + 5], outline=color, width=2)
    draw.line([(x1 + 10, y + d * 10), (x1 + 26, y + d * 10)], fill=color, width=1)
    draw.line([(x2 - 26, y + d * 10), (x2 - 10, y + d * 10)], fill=color, width=1)

    if center_gap > 0:
        mid = (x1 + x2) // 2
        left_end = max(x1 + 34, mid - center_gap // 2)
        right_start = min(x2 - 34, mid + center_gap // 2)
        draw.line([(x1 + 30, y), (left_end, y)], fill=color, width=2)
        draw.line([(right_start, y), (x2 - 30, y)], fill=color, width=2)
        _draw_four_point_star(draw, left_end, y, 7, 2, color)
        _draw_four_point_star(draw, right_start, y, 7, 2, color)
    else:
        draw.line([(x1 + 30, y), (x2 - 30, y)], fill=color, width=2)
        _draw_four_point_star(draw, (x1 + x2) // 2, y, 8, 2, color)


def _draw_print_crop_marks(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    color: tuple[int, int, int, int],
    *,
    margin: int = 26,
    arm: int = 16,
) -> None:
    """Draw precision print-registration corner crop marks."""
    for cx, cy, dx, dy in (
        (margin, margin, 1, 1),
        (w - margin, margin, -1, 1),
        (margin, h - margin, 1, -1),
        (w - margin, h - margin, -1, -1),
    ):
        draw.line([(cx, cy), (cx + dx * arm, cy)], fill=color, width=1)
        draw.line([(cx, cy), (cx, cy + dy * arm)], fill=color, width=1)


def _draw_micro_barcode(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    h: int,
    color: tuple[int, int, int, int],
) -> None:
    """Draw a minimal Swiss-catalog registration barcode graphic."""
    widths = (3, 1, 2, 1, 4, 1, 2, 2, 1, 3, 1, 2, 1, 1, 3, 2, 1, 4, 1, 2)
    cx = x
    for i, bw in enumerate(widths):
        if i % 2 == 0:
            draw.rectangle([cx, y, cx + bw * 2 - 1, y + h], fill=color)
        cx += bw * 2 + 2


def _luminance(rgb: tuple[int, int, int]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _punch_window_alpha(fg: Image.Image, window_mask: Image.Image) -> Image.Image:
    """Clear alpha cleanly inside window_mask (where mask == 255 -> alpha 0) for 1:1 framed card masks."""
    inv_mask = window_mask.point(lambda v: 255 - v)
    out = fg.copy()
    out.putalpha(ImageChops.darker(out.getchannel("A"), inv_mask))
    return out


def _build_garment_card_layers(
    *,
    style: str,
    title: str,
    subtitle: str,
    swatches: list[str],
    author_name: str,
) -> tuple[Image.Image, Image.Image, float, int]:
    """Dedicated 5 framed-artwork styles tailored for square/flat-lay garment images with studio backgrounds."""
    style_key = _STYLE_ALIASES.get(str(style or "").strip(), "style_1")
    accent_rgb = _parse_hex_rgb(swatches[0] if swatches else "#9A7B56")
    accent_hex = f"#{accent_rgb[0]:02X}{accent_rgb[1]:02X}{accent_rgb[2]:02X}"

    # =========================================================================
    # 装扮卡 风格 1: 美术馆留白画框 (Gallery Mat Polaroid)
    # =========================================================================
    if style_key == "style_1":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (252, 250, 246, 255))
        fg = Image.new("RGBA", (CARD_W, CARD_H), (246, 242, 235, 255))
        wx1, wy1, wx2, wy2 = 76, 122, 824, 922

        # Soft gallery mat bevel shadow around the window opening
        win_mask = Image.new("L", (CARD_W, CARD_H), 0)
        ImageDraw.Draw(win_mask).rectangle([wx1, wy1, wx2, wy2], fill=255)
        fg = _punch_window_alpha(fg, win_mask)

        draw = ImageDraw.Draw(fg)
        # Subtle outer gallery border & crisp hairline mat frame
        draw.rectangle([28, 28, CARD_W - 28, CARD_H - 28], outline=(28, 25, 23, 38), width=1)
        draw.rectangle([wx1 - 1, wy1 - 1, wx2 + 1, wy2 + 1], outline=(28, 25, 23, 86), width=2)
        draw.rectangle([wx1 - 10, wy1 - 10, wx2 + 10, wy2 + 10], outline=(154, 123, 86, 68), width=1)

        # Top editorial catalog header
        f_top = _load_bold_font(16)
        draw.text((76, 66), "SOLIS ATELIER  //  GARMENT ARCHIVE", fill=(42, 38, 34, 210), font=f_top)
        draw.line([(76, 94), (CARD_W - 76, 94)], fill=(28, 25, 23, 45), width=1)

        # Pantone color dot + hex tag nestled at bottom-right of mat frame
        draw.rounded_rectangle([wx2 - 144, wy2 + 18, wx2, wy2 + 54], radius=18, fill=(255, 253, 249, 248), outline=(28, 25, 23, 45), width=1)
        draw.ellipse([wx2 - 134, wy2 + 25, wx2 - 112, wy2 + 47], fill=(*accent_rgb, 255), outline=(28, 25, 23, 90), width=1)
        draw.text((wx2 - 102, wy2 + 27), accent_hex, fill=(58, 52, 46, 225), font=_load_font(15))

        # Clean museum bottom typography
        f_title = _load_serif_font(56)
        f_sub = _load_font(18)
        clean_title = _ellipsis_text(draw, title, f_title, CARD_W - 160)
        if clean_title:
            draw.text((76, 1004), clean_title, fill=(24, 21, 18, 255), font=f_title)
        sub_line = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 160)
        if sub_line:
            draw.text((78, 1090), sub_line, fill=(116, 104, 92, 235), font=f_sub)

        draw.line([(76, 1218), (CARD_W - 76, 1218)], fill=(28, 25, 23, 38), width=1)
        draw.text((76, 1244), "CURATED PIECE", fill=(134, 124, 112, 200), font=_load_font(15))
        if author_name:
            c_txt = _ellipsis_text(draw, f"BY {author_name}", _load_font(17), 360)
            cw = draw.textbbox((0, 0), c_txt, font=_load_font(17))[2]
            draw.text((CARD_W - 76 - cw, 1242), c_txt, fill=(42, 38, 34, 230), font=_load_font(17))
        return bg, fg, 0.76, -153

    # =========================================================================
    # 装扮卡 风格 2: 潘通色票标本档案卡 (Pantone Archival Swatch)
    # =========================================================================
    if style_key == "style_2":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (249, 248, 245, 255))
        fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        split_y = 836

        # Designer Pantone color apron below split_y
        swatch_rgb = tuple(int(c * 0.72 + 236 * 0.28) for c in accent_rgb)
        dark_ink = _luminance(swatch_rgb) >= 145
        ink_main = (22, 20, 18, 255) if dark_ink else (250, 247, 242, 255)
        ink_sub = (58, 52, 46, 215) if dark_ink else (236, 228, 218, 210)
        ink_line = (22, 20, 18, 62) if dark_ink else (255, 255, 255, 72)

        draw = ImageDraw.Draw(fg)
        draw.rectangle([0, split_y, CARD_W, CARD_H], fill=(*swatch_rgb, 255))
        draw.line([(0, split_y), (CARD_W, split_y)], fill=(22, 24, 28, 255), width=4)

        # Crisp top-left museum specimen badge over the top garment pane
        f_kicker = _load_bold_font(16)
        k_txt = "SWATCH // GARMENT"
        kw = draw.textbbox((0, 0), k_txt, font=f_kicker)[2]
        draw.rectangle([38, 38, 38 + kw + 28, 72], fill=(22, 24, 28, 238))
        draw.text((52, 46), k_txt, fill=(250, 248, 244, 255), font=f_kicker)

        # Right-side 3-tone Pantone vertical swatch chips
        tone_1 = accent_rgb
        tone_2 = tuple(min(255, int(c * 0.68 + 255 * 0.32)) for c in accent_rgb)
        tone_3 = tuple(max(0, int(c * 0.62)) for c in accent_rgb)
        for idx, trgb in enumerate((tone_1, tone_2, tone_3)):
            bx = CARD_W - 104
            by = split_y + 52 + idx * 66
            draw.rounded_rectangle([bx, by, bx + 48, by + 48], radius=6, fill=(*trgb, 255), outline=ink_main, width=2)

        # Large bold Pantone typography on the left
        f_code = _load_bold_font(20)
        draw.text((56, split_y + 48), f"PANTONE  {accent_hex}", fill=ink_sub, font=f_code)
        f_title = _load_bold_font(60)
        clean_title = _ellipsis_text(draw, title, f_title, CARD_W - 196)
        if clean_title:
            draw.text((54, split_y + 104), clean_title, fill=ink_main, font=f_title)
        f_sub = _load_font(19)
        sub_line = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 196)
        if sub_line:
            draw.text((56, split_y + 196), sub_line, fill=ink_sub, font=f_sub)

        draw.line([(56, CARD_H - 104), (CARD_W - 56, CARD_H - 104)], fill=ink_line, width=1)
        draw.text((56, CARD_H - 76), "SOLIS ATELIER EDITION", fill=ink_sub, font=_load_font(15))
        if author_name:
            c_txt = _ellipsis_text(draw, f"DESIGNED BY {author_name}", _load_font(16), 380)
            cw = draw.textbbox((0, 0), c_txt, font=_load_font(16))[2]
            draw.text((CARD_W - 56 - cw, CARD_H - 77), c_txt, fill=ink_main, font=_load_font(16))
        return bg, fg, 0.84, -257

    # =========================================================================
    # 装扮卡 风格 3: 东方绫绢册页画窗 (Oriental Silk-Mounted Album)
    # =========================================================================
    if style_key == "style_3":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (252, 249, 243, 255))
        fg = Image.new("RGBA", (CARD_W, CARD_H), (246, 241, 231, 255))
        bdraw = ImageDraw.Draw(fg)
        bot_silk = tuple(int(c * 0.22 + 228 * 0.78) for c in accent_rgb)
        for y in range(0, CARD_H, 4):
            t = y / max(1, CARD_H - 1)
            rc = int(248 * (1 - t) + bot_silk[0] * t)
            gc = int(243 * (1 - t) + bot_silk[1] * t)
            bc = int(233 * (1 - t) + bot_silk[2] * t)
            bdraw.rectangle([0, y, CARD_W, y + 4], fill=(rc, gc, bc, 255))
        for y in range(0, CARD_H, 8):
            bdraw.line([(0, y), (CARD_W, y)], fill=(255, 252, 246, 36), width=1)

        wx1, wy1, wx2, wy2 = 96, 134, 804, 964
        win_mask = Image.new("L", (CARD_W, CARD_H), 0)
        ImageDraw.Draw(win_mask).rounded_rectangle([wx1, wy1, wx2, wy2], radius=18, fill=255)
        fg = _punch_window_alpha(fg, win_mask)

        draw = ImageDraw.Draw(fg)
        gold_rich = (176, 136, 74, 235)
        gold_soft = (188, 152, 92, 132)
        gold_faint = (188, 152, 92, 72)

        # Outer border & traditional mitered fretwork (回纹) corners
        draw.rectangle([24, 24, CARD_W - 24, CARD_H - 24], outline=gold_rich, width=2)
        draw.rectangle([34, 34, CARD_W - 34, CARD_H - 34], outline=gold_soft, width=1)
        for sx, sy, dx, dy in (
            (34, 34, 1, 1),
            (CARD_W - 34, 34, -1, 1),
            (34, CARD_H - 34, 1, -1),
            (CARD_W - 34, CARD_H - 34, -1, -1),
        ):
            draw.line([(sx, sy + dy * 38), (sx + dx * 18, sy + dy * 38), (sx + dx * 18, sy + dy * 18), (sx + dx * 38, sy + dy * 18), (sx + dx * 38, sy)], fill=gold_rich, width=2)
            rx0, rx1 = sorted((sx + dx * 4, sx + dx * 11))
            ry0, ry1 = sorted((sy + dy * 4, sy + dy * 11))
            draw.rectangle([rx0, ry0, rx1, ry1], fill=gold_soft)

        # Double gilded silk mounting frame around the garment window
        draw.rounded_rectangle([wx1, wy1, wx2, wy2], radius=18, outline=gold_rich, width=3)
        draw.rounded_rectangle([wx1 - 10, wy1 - 10, wx2 + 10, wy2 + 10], radius=24, outline=gold_soft, width=1)

        # Top-right subtle translucent silk calligraphy cartouche + cinnabar chop seal
        v_chars = [ch for ch in str(title or "").strip() if not ch.isspace()][:7]
        cart_h = max(180, len(v_chars) * 52 + 96)
        cx1, cy1, cx2, cy2 = CARD_W - 144, 62, CARD_W - 64, min(780, 62 + cart_h)
        draw.rounded_rectangle([cx1, cy1, cx2, cy2], radius=8, fill=(252, 249, 242, 230), outline=gold_rich, width=2)
        draw.rounded_rectangle([cx1 + 4, cy1 + 4, cx2 - 4, cy2 - 4], radius=5, outline=gold_faint, width=1)

        f_vtitle = _load_serif_font(42)
        vy = cy1 + 18
        for ch in v_chars:
            bbox = draw.textbbox((0, 0), ch, font=f_vtitle)
            cw = bbox[2] - bbox[0]
            draw.text((cx1 + (cx2 - cx1 - cw) // 2, vy), ch, fill=(36, 28, 22, 255), font=f_vtitle)
            vy += 50

        seal_s = 38
        seal_x = cx1 + (cx2 - cx1 - seal_s) // 2
        seal_y = min(cy2 - seal_s - 14, vy + 8)
        cinnabar = (182, 48, 40, 245)
        draw.rounded_rectangle([seal_x, seal_y, seal_x + seal_s, seal_y + seal_s], radius=4, fill=(182, 48, 40, 232))
        draw.rectangle([seal_x + 4, seal_y + 4, seal_x + seal_s - 4, seal_y + seal_s - 4], outline=(252, 246, 238, 175), width=1)
        seal_ch = v_chars[0] if v_chars else "雅"
        f_seal = _load_serif_font(20)
        sb = draw.textbbox((0, 0), seal_ch, font=f_seal)
        draw.text((seal_x + (seal_s - (sb[2] - sb[0])) // 2, seal_y + (seal_s - (sb[3] - sb[1])) // 2 - 2), seal_ch, fill=(252, 248, 242, 255), font=f_seal)
        draw.line([(cx1 + (cx2 - cx1) // 2, cy2), (cx1 + (cx2 - cx1) // 2, cy2 + 36)], fill=gold_rich, width=2)
        _draw_four_point_star(draw, cx1 + (cx2 - cx1) // 2, cy2 + 42, 6, 2, cinnabar)

        # Top-left monograph header
        draw.text((96, 72), "SOLIS ATELIER  ·  GARMENT ALBUM", fill=(116, 94, 68, 215), font=_load_font(15))

        # Bottom calligraphy colophon
        f_bt = _load_serif_font(48)
        clean_bt = _ellipsis_text(draw, title, f_bt, CARD_W - 190)
        if clean_bt:
            tw = draw.textbbox((0, 0), clean_bt, font=f_bt)[2]
            draw.text(((CARD_W - tw) // 2, 1024), clean_bt, fill=(36, 28, 22, 255), font=f_bt)

        div_y = 1126
        draw.line([(96, div_y), (CARD_W // 2 - 24, div_y)], fill=gold_soft, width=1)
        draw.line([(CARD_W // 2 + 24, div_y), (CARD_W - 96, div_y)], fill=gold_soft, width=1)
        _draw_four_point_star(draw, CARD_W // 2, div_y, 9, 3, gold_rich)

        f_sub = _load_font(17)
        sub_txt = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 200)
        if sub_txt:
            sw = draw.textbbox((0, 0), sub_txt, font=f_sub)[2]
            draw.text(((CARD_W - sw) // 2, 1158), sub_txt, fill=(128, 98, 62, 235), font=f_sub)
        if author_name:
            f_meta = _load_serif_font(20)
            c_txt = f"制 · {author_name}"
            cw = draw.textbbox((0, 0), c_txt, font=f_meta)[2]
            draw.text(((CARD_W - cw) // 2, 1214), c_txt, fill=(56, 46, 36, 235), font=f_meta)
        return bg, fg, 0.74, -126

    # =========================================================================
    # 装扮卡 风格 4: 暗夜鎏金圆拱珠宝橱窗 (Velvet Noir Jewelry Vitrine)
    # =========================================================================
    if style_key == "style_4":
        # Softly illuminated champagne-ivory vitrine backing inside the arch
        bg = Image.new("RGBA", (CARD_W, CARD_H), (249, 245, 238, 255))
        bg_glow = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        bgd = ImageDraw.Draw(bg_glow)
        bgd.ellipse([120, 140, CARD_W - 120, 940], fill=(*accent_rgb, 42))
        bg_glow = bg_glow.filter(ImageFilter.GaussianBlur(70))
        bg = Image.alpha_composite(bg, bg_glow)

        # Deep royal velvet surround
        fg = Image.new("RGBA", (CARD_W, CARD_H), (20, 14, 22, 255))
        fdraw = ImageDraw.Draw(fg)
        velvet_top = tuple(int(c * 0.16 + 22 * 0.84) for c in accent_rgb)
        velvet_mid = tuple(int(c * 0.24 + 32 * 0.76) for c in accent_rgb)
        for y in range(0, CARD_H, 4):
            t = y / max(1, CARD_H - 1)
            k = math.sin(t * math.pi)
            rc = int(velvet_top[0] * (1 - k) + velvet_mid[0] * k)
            gc = int(velvet_top[1] * (1 - k) + velvet_mid[1] * k)
            bc = int(velvet_top[2] * (1 - k) + velvet_mid[2] * k)
            fdraw.rectangle([0, y, CARD_W, y + 4], fill=(rc, gc, bc, 255))

        gold_bright = (238, 204, 142, 235)
        gold_mid = (214, 174, 112, 168)
        gold_dim = (214, 174, 112, 82)

        # Subtle radial rose-window rays radiating around the arch surround
        ax1, ay1, ax2, ay2 = 108, 128, CARD_W - 108, 976
        arch_w = ax2 - ax1
        arch_r = arch_w // 2
        arch_cy = ay1 + arch_r
        for i in range(16):
            ang = math.radians(i * 22.5)
            x2 = CARD_W // 2 + int(470 * math.cos(ang))
            y2 = arch_cy + int(470 * math.sin(ang))
            fdraw.line([(CARD_W // 2, arch_cy), (x2, y2)], fill=(214, 174, 112, 30), width=1)

        # Punch out the smooth Gothic Cathedral Arch vitrine window!
        arch_mask = Image.new("L", (CARD_W, CARD_H), 0)
        amd = ImageDraw.Draw(arch_mask)
        amd.ellipse([ax1, ay1, ax2, ay1 + arch_w], fill=255)
        amd.rectangle([ax1, arch_cy, ax2, ay2], fill=255)
        fg = _punch_window_alpha(fg, arch_mask)

        draw = ImageDraw.Draw(fg)
        # Double gilded arch molding + crown star
        draw.arc([ax1, ay1, ax2, ay1 + arch_w], start=180, end=360, fill=gold_bright, width=3)
        draw.line([(ax1, arch_cy), (ax1, ay2)], fill=gold_bright, width=3)
        draw.line([(ax2, arch_cy), (ax2, ay2)], fill=gold_bright, width=3)
        draw.line([(ax1, ay2), (ax2, ay2)], fill=gold_bright, width=3)
        draw.arc([ax1 - 10, ay1 - 10, ax2 + 10, ay1 + arch_w + 10], start=180, end=360, fill=gold_dim, width=1)
        draw.line([(ax1 - 10, arch_cy), (ax1 - 10, ay2 + 10)], fill=gold_dim, width=1)
        draw.line([(ax2 + 10, arch_cy), (ax2 + 10, ay2 + 10)], fill=gold_dim, width=1)
        draw.line([(ax1 - 10, ay2 + 10), (ax2 + 10, ay2 + 10)], fill=gold_dim, width=1)

        # Outer filigree border & 4-corner star crests
        draw.rectangle([22, 22, CARD_W - 22, CARD_H - 22], outline=gold_mid, width=2)
        draw.rectangle([32, 32, CARD_W - 32, CARD_H - 32], outline=gold_dim, width=1)
        for cx, cy in ((46, 46), (CARD_W - 46, 46), (46, CARD_H - 46), (CARD_W - 46, CARD_H - 46)):
            _draw_four_point_star(draw, cx, cy, 12, 3, gold_bright)

        # Top crown header & star crest
        f_top = _load_font(15)
        crown_txt = "SOLIS  ATELIER   ·   VITRINE"
        ctw = draw.textbbox((0, 0), crown_txt, font=f_top)[2]
        draw.text(((CARD_W - ctw) // 2, 48), crown_txt, fill=gold_bright, font=f_top)
        _draw_four_point_star(draw, CARD_W // 2, ay1 - 18, 14, 4, gold_bright)

        # Sculpted Baroque title lockup at bottom
        _draw_ornate_bracket_pair(draw, 84, CARD_W - 84, 1028, gold_bright, is_top=True, center_gap=0)
        f_title = _load_serif_font(54)
        f_sub = _load_font(18)
        clean_title = _ellipsis_text(draw, title, f_title, CARD_W - 180)
        if clean_title:
            tw = draw.textbbox((0, 0), clean_title, font=f_title)[2]
            tx = (CARD_W - tw) // 2
            draw.text((tx, 1066), clean_title, fill=(0, 0, 0, 175), font=f_title)
            draw.text((tx, 1062), clean_title, fill=(252, 246, 232, 255), font=f_title)
        if subtitle:
            sub_txt = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 180)
            sw = draw.textbbox((0, 0), sub_txt, font=f_sub)[2]
            draw.text(((CARD_W - sw) // 2, 1146), sub_txt, fill=gold_bright, font=f_sub)
        _draw_ornate_bracket_pair(draw, 84, CARD_W - 84, 1196, gold_mid, is_top=False, center_gap=0)

        if author_name:
            f_cr = _load_font(16)
            c_txt = _ellipsis_text(draw, f"BY  {author_name}", f_cr, CARD_W - 180)
            cw = draw.textbbox((0, 0), c_txt, font=f_cr)[2]
            draw.text(((CARD_W - cw) // 2, 1230), c_txt, fill=(236, 224, 204, 220), font=f_cr)
        return bg, fg, 0.72, -123

    # =========================================================================
    # 装扮卡 风格 5: 复古法式时装邮票卡 (Atelier Postage Stamp Edition)
    # =========================================================================
    if style_key == "style_5":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (253, 251, 247, 255))
        morandi_rgb = tuple(int(c * 0.42 + 78 * 0.58) for c in accent_rgb)
        fg = Image.new("RGBA", (CARD_W, CARD_H), (*morandi_rgb, 255))

        fdraw = ImageDraw.Draw(fg)
        for y in range(20, CARD_H, 24):
            for x in range(20, CARD_W, 24):
                fdraw.point((x, y), fill=(255, 255, 255, 28))

        sx1, sy1, sx2, sy2 = 82, 84, 818, 920
        stamp_shape = Image.new("L", (CARD_W, CARD_H), 0)
        sd = ImageDraw.Draw(stamp_shape)
        sd.rectangle([sx1, sy1, sx2, sy2], fill=255)
        tooth_step = 32
        tooth_r = 10
        for px in range(sx1 + 16, sx2 - 8, tooth_step):
            sd.ellipse([px - tooth_r, sy1 - tooth_r, px + tooth_r, sy1 + tooth_r], fill=0)
            sd.ellipse([px - tooth_r, sy2 - tooth_r, px + tooth_r, sy2 + tooth_r], fill=0)
        for py in range(sy1 + 16, sy2 - 8, tooth_step):
            sd.ellipse([sx1 - tooth_r, py - tooth_r, sx1 + tooth_r, py + tooth_r], fill=0)
            sd.ellipse([sx2 - tooth_r, py - tooth_r, sx2 + tooth_r, py + tooth_r], fill=0)

        shadow = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        shadow.paste((18, 15, 14, 92), (8, 14), stamp_shape)
        shadow = shadow.filter(ImageFilter.GaussianBlur(14))
        fg = Image.alpha_composite(fg, shadow)

        stamp_paper = Image.new("RGBA", (CARD_W, CARD_H), (252, 249, 242, 255))
        fg.paste(stamp_paper, (0, 0), stamp_shape)

        wx1, wy1, wx2, wy2 = 132, 134, 768, 868
        win_mask = Image.new("L", (CARD_W, CARD_H), 0)
        ImageDraw.Draw(win_mask).rectangle([wx1, wy1, wx2, wy2], fill=255)
        fg = _punch_window_alpha(fg, win_mask)

        draw = ImageDraw.Draw(fg)
        draw.rectangle([wx1 - 1, wy1 - 1, wx2 + 1, wy2 + 1], outline=(58, 50, 44, 150), width=2)
        draw.rectangle([wx1 - 9, wy1 - 9, wx2 + 9, wy2 + 9], outline=(58, 50, 44, 58), width=1)

        pm_layer = Image.new("RGBA", (220, 220), (0, 0, 0, 0))
        pmd = ImageDraw.Draw(pm_layer)
        pm_col = (148, 56, 48, 178)
        pmd.ellipse([18, 18, 202, 202], outline=pm_col, width=3)
        pmd.ellipse([30, 30, 190, 190], outline=pm_col, width=1)
        pmd.line([(16, 98), (204, 98)], fill=pm_col, width=2)
        pmd.line([(16, 124), (204, 124)], fill=pm_col, width=2)
        f_pm = _load_bold_font(15)
        for txt, py in (("SOLIS", 64), ("ATELIER", 103), ("NO.01", 136)):
            tw = pmd.textbbox((0, 0), txt, font=f_pm)[2]
            pmd.text(((220 - tw) // 2, py), txt, fill=pm_col, font=f_pm)
        pm_rot = pm_layer.rotate(-14, expand=True, resample=Image.Resampling.BICUBIC)
        fg.alpha_composite(pm_rot, (612, 42))

        ink_light = _luminance(morandi_rgb) < 155
        t_main = (252, 249, 244, 255) if ink_light else (28, 24, 22, 255)
        t_sub = (238, 230, 220, 215) if ink_light else (74, 66, 58, 220)
        t_rule = (255, 255, 255, 85) if ink_light else (28, 24, 22, 65)

        f_title = _load_serif_font(56)
        f_sub = _load_font(18)
        clean_title = _ellipsis_text(draw, title, f_title, CARD_W - 140)
        if clean_title:
            tw = draw.textbbox((0, 0), clean_title, font=f_title)[2]
            draw.text(((CARD_W - tw) // 2, 994), clean_title, fill=t_main, font=f_title)

        draw.line([(160, 1084), (CARD_W - 160, 1084)], fill=t_rule, width=1)

        if subtitle:
            sub_txt = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 160)
            sw = draw.textbbox((0, 0), sub_txt, font=f_sub)[2]
            draw.text(((CARD_W - sw) // 2, 1110), sub_txt, fill=t_sub, font=f_sub)

        if author_name:
            f_cr = _load_font(17)
            c_txt = _ellipsis_text(draw, f"POSTAGE EDITION  ·  BY {author_name}", f_cr, CARD_W - 160)
            cw = draw.textbbox((0, 0), c_txt, font=f_cr)[2]
            draw.text(((CARD_W - cw) // 2, 1218), c_txt, fill=t_main, font=f_cr)
        return bg, fg, 0.68, -174

    # =========================================================================
    # 装扮卡 风格 6: 先锋工业标本档案卡 (Swiss Technical Specimen Dossier)
    # =========================================================================
    bg = Image.new("RGBA", (CARD_W, CARD_H), (249, 249, 247, 255))
    fg = Image.new("RGBA", (CARD_W, CARD_H), (226, 225, 220, 255))
    fdraw = ImageDraw.Draw(fg)
    for d in range(-CARD_H, CARD_W, 24):
        fdraw.line([(d, 0), (d + CARD_H, CARD_H)], fill=(24, 26, 30, 14), width=1)

    # Top-left sharp diagonal accent wedge
    fdraw.polygon([(0, 0), (248, 0), (0, 112)], fill=(*accent_rgb, 240))

    wx1, wy1, wx2, wy2 = 84, 138, 816, 926
    win_mask = Image.new("L", (CARD_W, CARD_H), 0)
    ImageDraw.Draw(win_mask).rectangle([wx1, wy1, wx2, wy2], fill=255)
    fg = _punch_window_alpha(fg, win_mask)

    draw = ImageDraw.Draw(fg)
    ink = (22, 24, 28, 255)
    ink_dim = (22, 24, 28, 125)
    _draw_print_crop_marks(draw, CARD_W, CARD_H, ink_dim, margin=24, arm=16)

    # Precision left-edge millimeter ruler ticks
    for ry in range(160, 910, 16):
        tick_len = 16 if (ry - 160) % 80 == 0 else 8
        draw.line([(42, ry), (42 + tick_len, ry)], fill=ink_dim, width=1)

    # Sharp specimen window frame + left tactical pillar
    draw.rectangle([wx1, wy1, wx2, wy2], outline=ink, width=2)
    draw.rectangle([wx1 - 8, wy1, wx1, wy2], fill=ink)

    # Top-right precision specification header
    f_micro = _load_bold_font(15)
    spec_txt = f"SPEC // GARMENT  ·  {accent_hex}"
    sw_m = draw.textbbox((0, 0), spec_txt, font=f_micro)[2]
    draw.rectangle([CARD_W - 84 - sw_m - 24, 52, CARD_W - 84, 86], fill=ink)
    draw.text((CARD_W - 84 - sw_m - 12, 60), spec_txt, fill=(248, 248, 244, 255), font=f_micro)

    # Bottom hard-shadow Swiss architectural plaque
    px1, py1, px2, py2 = 84, 996, 816, 1254
    draw.rectangle([px1 + 10, py1 + 10, px2 + 10, py2 + 10], fill=(*accent_rgb, 245))
    draw.rectangle([px1, py1, px2, py2], fill=(255, 255, 255, 254), outline=ink, width=2)
    draw.rectangle([px1, py1, px1 + 10, py2], fill=ink)

    f_title = _load_bold_font(54)
    f_sub = _load_font(17)
    clean_title = _ellipsis_text(draw, title, f_title, (px2 - px1) - 72)
    if clean_title:
        draw.text((px1 + 34, py1 + 28), clean_title, fill=ink, font=f_title)
    sub_line = _ellipsis_text(draw, subtitle.upper(), f_sub, (px2 - px1) - 72)
    if sub_line:
        draw.text((px1 + 36, py1 + 112), sub_line, fill=(96, 94, 88, 255), font=f_sub)

    draw.line([(px1 + 34, py1 + 162), (px2 - 34, py1 + 162)], fill=(22, 24, 28, 38), width=1)
    _draw_micro_barcode(draw, px1 + 36, py1 + 184, 34, ink)
    credit_txt = f"BY {author_name}" if author_name else "SOLIS TECHNICAL ARCHIVE"
    c_clean = _ellipsis_text(draw, credit_txt.upper(), f_micro, 340)
    cw = draw.textbbox((0, 0), c_clean, font=f_micro)[2]
    draw.text((px2 - 36 - cw, py1 + 194), c_clean, fill=ink, font=f_micro)
    return bg, fg, 0.74, -143


def _build_card_layers(
    *,
    style: str,
    kind_label: str,
    title: str,
    subtitle: str,
    swatches: list[str],
    is_portrait: bool,
    author_name: str,
    model_name: str,
) -> tuple[Image.Image, Image.Image, float, int]:
    """Render separate (bg_rgba, fg_rgba, hero_fill, y_bias_px) layers via pluggable registry or built-ins."""
    raw_style = str(style or "").strip()
    mapped = _STYLE_ALIASES.get(raw_style, raw_style or "style_1")
    target_kind = "garment" if kind_label == "GARMENT" else "outfit"
    spec = get_card_style(mapped, target_kind)
    if spec is not None and not spec.builtin:
        ctx = CardRenderContext(
            kind_label=kind_label,
            title=title,
            subtitle=subtitle,
            swatches=list(swatches or []),
            is_portrait=is_portrait,
            author_name=author_name,
            model_name=model_name,
        )
        return spec.render(ctx)
    return _build_builtin_card_layers(
        style=mapped,
        kind_label=kind_label,
        title=title,
        subtitle=subtitle,
        swatches=swatches,
        is_portrait=is_portrait,
        author_name=author_name,
        model_name=model_name,
    )


def _build_builtin_card_layers(
    *,
    style: str,
    kind_label: str,
    title: str,
    subtitle: str,
    swatches: list[str],
    is_portrait: bool,
    author_name: str,
    model_name: str,
) -> tuple[Image.Image, Image.Image, float, int]:
    """Render built-in (bg_rgba, fg_rgba, hero_fill, y_bias_px) layers for 1:1 WYSIWYG preview & export."""
    if kind_label == "GARMENT":
        return _build_garment_card_layers(
            style=style,
            title=title,
            subtitle=subtitle,
            swatches=swatches,
            author_name=author_name,
        )
    style_key = _STYLE_ALIASES.get(str(style or "").strip(), "style_1")
    accent_rgb = _parse_hex_rgb(swatches[0] if swatches else "#9A7B56")

    # =========================================================================
    # 风格 1 (style_1): 撞色斜切先锋杂志封面 — 大比例主体破框
    # =========================================================================
    if style_key == "style_1":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (242, 240, 235, 255))
        bdraw = ImageDraw.Draw(bg)

        band_rgb = tuple(int(c * 0.78 + 255 * 0.22) for c in accent_rgb)
        bdraw.polygon([(0, 0), (CARD_W, 0), (CARD_W, 520), (0, 740)], fill=(*band_rgb, 255))

        bg_word = (subtitle.split()[0] if subtitle.split() else "ATELIER").upper()[:10]
        bdraw.text((-16, 175), bg_word, fill=(255, 255, 255, 128), font=_load_bold_font(198))
        bdraw.text((22, 395), "ARCHIVE", fill=(24, 26, 30, 20), font=_load_bold_font(168))

        fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        draw = ImageDraw.Draw(fg)

        f_kicker = _load_bold_font(18)
        tag_text = f"ATELIER // {kind_label}"
        tw_k = draw.textbbox((0, 0), tag_text, font=f_kicker)[2]
        draw.rectangle([48, 46, 48 + tw_k + 32, 84], fill=(22, 24, 28, 255))
        draw.text((64, 55), tag_text, fill=(250, 248, 244, 255), font=f_kicker)

        sw_list = [s for s in swatches if str(s).startswith("#")][:4] or ["#1D2024", "#9A7B56", "#DCD8CE"]
        for i, hx in enumerate(sw_list):
            cy = 104 + i * 44
            rgb = _parse_hex_rgb(hx)
            draw.ellipse([CARD_W - 66, cy, CARD_W - 38, cy + 28], fill=(*rgb, 255), outline=(22, 24, 28, 255), width=2)

        px1, py1, px2, py2 = 48, 1094, 712, 1288
        draw.rectangle([px1 + 10, py1 + 10, px2 + 10, py2 + 10], fill=(*accent_rgb, 245))
        draw.rectangle([px1, py1, px2, py2], fill=(255, 255, 255, 252), outline=(22, 24, 28, 255), width=3)

        f_title = _load_bold_font(54)
        f_sub = _load_font(17)
        clean_title = _ellipsis_text(draw, title, f_title, (px2 - px1) - 56)
        if clean_title:
            draw.text((px1 + 28, py1 + 24), clean_title, fill=(20, 22, 26, 255), font=f_title)
        sub_line = _ellipsis_text(draw, subtitle.upper(), f_sub, (px2 - px1) - 56)
        if sub_line:
            draw.text((px1 + 30, py1 + 104), sub_line, fill=(108, 102, 94, 255), font=f_sub)
        credits = []
        if author_name:
            credits.append(f"BY {author_name}")
        if model_name:
            credits.append(f"MODEL {model_name}")
        if credits:
            c_txt = _ellipsis_text(draw, "  /  ".join(credits), f_sub, (px2 - px1) - 56)
            draw.text((px1 + 30, py1 + 142), c_txt, fill=(22, 24, 28, 235), font=f_sub)
        return bg, fg, (0.95 if is_portrait else 0.84), -76

    # =========================================================================
    # 风格 2 (style_2): 午夜剧场黑金全幅海报 — 放大主体满幅表现
    # =========================================================================
    if style_key == "style_2":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (14, 12, 20, 255))
        glow = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse([50, 90, CARD_W - 50, 1020], fill=(*accent_rgb, 102))
        glow = glow.filter(ImageFilter.GaussianBlur(95))
        bg = Image.alpha_composite(bg, glow)

        fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        top_scrim = Image.new("RGBA", (CARD_W, 220), (0, 0, 0, 0))
        tsd = ImageDraw.Draw(top_scrim)
        for y in range(0, 220, 2):
            a = int(150 * ((1.0 - y / 220.0) ** 1.6))
            tsd.rectangle([0, y, CARD_W, y + 2], fill=(10, 8, 16, a))
        fg.alpha_composite(top_scrim, (0, 0))

        bot_scrim = _draw_vertical_scrim(CARD_W, CARD_H, (10, 8, 16), top_alpha=0, bottom_alpha=246, start_ratio=0.58)
        fg = Image.alpha_composite(fg, bot_scrim)
        draw = ImageDraw.Draw(fg)

        champagne = (232, 206, 162, 225)
        champagne_dim = (232, 206, 162, 115)
        draw.rectangle([28, 28, CARD_W - 28, CARD_H - 28], outline=(232, 206, 162, 76), width=1)

        f_kicker = _load_font(16)
        f_title = _load_serif_font(64)
        f_sub = _load_font(18)
        f_credit = _load_font(17)

        top_txt = f"SOLIS ATELIER   ·   {kind_label}"
        tw_top = draw.textbbox((0, 0), top_txt, font=f_kicker)[2]
        draw.text(((CARD_W - tw_top) // 2, 52), top_txt, fill=champagne, font=f_kicker)

        clean_title = _ellipsis_text(draw, title, f_title, CARD_W - 140)
        if clean_title:
            tw = draw.textbbox((0, 0), clean_title, font=f_title)[2]
            tx = (CARD_W - tw) // 2
            draw.text((tx, 1064), clean_title, fill=(0, 0, 0, 155), font=f_title)
            draw.text((tx, 1060), clean_title, fill=(252, 248, 240, 255), font=f_title)

        dy = 1150
        draw.line([(260, dy), (432, dy)], fill=champagne_dim, width=1)
        draw.polygon([(450, dy - 6), (456, dy), (450, dy + 6), (444, dy)], fill=champagne)
        draw.line([(468, dy), (640, dy)], fill=champagne_dim, width=1)

        if subtitle:
            sub_txt = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 160)
            sw = draw.textbbox((0, 0), sub_txt, font=f_sub)[2]
            draw.text(((CARD_W - sw) // 2, 1172), sub_txt, fill=champagne, font=f_sub)

        credits = []
        if author_name:
            credits.append(f"BY  {author_name}")
        if model_name:
            credits.append(f"MODEL  {model_name}")
        if credits:
            c_txt = "      ·      ".join(credits)
            cw = draw.textbbox((0, 0), c_txt, font=f_credit)[2]
            draw.text(((CARD_W - cw) // 2, 1240), c_txt, fill=(244, 236, 224, 215), font=f_credit)
        return bg, fg, (0.97 if is_portrait else 0.86), -72

    # =========================================================================
    # 风格 3 (style_3): 浮金青瓷东方雅集画卷 — 鎏金星盘圆窗 + 云纹金线 + 丝绢竖牌朱印
    # =========================================================================
    if style_key == "style_3":
        # Sumptuous warm antique silk-ivory flowing into misty celadon-accent horizon
        bg = Image.new("RGBA", (CARD_W, CARD_H), (246, 241, 231, 255))
        bdraw = ImageDraw.Draw(bg)
        bot_silk = tuple(int(c * 0.24 + 226 * 0.76) for c in accent_rgb)
        for y in range(0, CARD_H, 4):
            t = y / max(1, CARD_H - 1)
            rc = int(248 * (1 - t) + bot_silk[0] * t)
            gc = int(244 * (1 - t) + bot_silk[1] * t)
            bc = int(234 * (1 - t) + bot_silk[2] * t)
            bdraw.rectangle([0, y, CARD_W, y + 4], fill=(rc, gc, bc, 255))
        # Fine horizontal silk-loom shimmer lines
        for y in range(0, CARD_H, 8):
            bdraw.line([(0, y), (CARD_W, y)], fill=(255, 252, 246, 36), width=1)

        # Luminous multi-tone celestial mist & gold-leaf bokeh behind the lunar halo
        aura = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        ad = ImageDraw.Draw(aura)
        ad.ellipse([60, 140, CARD_W - 60, 1020], fill=(*accent_rgb, 78))
        ad.ellipse([190, 260, CARD_W - 190, 880], fill=(255, 248, 224, 175))
        ad.ellipse([-140, 880, 420, 1380], fill=(214, 182, 124, 72))
        aura = aura.filter(ImageFilter.GaussianBlur(72))
        bg = Image.alpha_composite(bg, aura)

        # Celestial Astrolabe Moon-Window (triple gilded rings + 12 compass ticks + sweeping cloud arcs)
        mcx, mcy, mr = 468, 566, 344
        halo = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo)
        gold_rich = (176, 136, 74, 232)
        gold_soft = (188, 152, 92, 128)
        gold_faint = (188, 152, 92, 68)
        moon_tint = tuple(int(c * 0.20 + 252 * 0.80) for c in accent_rgb)
        hd.ellipse([mcx - mr, mcy - mr, mcx + mr, mcy + mr], fill=(*moon_tint, 198))
        hd.ellipse([mcx - mr, mcy - mr, mcx + mr, mcy + mr], outline=gold_rich, width=3)
        hd.ellipse([mcx - mr - 16, mcy - mr - 16, mcx + mr + 16, mcy + mr + 16], outline=gold_soft, width=1)
        hd.ellipse([mcx - mr + 14, mcy - mr + 14, mcx + mr - 14, mcy + mr - 14], outline=(255, 252, 246, 210), width=2)
        hd.ellipse([mcx - mr + 46, mcy - mr + 46, mcx + mr - 46, mcy + mr - 46], outline=gold_faint, width=1)

        # 12 radial celestial compass ticks & tiny gold stars around outer orbit
        for i in range(12):
            ang = math.radians(i * 30)
            x_in = mcx + int((mr + 4) * math.cos(ang))
            y_in = mcy + int((mr + 4) * math.sin(ang))
            x_out = mcx + int((mr + 22) * math.cos(ang))
            y_out = mcy + int((mr + 22) * math.sin(ang))
            hd.line([(x_in, y_in), (x_out, y_out)], fill=gold_rich, width=2 if i % 3 == 0 else 1)
            if i % 3 == 0:
                sx = mcx + int((mr + 32) * math.cos(ang))
                sy = mcy + int((mr + 32) * math.sin(ang))
                _draw_four_point_star(hd, sx, sy, 8, 2, gold_rich)

        # Sweeping golden silk cloud-arcs crossing diagonally behind character
        hd.arc([-220, 420, 740, 1180], start=210, end=355, fill=gold_soft, width=2)
        hd.arc([-200, 444, 760, 1204], start=215, end=350, fill=gold_faint, width=1)
        hd.arc([240, 40, 1180, 760], start=85, end=205, fill=gold_soft, width=2)
        bg = Image.alpha_composite(bg, halo)

        # Foreground: frosted silk lower mist + gilded fretwork corners + vertical silk cartouche & cinnabar chop
        fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        bot_mist = _draw_vertical_scrim(CARD_W, CARD_H, (246, 241, 231), top_alpha=0, bottom_alpha=242, start_ratio=0.68)
        fg = Image.alpha_composite(fg, bot_mist)
        draw = ImageDraw.Draw(fg)

        # Double gilded gallery border + traditional mitered fretwork (回纹) corner ornaments
        draw.rectangle([24, 24, CARD_W - 24, CARD_H - 24], outline=gold_rich, width=2)
        draw.rectangle([34, 34, CARD_W - 34, CARD_H - 34], outline=gold_soft, width=1)
        for sx, sy, dx, dy in (
            (34, 34, 1, 1),
            (CARD_W - 34, 34, -1, 1),
            (34, CARD_H - 34, 1, -1),
            (CARD_W - 34, CARD_H - 34, -1, -1),
        ):
            draw.line([(sx, sy + dy * 38), (sx + dx * 18, sy + dy * 38), (sx + dx * 18, sy + dy * 18), (sx + dx * 38, sy + dy * 18), (sx + dx * 38, sy)], fill=gold_rich, width=2)
            rx0, rx1 = sorted((sx + dx * 4, sx + dx * 11))
            ry0, ry1 = sorted((sy + dy * 4, sy + dy * 11))
            draw.rectangle([rx0, ry0, rx1, ry1], fill=gold_soft)

        # Top-left translucent silk calligraphy cartouche with vertical Song-serif title & carved vermilion seal
        v_chars = [ch for ch in str(title or "").strip() if not ch.isspace()][:8]
        cart_h = max(210, len(v_chars) * 60 + 110)
        cx1, cy1, cx2, cy2 = 56, 66, 142, min(920, 66 + cart_h)
        draw.rounded_rectangle([cx1, cy1, cx2, cy2], radius=8, fill=(252, 249, 242, 218), outline=gold_rich, width=2)
        draw.rounded_rectangle([cx1 + 5, cy1 + 5, cx2 - 5, cy2 - 5], radius=5, outline=gold_faint, width=1)

        f_vtitle = _load_serif_font(48)
        vy = cy1 + 22
        for ch in v_chars:
            bbox = draw.textbbox((0, 0), ch, font=f_vtitle)
            cw = bbox[2] - bbox[0]
            draw.text((cx1 + (cx2 - cx1 - cw) // 2, vy), ch, fill=(36, 28, 22, 255), font=f_vtitle)
            vy += 58

        # Carved vermilion cinnabar square chop seal + delicate gold tassel line
        seal_s = 42
        seal_x = cx1 + (cx2 - cx1 - seal_s) // 2
        seal_y = min(cy2 - seal_s - 18, vy + 10)
        cinnabar = (182, 48, 40, 245)
        draw.rounded_rectangle([seal_x, seal_y, seal_x + seal_s, seal_y + seal_s], radius=4, fill=(182, 48, 40, 232))
        draw.rectangle([seal_x + 4, seal_y + 4, seal_x + seal_s - 4, seal_y + seal_s - 4], outline=(252, 246, 238, 175), width=1)
        seal_ch = v_chars[0] if v_chars else "雅"
        f_seal = _load_serif_font(22)
        sb = draw.textbbox((0, 0), seal_ch, font=f_seal)
        draw.text((seal_x + (seal_s - (sb[2] - sb[0])) // 2, seal_y + (seal_s - (sb[3] - sb[1])) // 2 - 2), seal_ch, fill=(252, 248, 242, 255), font=f_seal)
        # Hanging gold tassel below cartouche
        draw.line([(cx1 + (cx2 - cx1) // 2, cy2), (cx1 + (cx2 - cx1) // 2, cy2 + 46)], fill=gold_rich, width=2)
        _draw_four_point_star(draw, cx1 + (cx2 - cx1) // 2, cy2 + 52, 7, 2, cinnabar)

        # Top-right subtle archival stamp
        f_top = _load_font(15)
        top_r = f"SOLIS ATELIER  ·  {kind_label}"
        trw = draw.textbbox((0, 0), top_r, font=f_top)[2]
        draw.text((CARD_W - 58 - trw, 58), top_r, fill=(116, 94, 68, 215), font=f_top)

        # Bottom luxury colophon bar with lotus-diamond divider
        div_y = 1208
        draw.line([(64, div_y), (CARD_W // 2 - 24, div_y)], fill=gold_soft, width=1)
        draw.line([(CARD_W // 2 + 24, div_y), (CARD_W - 64, div_y)], fill=gold_soft, width=1)
        _draw_four_point_star(draw, CARD_W // 2, div_y, 10, 3, gold_rich)

        f_sub = _load_font(17)
        f_meta = _load_serif_font(20)
        sub_txt = _ellipsis_text(draw, subtitle.upper(), f_sub, 420)
        if sub_txt:
            draw.text((64, 1236), sub_txt, fill=(128, 98, 62, 235), font=f_sub)

        credits = []
        if author_name:
            credits.append(f"制 · {author_name}")
        if model_name:
            credits.append(f"演绎 · {model_name}")
        if credits:
            c_txt = "    |    ".join(credits)
            cw = draw.textbbox((0, 0), c_txt, font=f_meta)[2]
            draw.text((CARD_W - 64 - cw, 1234), c_txt, fill=(48, 38, 30, 240), font=f_meta)
        return bg, fg, (0.96 if is_portrait else 0.84), -46

    # =========================================================================
    # 风格 4 (style_4): 巴洛克暗夜玫瑰花窗高定卡 — 哥特尖拱 + 十六芒星玫瑰花窗 + 鎏金雕花
    # =========================================================================
    if style_key == "style_4":
        # Deep royal velvet-espresso & burgundy-plum gradient backdrop
        bg = Image.new("RGBA", (CARD_W, CARD_H), (20, 14, 22, 255))
        bdraw = ImageDraw.Draw(bg)
        velvet_top = tuple(int(c * 0.16 + 22 * 0.84) for c in accent_rgb)
        velvet_mid = tuple(int(c * 0.24 + 30 * 0.76) for c in accent_rgb)
        for y in range(0, CARD_H, 4):
            t = y / max(1, CARD_H - 1)
            k = math.sin(t * math.pi)
            rc = int(velvet_top[0] * (1 - k) + velvet_mid[0] * k)
            gc = int(velvet_top[1] * (1 - k) + velvet_mid[1] * k)
            bc = int(velvet_top[2] * (1 - k) + velvet_mid[2] * k)
            bdraw.rectangle([0, y, CARD_W, y + 4], fill=(rc, gc, bc, 255))

        # Luminous stained-glass radiant glow behind the rose window
        glow = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        rcx, rcy = CARD_W // 2, 468
        gd.ellipse([rcx - 360, rcy - 360, rcx + 360, rcy + 360], fill=(*accent_rgb, 148))
        gd.ellipse([rcx - 210, rcy - 210, rcx + 210, rcy + 210], fill=(246, 214, 152, 138))
        glow = glow.filter(ImageFilter.GaussianBlur(78))
        bg = Image.alpha_composite(bg, glow)

        # Intricate 16-spoke Gothic Stained-Glass Rose-Window Mandala + Pointed Cathedral Arch
        rose = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rose)
        gold_bright = (238, 204, 142, 232)
        gold_mid = (214, 174, 112, 165)
        gold_dim = (214, 174, 112, 82)

        for rad, col, w_line in ((326, gold_mid, 3), (308, gold_dim, 1), (242, gold_mid, 2), (164, gold_dim, 1), (86, gold_mid, 2)):
            rd.ellipse([rcx - rad, rcy - rad, rcx + rad, rcy + rad], outline=col, width=w_line)
        # 16 radial rose-window spokes & stained-glass diamond petals
        for i in range(16):
            ang = math.radians(i * 22.5)
            x1 = rcx + int(86 * math.cos(ang))
            y1 = rcy + int(86 * math.sin(ang))
            x2 = rcx + int(326 * math.cos(ang))
            y2 = rcy + int(326 * math.sin(ang))
            rd.line([(x1, y1), (x2, y2)], fill=gold_dim if i % 2 else gold_mid, width=1 if i % 2 else 2)
            # Outer gothic trefoil petal circles
            px = rcx + int(275 * math.cos(ang))
            py = rcy + int(275 * math.sin(ang))
            rd.ellipse([px - 28, py - 28, px + 28, py + 28], outline=gold_dim, width=1)
            if i % 2 == 0:
                sx = rcx + int(204 * math.cos(ang))
                sy = rcy + int(204 * math.sin(ang))
                _draw_four_point_star(rd, sx, sy, 10, 3, gold_bright)

        # Tall gilded gothic arch pillars framing the rose window
        ax1, ay1, ax2, ay2 = 62, 114, CARD_W - 62, 1146
        arch_w = ax2 - ax1
        arch_cy = ay1 + arch_w // 2
        rd.arc([ax1, ay1, ax2, ay1 + arch_w], start=180, end=360, fill=gold_bright, width=3)
        rd.arc([ax1 + 12, ay1 + 12, ax2 - 12, ay1 + arch_w - 12], start=180, end=360, fill=gold_dim, width=1)
        rd.line([(ax1, arch_cy), (ax1, ay2)], fill=gold_mid, width=2)
        rd.line([(ax2, arch_cy), (ax2, ay2)], fill=gold_mid, width=2)
        rd.line([(ax1 + 12, arch_cy), (ax1 + 12, ay2)], fill=gold_dim, width=1)
        rd.line([(ax2 - 12, arch_cy), (ax2 - 12, ay2)], fill=gold_dim, width=1)

        # Floating champagne gold-dust stars
        for sx, sy, sr in ((132, 232, 11), (768, 248, 12), (112, 540, 8), (786, 510, 9), (156, 780, 7), (748, 760, 8)):
            _draw_four_point_star(rd, sx, sy, sr, max(2, sr // 4), gold_bright)
        bg = Image.alpha_composite(bg, rose)

        # Foreground: plush velvet bottom scrim + baroque filigree frame + jewel-box title lockup
        fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        bot_scrim = _draw_vertical_scrim(CARD_W, CARD_H, (16, 11, 18), top_alpha=0, bottom_alpha=248, start_ratio=0.56)
        fg = Image.alpha_composite(fg, bot_scrim)
        draw = ImageDraw.Draw(fg)

        # Outer gilded filigree border & 4-corner star crests
        draw.rectangle([22, 22, CARD_W - 22, CARD_H - 22], outline=gold_mid, width=2)
        draw.rectangle([32, 32, CARD_W - 32, CARD_H - 32], outline=gold_dim, width=1)
        for cx, cy in ((46, 46), (CARD_W - 46, 46), (46, CARD_H - 46), (CARD_W - 46, CARD_H - 46)):
            _draw_four_point_star(draw, cx, cy, 12, 3, gold_bright)

        # Crown crest at top center
        f_top = _load_font(15)
        crown_txt = f"SOLIS  ATELIER   ·   {kind_label}"
        ctw = draw.textbbox((0, 0), crown_txt, font=f_top)[2]
        draw.text(((CARD_W - ctw) // 2, 48), crown_txt, fill=gold_bright, font=f_top)
        _draw_four_point_star(draw, CARD_W // 2, 92, 15, 4, gold_bright)
        draw.line([(230, 92), (CARD_W // 2 - 26, 92)], fill=gold_dim, width=1)
        draw.line([(CARD_W // 2 + 26, 92), (CARD_W - 230, 92)], fill=gold_dim, width=1)

        # Sculpted Baroque title lockup framed by symmetrical filigree brackets
        _draw_ornate_bracket_pair(draw, 74, CARD_W - 74, 1054, gold_bright, is_top=True, center_gap=0)

        f_title = _load_serif_font(58)
        f_sub = _load_font(18)
        f_credit = _load_font(16)
        clean_title = _ellipsis_text(draw, title, f_title, CARD_W - 170)
        if clean_title:
            tw = draw.textbbox((0, 0), clean_title, font=f_title)[2]
            tx = (CARD_W - tw) // 2
            draw.text((tx, 1088), clean_title, fill=(0, 0, 0, 175), font=f_title)
            draw.text((tx, 1084), clean_title, fill=(252, 246, 232, 255), font=f_title)

        if subtitle:
            sub_txt = _ellipsis_text(draw, subtitle.upper(), f_sub, CARD_W - 180)
            sw = draw.textbbox((0, 0), sub_txt, font=f_sub)[2]
            draw.text(((CARD_W - sw) // 2, 1172), sub_txt, fill=gold_bright, font=f_sub)

        _draw_ornate_bracket_pair(draw, 74, CARD_W - 74, 1222, gold_mid, is_top=False, center_gap=0)

        credits = []
        if author_name:
            credits.append(f"BY  {author_name}")
        if model_name:
            credits.append(f"MODEL  {model_name}")
        if credits:
            c_txt = _ellipsis_text(draw, "     ·     ".join(credits), f_credit, CARD_W - 160)
            cw = draw.textbbox((0, 0), c_txt, font=f_credit)[2]
            draw.text(((CARD_W - cw) // 2, 1248), c_txt, fill=(236, 224, 204, 220), font=f_credit)
        return bg, fg, (0.97 if is_portrait else 0.85), -58

    # =========================================================================
    # 风格 5 (style_5): 暗夜聚光大字海报 — 网点光晕 + 巨幅英文衬线 + 对称雕花括号
    # =========================================================================
    if style_key == "style_5":
        bg = Image.new("RGBA", (CARD_W, CARD_H), (16, 13, 24, 255))
        glow = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        spot_rgb = tuple(int(c * 0.52 + 232 * 0.48) for c in accent_rgb)
        gd.ellipse([40, 120, CARD_W - 40, 1020], fill=(*spot_rgb, 185))
        gd.ellipse([160, 220, CARD_W - 160, 880], fill=(244, 238, 252, 165))
        glow = glow.filter(ImageFilter.GaussianBlur(82))
        bg = Image.alpha_composite(bg, glow)

        dots = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(dots)
        for y in range(60, 1060, 22):
            offset = 11 if ((y // 22) % 2) else 0
            for x in range(offset, CARD_W, 22):
                dd.ellipse([x - 2, y - 2, x + 2, y + 2], fill=(20, 14, 30, 34))
        dd.polygon([(0, 620), (CARD_W, 470), (CARD_W, 492), (0, 646)], fill=(*accent_rgb, 145))
        bg = Image.alpha_composite(bg, dots)

        en_hero = (subtitle or "ATELIER").strip().upper()
        wm_layer = Image.new("RGBA", (CARD_W, 380), (0, 0, 0, 0))
        wmd = ImageDraw.Draw(wm_layer)
        wm_word = (en_hero.split()[0] if en_hero.split() else "ATELIER")[:10]
        wmd.text((36, 48), wm_word, fill=(*accent_rgb, 88), font=_load_serif_font(200))
        wm_rot = wm_layer.rotate(11, expand=True, resample=Image.Resampling.BICUBIC)
        bg.alpha_composite(wm_rot, (-40, 360))

        sparks = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        sd = ImageDraw.Draw(sparks)
        for sx, sy, sr, sa in (
            (140, 240, 16, 130),
            (760, 290, 18, 125),
            (190, 440, 10, 110),
            (730, 520, 12, 140),
            (120, 740, 14, 95),
            (780, 680, 11, 115),
        ):
            sd.ellipse([sx - sr, sy - sr // 2, sx + sr, sy + sr // 2], fill=(*accent_rgb, sa))
        bg = Image.alpha_composite(bg, sparks)

        fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
        bot_scrim = _draw_vertical_scrim(CARD_W, CARD_H, (12, 10, 20), top_alpha=0, bottom_alpha=252, start_ratio=0.52)
        fg = Image.alpha_composite(fg, bot_scrim)
        draw = ImageDraw.Draw(fg)

        for x in range(36, CARD_W, 44):
            draw.line([(x, 1030), (x, CARD_H - 18)], fill=(255, 255, 255, 16), width=1)

        f_badge = _load_bold_font(16)
        draw.text((48, 44), f"SOLIS  //  {kind_label}", fill=(244, 238, 248, 220), font=f_badge)
        draw.line([(48, 72), (176, 72)], fill=(*accent_rgb, 210), width=2)

        f_zh = _load_bold_font(34)
        clean_zh = _ellipsis_text(draw, title, f_zh, CARD_W - 320)
        zh_w = draw.textbbox((0, 0), clean_zh, font=f_zh)[2] if clean_zh else 0
        _draw_ornate_bracket_pair(draw, 54, CARD_W - 54, 1074, (232, 228, 238, 225), is_top=True, center_gap=zh_w + 56)
        if clean_zh:
            draw.text(((CARD_W - zh_w) // 2, 1052), clean_zh, fill=(248, 246, 252, 255), font=f_zh)

        en_size = 96
        f_en = _load_serif_font(en_size)
        while en_size > 46 and draw.textbbox((0, 0), en_hero, font=f_en)[2] > CARD_W - 148:
            en_size -= 6
            f_en = _load_serif_font(en_size)
        clean_en = _ellipsis_text(draw, en_hero, f_en, CARD_W - 140)
        if clean_en:
            en_box = draw.textbbox((0, 0), clean_en, font=f_en)
            ew = en_box[2] - en_box[0]
            eh = en_box[3] - en_box[1]
            ey = 1106 + max(0, (108 - eh) // 2)
            draw.text(((CARD_W - ew) // 2, ey), clean_en, fill=(246, 244, 248, 255), font=f_en)

        _draw_ornate_bracket_pair(draw, 54, CARD_W - 54, 1244, (232, 228, 238, 210), is_top=False, center_gap=0)

        credits = []
        if author_name:
            credits.append(f"BY {author_name}")
        if model_name:
            credits.append(f"MODEL {model_name}")
        footer_raw = "   ·   ".join(credits) if credits else "SOLIS  ATELIER  COLLECTION"
        f_foot = _load_font(17)
        foot_txt = _ellipsis_text(draw, footer_raw.upper(), f_foot, CARD_W - 140)
        if foot_txt:
            fw = draw.textbbox((0, 0), foot_txt, font=f_foot)[2]
            draw.text(((CARD_W - fw) // 2, 1268), foot_txt, fill=(220, 214, 228, 215), font=f_foot)

        return bg, fg, (0.98 if is_portrait else 0.86), -64

    # =========================================================================
    # 风格 6 (style_6): 先锋工业机能图鉴 — 冷灰斜纹网格 + 单点楔形撞色 + 印刷级微标标尺
    # =========================================================================
    bg = Image.new("RGBA", (CARD_W, CARD_H), (223, 222, 217, 255))
    bdraw = ImageDraw.Draw(bg)
    for y in range(0, CARD_H, 4):
        t = y / max(1, CARD_H - 1)
        c_val = int(234 - t * 22)
        bdraw.rectangle([0, y, CARD_W, y + 4], fill=(c_val, c_val - 1, c_val - 4, 255))
    # Crisp 45-degree architectural drafting diagonals
    for d in range(-CARD_H, CARD_W, 20):
        bdraw.line([(d, 0), (d + CARD_H, CARD_H)], fill=(24, 27, 32, 14), width=1)

    # Sharp top-left high-chroma diagonal accent wedge
    bdraw.polygon([(0, 0), (264, 0), (0, 118)], fill=(*accent_rgb, 245))

    # Mid-stage architectural white display band with heavy charcoal left pillar
    bdraw.rectangle([38, 260, CARD_W - 38, 920], fill=(255, 255, 255, 198), outline=(255, 255, 255, 255), width=3)
    bdraw.rectangle([38, 260, 48, 920], fill=(22, 25, 30, 255))

    # Bleeding oversized industrial sans typography behind hero
    en_tokens = [w for w in str(subtitle or "ATELIER COLLECTION").strip().upper().split() if w]
    w1 = (en_tokens[0] if en_tokens else "ATELIER")[:9]
    w2 = (" ".join(en_tokens[1:]) if len(en_tokens) > 1 else "EDITION")[:12]
    bdraw.text((28, 300), w1, fill=(24, 27, 32, 216), font=_load_bold_font(196))
    bdraw.text((54, 524), w2, fill=(24, 27, 32, 74), font=_load_bold_font(124))

    # Right-edge vertical precision ruler ticks
    for ry in range(180, 960, 18):
        tl = 18 if (ry - 180) % 90 == 0 else 8
        bdraw.line([(CARD_W - 22 - tl, ry), (CARD_W - 22, ry)], fill=(24, 27, 32, 110), width=1)

    fg = Image.new("RGBA", (CARD_W, CARD_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(fg)
    ink = (20, 23, 28, 255)
    ink_dim = (20, 23, 28, 128)
    _draw_print_crop_marks(draw, CARD_W, CARD_H, ink_dim, margin=22, arm=16)

    # Top-right monochrome technical index block
    f_micro = _load_bold_font(15)
    f_tiny = _load_font(13)
    tag_txt = f"SOLIS // {kind_label} 06"
    tw_tag = draw.textbbox((0, 0), tag_txt, font=f_micro)[2]
    draw.rectangle([CARD_W - 44 - tw_tag - 26, 42, CARD_W - 44, 76], fill=ink)
    draw.text((CARD_W - 44 - tw_tag - 13, 50), tag_txt, fill=(250, 249, 245, 255), font=f_micro)
    draw.text((CARD_W - 210, 88), "MONOGRAPH // PRINT", fill=ink_dim, font=f_tiny)

    # Bottom-left Swiss hard-shadow architectural title plaque
    px1, py1, px2, py2 = 44, 1076, 650, 1292
    draw.rectangle([px1 + 9, py1 + 9, px2 + 9, py2 + 9], fill=(*accent_rgb, 245))
    draw.rectangle([px1, py1, px2, py2], fill=(255, 255, 255, 252), outline=ink, width=2)
    draw.rectangle([px1, py1, px1 + 10, py2], fill=ink)

    f_title = _load_bold_font(52)
    f_sub = _load_font(16)
    clean_title = _ellipsis_text(draw, title, f_title, (px2 - px1) - 62)
    if clean_title:
        draw.text((px1 + 30, py1 + 22), clean_title, fill=ink, font=f_title)
    sub_line = _ellipsis_text(draw, subtitle.upper(), f_sub, (px2 - px1) - 62)
    if sub_line:
        draw.text((px1 + 32, py1 + 102), sub_line, fill=(92, 90, 86, 255), font=f_sub)

    draw.line([(px1 + 30, py1 + 144), (px2 - 28, py1 + 144)], fill=(20, 23, 28, 38), width=1)
    credits = []
    if author_name:
        credits.append(f"BY {author_name}")
    if model_name:
        credits.append(f"MODEL {model_name}")
    c_line = "  //  ".join(credits) if credits else "SOLIS ATELIER ARCHIVE"
    draw.text((px1 + 32, py1 + 162), _ellipsis_text(draw, c_line.upper(), f_micro, (px2 - px1) - 62), fill=ink, font=f_micro)

    # Bottom-right print registration barcode + color calibration strip
    sw_list = [s for s in swatches if str(s).startswith("#")][:4] or ["#1D2024", "#9A7B56", "#DCD8CE"]
    for i, hx in enumerate(sw_list):
        sx = 684 + i * 44
        rgb = _parse_hex_rgb(hx)
        draw.rectangle([sx, 1136, sx + 32, 1168], fill=(*rgb, 255), outline=ink, width=1)
    _draw_micro_barcode(draw, 684, 1190, 46, ink)
    draw.text((684, 1246), "REF. 06-A // 900x1350", fill=ink_dim, font=f_tiny)
    return bg, fg, (0.96 if is_portrait else 0.84), -52


def _draw_card_canvas(
    *,
    style: str,
    kind_label: str,
    title: str,
    subtitle: str,
    swatches: list[str],
    hero_bytes: bytes,
    is_portrait: bool,
    author_name: str,
    model_name: str,
    crop_zoom: float = 1.0,
    crop_x: float = 0.0,
    crop_y: float = 0.0,
    feather_px: float = 0.0,
) -> Image.Image:
    bg, fg, hero_fill, y_bias_px = _build_card_layers(
        style=style,
        kind_label=kind_label,
        title=title,
        subtitle=subtitle,
        swatches=swatches,
        is_portrait=is_portrait,
        author_name=author_name,
        model_name=model_name,
    )
    hero = _compose_hero_layer(
        hero_bytes,
        CARD_W,
        CARD_H,
        (0, 0, 0, 0),
        hero_fill=hero_fill,
        y_bias_px=y_bias_px,
        trim_alpha=True,
        crop_zoom=crop_zoom,
        crop_x=crop_x,
        crop_y=crop_y,
        feather_px=feather_px,
    )
    out = Image.alpha_composite(bg, hero)
    return Image.alpha_composite(out, fg)


def _rgba_to_webp_url(img: Image.Image, max_w: int = 600, quality: int = 86) -> str:
    w, h = img.size
    out = img
    if w > max_w:
        nh = max(1, int(round(h * (max_w / w))))
        out = img.resize((max_w, nh), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="WEBP", quality=quality, method=4)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def render_card_preview_layers(
    *,
    kind: str,
    target_obj: dict[str, Any],
    media: MediaStore,
    style: str = "style_1",
    visual_mode: str = "tryon",
    title_override: str = "",
    subtitle_override: str = "",
    author_name: str = "",
    show_author: bool = True,
    model_name: str = "",
    show_model: bool = True,
    feather_px: float = 0.0,
    slot_defs: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return 1:1 WYSIWYG separated (bg_url, hero_url, fg_url, metrics) for 60fps local card framing."""
    is_outfit = kind == "outfit"
    clean_author = sanitize_author_name(author_name) if show_author else ""
    clean_model = sanitize_author_name(model_name) if (is_outfit and show_model) else ""

    if is_outfit:
        items = list(target_obj.get("items") or [])
        if not items:
            raise ValueError("该套装不包含任何散件，无法预览套装卡。")
        tryon_mid = str(target_obj.get("tryon_media_id") or "").strip()
        has_tryon = bool(tryon_mid and media.exists(tryon_mid))
        eff_visual = "tryon" if (visual_mode == "tryon" and has_tryon) else "collage"
        collage_mid = str(target_obj.get("collage_media_id") or "").strip()
        if eff_visual == "tryon":
            hero_bytes = media.read_bytes(tryon_mid)
        elif collage_mid and media.exists(collage_mid):
            hero_bytes = media.read_bytes(collage_mid)
        else:
            hero_bytes = render_outfit_collage_bytes(
                str(target_obj.get("name") or "套装"),
                items,
                media,
                slot_defs=slot_defs,
                slot_order=list(target_obj.get("slot_order") or []),
            )
        pm = dict(target_obj.get("poster_meta") or {})
        eff_title = str(title_override or pm.get("theme_zh") or target_obj.get("name") or "未命名穿搭").strip()
        eff_sub = str(subtitle_override or pm.get("theme_en") or f"{len(items)} PIECES COLLECTION").strip()
        swatches: list[str] = []
        if pm.get("accent_hex"):
            swatches.append(str(pm["accent_hex"]))
        for it in items:
            hx = str((it.get("garment") or {}).get("dominant_hex") or "").strip()
            if hx and hx not in swatches:
                swatches.append(hx)
        is_portrait = eff_visual == "tryon"
        kind_label = "LOOKBOOK"
    else:
        mid = str(target_obj.get("media_id") or "").strip()
        if not mid or not media.exists(mid):
            raise ValueError("未找到单品原图，无法预览装扮卡。")
        hero_bytes = media.read_bytes(mid)
        smap = slot_map_from_defs(slot_defs)
        slot_key = str(target_obj.get("slot") or "").strip().lower()
        slot_meta = smap.get(slot_key) or {"label_zh": slot_key, "label_en": slot_key.upper()}
        eff_title = str(title_override or target_obj.get("name") or "未命名单品").strip()
        eff_sub = str(subtitle_override or f"{slot_meta['label_en']}  ·  {slot_meta['label_zh']}").strip()
        dom_hex = str(target_obj.get("dominant_hex") or "").strip()
        swatches = [dom_hex] if dom_hex else []
        is_portrait = False
        kind_label = "GARMENT"

    bg, fg, hero_fill, y_bias_px = _build_card_layers(
        style=style,
        kind_label=kind_label,
        title=eff_title,
        subtitle=eff_sub,
        swatches=swatches,
        is_portrait=is_portrait,
        author_name=clean_author,
        model_name=clean_model,
    )
    with Image.open(io.BytesIO(hero_bytes)) as opened:
        trimmed = _trim_transparent_subject(ImageOps.exif_transpose(opened).convert("RGBA"))
    if feather_px > 0:
        trimmed = _apply_edge_feather(trimmed, feather_px)
    _, base_w, base_h = _compute_hero_base_metrics(trimmed, CARD_W, CARD_H, hero_fill=hero_fill, trim_alpha=True)
    return {
        "bg_url": _rgba_to_webp_url(bg, max_w=600, quality=88),
        "fg_url": _rgba_to_webp_url(fg, max_w=600, quality=92),
        "hero_url": _rgba_to_webp_url(trimmed, max_w=900, quality=90),
        "metrics": {
            "base_w_pct": round((base_w / CARD_W) * 100.0, 4),
            "base_h_pct": round((base_h / CARD_H) * 100.0, 4),
            "y_bias_pct": round((y_bias_px / CARD_H) * 100.0, 4),
        },
    }


def render_garment_card_bytes(
    garment: dict[str, Any],
    media: MediaStore,
    *,
    style: str = "style_1",
    title_override: str = "",
    subtitle_override: str = "",
    author_name: str = "",
    show_author: bool = True,
    crop_zoom: float = 1.0,
    crop_x: float = 0.0,
    crop_y: float = 0.0,
    feather_px: float = 0.0,
    slot_defs: Sequence[dict[str, Any]] | None = None,
) -> bytes:
    """Render a collectible PNG Garment Card with full embedded garment metadata & image."""
    mid = str(garment.get("media_id") or "").strip()
    if not mid or not media.exists(mid):
        raise ValueError("未找到单品原图，无法生成装扮卡。")
    raw_bytes = media.read_bytes(mid)
    norm_png, _ = normalize_image_bytes(raw_bytes)
    smap = slot_map_from_defs(slot_defs)
    slot_key = str(garment.get("slot") or "").strip().lower()
    slot_meta = smap.get(slot_key) or {"label_zh": slot_key, "label_en": slot_key.upper()}
    eff_title = str(title_override or garment.get("name") or "未命名单品").strip()
    eff_sub = str(subtitle_override or f"{slot_meta['label_en']}  ·  {slot_meta['label_zh']}").strip()
    clean_author = sanitize_author_name(author_name) if show_author else ""
    dom_hex = str(garment.get("dominant_hex") or "").strip()
    if not dom_hex:
        _, dom_hex = extract_dominant_color_family(norm_png)

    card_img = _draw_card_canvas(
        style=style,
        kind_label="GARMENT",
        title=eff_title,
        subtitle=eff_sub,
        swatches=[dom_hex] if dom_hex else [],
        hero_bytes=norm_png,
        is_portrait=False,
        author_name=clean_author,
        model_name="",
        crop_zoom=crop_zoom,
        crop_x=crop_x,
        crop_y=crop_y,
        feather_px=feather_px,
    )
    payload = {
        "format_version": CARD_FORMAT_VERSION,
        "card_type": "garment",
        "card_style": _STYLE_ALIASES.get(style, style or "style_1"),
        "author_name": clean_author,
        "model_name": "",
        "garment": {
            "name": eff_title,
            "slot": slot_key,
            "description": str(garment.get("description") or ""),
            "visual_prompt": str(garment.get("visual_prompt") or ""),
            "style_tags": list(garment.get("style_tags") or []),
            "seasons": list(garment.get("seasons") or []),
            "temp_min": float(garment.get("temp_min", -10.0)),
            "temp_max": float(garment.get("temp_max", 40.0)),
            "scene_type": str(garment.get("scene_type") or "universal"),
            "dominant_hex": dom_hex,
            "color_family": str(garment.get("color_family") or ""),
        },
        "image_b64": base64.b64encode(norm_png).decode("ascii"),
    }
    return _embed_payload_into_png(card_img, payload)


def render_outfit_card_bytes(
    outfit: dict[str, Any],
    media: MediaStore,
    *,
    style: str = "style_1",
    visual_mode: str = "tryon",
    title_override: str = "",
    subtitle_override: str = "",
    author_name: str = "",
    show_author: bool = True,
    model_name: str = "",
    show_model: bool = True,
    crop_zoom: float = 1.0,
    crop_x: float = 0.0,
    crop_y: float = 0.0,
    feather_px: float = 0.0,
    slot_defs: Sequence[dict[str, Any]] | None = None,
) -> bytes:
    """Render a collectible PNG Outfit Card embedding all piece images & metadata."""
    items = list(outfit.get("items") or [])
    if not items:
        raise ValueError("该套装不包含任何散件，无法生成套装卡。")
    tryon_mid = str(outfit.get("tryon_media_id") or "").strip()
    has_tryon = bool(tryon_mid and media.exists(tryon_mid))
    eff_visual = "tryon" if (visual_mode == "tryon" and has_tryon) else "collage"

    collage_mid = str(outfit.get("collage_media_id") or "").strip()
    collage_bytes = (
        media.read_bytes(collage_mid)
        if collage_mid and media.exists(collage_mid)
        else render_outfit_collage_bytes(
            str(outfit.get("name") or "套装"),
            items,
            media,
            slot_defs=slot_defs,
            slot_order=list(outfit.get("slot_order") or []),
        )
    )
    hero_bytes = media.read_bytes(tryon_mid) if eff_visual == "tryon" else collage_bytes

    pm = dict(outfit.get("poster_meta") or {})
    eff_title = str(title_override or pm.get("theme_zh") or outfit.get("name") or "未命名穿搭").strip()
    subtitle = str(subtitle_override or pm.get("theme_en") or f"{len(items)} PIECES COLLECTION").strip()
    swatches: list[str] = []
    if pm.get("accent_hex"):
        swatches.append(str(pm["accent_hex"]))
    embedded_items: list[dict[str, Any]] = []
    for it in items:
        g = dict(it.get("garment") or {})
        g_mid = str(g.get("media_id") or "").strip()
        if not g_mid or not media.exists(g_mid):
            continue
        norm_png, _ = normalize_image_bytes(media.read_bytes(g_mid))
        hx = str(g.get("dominant_hex") or "").strip()
        if not hx:
            _, hx = extract_dominant_color_family(norm_png)
        if hx and hx not in swatches:
            swatches.append(hx)
        embedded_items.append(
            {
                "slot": str(it.get("slot") or g.get("slot") or "").strip().lower(),
                "name": str(g.get("name") or "未命名单品"),
                "description": str(g.get("description") or ""),
                "visual_prompt": str(g.get("visual_prompt") or ""),
                "style_tags": list(g.get("style_tags") or []),
                "seasons": list(g.get("seasons") or []),
                "temp_min": float(g.get("temp_min", -10.0)),
                "temp_max": float(g.get("temp_max", 40.0)),
                "scene_type": str(g.get("scene_type") or "universal"),
                "dominant_hex": hx,
                "color_family": str(g.get("color_family") or ""),
                "image_b64": base64.b64encode(norm_png).decode("ascii"),
            }
        )
    if not embedded_items:
        raise ValueError("未能读取到套装中的有效散件图片。")

    clean_author = sanitize_author_name(author_name) if show_author else ""
    clean_model = sanitize_author_name(model_name) if show_model else ""
    card_img = _draw_card_canvas(
        style=style,
        kind_label="LOOKBOOK",
        title=eff_title,
        subtitle=subtitle,
        swatches=swatches,
        hero_bytes=hero_bytes,
        is_portrait=(eff_visual == "tryon"),
        author_name=clean_author,
        model_name=clean_model,
        crop_zoom=crop_zoom,
        crop_x=crop_x,
        crop_y=crop_y,
        feather_px=feather_px,
    )
    payload: dict[str, Any] = {
        "format_version": CARD_FORMAT_VERSION,
        "card_type": "outfit",
        "card_style": _STYLE_ALIASES.get(style, style or "style_1"),
        "author_name": clean_author,
        "model_name": clean_model,
        "outfit": {
            "name": eff_title,
            "description": str(outfit.get("description") or ""),
            "style_tags": list(outfit.get("style_tags") or []),
            "scene_type": str(outfit.get("scene_type") or "universal"),
            "seasons": list(outfit.get("seasons") or []),
            "temp_min": float(outfit.get("temp_min", -10.0)),
            "temp_max": float(outfit.get("temp_max", 40.0)),
            "slot_order": list(outfit.get("slot_order") or []),
            "poster_meta": {**pm, "theme_zh": eff_title, "theme_en": subtitle},
        },
        "items": embedded_items,
    }
    return _embed_payload_into_png(card_img, payload)


def inspect_card_bytes(png_bytes: bytes) -> dict[str, Any]:
    """Return a non-destructive preview summary of a collectible PNG card."""
    data = extract_card_payload(png_bytes)
    ctype = data["card_type"]
    author = sanitize_author_name(data.get("author_name"))
    model = sanitize_author_name(data.get("model_name"))
    if ctype == "garment":
        g = dict(data.get("garment") or {})
        raw_img = base64.b64decode(str(data.get("image_b64") or "").encode("ascii"))
        return {
            "card_type": "garment",
            "name": str(g.get("name") or "未命名单品"),
            "description": str(g.get("description") or ""),
            "scene_type": str(g.get("scene_type") or "universal"),
            "temp_min": float(g.get("temp_min", -10.0)),
            "temp_max": float(g.get("temp_max", 40.0)),
            "author_name": author,
            "model_name": "",
            "items": [
                {
                    "slot": str(g.get("slot") or ""),
                    "name": str(g.get("name") or "未命名单品"),
                    "description": str(g.get("description") or ""),
                    "thumb_url": _b64_png_thumb(raw_img, 240),
                }
            ],
        }
    o = dict(data.get("outfit") or {})
    preview_items: list[dict[str, Any]] = []
    for it in list(data.get("items") or []):
        try:
            raw_img = base64.b64decode(str(it.get("image_b64") or "").encode("ascii"))
            thumb = _b64_png_thumb(raw_img, 220)
        except Exception:
            thumb = ""
        preview_items.append(
            {
                "slot": str(it.get("slot") or ""),
                "name": str(it.get("name") or "未命名单品"),
                "description": str(it.get("description") or ""),
                "thumb_url": thumb,
            }
        )
    return {
        "card_type": "outfit",
        "name": str(o.get("name") or "未命名穿搭"),
        "description": str(o.get("description") or ""),
        "scene_type": str(o.get("scene_type") or "universal"),
        "temp_min": float(o.get("temp_min", -10.0)),
        "temp_max": float(o.get("temp_max", 40.0)),
        "author_name": author,
        "model_name": model,
        "items": preview_items,
    }


def import_card_bytes(
    png_bytes: bytes,
    storage: WardrobeStorage,
    media: MediaStore,
) -> dict[str, Any]:
    """Import a collectible PNG Garment or Outfit Card into storage & media."""
    data = extract_card_payload(png_bytes)
    ctype = data["card_type"]
    author = sanitize_author_name(data.get("author_name"))
    model = sanitize_author_name(data.get("model_name"))
    slot_defs = storage.get_slot_defs()
    smap = slot_map_from_defs(slot_defs)

    if ctype == "garment":
        g = dict(data.get("garment") or {})
        raw_img = base64.b64decode(str(data.get("image_b64") or "").encode("ascii"))
        norm_png, _ = normalize_image_bytes(raw_img)
        mid = media.save_bytes("garments", norm_png)
        fam, hx = extract_dominant_color_family(norm_png)
        slot_key = str(g.get("slot") or "").strip().lower()
        if slot_key not in smap:
            slot_key = next(iter(smap.keys()), "top")
        saved = storage.save_garment(
            {
                "name": str(g.get("name") or "导入单品"),
                "slot": slot_key,
                "media_id": mid,
                "description": str(g.get("description") or ""),
                "visual_prompt": str(g.get("visual_prompt") or ""),
                "style_tags": list(g.get("style_tags") or []),
                "seasons": list(g.get("seasons") or []),
                "temp_min": float(g.get("temp_min", -10.0)),
                "temp_max": float(g.get("temp_max", 40.0)),
                "scene_type": str(g.get("scene_type") or "universal"),
                "ownership_status": "owned",
                "source": "card_import",
                "color_family": fam or str(g.get("color_family") or ""),
                "dominant_hex": hx or str(g.get("dominant_hex") or ""),
                "author_name": author,
            }
        )
        return {
            "card_type": "garment",
            "garments": 1,
            "outfits": 0,
            "imported_garment_ids": [saved["id"]],
            "imported_outfit_id": "",
            "author_name": author,
            "model_name": "",
        }

    o = dict(data.get("outfit") or {})
    slots: dict[str, str] = {}
    imported_gids: list[str] = []
    for it in list(data.get("items") or []):
        slot_key = str(it.get("slot") or "").strip().lower()
        if slot_key not in smap or slot_key in slots:
            continue
        raw_img = base64.b64decode(str(it.get("image_b64") or "").encode("ascii"))
        norm_png, _ = normalize_image_bytes(raw_img)
        mid = media.save_bytes("garments", norm_png)
        fam, hx = extract_dominant_color_family(norm_png)
        saved_g = storage.save_garment(
            {
                "name": str(it.get("name") or "导入单品"),
                "slot": slot_key,
                "media_id": mid,
                "description": str(it.get("description") or ""),
                "visual_prompt": str(it.get("visual_prompt") or ""),
                "style_tags": list(it.get("style_tags") or []),
                "seasons": list(it.get("seasons") or []),
                "temp_min": float(it.get("temp_min", -10.0)),
                "temp_max": float(it.get("temp_max", 40.0)),
                "scene_type": str(it.get("scene_type") or "universal"),
                "ownership_status": "owned",
                "source": "card_import",
                "color_family": fam or str(it.get("color_family") or ""),
                "dominant_hex": hx or str(it.get("dominant_hex") or ""),
                "author_name": author,
            }
        )
        slots[slot_key] = saved_g["id"]
        imported_gids.append(saved_g["id"])

    if not slots:
        raise ValueError("套装卡中未包含可导入的有效散件。")
    ok, err = validate_outfit_slots(slots, slot_defs=slot_defs)
    if not ok:
        raise ValueError(err or "套装卡内的部位搭配不完整。")

    slot_order = [s for s in list(o.get("slot_order") or []) if s in slots]
    saved_o = storage.save_outfit(
        {
            "name": str(o.get("name") or "导入套装"),
            "description": str(o.get("description") or ""),
            "style_tags": list(o.get("style_tags") or []),
            "scene_type": str(o.get("scene_type") or "universal"),
            "seasons": list(o.get("seasons") or []),
            "temp_min": float(o.get("temp_min", -10.0)),
            "temp_max": float(o.get("temp_max", 40.0)),
            "ref_mode": "both",
            "slot_order": slot_order,
            "author_name": author,
        },
        slots,
    )
    if isinstance(o.get("poster_meta"), dict) and o["poster_meta"]:
        storage.update_outfit_media(saved_o["id"], poster_meta=o["poster_meta"])
    fp = compute_collage_fingerprint(saved_o["name"], saved_o["items"], slot_order=slot_order)
    png = render_outfit_collage_bytes(
        saved_o["name"], saved_o["items"], media, slot_defs=slot_defs, slot_order=slot_order
    )
    c_mid = media.save_bytes("collages", png)
    storage.update_outfit_media(saved_o["id"], collage_media_id=c_mid, collage_fingerprint=fp)
    return {
        "card_type": "outfit",
        "garments": len(imported_gids),
        "outfits": 1,
        "imported_garment_ids": imported_gids,
        "imported_outfit_id": saved_o["id"],
        "author_name": author,
        "model_name": model,
    }


def _register_builtin_styles() -> None:
    builtin_specs = (
        ("style_1", "风格 1", "撞色斜切杂志封面 / 暖白美术馆装裱"),
        ("style_2", "风格 2", "午夜剧场黑金全幅 / 黑金珠宝陈列"),
        ("style_3", "风格 3", "东方宣纸朱砂工笔 / 东方卷轴装裱"),
        ("style_4", "风格 4", "巴洛克玫瑰窗华丽典藏 / 欧式拱窗画框"),
        ("style_5", "风格 5", "暗夜聚光海报 / 暗调藏品邮票"),
        ("style_6", "风格 6", "瑞士工业图鉴 / 精密标本网格"),
    )
    for idx, (sid, label, desc) in enumerate(builtin_specs, 1):
        def _make_renderer(bound_id: str):
            def _render(ctx: CardRenderContext):
                return _build_builtin_card_layers(
                    style=bound_id,
                    kind_label=ctx.kind_label,
                    title=ctx.title,
                    subtitle=ctx.subtitle,
                    swatches=ctx.swatches,
                    is_portrait=ctx.is_portrait,
                    author_name=ctx.author_name,
                    model_name=ctx.model_name,
                )
            return _render

        register_card_style(
            sid,
            label,
            target="both",
            description=desc,
            author="Official",
            builtin=True,
            order=idx,
        )(_make_renderer(sid))


_register_builtin_styles()
