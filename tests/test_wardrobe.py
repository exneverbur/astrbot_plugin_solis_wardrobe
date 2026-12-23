"""Comprehensive tests covering storage, collage, packs, relay providers, and SOLIS dual-mode bridge."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

# Ensure workspace root is importable for package-relative imports
PKG_ROOT = Path(__file__).resolve().parents[2]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from astrbot_plugin_solis_wardrobe.core.collage import (
    compute_collage_fingerprint,
    render_outfit_collage_bytes,
)
from astrbot_plugin_solis_wardrobe.core.constants import (
    apply_slot_assignment,
    is_changeable_location,
    validate_outfit_slots,
)
from astrbot_plugin_solis_wardrobe.core.media import MediaStore
from astrbot_plugin_solis_wardrobe.core.packs import (
    export_wardrobe_pack_bytes,
    import_wardrobe_pack_bytes,
    install_starter_wardrobe,
)
from astrbot_plugin_solis_wardrobe.core.solis_bridge import SolisBridge
from astrbot_plugin_solis_wardrobe.core.storage import WardrobeStorage
from astrbot_plugin_solis_wardrobe.core.wardrobe_service import WardrobeService
from astrbot_plugin_solis_wardrobe.providers.image_provider import (
    ImageGenRequest,
    ImageReference,
    ProviderConfig,
    RelayImageProvider,
)


def _sample_png(color: tuple[int, int, int] = (200, 180, 170)) -> bytes:
    img = Image.new("RGB", (64, 64), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class WardrobeCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.storage = WardrobeStorage(self.root / "wardrobe.db")
        self.media = MediaStore(self.root / "media")
        self.service = WardrobeService(self.storage, self.media)

    def tearDown(self) -> None:
        self.storage.close()
        self.tmp.cleanup()

    def test_slot_exclusivity_and_validation(self) -> None:
        slots = apply_slot_assignment({}, "top", "g_top")
        ok, msg = validate_outfit_slots(slots)
        self.assertFalse(ok)
        self.assertIn("下装", msg)

        slots = apply_slot_assignment(slots, "bottom", "g_bot")
        ok, _ = validate_outfit_slots(slots)
        self.assertTrue(ok)

        # Selecting dress removes both top and bottom
        slots = apply_slot_assignment(slots, "dress", "g_dress")
        self.assertEqual(slots, {"dress": "g_dress"})
        ok, _ = validate_outfit_slots(slots)
        self.assertTrue(ok)

        # Selecting top removes dress
        slots = apply_slot_assignment(slots, "top", "g_top")
        self.assertEqual(slots, {"top": "g_top"})
        ok, _ = validate_outfit_slots(slots)
        self.assertFalse(ok)

    def test_media_security_and_cleanup(self) -> None:
        mid = self.media.save_bytes("garments", _sample_png())
        self.assertTrue(self.media.exists(mid))
        orphan = self.media.save_bytes("photos", _sample_png((10, 20, 30)))
        with self.assertRaises(ValueError):
            self.media.resolve_path("../secret.txt")
        with self.assertRaises(ValueError):
            self.media.resolve_path("garments/../../evil.png")
        data_url = self.media.read_data_url(mid, thumb_px=32)
        self.assertTrue(data_url.startswith("data:image/webp;base64,"))

        res = self.media.cleanup_orphans({mid})
        self.assertEqual(res["removed"], 1)
        self.assertTrue(self.media.exists(mid))
        self.assertFalse(self.media.exists(orphan))

    def test_dynamic_collage_grid_counts(self) -> None:
        mid = self.media.save_bytes("garments", _sample_png((210, 195, 180)))
        all_slots = ["dress", "top", "bottom", "outerwear", "headwear", "legwear", "footwear", "accessory"]
        for count in (2, 3, 4, 6, 8):
            items = [
                {"slot": all_slots[i], "garment": {"id": f"g{i}", "slot": all_slots[i], "media_id": mid, "name": f"测试单品{i}", "description": "柔软羊毛质地"}}
                for i in range(count)
            ]
            png = render_outfit_collage_bytes(f"测试搭配_{count}", items, self.media)
            with Image.open(io.BytesIO(png)) as img:
                self.assertEqual(img.size, (1200, 960))
            fp1 = compute_collage_fingerprint(f"测试搭配_{count}", items)
            fp2 = compute_collage_fingerprint(f"测试搭配_{count}", list(reversed(items)))
            self.assertEqual(fp1, fp2)

    def test_starter_pack_and_zip_roundtrip(self) -> None:
        installed = install_starter_wardrobe(self.storage, self.media)
        self.assertGreaterEqual(installed["created_garments"], 7)
        self.assertEqual(installed["created_outfits"], 2)
        active = self.storage.get_active_outfit("default")
        self.assertIsNotNone(active)
        self.assertTrue(self.media.exists(active["collage_media_id"]))

        archive = export_wardrobe_pack_bytes(self.storage, self.media)
        self.assertGreater(len(archive), 1000)

        with tempfile.TemporaryDirectory() as td2:
            s2 = WardrobeStorage(Path(td2) / "w2.db")
            m2 = MediaStore(Path(td2) / "m2")
            try:
                imp = import_wardrobe_pack_bytes(s2, m2, archive)
                self.assertGreaterEqual(imp["garments"], 7)
                self.assertEqual(imp["outfits"], 2)
            finally:
                s2.close()

    def test_settings_preserves_masked_api_keys(self) -> None:
        self.storage.save_settings({"providers": {"photo": {"api_key": "sk-secret-12345678", "base_url": "https://r.test"}}})
        self.storage.save_settings({"providers": {"photo": {"api_key": "••••5678", "model": "gemini-image"}}})
        loaded = self.storage.get_settings()
        self.assertEqual(loaded["providers"]["photo"]["api_key"], "sk-secret-12345678")
        self.assertEqual(loaded["providers"]["photo"]["model"], "gemini-image")

    def test_location_gate_rules(self) -> None:
        self.assertTrue(is_changeable_location("卧室"))
        self.assertTrue(is_changeable_location("星光商场三楼试衣间"))
        self.assertFalse(is_changeable_location("步行街咖啡馆"))
        self.assertFalse(is_changeable_location("教学楼走廊"))

    def test_economy_catalog_and_gifts(self) -> None:
        mid = self.media.save_bytes("garments", _sample_png())
        item = self.service.register_shop_item(
            {
                "id": "shop_dress_01",
                "name": "丝绒礼服裙",
                "slot": "dress",
                "media_id": mid,
                "price": 299,
                "shop_sku": "SKU-001",
            }
        )
        self.assertEqual(item["ownership_status"], "locked")
        self.assertFalse(self.service.has_item("shop_dress_01"))

        granted = asyncio.run(self.service.grant_item("shop_dress_01", source="gift", gifted_by="不相疑"))
        self.assertEqual(granted["ownership_status"], "gifted")
        self.assertEqual(granted["gifted_by"], "不相疑")
        self.assertTrue(self.service.has_item("shop_dress_01"))

        revoked = self.service.revoke_item("shop_dress_01")
        self.assertEqual(revoked["ownership_status"], "locked")
        self.assertFalse(self.service.has_item("shop_dress_01"))

    def test_dual_mode_solis_bridge_standalone_and_linked(self) -> None:
        install_starter_wardrobe(self.storage, self.media)
        # Standalone mode
        with patch.dict(sys.modules, {"solis_ext": None}, clear=False):
            sys.modules.pop("solis_ext", None)
            bridge = SolisBridge(self.service)
            self.assertFalse(bridge.try_attach())
            self.assertFalse(bridge.is_linked)
            ctx = asyncio.run(bridge.read_solis_context("group_1"))
            self.assertFalse(ctx["linked"])

        # Linked mode using SOLIS's real WorldExtension/SolisExtBus if present in workspace
        vw_root = PKG_ROOT / "astrbot_plugin_virtual_world" / "astrbot_plugin_virtual_world"
        if str(vw_root.parent) not in sys.path:
            sys.path.insert(0, str(vw_root.parent))
        from astrbot_plugin_virtual_world.extensions.bus import SolisExtBus
        from astrbot_plugin_virtual_world.extensions.manager import ExtensionManager

        fake_bus = SolisExtBus("solis_ext")
        fake_state = types.SimpleNamespace(
            session_id="qq:GroupMessage:12345",
            node_id="cafe",
            external_state={},
            ext_data={},
        )

        class _FakeEngine:
            def node(self, nid):
                return types.SimpleNamespace(id=nid, name="街头咖啡馆" if nid == "cafe" else "卧室")

            def session_state(self, sid):
                class _Ctx:
                    async def __aenter__(self_inner):
                        return fake_state

                    async def __aexit__(self_inner, *args):
                        return False

                return _Ctx()

        class _FakePlugin:
            def __init__(self):
                self.engine = _FakeEngine()
                self.store = None
                self.db = None

        mgr = ExtensionManager(_FakePlugin())
        with patch.dict(sys.modules, {"solis_ext": fake_bus}):
            fake_bus.bind_host(mgr)
            bridge = SolisBridge(self.service)
            self.assertTrue(bridge.try_attach())
            self.assertTrue(bridge.is_linked)

            # Gate should block change_clothes in cafe
            reason = mgr.gate_reason(
                types.SimpleNamespace(id="change_clothes"),
                fake_state,
                session_id="qq:GroupMessage:12345",
            )
            self.assertIn("咖啡馆", reason)

            # Gate should allow change_clothes in bedroom
            fake_state.node_id = "bedroom"
            reason_ok = mgr.gate_reason(
                types.SimpleNamespace(id="change_clothes"),
                fake_state,
                session_id="qq:GroupMessage:12345",
            )
            self.assertEqual(reason_ok, "")

            # Sync outfit to SOLIS state slot
            active = self.storage.get_active_outfit("default")
            asyncio.run(self.service.wear_outfit(active["id"], scope_key="default", session_id="qq:GroupMessage:12345"))
            self.assertIn("outfit", fake_state.external_state)
            self.assertEqual(fake_state.external_state["outfit"]["label"], "今日穿搭")
            bridge.stop()
            fake_bus.clear_for_tests()


class RelayProviderMockTests(unittest.TestCase):
    def test_openai_chat_and_gemini_native_parsing(self) -> None:
        png = _sample_png((120, 140, 180))
        b64 = base64.b64encode(png).decode("ascii")

        class _FakeResp:
            def __init__(self, payload: dict) -> None:
                self.status = 200
                self._payload = payload

            async def text(self) -> str:
                return json.dumps(self._payload)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class _FakeSession:
            def __init__(self, payload: dict) -> None:
                self._payload = payload

            def post(self, *args, **kwargs):
                return _FakeResp(self._payload)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        # Test OpenAI Chat multimodal response extraction
        chat_payload = {
            "choices": [
                {
                    "message": {
                        "content": f"已完成出图 ![img](data:image/png;base64,{b64})"
                    }
                }
            ]
        }
        prov_chat = RelayImageProvider(
            ProviderConfig(
                protocol="openai_chat_image",
                base_url="https://relay.example.com/v1",
                api_key="sk-test",
                model="gemini-2.5-flash-image",
            )
        )
        with patch("aiohttp.ClientSession", return_value=_FakeSession(chat_payload)):
            res = asyncio.run(
                prov_chat.generate(
                    ImageGenRequest(
                        prompt="测试自拍",
                        references=[ImageReference(label="人设图", raw_bytes=png)],
                    )
                )
            )
        self.assertTrue(res.ok)
        self.assertEqual(res.ext, "png")

        # Test Gemini Native response extraction
        gemini_payload = {
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {"inlineData": {"mimeType": "image/png", "data": b64}}
                        ]
                    }
                }
            ]
        }
        prov_gem = RelayImageProvider(
            ProviderConfig(
                protocol="gemini_native",
                base_url="https://relay.example.com",
                api_key="sk-test",
                model="gemini-2.5-flash-image",
            )
        )
        with patch("aiohttp.ClientSession", return_value=_FakeSession(gemini_payload)):
            res2 = asyncio.run(prov_gem.generate(ImageGenRequest(prompt="测试合影")))
        self.assertTrue(res2.ok)
        self.assertEqual(res2.ext, "png")

        # Test list_models on OpenAI compatible relay
        class _FakeGetResp:
            def __init__(self, payload: dict) -> None:
                self.status = 200
                self._payload = payload

            async def text(self) -> str:
                return json.dumps(self._payload)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        class _FakeGetSession:
            def __init__(self, payload: dict) -> None:
                self._payload = payload

            def get(self, *args, **kwargs):
                return _FakeGetResp(self._payload)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        with patch("aiohttp.ClientSession", return_value=_FakeGetSession({"data": [{"id": "gemini-2.5-flash-image"}, {"id": "gpt-image-1"}]})):
            ok_m, models, _ = asyncio.run(prov_chat.list_models())
        self.assertTrue(ok_m)
        self.assertEqual(models, ["gemini-2.5-flash-image", "gpt-image-1"])

    def test_vision_requires_explicit_astrbot_or_custom_provider(self) -> None:
        png = _sample_png((180, 160, 150))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                ref_mid = media.save_bytes("refs", png)
                # Should fail explicitly instead of falling back to photo model
                with self.assertRaises(RuntimeError):
                    asyncio.run(service.infer_profile_appearance([ref_mid]))

                async def _fake_astrbot_vision(pid: str, prompt: str, path: str) -> str:
                    self.assertEqual(pid, "openai/qwen-vl")
                    self.assertTrue(Path(path).is_file())
                    return "银白长发，浅紫双眸，清透日系画风。"

                service.astrbot_vision_callback = _fake_astrbot_vision
                storage.save_settings(
                    {"providers": {"vision": {"source": "astrbot", "astrbot_provider_id": "openai/qwen-vl"}}}
                )
                desc = asyncio.run(service.infer_profile_appearance([ref_mid]))
                self.assertIn("银白长发", desc)
            finally:
                storage.close()

    def test_photo_ref_mode_and_daily_auto_generation(self) -> None:
        png = _sample_png((160, 140, 120))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                install_starter_wardrobe(storage, media)
                outfits = storage.list_outfits()
                target = outfits[0]
                self.assertEqual(target["ref_mode"], "both")

                # New outfit without tryon_media_id gracefully falls back to collage
                storage.update_outfit_media(target["id"], tryon_media_id="")
                asyncio.run(service.wear_outfit(target["id"], scope_key="default"))
                fallback_refs: list[int] = []

                async def _fake_gen_fallback(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    fallback_refs.append(len(req.references))
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen_fallback):
                    rec_fb = asyncio.run(
                        service.generate_photo(
                            mode="selfie",
                            intent="日常随拍",
                            session_id="test_sess_fb",
                        )
                    )
                self.assertEqual(rec_fb["ref_strategy"], "collage")
                self.assertEqual(fallback_refs[0], 1)

                tryon_mid = media.save_bytes("tryon", png)
                storage.update_outfit_media(target["id"], tryon_media_id=tryon_mid, ref_mode="both")
                asyncio.run(service.wear_outfit(target["id"], scope_key="default"))

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    # Expect profile (0 if none) + tryon + collage + target (1) = 3 refs when target provided
                    self._last_ref_count = len(req.references)
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    rec = asyncio.run(
                        service.generate_photo(
                            mode="photo_with_target",
                            intent="与桌上的咖啡杯合影",
                            session_id="test_sess",
                            target_image_bytes=png,
                        )
                    )
                self.assertEqual(rec["ref_strategy"], "both")
                self.assertEqual(self._last_ref_count, 3)
                self.assertEqual(rec["outfit_id"], target["id"])
                history = storage.list_photos(outfit_id=target["id"])
                self.assertEqual(len(history), 2)
            finally:
                storage.close()

    def test_custom_configurable_slots_and_exclusivity(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.constants import default_slot_dicts

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            try:
                defs = default_slot_dicts()
                defs.append(
                    {
                        "key": "scarf",
                        "label_zh": "围巾",
                        "label_en": "Scarf",
                        "badge_en": "SCARF",
                        "role": "optional",
                        "exclusive_with": [],
                    }
                )
                defs.append(
                    {
                        "key": "kimono",
                        "label_zh": "和服",
                        "label_en": "Kimono",
                        "badge_en": "KIMONO",
                        "role": "onepiece",
                        "exclusive_with": ["top", "bottom"],
                    }
                )
                storage.save_settings({"custom_slots": defs})
                loaded = storage.get_slot_defs()
                keys = [d["key"] for d in loaded]
                self.assertIn("scarf", keys)
                self.assertIn("kimono", keys)

                ok_k, _ = validate_outfit_slots({"kimono": "g_k", "scarf": "g_s"}, slot_defs=loaded)
                self.assertTrue(ok_k)

                assigned = apply_slot_assignment({"top": "g1", "bottom": "g2"}, "kimono", "g_k", slot_defs=loaded)
                self.assertEqual(assigned, {"kimono": "g_k"})
                assigned2 = apply_slot_assignment({"kimono": "g_k"}, "top", "g1", slot_defs=loaded)
                self.assertEqual(assigned2, {"top": "g1"})
            finally:
                storage.close()

    def test_custom_slot_order_collage_and_persistence(self) -> None:
        png_a = _sample_png((245, 205, 210))
        png_b = _sample_png((170, 185, 210))
        png_c = _sample_png((140, 100, 80))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            try:
                g_top = storage.save_garment({"name": "针织衫", "slot": "top", "media_id": media.save_bytes("garments", png_a)})
                g_bot = storage.save_garment({"name": "百褶裙", "slot": "bottom", "media_id": media.save_bytes("garments", png_b)})
                g_shoe = storage.save_garment({"name": "皮鞋", "slot": "shoes", "media_id": media.save_bytes("garments", png_c)})

                slots = {"top": g_top["id"], "bottom": g_bot["id"], "shoes": g_shoe["id"]}
                order_1 = ["top", "bottom", "shoes"]
                order_2 = ["shoes", "top", "bottom"]

                out = storage.save_outfit({"name": "排序测试装", "slot_order": order_2}, slots)
                fetched = storage.get_outfit(out["id"])
                self.assertIsNotNone(fetched)
                assert fetched is not None
                self.assertEqual(fetched["slot_order"], order_2)
                self.assertEqual([it["slot"] for it in fetched["items"]], order_2)

                items_map = {
                    "top": {"slot": "top", "garment": g_top},
                    "bottom": {"slot": "bottom", "garment": g_bot},
                    "shoes": {"slot": "shoes", "garment": g_shoe},
                }
                fp1 = compute_collage_fingerprint(
                    "排序测试装",
                    [items_map[k] for k in order_1],
                    slot_order=order_1,
                )
                fp2 = compute_collage_fingerprint(
                    "排序测试装",
                    [items_map[k] for k in order_1],
                    slot_order=order_2,
                )
                self.assertNotEqual(fp1, fp2)

                board_bytes = render_outfit_collage_bytes(
                    "排序测试装",
                    [items_map[k] for k in order_1],
                    media,
                    slot_order=order_2,
                )
                self.assertGreater(len(board_bytes), 500)
            finally:
                storage.close()

    def test_starter_wardrobe_loads_assets_and_upgrades_existing(self) -> None:
        tiny_png = _sample_png((120, 120, 120))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            try:
                old_g = storage.save_garment(
                    {
                        "name": "奶油樱粉水手领针织开衫",
                        "slot": "top",
                        "source": "system_default",
                        "style_tags": ["日系", "甜美"],
                        "media_id": media.save_bytes("garments", tiny_png),
                    }
                )
                old_mid = old_g["media_id"]

                res = install_starter_wardrobe(storage, media)
                self.assertGreaterEqual(res["created_garments"], 7)
                self.assertGreaterEqual(res["created_outfits"], 2)

                garments = storage.list_garments()
                self.assertEqual(len(garments), 8)
                upgraded = [g for g in garments if g["id"] == old_g["id"]][0]
                self.assertNotEqual(upgraded["media_id"], old_mid)
                self.assertGreater(len(media.read_bytes(upgraded["media_id"])), 5000)

                outfits = storage.list_outfits()
                names = {o["name"] for o in outfits}
                self.assertIn("初樱学院甜美套装", names)
                self.assertIn("云朵草莓居家裙装", names)

                # Pack roundtrip preserves slot_order
                pack_bytes = export_wardrobe_pack_bytes(storage, media)
                storage2 = WardrobeStorage(root / "w2.db")
                media2 = MediaStore(root / "m2")
                try:
                    imp = import_wardrobe_pack_bytes(storage2, media2, pack_bytes)
                    self.assertEqual(imp["garments"], 8)
                    self.assertEqual(imp["outfits"], 2)
                    imported_outfits = storage2.list_outfits()
                    self.assertTrue(all(len(o["slot_order"]) >= 3 for o in imported_outfits))
                finally:
                    storage2.close()
            finally:
                storage.close()

    def test_generate_tryon_portrait_aspect_and_update(self) -> None:
        from PIL import ImageDraw

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                install_starter_wardrobe(storage, media)
                target = storage.list_outfits()[0]
                captured = {}

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    captured["aspect_ratio"] = req.aspect_ratio
                    captured["ref_count"] = len(req.references)
                    captured["prompt"] = req.prompt
                    # Draw synthetic standing figure inside clean off-white studio background
                    sheet_img = Image.new("RGB", (600, 800), (255, 255, 255))
                    draw = ImageDraw.Draw(sheet_img)
                    draw.ellipse([240, 60, 360, 180], fill=(240, 210, 200))
                    draw.rectangle([220, 180, 380, 520], fill=(220, 140, 150))
                    draw.rectangle([240, 520, 360, 760], fill=(60, 70, 90))
                    sbuf = io.BytesIO()
                    sheet_img.save(sbuf, format="PNG")
                    return ImageGenResult(ok=True, image_bytes=sbuf.getvalue(), ext="png", provider_label="mock-img")

                # Case 1: Foreground bbox fallback without VLM
                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    updated = asyncio.run(service.generate_tryon_for_outfit(target["id"]))
                self.assertEqual(captured["aspect_ratio"], "4:3")
                self.assertEqual(captured["ref_count"], 2)  # outfit sheet and fallback layout
                self.assertTrue(updated["tryon_media_id"])
                details = updated.get("detail_media_ids") or {}
                self.assertEqual(set(details.keys()), {"face", "attire", "lower"})
                for zone in ("face", "attire", "lower"):
                    with Image.open(media.resolve_path(details[zone])) as crop_im:
                        cw, ch = crop_im.size
                        self.assertEqual(cw, ch)
                        self.assertGreaterEqual(cw, 100)

                portrait = storage.find_photo_by_media(target["id"], updated["tryon_media_id"])
                source = portrait["target_media_id"]
                self.assertTrue(media.exists(source))
                self.assertIn(source, storage.referenced_media_ids())
                self.assertEqual(portrait["extra"]["source_backdrop"], "chroma")
                self.assertNotEqual(source, portrait["media_id"])
                with patch.object(RelayImageProvider, "generate", side_effect=AssertionError("unexpected generation")):
                    self.assertTrue(asyncio.run(service.recut_portrait(portrait["id"]))["reused"])
                    storage.save_settings({"portrait_cutout": {"mode": "native_transparent"}})
                    with self.assertRaisesRegex(ValueError, "原生透明"):
                        asyncio.run(service.recut_portrait(portrait["id"]))
                    storage.save_settings({"portrait_cutout": {"mode": "remote"}})
                    with self.assertRaisesRegex(ValueError, "确认发送"):
                        asyncio.run(service.recut_portrait(portrait["id"]))
                    storage.save_settings({"portrait_cutout": {"mode": "chroma"}})
                    altered = Image.open(media.resolve_path(portrait["media_id"])).convert("RGBA")
                    altered.putpixel((300, 350), (1, 2, 3, 255))
                    alternate = io.BytesIO()
                    altered.save(alternate, format="PNG")
                    with patch("astrbot_plugin_solis_wardrobe.core.wardrobe_service.keyout_portrait_background_rgba",
                               return_value=alternate.getvalue()) as cut:
                        version = asyncio.run(service.recut_portrait(portrait["id"]))["photo"]
                        cut.assert_called_once_with(media.read_bytes(source))
                    self.assertEqual(version["target_media_id"], source)
                    self.assertNotEqual(version["media_id"], portrait["media_id"])
                    self.assertEqual(storage.get_outfit(target["id"])["tryon_media_id"], portrait["media_id"])
                    self.assertEqual(set(version["extra"]["detail_media_ids"]), {"face", "attire", "lower"})
                    service.manual_purge_photos(photo_ids=[version["id"]])
                    self.assertTrue(media.exists(source))
                    legacy = storage.add_photo(session_id="studio", mode="portrait", outfit_id=target["id"],
                                               media_id="tryon/legacy.png")
                    with self.assertRaisesRegex(ValueError, "未保留"):
                        asyncio.run(service.recut_portrait(legacy["id"]))

                # Case 2: With VLM normalized coordinates
                storage.save_settings(
                    {"providers": {"vision": {"source": "astrbot", "astrbot_provider_id": "openai/qwen-vl"}}}
                )

                async def _fake_vlm_boxes(pid: str, prompt: str, path: str) -> str:
                    return '{"face":[0.35,0.06,0.65,0.25],"attire":[0.32,0.22,0.68,0.64],"lower":[0.35,0.62,0.65,0.96]}'

                service.astrbot_vision_callback = _fake_vlm_boxes
                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    updated2 = asyncio.run(service.generate_tryon_for_outfit(target["id"]))
                self.assertEqual(set((updated2.get("detail_media_ids") or {}).keys()), {"face", "attire", "lower"})
            finally:
                storage.close()

    def test_web_wear_outfit_broadcasts_and_slot_role_fallback(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.constants import normalize_slot_defs

        defs = normalize_slot_defs([{"key": "dress"}, {"key": "top"}, {"key": "bottom"}, {"key": "scarf"}])
        roles = {d["key"]: d["role"] for d in defs}
        self.assertEqual(roles["dress"], "onepiece")
        self.assertEqual(roles["top"], "top_part")
        self.assertEqual(roles["bottom"], "bottom_part")
        self.assertEqual(roles["scarf"], "optional")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                install_starter_wardrobe(storage, media)
                out = storage.list_outfits()[0]
                sync_calls: list[tuple[str, str]] = []

                async def _fake_sync(sid: str, outfit: dict) -> int:
                    sync_calls.append((sid, outfit["id"]))
                    return 2

                service.solis_sync_callback = _fake_sync
                active = asyncio.run(service.wear_outfit(out["id"], scope_key="default"))
                self.assertEqual(sync_calls, [("", out["id"])])
                self.assertEqual(active["solis_synced_sessions"], 2)
            finally:
                storage.close()

    def test_multi_profile_create_switch_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            storage = WardrobeStorage(Path(td) / "w.db")
            try:
                storage.save_profile({"scope_key": "default", "name": "默认主形象", "appearance_text": "银发"})
                storage.save_profile({"scope_key": "prof_alt", "name": "夏日海滩形象", "appearance_text": "短发草帽"})
                self.assertEqual(len(storage.list_profiles()), 2)

                storage.set_active_profile_scope("prof_alt")
                self.assertEqual(storage.get_active_profile_scope(), "prof_alt")
                self.assertEqual(storage.get_profile("default")["name"], "夏日海滩形象")
                self.assertEqual(storage.get_profile("default", resolve_active=False)["name"], "默认主形象")

                self.assertFalse(storage.delete_profile("default"))
                self.assertTrue(storage.delete_profile("prof_alt"))
                self.assertEqual(storage.get_active_profile_scope(), "default")
                self.assertEqual(storage.get_profile("default")["name"], "默认主形象")
            finally:
                storage.close()

    def test_slice_knolling_grid_bytes_crops_quadrants(self) -> None:
        from PIL import ImageDraw
        from astrbot_plugin_solis_wardrobe.core.collage import slice_knolling_grid_bytes

        grid = Image.new("RGB", (400, 400), (247, 247, 248))
        draw = ImageDraw.Draw(grid)
        colors = [(220, 40, 40), (40, 90, 220), (40, 170, 60), (220, 150, 30)]
        centers = [(100, 100), (300, 100), (100, 300), (300, 300)]
        for (cx, cy), rgb in zip(centers, colors):
            draw.rectangle([cx - 35, cy - 35, cx + 35, cy + 35], fill=rgb)
        buf = io.BytesIO()
        grid.save(buf, format="PNG")

        pieces = slice_knolling_grid_bytes(buf.getvalue(), 4, 2, 2, output_size=256)
        self.assertEqual(len(pieces), 4)
        for pb, expected in zip(pieces, colors):
            with Image.open(io.BytesIO(pb)) as im:
                self.assertEqual(im.size, (256, 256))
                px = im.getpixel((128, 128))
                self.assertEqual(px[:3], expected)

    def test_decompose_outfit_two_calls_and_single_refine(self) -> None:
        from PIL import ImageDraw

        grid = Image.new("RGB", (400, 400), (247, 247, 248))
        draw = ImageDraw.Draw(grid)
        for (cx, cy), rgb in zip([(100, 100), (300, 100), (100, 300)], [(210, 90, 120), (80, 90, 140), (90, 60, 40)]):
            draw.rectangle([cx - 35, cy - 35, cx + 35, cy + 35], fill=rgb)
        gbuf = io.BytesIO()
        grid.save(gbuf, format="PNG")
        grid_png = gbuf.getvalue()
        src_png = _sample_png((180, 170, 165))
        refined_png = _sample_png((250, 200, 210))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            },
                            "vision": {
                                "source": "astrbot",
                                "astrbot_provider_id": "openai/qwen-vl",
                            },
                        }
                    }
                )
                vlm_calls = 0
                img_calls = 0

                async def _fake_vlm(pid: str, prompt: str, path: str) -> str:
                    nonlocal vlm_calls
                    vlm_calls += 1
                    return json.dumps(
                        {
                            "outfit_name": "蓝调周末套装",
                            "outfit_description": "樱粉针织配学院百褶裙与皮鞋",
                            "scene_type": "outdoor",
                            "seasons": ["spring", "autumn"],
                            "temp_min": 12,
                            "temp_max": 24,
                            "items": [
                                {"slot": "top", "name": "樱粉针织衫", "description": "柔软针织上衣", "visual_prompt": "pink knit top"},
                                {"slot": "bottom", "name": "学院百褶裙", "description": "海军蓝百褶裙", "visual_prompt": "navy pleated skirt"},
                                {"slot": "footwear", "name": "复古乐福鞋", "description": "深棕系皮鞋", "visual_prompt": "brown loafers"},
                            ],
                        },
                        ensure_ascii=False,
                    )

                service.astrbot_vision_callback = _fake_vlm

                async def _fake_img(self_prov, req):
                    nonlocal img_calls
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    img_calls += 1
                    payload_bytes = grid_png if img_calls == 1 else refined_png
                    return ImageGenResult(ok=True, image_bytes=payload_bytes, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_img):
                    res = asyncio.run(service.decompose_outfit_image(src_png, auto_wear=True))
                self.assertEqual(vlm_calls, 1)
                self.assertEqual(img_calls, 1)
                self.assertEqual(len(res["garments"]), 3)
                self.assertTrue(all(g["source_media_id"] for g in res["garments"]))
                self.assertIsNotNone(res["outfit"])
                self.assertEqual(res["outfit"]["name"], "蓝调周末套装")
                self.assertEqual(storage.get_active_outfit("default")["id"], res["outfit"]["id"])

                # Test single-item fallback refinement invalidates collage fingerprint cleanly
                first_g = res["garments"][0]
                old_mid = first_g["media_id"]
                with patch.object(RelayImageProvider, "generate", _fake_img):
                    refined_g = asyncio.run(service.refine_garment_from_source(first_g["id"]))
                self.assertEqual(img_calls, 2)
                self.assertNotEqual(refined_g["media_id"], old_mid)
                reloaded_out = storage.get_outfit(res["outfit"]["id"])
                self.assertEqual(reloaded_out["collage_fingerprint"], "")
            finally:
                storage.close()

    def test_infer_outfit_metadata_and_task_tracking(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {"providers": {"vision": {"source": "astrbot", "astrbot_provider_id": "openai/qwen-vl"}}}
                )
                install_starter_wardrobe(storage, media)
                out = storage.list_outfits()[0]

                async def _fake_vlm(pid: str, prompt: str, path: str) -> str:
                    return json.dumps(
                        {
                            "name": "樱雪学院假日装",
                            "description": "樱粉开衫与格纹百褶短裙搭配出轻盈日系少女感。",
                            "scene_type": "outdoor",
                            "seasons": ["spring", "autumn"],
                            "temp_min": 14,
                            "temp_max": 22,
                        },
                        ensure_ascii=False,
                    )

                service.astrbot_vision_callback = _fake_vlm
                meta = asyncio.run(service.infer_outfit_metadata(out["slots"], slot_order=out["slot_order"]))
                self.assertEqual(meta["name"], "樱雪学院假日装")
                self.assertEqual(meta["scene_type"], "outdoor")
                self.assertEqual(meta["seasons"], ["spring", "autumn"])
                self.assertEqual(meta["temp_min"], 14.0)
                self.assertEqual(meta["temp_max"], 22.0)

                tasks = service.list_tasks()
                self.assertEqual(len(tasks), 1)
                self.assertEqual(tasks[0]["status"], "done")
                self.assertEqual(tasks[0]["progress"], 100)
                removed = service.clear_finished_tasks()
                self.assertEqual(removed, 1)
                self.assertEqual(service.list_tasks(), [])
            finally:
                storage.close()

    def test_profile_import_solis_and_generate_ref(self) -> None:
        ref_png = _sample_png((245, 225, 230))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )

                async def _fake_persona(sid: str) -> dict:
                    return {"linked": True, "session_id": "s1", "persona_text": "银发少女\n浅紫色眼眸\n温柔安静"}

                service.solis_persona_callback = _fake_persona
                imp = asyncio.run(service.import_solis_persona())
                self.assertIn("银发少女", imp["appearance_text"])

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    if req.aspect_ratio == "1:1":
                        self.assertIn("下边缘止于肩线", req.prompt)
                        self.assertEqual(len(req.references), 1)
                        return ImageGenResult(ok=True, image_bytes=_sample_png((11, 22, 33)), ext="png", provider_label="mock-img")
                    self.assertEqual(req.aspect_ratio, "16:9")
                    self.assertIn("四视图", req.prompt)
                    self.assertIn("银发少女", req.prompt)
                    return ImageGenResult(ok=True, image_bytes=ref_png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    res = asyncio.run(service.generate_profile_reference(appearance_text=imp["appearance_text"]))
                self.assertEqual(len(res["profile"]["ref_media_ids"]), 1)
                self.assertTrue(res["headshot_media_id"])
                self.assertIn(res["headshot_media_id"], storage.referenced_media_ids())
                self.assertEqual(res["profile"]["headshots"][res["media_id"]], res["headshot_media_id"])
                self.assertEqual(len(service._collect_profile_references(res["profile"])), 2)
                self.assertEqual(res["profile"]["primary_ref_media_id"], res["media_id"])

                storage.save_settings(
                    {"providers": {"vision": {"source": "astrbot", "astrbot_provider_id": "openai/qwen-vl"}}}
                )

                async def _fake_vlm(pid: str, prompt: str, path: str) -> str:
                    return "2.5D半写实日系画风，低饱和柔和光影，质感细腻通透1. file.png。"

                service.astrbot_vision_callback = _fake_vlm
                cleaned = asyncio.run(service.infer_profile_appearance([res["media_id"]]))
                self.assertNotIn("file.png", cleaned)
                self.assertNotIn("1.", cleaned)
                self.assertEqual(cleaned, "2.5D半写实日系画风，低饱和柔和光影，质感细腻通透。")
            finally:
                storage.close()

    def test_solis_bridge_extension_photo_actions_and_hidden_builtins(self) -> None:
        from astrbot_plugin_virtual_world.astrbot_plugin_virtual_world.extensions.base import (
            WorldExtension,
            action as ext_action,
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            bridge = SolisBridge(service)
            fake_bus = types.ModuleType("solis_ext")
            registered: list[Any] = []
            fake_bus.WorldExtension = WorldExtension
            fake_bus.action = ext_action
            fake_bus.register = lambda ext: registered.append(ext)
            fake_bus.host = lambda: object()
            try:
                with patch.dict(sys.modules, {"solis_ext": fake_bus}):
                    ok = bridge.try_attach()
                    self.assertTrue(ok)
                    self.assertEqual(len(registered), 1)
                    actions = registered[0].collect_actions()
                    self.assertEqual(
                        set(actions.keys()),
                        {
                            "wardrobe_selfie",
                            "wardrobe_leg_photo",
                            "wardrobe_take_photo",
                            "photo_with_target",
                            "wardrobe_browse",
                            "wardrobe_wear",
                            "wardrobe_try_image",
                        },
                    )
                    self.assertEqual(
                        registered[0].hidden_actions(None),
                        {"selfie", "leg_photo", "take_photo", "change_clothes"},
                    )
            finally:
                storage.close()

    def test_garment_dominant_color_sampling_and_filter(self) -> None:
        from PIL import ImageDraw
        from astrbot_plugin_solis_wardrobe.core.collage import extract_dominant_color_family

        def _studio_item(rgb: tuple[int, int, int]) -> bytes:
            im = Image.new("RGB", (128, 128), (247, 247, 248))
            ImageDraw.Draw(im).rectangle([28, 28, 100, 100], fill=rgb)
            b = io.BytesIO()
            im.save(b, format="PNG")
            return b.getvalue()

        fam_pink, hex_pink = extract_dominant_color_family(_studio_item((240, 175, 195)))
        fam_blue, _ = extract_dominant_color_family(_studio_item((85, 125, 195)))
        fam_black, _ = extract_dominant_color_family(_studio_item((26, 26, 30)))
        self.assertEqual(fam_pink, "pink")
        self.assertEqual(fam_blue, "blue")
        self.assertEqual(fam_black, "black")
        self.assertTrue(hex_pink.startswith("#"))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_garment({"name": "粉色开衫", "slot": "top", "media_id": media.save_bytes("garments", _studio_item((240, 175, 195)))})
                storage.save_garment({"name": "蓝色短裙", "slot": "bottom", "media_id": media.save_bytes("garments", _studio_item((85, 125, 195)))})
                filled = service.ensure_garment_colors()
                self.assertEqual(filled, 2)
                pink_only = storage.list_garments(color_family="pink")
                self.assertEqual(len(pink_only), 1)
                self.assertEqual(pink_only[0]["name"], "粉色开衫")
            finally:
                storage.close()

    def test_generate_outfit_from_text_single_grid_call(self) -> None:
        from PIL import ImageDraw

        grid = Image.new("RGB", (400, 400), (247, 247, 248))
        draw = ImageDraw.Draw(grid)
        for (cx, cy), rgb in zip([(100, 100), (300, 100), (100, 300)], [(240, 210, 220), (80, 100, 150), (90, 60, 45)]):
            draw.rectangle([cx - 35, cy - 35, cx + 35, cy + 35], fill=rgb)
        gbuf = io.BytesIO()
        grid.save(gbuf, format="PNG")
        grid_png = gbuf.getvalue()

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                img_calls = 0

                async def _fake_img(self_prov, req):
                    nonlocal img_calls
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    img_calls += 1
                    self.assertEqual(req.references, [])
                    return ImageGenResult(ok=True, image_bytes=grid_png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_img):
                    res = asyncio.run(
                        service.generate_outfit_from_text("水手领樱粉上衣配深蓝百褶裙和小皮鞋", auto_wear=True)
                    )
                self.assertEqual(img_calls, 1)
                self.assertGreaterEqual(len(res["garments"]), 3)
                self.assertTrue(all(g["color_family"] for g in res["garments"]))
                self.assertIsNotNone(res["outfit"])
                self.assertEqual(storage.get_active_outfit("default")["id"], res["outfit"]["id"])
            finally:
                storage.close()

    def test_image_quality_forwarding_and_preset_override(self) -> None:
        from astrbot_plugin_solis_wardrobe.providers.image_provider import (
            _normalize_gemini_image_size,
            _normalize_openai_quality,
        )

        self.assertEqual(_normalize_gemini_image_size("2K"), "2K")
        self.assertEqual(_normalize_gemini_image_size("hd"), "2K")
        self.assertEqual(_normalize_openai_quality("4K"), "high")
        self.assertEqual(_normalize_openai_quality("1K"), "medium")
        self.assertEqual(_normalize_openai_quality("4K", "dall-e-3"), "hd")
        self.assertEqual(_normalize_openai_quality("1K", "dall-e-3"), "standard")

        png = _sample_png((200, 190, 185))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "gemini_native",
                                "base_url": "https://relay.example.com/v1beta",
                                "api_key": "sk-test",
                                "model": "gemini-3-pro-image-preview",
                                "default_quality": "2K",
                            }
                        },
                        "photo_presets": {
                            "selfie": {"aspect_ratio": "9:16", "quality": "4K"},
                            "take_photo": {"aspect_ratio": "16:9", "quality": ""},
                        },
                    }
                )
                captured: list[tuple[str, str, str, str, str]] = []

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    # Legacy K-valued quality settings migrate to resolution, not rendering quality.
                    captured.append((req.aspect_ratio, req.resolution, self_prov.config.default_resolution,
                                     req.quality, self_prov.config.default_quality))
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-gem")

                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    asyncio.run(service.generate_photo(mode="selfie", intent="午后自拍", include_self=False))
                    asyncio.run(service.generate_photo(mode="take_photo", intent="街景随拍", include_self=False))

                self.assertEqual(captured[0], ("9:16", "4K", "2K", "", ""))
                self.assertEqual(captured[1], ("16:9", "", "2K", "", ""))
            finally:
                storage.close()

    def test_profile_art_style_gender_and_safety_prompt_anchor(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.solis_bridge import SolisBridge

        png = _sample_png((220, 225, 235))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                saved = storage.save_profile(
                    {
                        "scope_key": "default",
                        "name": "男主档案",
                        "art_style": "realistic",
                        "gender": "male",
                        "appearance_text": "五官精致幼态，黑发青年",
                    }
                )
                self.assertEqual(saved["art_style"], "realistic")
                self.assertEqual(saved["gender"], "male")

                # SolisBridge gender inference from pronoun & text
                self.assertEqual(SolisBridge._infer_gender_from_persona("银发", "他"), "male")
                self.assertEqual(SolisBridge._infer_gender_from_persona("年轻男性研究生", ""), "male")
                self.assertEqual(SolisBridge._infer_gender_from_persona("银发", "她"), "female")

                captured_prompts: list[str] = []

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    captured_prompts.append(req.prompt)
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    ref_res = asyncio.run(
                        service.generate_profile_reference(
                            scope_key="default",
                            art_style="realistic",
                            gender="male",
                            appearance_text="五官精致幼态，黑发青年",
                        )
                    )
                    asyncio.run(service.generate_photo(mode="selfie", intent="日常随拍", include_self=True))

                # By default safety_prompt is disabled: no forced anchor & original wording preserved
                self.assertIn("纯白色宽松圆领棉质T恤", captured_prompts[0])
                self.assertNotIn("人物合规与画风锚点", captured_prompts[0])
                self.assertNotIn("成年男性", captured_prompts[0])
                self.assertIn("幼态", captured_prompts[0])
                self.assertNotIn("人物合规与画风锚点", captured_prompts[-1])
                self.assertIn("幼态", captured_prompts[-1])
                self.assertEqual(ref_res["profile"]["appearance_text"], "五官精致幼态，黑发青年")
                tasks = service.list_tasks()
                self.assertTrue(any(t.get("detail") == "头肩图未能生成，仅保留四视图。" for t in tasks))

                # Opt-in enabling injects anchor in photo generation, still not forced in text-to-4-view
                storage.save_settings({"safety_prompt": {"enabled": True}})
                captured_optin: list[str] = []

                async def _fake_gen_optin(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    captured_optin.append(req.prompt)
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen_optin):
                    asyncio.run(
                        service.generate_profile_reference(
                            scope_key="default",
                            art_style="realistic",
                            gender="male",
                            appearance_text="五官精致幼态，黑发青年",
                        )
                    )
                    asyncio.run(service.generate_photo(mode="selfie", intent="日常随拍", include_self=True))

                self.assertNotIn("人物合规与画风锚点", captured_optin[0])
                self.assertNotIn("幼态", captured_optin[0])
                self.assertIn("成年男性", captured_optin[-1])
                self.assertIn("三次元真人摄影质感", captured_optin[-1])
                self.assertNotIn("幼态", captured_optin[-1])
            finally:
                storage.close()

    def test_custom_location_gate_and_home_node_rules(self) -> None:
        from types import SimpleNamespace
        from astrbot_plugin_solis_wardrobe.core.constants import is_home_location
        from astrbot_plugin_solis_wardrobe.core.solis_bridge import SolisBridge

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            bridge = SolisBridge(service)
            try:
                # Default rejects custom names without built-in keywords
                self.assertFalse(is_changeable_location("林间木屋"))
                self.assertFalse(is_home_location("林间木屋"))

                # Custom node_id or keyword rules allow both home & clothing changes
                storage.save_settings(
                    {
                        "solis_sync": {
                            "home_locations": ["cabin_01", "阁楼"],
                            "changeable_locations": ["boutique_x"],
                        }
                    }
                )
                is_home, can_change = bridge._location_flags("林间木屋", node_id="cabin_01")
                self.assertTrue(is_home)
                self.assertTrue(can_change)

                is_home_kw, can_change_kw = bridge._location_flags("顶楼秘密阁楼", node_id="attic_9")
                self.assertTrue(is_home_kw)
                self.assertTrue(can_change_kw)

                is_home_shop, can_change_shop = bridge._location_flags("高定买手空间", node_id="boutique_x")
                self.assertFalse(is_home_shop)
                self.assertTrue(can_change_shop)

                # Connected mock SDK returning custom world nodes
                class _MockSdk:
                    def nodes(self):
                        return [{"id": "cabin_01", "name": "林间木屋"}, {"id": "park_01", "name": "中央公园"}]

                    async def get_state(self, sid):
                        return SimpleNamespace(node_id="cabin_01")

                    def place_text(self, state):
                        return "林间木屋"

                bridge.ext = SimpleNamespace(sdk=_MockSdk())
                with patch.object(SolisBridge, "is_linked", new=property(lambda _self: True)):
                    ctx_data = asyncio.run(bridge.read_solis_context("s1"))
                self.assertTrue(ctx_data["is_home"])
                self.assertTrue(ctx_data["location_changeable"])
                self.assertEqual([n["id"] for n in ctx_data["nodes"]], ["cabin_01", "park_01"])
            finally:
                storage.close()

    def test_solis_bridge_intent_compat_user_image_expand_and_followup(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.solis_bridge import SolisBridge, _extract_action_intent

        self.assertEqual(_extract_action_intent({"target": "和橘猫合影"}), "和橘猫合影")
        self.assertEqual(_extract_action_intent({"text": "阳光下比耶"}), "阳光下比耶")

        png = _sample_png((245, 220, 225))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            user_img_path = root / "cat.png"
            user_img_path.write_bytes(png)

            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            bridge = SolisBridge(service)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                gen_calls: list[dict] = []
                sent_imgs: list[tuple[str, str]] = []
                said_texts: list[tuple[str, str]] = []
                captured_refs: list[int] = []
                captured_intents: list[str] = []

                class _FullSdk:
                    def recent_user_image(self, state, session_id=""):
                        return str(user_img_path)

                    async def get_state(self, sid):
                        return None

                    async def persona_text(self, state, session_id=""):
                        return "温柔活泼的女孩子"

                    async def generate(self, session_id, *, system_prompt, prompt, temperature=None, slot="helper"):
                        gen_calls.append({"slot": slot, "prompt": prompt})
                        if slot == "helper":
                            return "靠在暖光窗边轻抚橘猫头顶微笑合影，日系自然生活光感。"
                        return "刚和这只小橘拍了一张合影，你看是不是超可爱的！"

                    async def send_image(self, session_id, source):
                        sent_imgs.append((session_id, source))
                        return True

                    async def say(self, session_id, text):
                        said_texts.append((session_id, text))
                        return True

                async def _fake_img_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    captured_refs.append(len(req.references))
                    captured_intents.append(req.prompt)
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                sdk = _FullSdk()
                with patch.object(RelayImageProvider, "generate", _fake_img_gen):
                    asyncio.run(
                        bridge._run_background_photo(
                            mode="photo_with_target",
                            intent="合影",
                            fallback_intent="与眼前事物自然同框合影",
                            session_id="s1",
                            location_text="客厅",
                            target_image_source=sdk.recent_user_image(None, "s1"),
                            sdk=sdk,
                        )
                    )

                self.assertGreaterEqual(captured_refs[0], 1)
                self.assertIn("靠在暖光窗边轻抚橘猫头顶微笑合影", captured_intents[0])
                self.assertEqual(len(sent_imgs), 1)
                self.assertEqual(len(said_texts), 1)
                self.assertIn("小橘", said_texts[0][1])
                self.assertEqual([c["slot"] for c in gen_calls], ["helper", "llm"])
            finally:
                storage.close()

    def test_first_person_leg_photo_and_custom_presets_extension_actions(self) -> None:
        from astrbot_plugin_virtual_world.astrbot_plugin_virtual_world.extensions.base import (
            WorldExtension,
            action as ext_action,
        )
        from astrbot_plugin_virtual_world.astrbot_plugin_virtual_world.extensions.schema import ActionSpec
        from astrbot_plugin_solis_wardrobe.core.constants import PHOTO_MODES
        from astrbot_plugin_solis_wardrobe.core.solis_bridge import SolisBridge

        _ActionSpec = ActionSpec
        _WorldExtension = WorldExtension

        self.assertIn("第一人称低头俯拍自己双腿", PHOTO_MODES["leg_photo"]["system_prompt"])

        png = _sample_png((235, 225, 230))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            bridge = SolisBridge(service)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                captured: list[tuple[str, str]] = []

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    captured.append((req.prompt, req.negative_prompt))
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                ref_mid = media.save_bytes("refs", png)
                storage.save_profile(
                    {
                        "scope_key": "default",
                        "name": "测试角色",
                        "art_style": "anime",
                        "appearance_text": "蓝发双马尾，右大腿外侧有淡蓝色月牙纹案",
                        "ref_media_ids": [ref_mid],
                        "primary_ref_media_id": ref_mid,
                    }
                )
                captured_leg: list[tuple[str, str, list[str]]] = []

                async def _fake_gen_leg(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    captured_leg.append((req.prompt, req.negative_prompt, [r.label for r in req.references]))
                    return ImageGenResult(ok=True, image_bytes=png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen_leg):
                    asyncio.run(service.generate_photo(mode="leg_photo", intent="床沿俯拍", include_self=True))
                self.assertIn("第一人称低头俯拍", captured_leg[0][0])
                self.assertIn("严禁画面中出现人脸", captured_leg[0][0])
                self.assertIn("二次元插画风格", captured_leg[0][0])
                self.assertIn("以下为用户提示（最高优先级", captured_leg[0][0])
                self.assertIn("右大腿外侧有淡蓝色月牙纹案", captured_leg[0][0])
                self.assertIn("人脸", captured_leg[0][1])
                self.assertIn("镜子", captured_leg[0][1])
                self.assertTrue(any("腿部/下身特征" in lbl for lbl in captured_leg[0][2]))

                # Add custom preset & disable leg_photo; omitting built-ins in save never deletes built-ins
                saved = storage.save_settings(
                    {
                        "photo_presets": {
                            "selfie": {"enabled": True},
                            "leg_photo": {"enabled": False},
                            "mirror_ootd": {
                                "label": "对镜OOTD",
                                "aspect_ratio": "3:4",
                                "system_prompt": "站在穿衣镜前记录今日完整穿搭。",
                                "action_description": "对镜展示全身穿搭时调用。",
                                "enabled": True,
                            },
                        }
                    }
                )
                presets = saved["photo_presets"]
                self.assertEqual(set(PHOTO_MODES.keys()) <= set(presets.keys()), True)
                self.assertFalse(presets["leg_photo"]["enabled"])
                self.assertIn("mirror_ootd", presets)

                # Disabled preset rejects generation
                with self.assertRaises(RuntimeError):
                    asyncio.run(service.generate_photo(mode="leg_photo", intent="拍腿", include_self=False))

                # Custom preset generates cleanly
                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    rec = asyncio.run(service.generate_photo(mode="mirror_ootd", intent="全身镜自拍", include_self=False))
                self.assertEqual(rec["mode"], "mirror_ootd")

                # Bridge dynamically collects custom actions & hides disabled actions
                registered: dict[str, object] = {}

                class _Bus:
                    ActionSpec = _ActionSpec
                    WorldExtension = _WorldExtension
                    action = staticmethod(ext_action)

                    @staticmethod
                    def on_event(t):
                        return lambda fn: fn

                    @staticmethod
                    def register(ext):
                        registered["ext"] = ext

                    @staticmethod
                    def host():
                        return None

                with patch.dict(sys.modules, {"solis_ext": _Bus}):
                    self.assertTrue(bridge.try_attach())
                    ext = registered["ext"]
                    actions = ext.collect_actions()
                    self.assertIn("wardrobe_custom_mirror_ootd", actions)
                    self.assertEqual(actions["wardrobe_custom_mirror_ootd"].name, "对镜OOTD")
                    hidden = ext.hidden_actions(None)
                    self.assertIn("wardrobe_leg_photo", hidden)

                # Deleting custom preset removes custom key while keeping all 4 built-ins
                saved2 = storage.save_settings({"photo_presets": {"selfie": {"enabled": True}}})
                self.assertNotIn("mirror_ootd", saved2["photo_presets"])
                for bk in PHOTO_MODES:
                    self.assertIn(bk, saved2["photo_presets"])
            finally:
                storage.close()

    def test_chroma_key_portrait_cutout_and_despill(self) -> None:
        from PIL import ImageDraw
        from astrbot_plugin_solis_wardrobe.core.collage import (
            CANVAS_BG,
            crop_portrait_detail_zones,
            keyout_portrait_background_rgba,
        )

        # Synthetic portrait on pure green screen with white dress + enclosed green gem + slight green halo
        img = Image.new("RGB", (180, 240), (0, 255, 0))
        draw = ImageDraw.Draw(img)
        draw.ellipse([70, 20, 110, 60], fill=(245, 220, 210))
        # Slight green-tinted rim around dress to test despill
        draw.rectangle([58, 60, 122, 172], fill=(210, 245, 210))
        draw.rectangle([62, 62, 118, 170], fill=(252, 248, 244))
        # Enclosed sage-green brooch inside white dress -> must remain opaque!
        draw.rectangle([84, 96, 96, 108], fill=(108, 128, 104))
        # Enclosed pure green-screen hole between two legs & shoes -> must be keyed out!
        draw.rectangle([70, 172, 82, 224], fill=(242, 215, 205))
        draw.rectangle([98, 172, 110, 224], fill=(242, 215, 205))
        draw.rectangle([70, 220, 110, 230], fill=(240, 228, 220))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        rgba_bytes = keyout_portrait_background_rgba(buf.getvalue())
        with Image.open(io.BytesIO(rgba_bytes)) as cut:
            self.assertEqual(cut.mode, "RGBA")
            # Corner green screen is transparent
            self.assertEqual(cut.getpixel((5, 5))[3], 0)
            # Enclosed green-screen hole between legs is ALSO transparent
            self.assertEqual(cut.getpixel((90, 195))[3], 0)
            # White dress body is solid opaque
            self.assertEqual(cut.getpixel((90, 130))[3], 255)
            # Enclosed green gem is protected (opaque!)
            self.assertEqual(cut.getpixel((90, 102))[3], 255)
            # Rim green tint is despilled cleanly
            rx, gx, bx, ax = cut.getpixel((59, 100))
            if ax > 0:
                self.assertLessEqual(gx - max(rx, bx), 6)

        # Detail zones crop onto solid ivory background
        zones = crop_portrait_detail_zones(rgba_bytes)
        self.assertEqual(set(zones.keys()), {"face", "attire", "lower"})
        with Image.open(io.BytesIO(zones["face"])) as face_im:
            self.assertEqual(face_im.mode, "RGB")
            self.assertEqual(face_im.getpixel((2, 2)), CANVAS_BG)

        # Verify dynamic backdrop selection avoids garment colors
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                g_mid = media.save_bytes("garments", _sample_png((40, 180, 70)))
                g_item = storage.save_garment(
                    {
                        "name": "森林绿连衣裙",
                        "slot": "dress",
                        "media_id": g_mid,
                        "color_family": "green",
                        "dominant_hex": "#28B446",
                    }
                )
                green_outfit = storage.save_outfit({"name": "绿裙套装"}, {"dress": g_item["id"]})
                prompts_seen: list[str] = []

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    prompts_seen.append(req.prompt)
                    return ImageGenResult(ok=True, image_bytes=buf.getvalue(), ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    asyncio.run(service.generate_tryon_for_outfit(green_outfit["id"]))
                    asyncio.run(service.generate_tryon_for_outfit(green_outfit["id"]))
                self.assertNotIn("#FF0000", prompts_seen[0])
                self.assertNotIn("#00FF00", prompts_seen[0])
                self.assertIn("【本次专属置景与光影策划】", prompts_seen[0])
                self.assertIn("人物姿态：", prompts_seen[0])
                self.assertIn("人物姿态：", prompts_seen[1])
                p0 = prompts_seen[0].split("人物姿态：", 1)[1].splitlines()[0]
                p1 = prompts_seen[1].split("人物姿态：", 1)[1].splitlines()[0]
                self.assertNotEqual(p0, p1)
                s0 = prompts_seen[0].split("局部置景：", 1)[1].splitlines()[0]
                s1 = prompts_seen[1].split("局部置景：", 1)[1].splitlines()[0]
                self.assertNotEqual(s0, s1)
            finally:
                storage.close()

    def test_chroma_key_shadowed_green_in_blue_hair(self) -> None:
        from PIL import ImageDraw
        from astrbot_plugin_solis_wardrobe.core.collage import keyout_portrait_background_rgba

        img = Image.new("RGB", (200, 240), (0, 255, 0))
        draw = ImageDraw.Draw(img)
        # Dark blue hair halo enclosing shadowed greenscreen pockets
        draw.rectangle([45, 25, 155, 130], fill=(52, 82, 148))
        # Shadowed dark green pocket & blue-shifted shadowed green pocket inside wavy blue hair
        draw.rectangle([58, 52, 76, 86], fill=(38, 170, 72))
        draw.rectangle([122, 54, 140, 88], fill=(62, 168, 112))
        # Cream dress below hair
        draw.rectangle([70, 120, 130, 210], fill=(250, 244, 236))

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        rgba_bytes = keyout_portrait_background_rgba(buf.getvalue())
        with Image.open(io.BytesIO(rgba_bytes)) as cut:
            self.assertEqual(cut.mode, "RGBA")
            # Exterior green background transparent
            self.assertEqual(cut.getpixel((6, 6))[3], 0)
            # Both shadowed / blue-shifted green pockets inside hair transparent
            self.assertEqual(cut.getpixel((67, 69))[3], 0)
            self.assertEqual(cut.getpixel((131, 70))[3], 0)
            # Blue hair & cream dress stay 100% opaque
            self.assertEqual(cut.getpixel((95, 65))[3], 255)
            self.assertEqual(cut.getpixel((100, 165))[3], 255)

    def test_green_transmission_preserves_partial_coverage(self):
        from astrbot_plugin_solis_wardrobe.core.collage import keyout_portrait_background_rgba
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (300, 220), (0, 255, 0))
        draw = ImageDraw.Draw(im)
        draw.rectangle((40, 40, 250, 170), fill=(85, 195, 105))
        draw.line((140, 40, 140, 170), fill=(32, 30, 54), width=5)
        draw.rectangle((170, 80, 215, 130), fill=(0, 255, 0))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        with Image.open(io.BytesIO(keyout_portrait_background_rgba(buf.getvalue()))) as cut:
            r, g, b, a = cut.getpixel((90, 90))
            self.assertTrue(130 < a < 180)
            self.assertLessEqual(g, max(r, b) + 2)
            self.assertEqual(cut.getpixel((140, 100))[3], 255)
            self.assertEqual(cut.getpixel((190, 100))[3], 0)
            self.assertEqual(cut.getpixel((2, 2))[3], 0)

    def test_live_local_queue_separates_wait_and_persists_samples(self):
        from astrbot_plugin_solis_wardrobe.core import collage
        async def exercise(service):
            tid = service._start_task("recut", "test")
            with collage._IMAGE_WORK_LOCK:
                job = asyncio.create_task(service._denoise(tid, _sample_png(), "medium"))
                for _ in range(100):
                    if "去噪等待" in service.list_tasks()[0]["active_steps"]:
                        break
                    await asyncio.sleep(.01)
                self.assertIn("等待本地处理", service.list_tasks()[0]["stage"])
                await asyncio.sleep(.08)
            await asyncio.wait_for(job, 5)
            item = service.list_tasks()[0]
            self.assertFalse(item["active_steps"])
            self.assertGreaterEqual(item["timings_seconds"]["去噪等待"], .07)
            elapsed, wait = service.storage.kv_get("denoise_samples_v1")["medium"][-1]
            self.assertEqual(elapsed, item["timings_seconds"]["去噪"])
            self.assertEqual(wait, item["timings_seconds"]["去噪等待"])
        with tempfile.TemporaryDirectory() as td:
            storage = WardrobeStorage(Path(td) / "w.db")
            try:
                asyncio.run(exercise(WardrobeService(storage, MediaStore(Path(td) / "m"))))
            finally:
                storage.close()

    def test_shared_image_limit_resize_and_cancel(self):
        from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenRequest, ImageGenResult

        async def exercise(service):
            started = []
            release = asyncio.Event()

            async def generate(provider, req):
                started.append(req.prompt)
                await release.wait()
                return ImageGenResult(ok=True, image_bytes=b"ok")

            async def resize(n):
                service.storage.save_settings({"runtime": {"max_concurrency": n}})
                await service.notify_image_limit_changed()
                await asyncio.sleep(0)

            with patch.object(RelayImageProvider, "generate", generate):
                await resize(1)
                jobs = [asyncio.create_task(service._generate_image_with_failover(
                    role, ImageGenRequest(prompt=str(i))))
                    for i, role in enumerate(("photo", "extract", "photo", "extract"))]
                await asyncio.sleep(0)
                self.assertEqual(started, ["0"])
                await resize(2)
                self.assertEqual(started, ["0", "1"])
                await resize(1)
                jobs[0].cancel()
                jobs[3].cancel()
                await asyncio.gather(jobs[0], jobs[3], return_exceptions=True)
                self.assertEqual(started, ["0", "1"])
                release.set()
                await asyncio.wait_for(asyncio.gather(jobs[1], jobs[2]), 2)
                self.assertEqual(started, ["0", "1", "2"])
                self.assertEqual(service._images_running, 0)

        with tempfile.TemporaryDirectory() as td:
            storage = WardrobeStorage(Path(td) / "w.db")
            try:
                asyncio.run(exercise(WardrobeService(storage, MediaStore(Path(td) / "m"))))
            finally:
                storage.close()

    def test_multi_provider_photo_pool_failover_and_mask_preserve(self) -> None:
        from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenRequest, ImageGenResult

        ok_png = _sample_png((240, 200, 210))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo_pool": [
                                {
                                    "id": "p_one",
                                    "name": "主供应商",
                                    "enabled": True,
                                    "protocol": "openai_chat_image",
                                    "base_url": "https://p1.example.com/v1",
                                    "api_key": "sk-secret-1111",
                                    "model": "model-p1",
                                },
                                {
                                    "id": "p_two",
                                    "name": "备用供应商",
                                    "enabled": True,
                                    "protocol": "gemini_native",
                                    "base_url": "https://p2.example.com",
                                    "api_key": "sk-secret-2222",
                                    "model": "model-p2",
                                },
                            ]
                        }
                    }
                )
                # Verify per-entry masked API keys preserved when saving masked placeholders
                re_saved = storage.save_settings(
                    {
                        "providers": {
                            "photo_pool": [
                                {
                                    "id": "p_one",
                                    "name": "主供应商",
                                    "enabled": True,
                                    "protocol": "openai_chat_image",
                                    "base_url": "https://p1.example.com/v1",
                                    "api_key": "••••1111",
                                    "model": "model-p1",
                                },
                                {
                                    "id": "p_two",
                                    "name": "备用供应商",
                                    "enabled": True,
                                    "protocol": "gemini_native",
                                    "base_url": "https://p2.example.com",
                                    "api_key": "__KEEP__",
                                    "model": "model-p2",
                                },
                            ]
                        }
                    }
                )
                pool = re_saved["providers"]["photo_pool"]
                self.assertEqual(pool[0]["api_key"], "sk-secret-1111")
                self.assertEqual(pool[1]["api_key"], "sk-secret-2222")

                tried_models: list[str] = []

                async def _mock_gen(self_prov, req):
                    tried_models.append(self_prov.config.model)
                    if self_prov.config.model == "model-p1":
                        return ImageGenResult(ok=False, error="503 overloaded", provider_label="model-p1")
                    return ImageGenResult(ok=True, image_bytes=ok_png, ext="png", provider_label="model-p2")

                with patch.object(RelayImageProvider, "generate", _mock_gen):
                    res = asyncio.run(service._generate_image_with_failover("photo", ImageGenRequest(prompt="test")))
                self.assertTrue(res.ok)
                self.assertEqual(tried_models, ["model-p1", "model-p2"])
                self.assertEqual(res.provider_label, "model-p2")
            finally:
                storage.close()

    def test_custom_safety_prompt_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "safety_prompt": {
                            "enabled": True,
                            "anchor_template": "【自定义合规】{gender_desc} / {style_desc}",
                            "replacements": [{"from": "测试敏感词", "to": "温和优雅表述"}],
                        }
                    }
                )
                prof = {"art_style": "anime", "gender": "female"}
                anchor = service._identity_anchor(prof)
                self.assertIn("【自定义合规】成年女性", anchor)
                self.assertEqual(service._sanitize_prompt("包含测试敏感词的句子"), "包含温和优雅表述的句子")

                storage.save_settings({"safety_prompt": {"enabled": False}})
                self.assertEqual(service._identity_anchor(prof), "")
                self.assertEqual(service._sanitize_prompt("包含测试敏感词的句子"), "包含测试敏感词的句子")
            finally:
                storage.close()

    def test_photo_retention_archive_trash_and_physical_purge(self) -> None:
        import time

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings({"runtime": {"max_photos": 10, "archive_retention_days": 14}})
                recs: list[dict[str, Any]] = []
                for idx in range(5):
                    mid = media.save_bytes("photos", _sample_png((100 + idx * 20, 120, 140)))
                    rec = storage.add_photo(
                        session_id="s1",
                        outfit_id="",
                        mode="selfie",
                        media_id=mid,
                        intent=f"shot_{idx}",
                    )
                    # Backdate created_at sequentially so ordering is deterministic
                    with storage._lock:
                        storage._conn.execute(
                            "UPDATE photos SET created_at = ? WHERE id = ?",
                            (1000.0 + idx * 10.0, rec["id"]),
                        )
                        storage._conn.commit()
                    recs.append(rec)

                # Enforce cap=3 directly and verify 2 oldest became archived while 3 stayed active
                storage.save_settings({"runtime": {"max_photos": 3}})
                with storage._lock:
                    storage._conn.execute("UPDATE photos SET status = 'active', archived_at = 0.0")
                    storage._conn.commit()
                archived_cnt = storage.enforce_photo_cap(3)
                self.assertEqual(archived_cnt, 2)
                counts = storage.photo_counts()
                self.assertEqual(counts, {"active": 3, "archived": 2})

                # Soft-delete 1 active photo -> moves directly into unified archive
                self.assertTrue(storage.delete_photo(recs[4]["id"]))
                self.assertEqual(storage.photo_counts(), {"active": 2, "archived": 3})

                # Restore 1 cap-archived photo -> back to active
                archived_rows = storage.list_photos(status="archived")
                self.assertEqual(len(archived_rows), 3)
                deleted_arch = archived_rows[0]
                keep_arch = archived_rows[1]
                expire_arch = archived_rows[2]
                self.assertTrue(storage.restore_photo(keep_arch["id"]))
                self.assertEqual(storage.photo_counts()["active"], 3)

                # Backdate remaining archived photo > 14 days and trigger auto-purge -> deletes DB + local file
                old_ts = time.time() - 15.5 * 86400.0
                with storage._lock:
                    storage._conn.execute(
                        "UPDATE photos SET archived_at = ? WHERE id = ?",
                        (old_ts, expire_arch["id"]),
                    )
                    storage._conn.commit()
                self.assertTrue(media.exists(expire_arch["media_id"]))
                auto_res = service.purge_expired_archives()
                self.assertEqual(auto_res["deleted_records"], 1)
                self.assertEqual(auto_res["removed_files"], 1)
                self.assertFalse(media.exists(expire_arch["media_id"]))

                # Manual purge archived -> deletes DB + local file while keeping active photos intact
                del_mid = deleted_arch["media_id"]
                self.assertTrue(media.exists(del_mid))
                man_res = service.manual_purge_photos(status="archived")
                self.assertEqual(man_res["deleted_records"], 1)
                self.assertEqual(man_res["removed_files"], 1)
                self.assertFalse(media.exists(del_mid))
                self.assertTrue(media.exists(recs[2]["media_id"]))
                self.assertEqual(storage.photo_counts(), {"active": 3, "archived": 0})
            finally:
                storage.close()

    def test_red_chroma_key_and_smart_backdrop_selection(self) -> None:
        from PIL import ImageDraw
        from astrbot_plugin_solis_wardrobe.core.collage import (
            choose_optimal_chroma_screen,
            keyout_portrait_background_rgba,
        )

        # Synthetic portrait on pure red (#FF0000) chroma-key screen with skin, pastel pink bow, and blue hair
        img = Image.new("RGB", (200, 240), (255, 0, 0))
        draw = ImageDraw.Draw(img)
        # Warm skin face (must stay opaque!)
        draw.ellipse([75, 24, 125, 74], fill=(248, 220, 206))
        # Dark blue hair framing face + enclosed pure red hair pocket
        draw.rectangle([52, 24, 78, 126], fill=(52, 82, 148))
        draw.rectangle([122, 24, 148, 126], fill=(52, 82, 148))
        draw.rectangle([58, 70, 72, 102], fill=(228, 18, 22))
        # Pastel pink ribbon (must stay opaque despite red channel dominance!)
        draw.rectangle([86, 82, 114, 102], fill=(242, 186, 200))
        # Cream dress & enclosed red pocket between legs
        draw.rectangle([72, 104, 128, 175], fill=(250, 245, 238))
        draw.rectangle([75, 175, 88, 225], fill=(242, 214, 202))
        draw.rectangle([112, 175, 125, 225], fill=(242, 214, 202))
        draw.rectangle([75, 220, 125, 230], fill=(240, 235, 230))

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        rgba_bytes = keyout_portrait_background_rgba(buf.getvalue())
        with Image.open(io.BytesIO(rgba_bytes)) as cut:
            self.assertEqual(cut.mode, "RGBA")
            # Exterior & enclosed red screen cleared
            self.assertEqual(cut.getpixel((6, 6))[3], 0)
            self.assertEqual(cut.getpixel((65, 86))[3], 0)
            self.assertEqual(cut.getpixel((100, 195))[3], 0)
            # Warm skin, pastel pink bow, blue hair & cream dress stay 100% opaque
            self.assertEqual(cut.getpixel((100, 48))[3], 255)
            self.assertEqual(cut.getpixel((100, 92))[3], 255)
            self.assertEqual(cut.getpixel((135, 60))[3], 255)
            self.assertEqual(cut.getpixel((100, 140))[3], 255)

        # Smart backdrop selection considers outfit colors + persona hair/ref colors
        # Pink/purple outfit -> magenta/red penalized heavily -> selects green or blue
        key1, spec1 = choose_optimal_chroma_screen({"pink", "purple"}, {"blue"})
        self.assertEqual(key1, "green")
        self.assertTrue(spec1)
        # Blue hair with a green outfit: avoid both colors and red spill.
        key2, spec2 = choose_optimal_chroma_screen({"green", "white"}, {"blue"})
        self.assertEqual(key2, "magenta")
        self.assertIn("#FF00FF", spec2)

    def test_request_metadata_uses_provider_options_without_retry(self):
        from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
        provider = RelayImageProvider(ProviderConfig(protocol='openai_images', base_url='https://example.invalid',
            model='image', api_key='mock', default_resolution='4K', default_quality='xhigh'))
        request = ImageGenRequest(prompt='test', aspect_ratio='4:3')
        with patch.object(provider, '_gen_openai_images', return_value=ImageGenResult(ok=True, image_bytes=_sample_png())) as gen:
            result = asyncio.run(provider.generate(request))
        gen.assert_awaited_once()
        self.assertEqual(result.request_info['size'], '3312x2480')
        self.assertEqual(result.request_info['quality'], 'xhigh')
        request.resolution = '2K'
        self.assertEqual(provider._image_options(request)[2], '2048x1536')

    def test_repeat_layout_does_not_mirror_or_force_empty_scene(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / 'w.db')
            try:
                svc = WardrobeService(storage, MediaStore(root / 'm'))
                self.assertEqual(svc._vary_layout('left'), 'left')
                self.assertIn(svc._vary_layout('left'), ('center','wrap','steps'))
                self.assertEqual(svc._vary_layout(''), '')
            finally:
                storage.close()

    def test_custom_scene_survives_unavailable_planner(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            try:
                service = WardrobeService(storage, MediaStore(root / "m"))
                service._recent_tryon_scenes.append("极地博物馆")
                with patch.object(service, "_call_text_llm", return_value="invalid") as call:
                    plan, tag, screen, layout = asyncio.run(service._plan_tryon_art_direction(
                        {}, [], extra_note="极地博物馆"))
                self.assertEqual(layout, "")
                self.assertEqual(tag, "极地博物馆")
                self.assertEqual(screen, "")
                self.assertIn("用户指定场景", plan)
                self.assertNotIn("最近已用过", call.await_args.args[0])
            finally:
                storage.close()

    def test_tryon_empty_backing_and_no_scene_preference(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            try:
                service = WardrobeService(storage, MediaStore(root / "m"))
                note = "只画人物，发后留空，禁止添加布景"
                reply = json.dumps({"scene": "人物四周留白", "hair_backing": "", "screen": "blue"})
                with patch.object(service, "_call_text_llm", return_value=reply) as call:
                    plan, _, screen, layout = asyncio.run(service._plan_tryon_art_direction({}, [], extra_note=note))
                call.assert_awaited_once()
                self.assertIn(note, call.await_args.args[0])
                self.assertEqual(layout, "")
                self.assertEqual(plan, "局部置景：人物四周留白")
                self.assertEqual(screen, "blue")
            finally:
                storage.close()

    def test_tryon_floating_diorama_and_poster_meta_single_vlm_call(self) -> None:
        from PIL import ImageDraw

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            },
                            "vision": {
                                "source": "astrbot",
                                "astrbot_provider_id": "openai/qwen-vl",
                            },
                        }
                    }
                )
                install_starter_wardrobe(storage, media)
                target = storage.list_outfits()[0]
                vlm_calls = 0
                text_plan_calls = 0

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    self.assertEqual(req.aspect_ratio, "4:3")
                    self.assertIn("华丽多层次局部主题置景", req.prompt)
                    self.assertTrue(req.prompt.startswith("【构图优先】"))
                    self.assertIn("微景浮岛", req.prompt)
                    self.assertIn("四角全空", req.prompt)
                    self.assertIn("【本次专属置景与光影策划】", req.prompt)
                    self.assertIn("复古拱窗切面", req.prompt)
                    screen = "#FF00FF" if text_plan_calls == 1 else "#0044FF"
                    self.assertIn(screen, req.prompt)
                    self.assertLess(req.prompt.index(screen), req.prompt.index("【前景与底色分离】"))
                    self.assertIn("半透明材质仍是完整连续的前景", req.prompt)
                    self.assertIn("尽量避开底色及其相近色", req.prompt)
                    self.assertIn("【前后景关系】", req.prompt)
                    self.assertIn("无常春藤的玻璃工坊与翠竹投影", req.prompt)
                    self.assertIn("无景只画人物", req.prompt)
                    self.assertIn("透出后方色彩与结构", req.prompt)
                    self.assertIn("【发丝精绘】", req.prompt)
                    self.assertIn("不照描参考图", req.prompt)
                    self.assertIn("左右最外侧飞发至最低发梢", req.prompt)
                    if text_plan_calls == 1:
                        self.assertIn("空间构图·左高右低", req.prompt)
                        self.assertEqual(req.references[-2].label, "套装单品拼图参考板")
                        self.assertEqual(Image.open(io.BytesIO(req.references[-1].raw_bytes)).size, (640, 480))
                        self.assertIn("发后实体置景：垂帘宽于两侧发梢", req.prompt)
                    else:
                        self.assertNotIn("空间构图·", req.prompt)
                        self.assertEqual(req.references[-1].label, "套装单品拼图参考板")
                        self.assertNotIn("发后实体置景：", req.prompt)
                    self.assertIn("遮挡的手指不必露出", req.prompt)
                    self.assertIn("悬空手掌", req.negative_prompt)
                    im = Image.new("RGB", (800, 600), (255, 0, 255))
                    dr = ImageDraw.Draw(im)
                    dr.rectangle([260, 60, 540, 540], fill=(245, 225, 215))
                    b = io.BytesIO()
                    im.save(b, format="PNG")
                    return ImageGenResult(ok=True, image_bytes=b.getvalue(), ext="png", provider_label="mock")

                async def _fake_vlm(pid: str, prompt: str, path: str) -> str:
                    nonlocal vlm_calls, text_plan_calls
                    if not path:
                        text_plan_calls += 1
                        self.assertIn("无常春藤的玻璃工坊与翠竹投影", prompt)
                        self.assertIn("单品主色", prompt)
                        self.assertIn("发丝后方的景物", prompt)
                        self.assertIn("最低发梢", prompt)
                        self.assertIn("透明物后景", prompt)
                        self.assertIn("左右手分别在做什么", prompt)
                        return json.dumps(
                            {
                                "tag": "复古拱窗切面",
                                "screen": "magenta" if text_plan_calls == 1 else "blue",
                                "layout": "left" if text_plan_calls == 1 else "none",
                                "hair_backing": "垂帘宽于两侧发梢" if text_plan_calls == 1 else None,
                                "scene": "半扇复古拱窗切面与午后斜光",
                                "pose": "侧身倚窗回眸",
                                "lighting": "通透斜射暖光",
                            },
                            ensure_ascii=False,
                        )
                    vlm_calls += 1
                    return json.dumps(
                        {
                            "face": [0.42, 0.10, 0.58, 0.28],
                            "attire": [0.36, 0.28, 0.64, 0.62],
                            "lower": [0.38, 0.60, 0.62, 0.90],
                            "theme_zh": "云莓轻眠曲超长裁切",
                            "theme_en": "Cloud Berry Soft Dream Extra",
                            "keywords": ["SOFT", "COZY", "PASTEL", "EXTRA"],
                            "poster_style": "romantic_serif",
                            "accent_hex": "#e8a0b0",
                        },
                        ensure_ascii=False,
                    )

                service.astrbot_vision_callback = _fake_vlm
                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    updated = asyncio.run(service.generate_tryon_for_outfit(target["id"], extra_note="无常春藤的玻璃工坊与翠竹投影"))

                self.assertEqual(text_plan_calls, 1)
                self.assertEqual(vlm_calls, 1)
                current = next(o for o in storage.list_outfits() if o["id"] == target["id"])
                self.assertEqual(current["detail_boxes"]["face"], [0.42, 0.10, 0.58, 0.28])
                saved = storage.find_photo_by_media(target["id"], updated["tryon_media_id"])
                self.assertEqual(saved["extra"]["pixel_sizes"]["source"], [800, 600])
                self.assertEqual(saved["extra"]["pixel_sizes"]["result"], [800, 600])
                pm = updated.get("poster_meta") or {}
                self.assertEqual(len(pm.get("theme_zh", "")), 5)
                self.assertEqual(pm.get("theme_zh"), "云莓轻眠曲")
                self.assertEqual(pm.get("theme_en"), "CLOUD BERRY SOFT DREAM")
                self.assertEqual(len(pm.get("keywords") or []), 3)
                self.assertEqual(pm.get("poster_style"), "romantic_serif")
                self.assertEqual(pm.get("accent_hex"), "#E8A0B0")
                reloaded = storage.get_outfit(target["id"])
                self.assertEqual(reloaded["poster_meta"], pm)
                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    redraw = asyncio.run(service.generate_tryon_for_outfit(target["id"], extra_note="无常春藤的玻璃工坊与翠竹投影"))
                self.assertEqual(redraw["poster_meta"], pm)
                self.assertEqual(vlm_calls, 2)
                self.assertEqual(text_plan_calls, 2)
            finally:
                storage.close()

    def test_headshot_failure_and_single_request_compatibility(self):
        from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            service = WardrobeService(storage, MediaStore(root / "media"))
            calls = []

            async def fake(role, req):
                calls.append(req.aspect_ratio)
                if req.aspect_ratio == "1:1":
                    return ImageGenResult(ok=False, error="headshot unavailable")
                return ImageGenResult(ok=True, image_bytes=_sample_png())

            try:
                with patch.object(service, "_try_image_providers", fake):
                    preview = asyncio.run(service.generate_profile_reference(
                        reference_images=[(_sample_png(), "image/png")], save_to_profile=False))
                    self.assertTrue(preview["warning"])
                    self.assertTrue(service.media.exists(preview["media_id"]))
                    self.assertEqual(storage.get_profile()["ref_media_ids"], [])
                    self.assertCountEqual(calls, ["16:9", "1:1"])
                    calls.clear()
                    single = asyncio.run(service.generate_profile_reference(
                        appearance_text="银发", include_headshot=False))
                    self.assertEqual(calls, ["16:9"])
                    self.assertFalse(single["warning"])
            finally:
                storage.close()

    def test_generate_profile_ref_from_reference_image(self) -> None:
        src_png = _sample_png((110, 140, 210))
        turnaround_png = _sample_png((244, 242, 238))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                storage.save_settings(
                    {
                        "providers": {
                            "photo": {
                                "protocol": "openai_chat_image",
                                "base_url": "https://relay.example.com/v1",
                                "api_key": "sk-test",
                                "model": "img-model",
                            }
                        }
                    }
                )
                src_mid1 = media.save_bytes("refs", src_png)
                src_mid2 = media.save_bytes("refs", _sample_png((80, 110, 190)))
                src_mid3 = media.save_bytes("refs", _sample_png((60, 90, 170)))
                stale_desc = "旧角色虎鲸发夹半厚涂设定"
                storage.save_profile(
                    {
                        "scope_key": "default",
                        "name": "参考图档案",
                        "appearance_text": stale_desc,
                        "style_prompt": "旧的2.5D半厚涂质感",
                        "ref_media_ids": [src_mid1, src_mid2, src_mid3],
                        "primary_ref_media_id": src_mid1,
                    }
                )
                captured: dict[str, Any] = {}

                async def _fake_gen(self_prov, req):
                    from astrbot_plugin_solis_wardrobe.providers.image_provider import ImageGenResult
                    if req.aspect_ratio == "1:1":
                        captured["head_refs"] = len(req.references)
                        return ImageGenResult(ok=True, image_bytes=_sample_png((9, 11, 13)), ext="png", provider_label="mock-img")
                    captured["aspect_ratio"] = req.aspect_ratio
                    captured["ref_count"] = len(req.references)
                    captured["prompt"] = req.prompt
                    return ImageGenResult(ok=True, image_bytes=turnaround_png, ext="png", provider_label="mock-img")

                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    res = asyncio.run(
                        service.generate_profile_reference(
                            source_media_ids=[src_mid1, src_mid2, src_mid3],
                            set_as_primary=True,
                        )
                    )
                self.assertEqual(captured["aspect_ratio"], "16:9")
                self.assertEqual(captured["ref_count"], 3)
                self.assertEqual(captured["head_refs"], 3)
                self.assertTrue(res["headshot_media_id"])
                self.assertEqual(service._collect_profile_references(res["profile"])[1].raw_bytes, media.read_bytes(res["headshot_media_id"]))
                self.assertIn("四视图", captured["prompt"])
                self.assertIn("以图生四视图一致性约束", captured["prompt"])
                self.assertNotIn("纯正二次元平涂", captured["prompt"])
                # Stale text & style must not pollute image-guided turnaround prompt, yet stay saved in profile
                self.assertNotIn("虎鲸发夹", captured["prompt"])
                self.assertNotIn("半厚涂质感", captured["prompt"])
                self.assertNotIn("人物合规与画风锚点", captured["prompt"])
                self.assertEqual(res["profile"]["appearance_text"], stale_desc)
                self.assertEqual(res["profile"]["primary_ref_media_id"], res["media_id"])

                # Primary reference must always sort to index 0
                reloaded = storage.get_profile("default")
                self.assertEqual(reloaded["ref_media_ids"][0], reloaded["primary_ref_media_id"])

                # Non-destructive turnaround generation with independent upload + supplementary note
                existing_refs = list(reloaded["ref_media_ids"])
                with patch.object(RelayImageProvider, "generate", _fake_gen):
                    nd_res = asyncio.run(
                        service.generate_profile_reference(
                            reference_images=[(src_png, "image/png")],
                            extra_note="右小腿外侧有蓝色星芒纹身",
                            save_to_profile=False,
                        )
                    )
                self.assertFalse(nd_res["saved_to_profile"])
                self.assertTrue(media.exists(nd_res["media_id"]))
                self.assertEqual(storage.get_profile("default")["ref_media_ids"], existing_refs)
                self.assertEqual(captured["ref_count"], 1)
                self.assertIn("以下为用户提示（最高优先级", captured["prompt"])
                self.assertIn("右小腿外侧有蓝色星芒纹身", captured["prompt"])
                self.assertEqual(captured["head_refs"], 1)
                self.assertTrue(nd_res["headshot_media_id"])
                saved = storage.save_profile({k:v for k,v in reloaded.items() if k != "headshots"})
                self.assertEqual(saved["headshots"], reloaded["headshots"])
                storage.save_profile({**saved, "ref_media_ids": [src_mid2]})
                self.assertNotIn(res["headshot_media_id"], storage.referenced_media_ids())
            finally:
                storage.close()

    def test_collectible_cards_roundtrip_truncation_and_media_assets(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.cards import (
            import_card_bytes,
            inspect_card_bytes,
            render_garment_card_bytes,
            render_outfit_card_bytes,
        )
        from astrbot_plugin_solis_wardrobe.core.constants import MAX_AUTHOR_NAME_LEN

        png = _sample_png((180, 150, 200))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            try:
                install_starter_wardrobe(storage, media)
                g0 = storage.list_garments()[0]
                o0 = storage.list_outfits()[0]
                overlong_author = "超级超级非常特别长的设计师署名文字超过二十个字符上限"

                # Garment cards across all 6 numbered styles + legacy alias compatibility
                for st in ("style_1", "style_2", "style_3", "style_4", "style_5", "style_6", "atelier_ivory", "velvet_noir", "gallery_grid"):
                    card_bytes = render_garment_card_bytes(
                        g0,
                        media,
                        style=st,
                        subtitle_override="CUSTOM GARMENT SUB",
                        author_name=overlong_author,
                        show_author=True,
                        slot_defs=storage.get_slot_defs(),
                    )
                    self.assertTrue(card_bytes.startswith(b"\x89PNG"))
                    pv = inspect_card_bytes(card_bytes)
                    self.assertEqual(pv["card_type"], "garment")
                    self.assertEqual(pv["name"], g0["name"])
                    self.assertEqual(len(pv["author_name"]), MAX_AUTHOR_NAME_LEN)

                before_g_count = len(storage.list_garments())
                g_card = render_garment_card_bytes(
                    g0, media, style="style_3", author_name=overlong_author, show_author=True, slot_defs=storage.get_slot_defs()
                )
                # Inspect must NOT mutate DB
                inspect_card_bytes(g_card)
                self.assertEqual(len(storage.list_garments()), before_g_count)
                # Import writes garment with truncated author_name
                g_imp = import_card_bytes(g_card, storage, media)
                self.assertEqual(g_imp["card_type"], "garment")
                self.assertEqual(g_imp["garments"], 1)
                new_g = storage.get_garment(g_imp["imported_garment_ids"][0])
                self.assertEqual(len(new_g["author_name"]), MAX_AUTHOR_NAME_LEN)
                self.assertEqual(new_g["source"], "card_import")

                # Outfit card with wide transparent-margin cutout portrait auto-trim + layered 1:1 preview across all 5 styles
                from PIL import ImageDraw
                from astrbot_plugin_solis_wardrobe.core.cards import render_card_preview_layers

                cutout_buf = io.BytesIO()
                cutout_img = Image.new("RGBA", (800, 600), (0, 0, 0, 0))
                ImageDraw.Draw(cutout_img).rectangle([310, 180, 490, 460], fill=(220, 140, 160, 255))
                cutout_img.save(cutout_buf, format="PNG")
                tryon_mid = media.save_bytes("tryon", cutout_buf.getvalue())
                o0_with_tryon = {**o0, "tryon_media_id": tryon_mid}
                for st in ("style_1", "style_2", "style_3", "style_4", "style_5", "style_6"):
                    layers = render_card_preview_layers(
                        kind="outfit",
                        target_obj=o0_with_tryon,
                        media=media,
                        style=st,
                        visual_mode="tryon",
                        title_override="自定义限定套装名",
                        subtitle_override="MIDNIGHT SERENADE",
                        author_name=overlong_author,
                        show_author=True,
                        model_name="测试模特",
                        show_model=True,
                        feather_px=14.0,
                        slot_defs=storage.get_slot_defs(),
                    )
                    self.assertTrue(layers["bg_url"].startswith("data:image/webp;base64,"))
                    self.assertTrue(layers["hero_url"].startswith("data:image/webp;base64,"))
                    self.assertTrue(layers["fg_url"].startswith("data:image/webp;base64,"))
                    self.assertGreater(layers["metrics"]["base_w_pct"], 0)
                    o_card = render_outfit_card_bytes(
                        o0_with_tryon,
                        media,
                        style=st,
                        visual_mode="tryon",
                        title_override="自定义限定套装名",
                        subtitle_override="MIDNIGHT SERENADE",
                        author_name=overlong_author,
                        show_author=True,
                        model_name="测试角色模特名超长截断测试用名字超过二十字符",
                        show_model=True,
                        crop_zoom=1.35,
                        crop_x=0.15,
                        crop_y=-0.2,
                        feather_px=14.0,
                        slot_defs=storage.get_slot_defs(),
                    )
                    self.assertTrue(o_card.startswith(b"\x89PNG"))
                o_pv = inspect_card_bytes(o_card)
                self.assertEqual(o_pv["card_type"], "outfit")
                self.assertEqual(o_pv["name"], "自定义限定套装名")
                self.assertEqual(len(o_pv["author_name"]), MAX_AUTHOR_NAME_LEN)
                self.assertEqual(len(o_pv["model_name"]), MAX_AUTHOR_NAME_LEN)
                o_imp = import_card_bytes(o_card, storage, media)
                self.assertEqual(o_imp["outfits"], 1)
                new_o = storage.get_outfit(o_imp["imported_outfit_id"])
                self.assertIsNotNone(new_o)
                self.assertEqual(len(new_o["author_name"]), MAX_AUTHOR_NAME_LEN)

                # Plain PNG without embedded metadata raises clear error
                with self.assertRaises(ValueError):
                    inspect_card_bytes(png)

                # Media assets listing includes newly uploaded files
                r1 = media.save_bytes("refs", png)
                assets = media.list_assets(categories=("refs",))
                self.assertTrue(any(a["media_id"] == r1 for a in assets))
            finally:
                storage.close()

    def test_batch_garment_update_delete_and_font_status(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.collage import check_cjk_font_status

        fs = check_cjk_font_status()
        self.assertIn("ok", fs)
        self.assertIn("hint", fs)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            try:
                install_starter_wardrobe(storage, media)
                garments = storage.list_garments()
                self.assertGreaterEqual(len(garments), 3)
                target_ids = [garments[0]["id"], garments[1]["id"]]

                updated = storage.batch_update_garments(
                    target_ids,
                    scene_type="home",
                    seasons=["winter"],
                    temp_min=-5.0,
                    temp_max=10.0,
                )
                self.assertEqual(updated, 2)
                for gid in target_ids:
                    g = storage.get_garment(gid)
                    self.assertEqual(g["scene_type"], "home")
                    self.assertEqual(g["seasons"], ["winter"])
                    self.assertEqual(g["temp_min"], -5.0)
                    self.assertEqual(g["temp_max"], 10.0)

                before = len(storage.list_garments())
                deleted = storage.batch_delete_garments(target_ids)
                self.assertEqual(deleted, 2)
                self.assertEqual(len(storage.list_garments()), before - 2)
            finally:
                storage.close()

    def test_pluggable_external_card_style_loader_and_render(self) -> None:
        from astrbot_plugin_solis_wardrobe.core.card_styles import (
            list_card_styles,
            load_external_card_styles,
            unregister_card_style,
        )
        from astrbot_plugin_solis_wardrobe.core.cards import (
            extract_card_payload,
            render_garment_card_bytes,
        )

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            styles_dir = root / "card_styles"
            styles_dir.mkdir(parents=True, exist_ok=True)
            (styles_dir / "custom_neon.py").write_text(
                "from PIL import Image\n"
                "from astrbot_plugin_solis_wardrobe.core.card_styles import register_card_style\n"
                "@register_card_style('unit_neon', name='测试霓虹', target='both', author='Tester', order=99)\n"
                "def _render(ctx):\n"
                "    bg = Image.new('RGBA', (ctx.card_w, ctx.card_h), (12, 16, 28, 255))\n"
                "    fg = Image.new('RGBA', (ctx.card_w, ctx.card_h), (0, 0, 0, 0))\n"
                "    return bg, fg, 0.8, -40\n",
                encoding="utf-8",
            )
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            try:
                loaded = load_external_card_styles(styles_dir)
                # External dynamic script execution is intentionally disabled for security
                self.assertEqual(loaded, [])
                ids = [s["id"] for s in list_card_styles()]
                self.assertIn("style_1", ids)
                self.assertNotIn("unit_neon", ids)

                # In-process registration via decorator still works cleanly
                from astrbot_plugin_solis_wardrobe.core.card_styles import register_card_style

                @register_card_style("unit_neon", name="测试霓虹", target="both", author="Tester", order=99)
                def _render(ctx):
                    bg = Image.new("RGBA", (ctx.card_w, ctx.card_h), (12, 16, 28, 255))
                    fg = Image.new("RGBA", (ctx.card_w, ctx.card_h), (0, 0, 0, 0))
                    return bg, fg, 0.8, -40

                ids2 = [s["id"] for s in list_card_styles()]
                self.assertIn("unit_neon", ids2)

                mid = media.save_bytes("garments", _sample_png((180, 140, 210)))
                g = storage.save_garment({"name": "测试丝巾", "slot": "accessory", "media_id": mid})
                card_png = render_garment_card_bytes(g, media, style="unit_neon", author_name="Tester")
                meta = extract_card_payload(card_png)
                self.assertEqual(meta["card_style"], "unit_neon")
            finally:
                unregister_card_style("unit_neon")
                storage.close()

    def test_solis_bridge_home_zone_allowed_nodes_browse_followup_and_sync_wear(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            service = WardrobeService(storage, media)
            try:
                install_starter_wardrobe(storage, media)
                outfits = service.list_valid_outfits()
                self.assertGreaterEqual(len(outfits), 2)
                target_outfit = outfits[0]
                other_outfit = outfits[1]
                storage.set_active_outfit("s1", other_outfit["id"])

                class _FakeSdk:
                    def is_home_zone(self, node_id: str = "", *, state=None) -> bool:
                        return node_id in ("sunroom", "bedroom")

                    def home_node_ids(self) -> list[str]:
                        return ["sunroom", "bedroom"]

                    def nodes(self) -> list[dict[str, str]]:
                        return [
                            {"id": "sunroom", "name": "阳光房"},
                            {"id": "bedroom", "name": "卧室"},
                            {"id": "cafe", "name": "街角咖啡馆"},
                            {"id": "mall_fit", "name": "商场试衣间"},
                        ]

                    def place_text(self, state) -> str:
                        return "阳光房"

                bridge = SolisBridge(service)
                sdk = _FakeSdk()
                is_home, can_change = bridge._location_flags("阳光房", "sunroom", sdk=sdk)
                self.assertTrue(is_home)
                self.assertTrue(can_change)
                allowed = bridge._allowed_change_node_ids(sdk=sdk)
                self.assertIn("sunroom", allowed)
                self.assertIn("bedroom", allowed)
                self.assertIn("mall_fit", allowed)
                self.assertNotIn("cafe", allowed)

                # Attach against a minimal fake solis_ext bus
                class _FakeSpec:
                    def __init__(self, id, name, description="", definition=None, handler_name="", gate_fn=None):
                        self.id = id
                        self.name = name
                        self.description = description
                        self.definition = definition or {"id": id, "name": name}
                        self.handler_name = handler_name
                        self.gate_fn = gate_fn

                class _FakeWorldExt:
                    sdk = None
                    def on_attach(self, s): self.sdk = s
                    def on_detach(self): self.sdk = None
                    def collect_actions(self):
                        specs = {}
                        for attr in dir(self):
                            fn = getattr(self, attr, None)
                            sp = getattr(fn, "__solis_action__", None)
                            if sp is not None:
                                specs[sp.id] = sp
                        return specs

                def _fake_action(id, name, description="", cost_minutes=5):
                    def dec(fn):
                        sp = _FakeSpec(id, name, description, {"id": id, "name": name}, fn.__name__)
                        fn.__solis_action__ = sp
                        fn.gate = lambda g: setattr(sp, "gate_fn", g) or g
                        return fn
                    return dec

                fake_bus = types.SimpleNamespace(
                    WorldExtension=_FakeWorldExt,
                    ActionSpec=_FakeSpec,
                    action=_fake_action,
                    on_event=lambda t: (lambda f: f),
                    host=lambda: object(),
                    register=lambda ext: ext.on_attach(sdk),
                    unregister=lambda eid: None,
                )
                with patch.dict(sys.modules, {"solis_ext": fake_bus}):
                    self.assertTrue(bridge.try_attach())
                    specs = bridge.ext.collect_actions()
                    self.assertIn("sunroom", specs["wardrobe_wear"].definition.get("allowed_nodes", []))

                    # Test wardrobe_browse triggers ctx.followup() instead of returning public text
                    followups: list[tuple[str, str]] = []
                    notes: list[str] = []
                    state_obj = types.SimpleNamespace(node_id="sunroom", external_state={})
                    ctx_browse = types.SimpleNamespace(
                        session_id="s1",
                        state=state_obj,
                        sdk=sdk,
                        params={},
                        note_self=lambda t: notes.append(t),
                        followup=lambda detail, hint="": followups.append((detail, hint)),
                    )
                    ret_browse = bridge.ext.do_wardrobe_browse(ctx_browse)
                    self.assertEqual(ret_browse, "")
                    self.assertEqual(len(followups), 1)
                    self.assertIn(target_outfit["name"], followups[0][0])

                    # Test wardrobe_wear synchronously updates storage active outfit (no same-turn photo race)
                    ctx_wear = types.SimpleNamespace(
                        session_id="s1",
                        state=state_obj,
                        sdk=sdk,
                        params={"outfit": target_outfit["name"]},
                        bucket={},
                        remember=lambda *a, **k: None,
                        note_self=lambda t: notes.append(t),
                    )
                    with patch.object(bridge, "_schedule_background", lambda c: c.close()):
                        ret_wear = bridge.ext.do_wardrobe_wear(ctx_wear)
                    self.assertEqual(ret_wear, "")
                    active_now = storage.get_active_outfit("s1")
                    self.assertEqual(active_now["id"], target_outfit["id"])
            finally:
                storage.close()

    def test_full_bleed_portrait_archives_original_without_overwriting(self):
        with tempfile.TemporaryDirectory() as td:
            storage = WardrobeStorage(Path(td) / "w.db")
            svc = WardrobeService(storage, MediaStore(Path(td) / "m"))
            try:
                install_starter_wardrobe(storage, svc.media)
                outfit = storage.list_outfits()[0]
                old = svc.media.save_bytes("tryon", _sample_png())
                storage.update_outfit_media(outfit["id"], tryon_media_id=old)
                image = Image.new("RGB", (320, 240))
                for i in range(8):
                    image.paste((30 + i * 27, 20 + i * 19, 10), (40*i, 0, 40*i+40, 240))
                buf = io.BytesIO()
                image.save(buf, "PNG")
                result = types.SimpleNamespace(ok=True, image_bytes=buf.getvalue(), provider_label="test")
                with patch.object(svc, "_plan_tryon_art_direction", return_value=("plan", "tag", "green", "")), \
                     patch.object(svc, "_generate_image_with_failover", return_value=result) as generate:
                    with self.assertRaisesRegex(ValueError, "原图已保存"):
                        asyncio.run(svc.generate_tryon_for_outfit(outfit["id"]))
                    generate.assert_awaited_once()
                self.assertEqual(storage.get_outfit(outfit["id"])["tryon_media_id"], old)
                photo = storage.list_photos(outfit_id=outfit["id"], mode="portrait")[0]
                self.assertEqual(photo["media_id"], photo["target_media_id"])
                self.assertTrue(photo["extra"]["cutout_warning"])
                with self.assertRaisesRegex(ValueError, "不能直接"):
                    storage.select_outfit_portrait(outfit["id"], photo["id"])
                with self.assertRaisesRegex(ValueError, "停止抠图"):
                    asyncio.run(svc.recut_portrait(photo["id"]))
            finally:
                storage.close()

    def test_portrait_vision_overlaps_denoise(self):
        with tempfile.TemporaryDirectory() as td:
            storage = WardrobeStorage(Path(td) / "w.db")
            svc = WardrobeService(storage, MediaStore(Path(td) / "m"))
            try:
                install_starter_wardrobe(storage, svc.media)
                outfit = storage.list_outfits()[0]
                storage.save_settings({"providers": {"vision": {"source": "astrbot", "astrbot_provider_id": "test"}}})
                seen = []

                async def run():
                    started, release = asyncio.Event(), asyncio.Event()

                    async def analyze(pid, prompt, path):
                        with Image.open(path) as preview:
                            seen.append((path, preview.size))
                        started.set()
                        await release.wait()
                        return '{}'

                    async def denoise(data, *args):
                        await asyncio.wait_for(started.wait(), timeout=5)
                        release.set()
                        return data

                    svc.astrbot_vision_callback = analyze
                    buf = io.BytesIO()
                    Image.new('RGBA', (1600, 1200), (100, 80, 150, 0)).save(buf, 'PNG')
                    result = types.SimpleNamespace(ok=True, image_bytes=buf.getvalue(), provider_label='mock')
                    with patch.object(svc, '_plan_tryon_art_direction', return_value=('plan', 'tag', 'green', '')), \
                         patch.object(svc, '_generate_image_with_failover', return_value=result), \
                         patch.object(svc, '_finish_portrait_pixels', denoise):
                        await svc.generate_tryon_for_outfit(outfit['id'])

                asyncio.run(run())
                self.assertEqual(seen[0][1], (1280, 960))
                self.assertFalse(Path(seen[0][0]).exists())
                version = storage.list_photos(outfit_id=outfit['id'], mode='portrait')[0]
                self.assertIn('视觉', version['extra']['timings_seconds'])
            finally:
                storage.close()

    def test_portrait_archived_to_gallery_and_switchable(self) -> None:
        """Regenerating a portrait archives both old and new versions into photos, and select_outfit_portrait switches them cleanly."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            storage = WardrobeStorage(root / "w.db")
            media = MediaStore(root / "m")
            svc = WardrobeService(storage, media)
            try:
                g_dress = storage.save_garment(
                    {"name": "夜空连衣裙", "slot": "dress", "media_id": media.save_bytes("garments", _sample_png((40, 50, 120)))}
                )
                outfit = asyncio.run(
                    svc.save_outfit_with_collage({"name": "星夜礼服"}, {"dress": g_dress["id"]})
                )
                # Simulate a pre-existing legacy portrait not yet in photos
                legacy_mid = media.save_bytes("tryon", _sample_png((80, 90, 160)))
                legacy_face = media.save_bytes("tryon", _sample_png((82, 92, 162)))
                storage.update_outfit_media(
                    outfit["id"],
                    tryon_media_id=legacy_mid,
                    detail_media_ids={"face": legacy_face},
                    poster_meta={"theme_zh": "旧版星夜", "theme_en": "LEGACY NIGHT", "poster_style": "romantic_serif"},
                )

                # Mock image gen + vision + text planner for generating a new portrait
                new_img = _sample_png((200, 140, 180))
                async def _fake_gen(role, req, **kwargs):
                    return types.SimpleNamespace(ok=True, image_bytes=new_img, provider_label="mock-cam", error="")

                async def _fake_plan(o, lines, extra_note="", **kwargs):
                    return ("局部置景：雕花石栏", "雨夜石栏", "green", "")

                with patch.object(svc, "_generate_image_with_failover", _fake_gen), \
                     patch.object(svc, "_plan_tryon_art_direction", _fake_plan), \
                     patch.object(svc, "_call_vision", return_value='{"face":[0.2,0.1,0.4,0.3],"theme_en":"IGNORE","poster_style":"oriental_ink","accent_hex":"#5a6b7c"}') as analyze:
                    updated = asyncio.run(svc.generate_tryon_for_outfit(outfit["id"], extra_note="雨夜"))

                new_mid = updated["tryon_media_id"]
                self.assertNotEqual(new_mid, legacy_mid)
                analyze.assert_awaited_once()
                prompt, analyzed_image = analyze.await_args.args
                self.assertEqual(analyzed_image, media.read_bytes(new_mid))
                for key in ("face", "attire", "lower", "poster_style", "accent_hex"):
                    self.assertIn(key, prompt)
                for key in ("theme_zh", "theme_en", "keywords"):
                    self.assertNotIn(key, prompt)
                self.assertEqual(updated["poster_meta"]["theme_zh"], "旧版星夜")
                self.assertEqual(updated["poster_meta"]["theme_en"], "LEGACY NIGHT")
                self.assertEqual(updated["poster_meta"]["poster_style"], "oriental_ink")
                self.assertEqual(updated["poster_meta"]["accent_hex"], "#5A6B7C")
                self.assertEqual(set(updated["detail_media_ids"]), {"face", "attire", "lower"})

                portraits = storage.list_photos(outfit_id=outfit["id"], mode="portrait")
                self.assertEqual(len(portraits), 2)
                by_mid = {p["media_id"]: p for p in portraits}
                self.assertIn(legacy_mid, by_mid)
                self.assertIn(new_mid, by_mid)
                self.assertEqual(by_mid[new_mid]["extra"]["poster_meta"], updated["poster_meta"])
                self.assertEqual(by_mid[new_mid]["extra"]["detail_boxes"]["face"], [0.2, 0.1, 0.4, 0.3])

                # Switch back to legacy portrait
                switched = storage.select_outfit_portrait(outfit["id"], by_mid[legacy_mid]["id"])
                self.assertIsNotNone(switched)
                assert switched is not None
                self.assertEqual(switched["tryon_media_id"], legacy_mid)
                self.assertEqual(switched["detail_media_ids"].get("face"), legacy_face)
                self.assertEqual(switched["poster_meta"].get("theme_zh"), "旧版星夜")

                # Referenced media IDs must protect both active and archived portrait detail crops
                refs = storage.referenced_media_ids()
                self.assertIn(legacy_mid, refs)
                self.assertIn(new_mid, refs)
                self.assertIn(legacy_face, refs)
            finally:
                storage.close()

    def test_chroma_key_preserves_purple_pupils_and_eye_color_cues(self) -> None:
        """Purple pupils inside a character face must stay opaque, and '紫瞳' must avoid magenta backdrop."""
        from PIL import Image, ImageDraw
        import io
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import (
            choose_optimal_chroma_screen,
            keyout_portrait_background_rgba,
        )

        # 1. '紫瞳' appearance text must never pick magenta screen
        key, _ = choose_optimal_chroma_screen({"pink", "white"}, {"purple"})
        self.assertEqual(key, "green")

        # 2. Even on a magenta screen, small dark-purple pupils inside the face must NOT be punched transparent
        img = Image.new("RGB", (320, 240), (255, 0, 255))
        draw = ImageDraw.Draw(img)
        # Warm skin face circle in center
        draw.ellipse((110, 60, 210, 160), fill=(252, 224, 206))
        # Two small purple anime pupils inside the face (even with magenta-ish hue!)
        draw.ellipse((134, 96, 148, 114), fill=(155, 70, 185))
        draw.ellipse((172, 96, 186, 114), fill=(155, 70, 185))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        out_bytes = keyout_portrait_background_rgba(buf.getvalue())
        out_arr = np.asarray(Image.open(io.BytesIO(out_bytes)).convert("RGBA"))
        # Outer corner must be transparent
        self.assertEqual(int(out_arr[4, 4, 3]), 0)
        # Both purple pupils must remain fully opaque!
        self.assertGreater(int(out_arr[105, 141, 3]), 240)
        self.assertGreater(int(out_arr[105, 179, 3]), 240)

    def test_media_thumb_atomic_and_corrupt_self_heal(self) -> None:
        """Corrupt cached .webp thumb file is automatically rebuilt on read."""
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            media = MediaStore(Path(td) / "m")
            mid = media.save_bytes("garments", _sample_png((120, 180, 220)))
            safe_key = hashlib.sha256(f"{mid}:240".encode("utf-8")).hexdigest()[:24]
            bad_thumb = media.thumb_dir / f"{safe_key}.webp"
            bad_thumb.write_bytes(b"corrupt")
            data_url = media.read_data_url(mid, thumb_px=240)
            self.assertTrue(data_url.startswith("data:image/"))
            rebuilt = bad_thumb.read_bytes()
            self.assertGreater(len(rebuilt), 16)
            self.assertEqual(rebuilt[:4], b"RIFF")

    def test_remote_cutout_response_decoding_and_secret_preserve(self) -> None:
        """Remote cutout parser decodes both raw PNG and JSON data_url responses, and storage preserves masked remote_api_key."""
        import base64
        import json
        from astrbot_plugin_solis_wardrobe.core.collage import _extract_remote_cutout_bytes

        png_bytes = _sample_png((180, 120, 210))
        # 1. Raw image/png binary response
        out_raw = _extract_remote_cutout_bytes(png_bytes, "image/png")
        self.assertTrue(out_raw.startswith(b"\x89PNG\r\n\x1a\n"))

        # 2. JSON data_url response
        b64 = base64.b64encode(png_bytes).decode("ascii")
        json_body = json.dumps({"ok": True, "data": {"image": f"data:image/png;base64,{b64}"}}).encode("utf-8")
        out_json = _extract_remote_cutout_bytes(json_body, "application/json")
        self.assertTrue(out_json.startswith(b"\x89PNG\r\n\x1a\n"))

        # 3. Secret key preservation with __KEEP__
        with tempfile.TemporaryDirectory() as td:
            st = WardrobeStorage(Path(td) / "w.db")
            try:
                st.save_settings({"portrait_cutout": {"mode": "remote", "remote_url": "http://127.0.0.1:7000/api/remove", "remote_api_key": "sk-cutout-secret-9999"}})
                st.save_settings({"portrait_cutout": {"mode": "remote", "remote_api_key": "__KEEP__"}})
                self.assertEqual(st.get_settings()["portrait_cutout"]["remote_api_key"], "sk-cutout-secret-9999")
            finally:
                st.close()


if __name__ == "__main__":
    unittest.main()
