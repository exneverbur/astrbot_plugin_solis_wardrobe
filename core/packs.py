"""Wardrobe pack (.zip) import/export and built-in starter collection."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .collage import compute_collage_fingerprint, render_outfit_collage_bytes
from .constants import slot_map_from_defs, validate_outfit_slots
from .media import MediaStore, normalize_image_bytes
from .storage import WardrobeStorage

PACK_FORMAT_VERSION = 1
STARTER_ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets" / "starter"


def _render_starter_illustration(slot: str, primary_rgb: tuple[int, int, int], accent_rgb: tuple[int, int, int]) -> bytes:
    """Draw a clean editorial studio garment illustration for zero-config starter pack."""
    w, h = 512, 512
    img = Image.new("RGBA", (w, h), (247, 247, 248, 255))
    draw = ImageDraw.Draw(img)

    if slot == "top":
        # Cardigan / shirt silhouette
        poly = [(160, 120), (352, 120), (420, 210), (382, 240), (344, 185), (344, 395), (168, 395), (168, 185), (130, 240), (92, 210)]
        draw.polygon(poly, fill=primary_rgb + (255,), outline=accent_rgb + (255,))
        draw.arc([205, 102, 307, 160], start=0, end=180, fill=accent_rgb + (255,), width=4)
        for y in range(180, 360, 46):
            draw.ellipse([251, y, 261, y + 10], fill=accent_rgb + (255,))
    elif slot == "bottom":
        # Pleated skirt silhouette
        poly = [(178, 125), (334, 125), (392, 385), (120, 385)]
        draw.polygon(poly, fill=primary_rgb + (255,), outline=accent_rgb + (255,))
        draw.rectangle([176, 118, 336, 146], fill=accent_rgb + (255,))
        for x in range(160, 360, 28):
            draw.line([(256 + (x - 256) * 0.65, 146), (x, 384)], fill=accent_rgb + (180,), width=3)
    elif slot == "dress":
        # One-piece lounge/day dress
        poly = [(192, 102), (320, 102), (345, 215), (402, 405), (110, 405), (167, 215)]
        draw.polygon(poly, fill=primary_rgb + (255,), outline=accent_rgb + (255,))
        draw.rectangle([167, 206, 345, 224], fill=accent_rgb + (255,))
        draw.arc([212, 84, 300, 138], start=0, end=180, fill=accent_rgb + (255,), width=4)
    elif slot == "legwear":
        # Pair of crew socks
        for dx in (-68, 68):
            cx = 256 + dx
            sock = [(cx - 30, 120), (cx + 26, 120), (cx + 26, 325), (cx + 58, 355), (cx + 46, 382), (cx - 30, 356)]
            draw.polygon(sock, fill=primary_rgb + (255,), outline=accent_rgb + (255,))
            draw.rectangle([cx - 30, 138, cx + 26, 152], fill=accent_rgb + (255,))
    elif slot == "footwear":
        # Pair of Mary Jane / loafers
        for dx in (-76, 76):
            cx = 256 + dx
            draw.rounded_rectangle([cx - 48, 220, cx + 48, 340], radius=34, fill=primary_rgb + (255,), outline=accent_rgb + (255,), width=3)
            draw.rounded_rectangle([cx - 28, 238, cx + 28, 286], radius=18, fill=(247, 247, 248, 255))
            draw.rectangle([cx - 46, 272, cx + 46, 284], fill=accent_rgb + (255,))
    elif slot == "headwear":
        # Beret silhouette
        draw.ellipse([128, 175, 384, 335], fill=primary_rgb + (255,), outline=accent_rgb + (255,), width=4)
        draw.line([(256, 152), (256, 178)], fill=accent_rgb + (255,), width=6)
    else:
        draw.rounded_rectangle([140, 140, 372, 372], radius=36, fill=primary_rgb + (255,), outline=accent_rgb + (255,), width=4)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def install_starter_wardrobe(storage: WardrobeStorage, media: MediaStore) -> dict[str, Any]:
    """Install curated cute Japanese girly starter garments + 2 complete outfits (day & home)."""
    starter_garments = [
        {
            "key": "cardigan_sakura",
            "asset": "cardigan_sakura.png",
            "name": "奶油樱粉水手领针织开衫",
            "slot": "top",
            "description": "奶油白与浅樱粉撞色水手领针织开衫，缀以丝带蝴蝶结与温润珍珠扣，柔和甜美。",
            "visual_prompt": "Japanese girly cream and pastel sakura pink sailor-collar knit cardigan sweater with satin ribbon bow and pearl buttons",
            "style_tags": ["日系", "甜美", "学院"],
            "seasons": ["spring", "autumn"],
            "temp_min": 10.0,
            "temp_max": 20.0,
            "scene_type": "outdoor",
            "rgb": (250, 224, 228),
            "accent": (214, 152, 166),
        },
        {
            "key": "skirt_plaid",
            "asset": "skirt_plaid.png",
            "name": "浅灰樱粉格纹百褶短裙",
            "slot": "bottom",
            "description": "高腰浅烟灰交织樱粉细格纹毛呢百褶短裙，褶裥立体利落，呈清新日系少女学院气质。",
            "visual_prompt": "Japanese academy style high-waisted pleated mini skirt in light heather gray with delicate sakura pink plaid tartan lines",
            "style_tags": ["日系", "学院", "格纹"],
            "seasons": ["spring", "autumn", "summer"],
            "temp_min": 10.0,
            "temp_max": 26.0,
            "scene_type": "outdoor",
            "rgb": (175, 170, 178),
            "accent": (222, 156, 170),
        },
        {
            "key": "socks_lace",
            "asset": "socks_lace.png",
            "name": "奶白蕾丝花边中筒袜",
            "slot": "legwear",
            "description": "奶白色精梳纯棉罗纹中筒堆堆袜，袜口缀以波浪蕾丝花边与淡粉细丝带蝴蝶结。",
            "visual_prompt": "cute cream-white ribbed cotton crew socks with scalloped lace trim and tiny pastel pink ribbon bows",
            "style_tags": ["日系", "蕾丝", "少女"],
            "seasons": ["spring", "autumn", "winter"],
            "temp_min": 5.0,
            "temp_max": 26.0,
            "scene_type": "universal",
            "rgb": (250, 246, 240),
            "accent": (226, 182, 190),
        },
        {
            "key": "shoes_maryjane",
            "asset": "shoes_maryjane.png",
            "name": "焦糖漆皮双搭扣玛丽珍鞋",
            "slot": "footwear",
            "description": "圆头焦糖棕漆皮双细搭扣玛丽珍鞋，搭配心形鎏金鞋扣与微粗低跟，精致复古。",
            "visual_prompt": "glossy caramel brown patent leather double-strap Mary Jane shoes with round toes and gold heart buckles",
            "style_tags": ["日系", "复古", "学院"],
            "seasons": ["spring", "autumn", "summer"],
            "temp_min": 8.0,
            "temp_max": 30.0,
            "scene_type": "outdoor",
            "rgb": (132, 82, 56),
            "accent": (78, 46, 30),
        },
        {
            "key": "beret_apricot",
            "asset": "beret_apricot.png",
            "name": "奶杏丝带蝴蝶结贝雷帽",
            "slot": "headwear",
            "description": "柔软暖奶杏色细羊毛贝雷帽，侧畔点缀浅奶油丝缎蝴蝶结，廓形俏皮温柔。",
            "visual_prompt": "soft milk-apricot beige wool beret hat with cream satin ribbon bow",
            "style_tags": ["日系", "甜美", "帽子"],
            "seasons": ["autumn", "winter", "spring"],
            "temp_min": 0.0,
            "temp_max": 22.0,
            "scene_type": "outdoor",
            "rgb": (236, 214, 188),
            "accent": (176, 140, 108),
        },
        {
            "key": "bag_ribbon",
            "asset": "bag_ribbon.png",
            "name": "奶油菱格蝴蝶结手提包",
            "slot": "accessory",
            "description": "奶油白小菱格绗缝迷你手提包，配浅粉蝴蝶结与编织浅金链条肩带，轻巧可爱。",
            "visual_prompt": "creamy-white quilted mini handbag with structured pastel pink bow and woven gold chain strap",
            "style_tags": ["日系", "甜美", "包袋"],
            "seasons": ["spring", "summer", "autumn", "winter"],
            "temp_min": -10.0,
            "temp_max": 40.0,
            "scene_type": "outdoor",
            "rgb": (248, 244, 236),
            "accent": (232, 178, 188),
        },
        {
            "key": "dress_strawberry",
            "asset": "dress_strawberry.png",
            "name": "奶白草莓荷叶领居家裙",
            "slot": "dress",
            "description": "奶白色双层柔纱纯棉长袖居家连衣裙，印有精致小红草莓与花朵娃娃领荷叶边，亲肤透气。",
            "visual_prompt": "cute milk-white soft cotton long-sleeve home lounge dress patterned with tiny strawberries and ruffled Peter Pan collar",
            "style_tags": ["日系", "居家", "少女"],
            "seasons": ["spring", "autumn", "summer"],
            "temp_min": 16.0,
            "temp_max": 26.0,
            "scene_type": "home",
            "rgb": (250, 246, 242),
            "accent": (218, 118, 134),
        },
        {
            "key": "slippers_bunny",
            "asset": "slippers_bunny.png",
            "name": "奶白绒耳垂耳兔居家拖鞋",
            "slot": "footwear",
            "description": "软糯奶白色长毛绒室内居家拖鞋，点缀樱粉内耳软垂兔耳与绣花小鼻头，温暖蓬松。",
            "visual_prompt": "fluffy milk-white plush indoor bunny slippers with floppy pastel-pink-lined ears",
            "style_tags": ["居家", "毛绒", "可爱"],
            "seasons": ["spring", "autumn", "winter"],
            "temp_min": 0.0,
            "temp_max": 26.0,
            "scene_type": "home",
            "rgb": (248, 244, 238),
            "accent": (232, 184, 194),
        },
    ]

    key_to_garment: dict[str, dict[str, Any]] = {}
    existing_by_name = {g["name"]: g for g in storage.list_garments()}
    created_garments = 0
    for item in starter_garments:
        asset_file = STARTER_ASSETS_DIR / item["asset"]
        if asset_file.is_file():
            raw = asset_file.read_bytes()
        else:
            raw = _render_starter_illustration(item["slot"], item["rgb"], item["accent"])
        mid = media.save_bytes("garments", raw)

        existing = existing_by_name.get(item["name"])
        if existing is not None:
            if existing.get("source") == "system_default" and existing.get("media_id") != mid:
                updated = storage.save_garment({**existing, "media_id": mid})
                key_to_garment[item["key"]] = updated
            else:
                key_to_garment[item["key"]] = existing
            continue
        saved = storage.save_garment(
            {
                "name": item["name"],
                "slot": item["slot"],
                "media_id": mid,
                "description": item["description"],
                "visual_prompt": item["visual_prompt"],
                "style_tags": item["style_tags"],
                "seasons": item["seasons"],
                "temp_min": item["temp_min"],
                "temp_max": item["temp_max"],
                "scene_type": item["scene_type"],
                "ownership_status": "owned",
                "source": "system_default",
            }
        )
        key_to_garment[item["key"]] = saved
        created_garments += 1

    slot_defs = storage.get_slot_defs()
    starter_outfits = [
        {
            "name": "初樱学院甜美套装",
            "description": "奶油樱粉水手领针织开衫搭配浅灰樱粉格纹百褶短裙、奶白蕾丝中筒袜与焦糖玛丽珍鞋，佐以奶杏贝雷帽及菱格蝴蝶结手提包，呈甜美日系少女外出风尚。",
            "style_tags": ["日系", "甜美", "学院"],
            "scene_type": "outdoor",
            "seasons": ["spring", "autumn"],
            "temp_min": 10.0,
            "temp_max": 20.0,
            "slot_order": ["headwear", "top", "accessory", "bottom", "legwear", "footwear"],
            "slots": {
                "top": key_to_garment["cardigan_sakura"]["id"],
                "bottom": key_to_garment["skirt_plaid"]["id"],
                "legwear": key_to_garment["socks_lace"]["id"],
                "footwear": key_to_garment["shoes_maryjane"]["id"],
                "headwear": key_to_garment["beret_apricot"]["id"],
                "accessory": key_to_garment["bag_ribbon"]["id"],
            },
        },
        {
            "name": "云朵草莓居家裙装",
            "description": "奶白草莓印花荷叶边居家裙搭配奶白蕾丝中筒袜与垂耳兔毛绒拖鞋，轻柔蓬松，适于室内休憩与日常起居。",
            "style_tags": ["日系", "居家", "少女"],
            "scene_type": "home",
            "seasons": ["spring", "autumn", "summer"],
            "temp_min": 16.0,
            "temp_max": 26.0,
            "slot_order": ["dress", "legwear", "footwear"],
            "slots": {
                "dress": key_to_garment["dress_strawberry"]["id"],
                "legwear": key_to_garment["socks_lace"]["id"],
                "footwear": key_to_garment["slippers_bunny"]["id"],
            },
        },
    ]

    existing_outfits = {o["name"]: o for o in storage.list_outfits()}
    created_outfits = 0
    first_outfit_id = ""
    for out_spec in starter_outfits:
        if out_spec["name"] in existing_outfits:
            if not first_outfit_id:
                first_outfit_id = existing_outfits[out_spec["name"]]["id"]
            continue
        ok, _ = validate_outfit_slots(out_spec["slots"], slot_defs=slot_defs)
        if not ok:
            continue
        saved_out = storage.save_outfit(out_spec, out_spec["slots"])
        slot_order = list(out_spec.get("slot_order") or [])
        fp = compute_collage_fingerprint(saved_out["name"], saved_out["items"], slot_order=slot_order)
        png = render_outfit_collage_bytes(
            saved_out["name"],
            saved_out["items"],
            media,
            slot_defs=slot_defs,
            slot_order=slot_order,
        )
        cid = media.save_bytes("collages", png)
        saved_out = storage.update_outfit_media(
            saved_out["id"], collage_media_id=cid, collage_fingerprint=fp
        ) or saved_out
        if not first_outfit_id:
            first_outfit_id = saved_out["id"]
        created_outfits += 1

    if first_outfit_id and storage.get_active_outfit("default") is None:
        storage.set_active_outfit("default", first_outfit_id)

    return {
        "created_garments": created_garments,
        "created_outfits": created_outfits,
    }


def export_wardrobe_pack_bytes(
    storage: WardrobeStorage,
    media: MediaStore,
    *,
    garment_ids: list[str] | None = None,
    outfit_ids: list[str] | None = None,
) -> bytes:
    """Package selected garments and outfits with media assets into a portable .zip archive."""
    selected_outfits: list[dict[str, Any]] = []
    if outfit_ids:
        for oid in outfit_ids:
            out = storage.get_outfit(oid)
            if out is not None:
                selected_outfits.append(out)
    else:
        selected_outfits = storage.list_outfits() if not garment_ids else []

    garment_map: dict[str, dict[str, Any]] = {}
    if garment_ids:
        for gid in garment_ids:
            g = storage.get_garment(gid)
            if g is not None:
                garment_map[g["id"]] = g
    else:
        for g in storage.list_garments():
            garment_map[g["id"]] = g

    for out in selected_outfits:
        for item in out.get("items") or []:
            g = item.get("garment") or {}
            if g.get("id"):
                garment_map[g["id"]] = g

    buf = io.BytesIO()
    packed_media: set[str] = set()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest_garments: list[dict[str, Any]] = []
        for g in garment_map.values():
            mid = str(g.get("media_id") or "")
            asset_rel = ""
            if mid and media.exists(mid):
                ext = Path(mid).suffix or ".png"
                asset_rel = f"media/garment_{g['id']}{ext}"
                if mid not in packed_media:
                    zf.writestr(asset_rel, media.read_bytes(mid))
                    packed_media.add(mid)
            manifest_garments.append(
                {
                    "id": g["id"],
                    "name": g["name"],
                    "slot": g["slot"],
                    "description": g["description"],
                    "visual_prompt": g["visual_prompt"],
                    "style_tags": g["style_tags"],
                    "seasons": g["seasons"],
                    "temp_min": g["temp_min"],
                    "temp_max": g["temp_max"],
                    "scene_type": g["scene_type"],
                    "asset": asset_rel,
                }
            )

        manifest_outfits: list[dict[str, Any]] = []
        for o in selected_outfits:
            tryon_rel = ""
            tmid = str(o.get("tryon_media_id") or "")
            if tmid and media.exists(tmid):
                ext = Path(tmid).suffix or ".png"
                tryon_rel = f"media/tryon_{o['id']}{ext}"
                zf.writestr(tryon_rel, media.read_bytes(tmid))
            manifest_outfits.append(
                {
                    "id": o["id"],
                    "name": o["name"],
                    "description": o["description"],
                    "style_tags": o["style_tags"],
                    "scene_type": o["scene_type"],
                    "seasons": o["seasons"],
                    "temp_min": o["temp_min"],
                    "temp_max": o["temp_max"],
                    "ref_mode": o.get("ref_mode") or "both",
                    "slot_order": list(o.get("slot_order") or []),
                    "slots": dict(o.get("slots") or {}),
                    "tryon_asset": tryon_rel,
                }
            )

        manifest = {
            "format_version": PACK_FORMAT_VERSION,
            "garments": manifest_garments,
            "outfits": manifest_outfits,
        }
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    return buf.getvalue()


def import_wardrobe_pack_bytes(
    storage: WardrobeStorage,
    media: MediaStore,
    raw_zip: bytes,
) -> dict[str, int]:
    """Safely validate and import garments & outfits from a .zip wardrobe archive."""
    if len(raw_zip) > 80 * 1024 * 1024:
        raise ValueError("服装包体积超出 80 MB 上限。")
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        if "manifest.json" not in zf.namelist():
            raise ValueError("服装包格式无效：缺少 manifest.json。")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("服装包清单格式错误。")

        slot_defs = storage.get_slot_defs()
        smap = slot_map_from_defs(slot_defs)
        old_to_new_garment: dict[str, str] = {}
        imported_garments = 0
        for g in manifest.get("garments") or []:
            if not isinstance(g, dict):
                continue
            slot = str(g.get("slot") or "").strip().lower()
            if slot not in smap:
                continue
            asset = str(g.get("asset") or "").strip().replace("\\", "/")
            if not asset or asset.startswith("/") or ".." in asset.split("/") or asset not in zf.namelist():
                continue
            raw_img = zf.read(asset)
            normalize_image_bytes(raw_img)
            mid = media.save_bytes("garments", raw_img)
            saved_g = storage.save_garment(
                {
                    "name": str(g.get("name") or "导入单品"),
                    "slot": slot,
                    "media_id": mid,
                    "description": str(g.get("description") or ""),
                    "visual_prompt": str(g.get("visual_prompt") or ""),
                    "style_tags": list(g.get("style_tags") or []),
                    "seasons": list(g.get("seasons") or []),
                    "temp_min": float(g.get("temp_min") if g.get("temp_min") is not None else -10.0),
                    "temp_max": float(g.get("temp_max") if g.get("temp_max") is not None else 40.0),
                    "scene_type": str(g.get("scene_type") or "universal"),
                    "ownership_status": "owned",
                    "source": "pack",
                }
            )
            old_id = str(g.get("id") or "")
            if old_id:
                old_to_new_garment[old_id] = saved_g["id"]
            imported_garments += 1

        imported_outfits = 0
        for o in manifest.get("outfits") or []:
            if not isinstance(o, dict):
                continue
            raw_slots = dict(o.get("slots") or {})
            mapped_slots: dict[str, str] = {}
            for slot, old_gid in raw_slots.items():
                new_gid = old_to_new_garment.get(str(old_gid))
                if new_gid and slot in smap:
                    mapped_slots[slot] = new_gid
            ok, _ = validate_outfit_slots(mapped_slots, slot_defs=slot_defs)
            if not ok:
                continue
            tryon_mid = ""
            tryon_asset = str(o.get("tryon_asset") or "").strip().replace("\\", "/")
            if tryon_asset and not tryon_asset.startswith("/") and ".." not in tryon_asset.split("/") and tryon_asset in zf.namelist():
                try:
                    raw_tryon = zf.read(tryon_asset)
                    normalize_image_bytes(raw_tryon)
                    tryon_mid = media.save_bytes("tryon", raw_tryon)
                except Exception:
                    tryon_mid = ""
            saved_o = storage.save_outfit(
                {
                    "name": str(o.get("name") or "导入穿搭"),
                    "description": str(o.get("description") or ""),
                    "style_tags": list(o.get("style_tags") or []),
                    "scene_type": str(o.get("scene_type") or "universal"),
                    "seasons": list(o.get("seasons") or []),
                    "temp_min": float(o.get("temp_min") if o.get("temp_min") is not None else -10.0),
                    "temp_max": float(o.get("temp_max") if o.get("temp_max") is not None else 40.0),
                    "ref_mode": str(o.get("ref_mode") or "both"),
                    "slot_order": list(o.get("slot_order") or []),
                    "tryon_media_id": tryon_mid,
                },
                mapped_slots,
            )
            slot_order = list(o.get("slot_order") or [])
            fp = compute_collage_fingerprint(saved_o["name"], saved_o["items"], slot_order=slot_order)
            png = render_outfit_collage_bytes(
                saved_o["name"], saved_o["items"], media, slot_defs=slot_defs, slot_order=slot_order
            )
            cid = media.save_bytes("collages", png)
            storage.update_outfit_media(saved_o["id"], collage_media_id=cid, collage_fingerprint=fp)
            imported_outfits += 1

    return {"garments": imported_garments, "outfits": imported_outfits}
