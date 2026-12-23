"""Regression coverage for straight-alpha portrait processing (no model download)."""
import io
import unittest

from PIL import Image
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_solis_wardrobe.core.collage import (
    denoise_anime_l0_bytes, merge_ai_person_mask_with_neutral_backdrop,
)


def png(image):
    buf = io.BytesIO()
    image.save(buf, 'PNG')
    return buf.getvalue()


class PortraitPrompt(unittest.TestCase):
    def compose(self, **options):
        from astrbot_plugin_solis_wardrobe.core.wardrobe_service import _compose_tryon_prompt
        args = dict(profile={}, settings={}, art_plan='局部置景：松林', item_lines=['黑色靴子'],
                    extra_note='', layout='center', headshot=True, surf=False,
                    backdrop='chroma', screen_spec='绿色底 #00FF00')
        return _compose_tryon_prompt(**{**args, **options})

    def test_default_migration_and_custom_template(self):
        from astrbot_plugin_solis_wardrobe.core.constants import LEGACY_TRYON_PROMPT
        legacy = self.compose(settings={'tryon_prompt': LEGACY_TRYON_PROMPT})
        self.assertEqual(legacy, self.compose())
        self.assertLess(len(legacy), 1100)
        self.assertIn('黑色靴子', legacy)
        self.assertIn('仅一只手', legacy)
        self.assertIn('彩墨风', self.compose(settings={'tryon_prompt': '彩墨风，使用抠像幕布'}))

    def test_preserve_long_user_note_once(self):
        note = '不要栏杆，' + '细节' * 1100 + '保留蓝色胸针'
        prompt = self.compose(extra_note=note, art_plan='局部置景：' + note + '\n人物姿态：侧坐')
        self.assertEqual(prompt.count(note), 1)
        self.assertIn('人物姿态：侧坐', prompt)
        self.assertIn('最高优先级', prompt)

    def test_screen_surrounds_scene_preferences(self):
        from astrbot_plugin_solis_wardrobe.core.collage import _CHROMA_SPECS_ZH
        for key, color in [('green', '#00FF00'), ('magenta', '#FF00FF'), ('blue', '#0044FF'), ('neutral', '#EAEAEF')]:
            for layout in ('', 'center'):
                prompt = self.compose(extra_note='海滨晚霞', layout=layout, screen_spec=_CHROMA_SPECS_ZH[key],
                                      backdrop='neutral' if key == 'neutral' else 'chroma')
                self.assertIn(color, prompt.splitlines()[0])
                self.assertIn(color, prompt.splitlines()[-1])
                self.assertLess(prompt.index('海滨晚霞'), prompt.index('【前景与底色分离】'))
                self.assertNotIn('一律以以下用户提示为准', prompt)

    def test_conditional_prompt(self):
        native = self.compose(backdrop='native', layout='', headshot=False, profile={'art_style':'realistic'})
        self.assertIn('Alpha', native)
        for skip in ('发丝精绘', '图2', '空间构图', '海浪', '#00FF00', '前景与底色分离'):
            self.assertNotIn(skip, native)
        neutral = self.compose(backdrop='neutral', surf=True)
        self.assertIn('海浪', neutral)
        self.assertIn('#EAEAEF', neutral)
        self.assertNotIn('#00FF00', neutral)


class PortraitEdges(unittest.TestCase):
    def test_dark_scenery_is_not_a_flat_screen(self):
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import _check_portrait_screen, MissingPortraitScreen
        flat = np.tile([64, 32, 45], (800, 1))
        _check_portrait_screen(flat, 100, 100, flat[0])
        textured = flat.copy()
        textured[::2, 0] += 16
        textured[1::2, 0] -= 16
        with self.assertRaises(MissingPortraitScreen):
            _check_portrait_screen(textured, 100, 100, flat[0])

    def test_padding_preserves_pixels_and_maps_focus_once(self):
        from astrbot_plugin_solis_wardrobe.core.collage import pad_portrait_canvas
        im = Image.new('RGBA', (400, 300))
        im.paste((80, 40, 200, 123), (20, 0, 395, 290))
        boxes = {'face': [400, 100, 600, 300]}
        data, mapped = pad_portrait_canvas(png(im), boxes)
        out = Image.open(io.BytesIO(data))
        w, h = out.size
        dx, dy = (w-400)//2, (h-300)//2
        self.assertGreaterEqual(dy, h*.06)
        self.assertEqual(out.crop((dx, dy, dx+400, dy+300)).tobytes(), im.tobytes())
        self.assertEqual(mapped['face'], [(dx+160)/w, (dy+30)/h, (dx+240)/w, (dy+90)/h])
        self.assertEqual(pad_portrait_canvas(data, mapped), (data, mapped))
        self.assertEqual(boxes['face'][0], 400)

    def test_shot_reservations_do_not_repeat_recent_directions(self):
        from astrbot_plugin_solis_wardrobe.core.wardrobe_service import WardrobeService
        svc = WardrobeService.__new__(WardrobeService)
        svc._recent_shots = []
        shots = [svc._reserve_shot() for _ in range(24)]
        for i in range(20):
            for values in zip(*shots[i:i+5]):
                self.assertEqual(len(set(values)), 5)

    def test_surf_guide_reserves_continuous_water_below_dock(self):
        from astrbot_plugin_solis_wardrobe.core.collage import TRYON_LAYOUTS, render_tryon_layout
        for layout in TRYON_LAYOUTS:
            guide = Image.open(io.BytesIO(render_tryon_layout(layout, "green", surf=True)))
            self.assertEqual(guide.getpixel((320, 60)), (0, 255, 0))
            self.assertEqual(guide.getpixel((320, 440)), (0, 255, 0))
            for x in range(160, 481, 20):
                # The curved foam crosses this row; both water and foam are foreground.
                samples = [guide.getpixel((x, y)) for y in range(366, 391)]
                self.assertTrue(all(r == g == b for r, g, b in samples))
                self.assertIn((166, 166, 166), samples)
                self.assertGreater(max(pixel[0] for pixel in samples), 200)

    def test_guide_headroom_matches_screen(self):
        from astrbot_plugin_solis_wardrobe.core.collage import TRYON_LAYOUTS, render_tryon_layout
        for layout in TRYON_LAYOUTS:
            for screen, color in [('green', (0,255,0)), ('magenta', (255,0,255)),
                                  ('blue', (0,68,255)), ('neutral', (234,234,239))]:
                guide = Image.open(io.BytesIO(render_tryon_layout(layout, screen)))
                self.assertEqual(guide.crop((0, 0, 640, 68)).getcolors(), [(640*68, color)])
                self.assertNotEqual(guide.getpixel((320, 88)), color)

    def test_layout_guides_have_clear_margins_and_backing(self):
        from PIL import ImageChops
        from astrbot_plugin_solis_wardrobe.core.collage import TRYON_LAYOUTS, render_tryon_layout
        self.assertEqual(len(set(map(render_tryon_layout, TRYON_LAYOUTS))), 5)
        for layout in TRYON_LAYOUTS:
            with self.subTest(layout=layout):
                guide = Image.open(io.BytesIO(render_tryon_layout(layout))).convert('L')
                self.assertEqual(guide.size, (640, 480))
                l, t, r, b = ImageChops.invert(guide).getbbox()
                self.assertGreaterEqual(min(l, 640-r), 77)
                self.assertGreaterEqual(min(t, 480-b), 29)
                for xy in ((320, 82), (245, 112), (395, 112), (245, 275), (395, 275)):
                    self.assertLess(guide.getpixel(xy), 255)

    def test_local_protection_is_feathered_and_preserves_transparency(self):
        from astrbot_plugin_solis_wardrobe.core.collage import restore_portrait_details, portrait_sizes
        from PIL import ImageChops
        original = Image.new('RGBA', (400, 300), (200, 110, 90, 255))
        smooth = Image.new('RGBA', original.size, (100, 100, 100, 255))
        for im in (original, smooth):
            im.putpixel((200, 50), (20, 60, 50, 80))
        boxes = {'face':[350, 20, 650, 300], 'attire':[.33,.32,.67,.6], 'lower':[.36,.65,.6,.95]}
        data = restore_portrait_details(png(original), png(smooth), boxes)
        restored = Image.open(io.BytesIO(data))
        self.assertIsNone(ImageChops.difference(original.getchannel('A'), restored.getchannel('A')).getbbox())
        self.assertEqual(restored.getpixel((200, 50)), (20,60,50,80))
        self.assertEqual(restored.getpixel((2, 2)), smooth.getpixel((2, 2)))
        self.assertGreater(restored.getpixel((205, 45))[0], restored.getpixel((205, 225))[0])
        self.assertGreater(restored.getpixel((205, 225))[0], restored.getpixel((205, 135))[0])
        self.assertEqual(portrait_sizes(data, data, {'face':png(original.crop((0,0,50,50)))})['crops']['face'], [50,50])
        self.assertEqual(restore_portrait_details(png(original), data, {'face': [1,2]}), data)

    def test_studio_shadow_prop_hair_and_gap(self):
        raw = Image.new('RGB', (100, 100), '#EAEAEF')
        raw.paste('#DADADF', (10, 10, 90, 90))
        raw.paste('#342820', (30, 30, 70, 70))
        raw.paste('#EAEAEF', (40, 40, 60, 60))
        raw.putpixel((29, 48), (143, 137, 136))
        mask = Image.new('RGBA', raw.size)
        mask.putpixel((25, 20), (60, 52, 38, 150))
        mask.putpixel((26, 20), (244, 244, 244, 255))
        result = Image.open(io.BytesIO(merge_ai_person_mask_with_neutral_backdrop(png(raw), png(mask))))
        self.assertEqual(result.getpixel((15, 15))[3], 0)
        self.assertEqual(result.getpixel((50, 50))[3], 0)
        self.assertEqual(result.getpixel((33, 33))[3], 255)
        self.assertEqual(result.getpixel((25, 20)), mask.getpixel((25, 20)))
        self.assertEqual(result.getpixel((26, 20))[3], 255)
        edge = result.getpixel((29, 48))
        self.assertTrue(100 < edge[3] < 170)
        self.assertLess(edge[0], 85)

    def test_red_screen_fine_gaps_and_warm_edge(self):
        from astrbot_plugin_solis_wardrobe.core.collage import keyout_portrait_background_rgba
        raw = Image.new('RGB', (100, 100), (250, 4, 2))
        raw.paste((120, 80, 54), (10, 10, 90, 90))
        raw.paste((133, 72, 49), (9, 10, 10, 90))
        raw.paste((249, 7, 3), (13, 35, 17, 39))
        raw.paste((249, 7, 3), (35, 35, 39, 39))
        raw.paste((205, 30, 25), (55, 55, 59, 59))
        cut = Image.open(io.BytesIO(keyout_portrait_background_rgba(png(raw))))
        self.assertEqual(cut.getpixel((15, 37))[3], 0)
        self.assertEqual(cut.getpixel((37, 37))[3], 255)
        self.assertEqual(cut.getpixel((57, 57))[3], 255)
        self.assertEqual(cut.getpixel((9, 40))[:3], (120, 80, 54))
        self.assertTrue(226 <= cut.getpixel((9, 40))[3] <= 232)
        self.assertEqual(cut.getpixel((10, 40)), (120, 80, 54, 255))

    def test_screen_connected_runs_match_four_way_reference(self):
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import _edge_connected_bg_mask
        rng = np.random.default_rng(23)
        for shape in [(1, 7), (8, 1), (30, 29), (259, 19)]:
            for density in (0, .2, .55, .85, 1):
                mask = rng.random(shape) < density
                expected = mask.copy()
                expected[1:-1, 1:-1] = False
                while True:
                    prev = expected.copy()
                    expected[1:] |= prev[:-1]
                    expected[:-1] |= prev[1:]
                    expected[:, 1:] |= prev[:, :-1]
                    expected[:, :-1] |= prev[:, 1:]
                    expected &= mask
                    if np.array_equal(prev, expected):
                        break
                np.testing.assert_array_equal(_edge_connected_bg_mask(mask), expected)

    def test_no_model_neutral_and_native_passthrough(self):
        from unittest.mock import patch
        from astrbot_plugin_solis_wardrobe.core import collage
        raw = Image.new('RGB', (120, 260), '#eaeaf1')
        raw.paste('#41322e', (15, 20, 105, 240))
        raw.paste('#eaeaf1', (32, 124, 45, 133))
        raw.paste('#ffffff', (55, 120, 78, 144))
        with patch.object(collage, '_run_ort_worker', side_effect=AssertionError):
            data = collage.keyout_portrait_background_rgba(png(raw))
            im = Image.open(io.BytesIO(data))
            self.assertEqual(im.getpixel((38, 128))[3], 0)
            self.assertEqual(im.getpixel((66, 128))[3], 255)
            second = Image.open(io.BytesIO(collage.keyout_portrait_background_rgba(data)))
            self.assertEqual(im.tobytes(), second.tobytes())

    def test_neutral_studio_keeps_glass_and_lace_highlights(self):
        from astrbot_plugin_solis_wardrobe.core.collage import keyout_portrait_background_rgba
        raw = Image.new('RGB', (160, 140), (233, 234, 241))
        raw.paste((110, 95, 95), (15, 15, 145, 125))
        raw.paste((235, 235, 241), (25, 25, 70, 75))
        raw.paste((233, 234, 241), (40, 40, 43, 43))
        raw.paste((251, 251, 253), (75, 8, 90, 60))
        result = Image.open(io.BytesIO(keyout_portrait_background_rgba(png(raw))))
        for pos in [(41, 41), (50, 55), (81, 12)]:
            self.assertEqual(result.getpixel(pos)[3], 255)
        self.assertEqual(result.getpixel((3, 3))[3], 0)

    def test_small_gap_across_strip_and_optional_ai_protection(self):
        from astrbot_plugin_solis_wardrobe.core import collage
        raw = Image.new('RGB', (160, 270), '#fa0402')
        raw.paste('#3a3331', (12, 15, 145, 250))
        raw.paste('#eb100c', (15, 126, 17, 130))
        raw.paste('#eb100c', (75, 126, 77, 130))
        mask = Image.new('RGBA', raw.size)
        mask.paste((0, 0, 0, 255), (15, 126, 17, 130))
        no_ai = Image.open(io.BytesIO(collage.keyout_portrait_background_rgba(png(raw))))
        ai = Image.open(io.BytesIO(collage.merge_ai_person_mask_with_chroma(png(raw), png(mask))))
        for y in (127, 128):
            self.assertEqual(no_ai.getpixel((15, y))[3], 0)
            self.assertEqual(no_ai.getpixel((75, y))[3], 255)
            self.assertEqual(ai.getpixel((15, y)), (235, 16, 12, 255))

    def test_screen_planner_whitelist_and_fallback(self):
        from astrbot_plugin_solis_wardrobe.core.collage import choose_optimal_chroma_screen
        for value in ('green', 'magenta', 'blue', 'neutral'):
            key, _ = choose_optimal_chroma_screen({'black'}, planned_screen=value.upper())
            self.assertEqual(key, value)
        for value in ('red', '', 'blue extra', None, ['blue']):
            key, spec = choose_optimal_chroma_screen({'blue'}, planned_screen=value)
            self.assertEqual(key, 'green')
            self.assertIn('#00FF00', spec)

    def test_sampled_screen_risks_can_veto_but_not_force_a_planned_color(self):
        from astrbot_plugin_solis_wardrobe.core.collage import measure_screen_risks, choose_optimal_chroma_screen
        sheet = Image.new('RGBA', (192, 192), (0, 255, 0, 0))
        sheet.paste('#463962', (30, 20, 160, 165))
        risks = measure_screen_risks([png(sheet), png(Image.new('RGB', (80, 80), 'white'))])
        self.assertEqual(risks['green'], 0)
        for value in ('magenta', 'blue'):
            self.assertGreaterEqual(risks[value], 60)
            self.assertEqual(choose_optimal_chroma_screen([], planned_screen=value, measured_risks=risks)[0], 'green')
        self.assertEqual(choose_optimal_chroma_screen([], planned_screen='neutral', measured_risks=risks)[0], 'neutral')
        risks = measure_screen_risks([png(sheet), png(Image.new('RGB', (64, 64), '#137a3a'))])
        self.assertEqual(choose_optimal_chroma_screen([], planned_screen='green', measured_risks=risks)[0], 'neutral')

    def test_detached_violet_line_and_clear_magenta_gaps(self):
        from astrbot_plugin_solis_wardrobe.core.collage import keyout_portrait_background_rgba
        image = Image.new('RGB', (240, 240), (250, 5, 249))
        image.paste((149, 93, 171), (107, 45, 111, 186))
        result = Image.open(io.BytesIO(keyout_portrait_background_rgba(png(image))))
        for y in range(46, 185):
            self.assertGreater(result.getpixel((109, y))[3], 150)
            self.assertEqual(result.getpixel((112, y))[3], 0)

    def test_additive_lamp_glow_does_not_become_a_solid_patch(self):
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import _recover_mixed_edges
        raw = np.full((64, 64, 3), (0, 255, 0), np.uint8)
        raw[12:52, 25:31] = (90, 245, 32)
        alpha = np.zeros(raw.shape[:2], np.uint8)
        r, g, b = raw.astype(np.int16).transpose(2, 0, 1)
        _recover_mixed_edges(raw, raw.copy(), alpha, (0, 255, 0), g - np.maximum(r, b), r+255-g+b, 'green')
        self.assertFalse(alpha.any())

    def test_continuous_pane_and_real_hole(self):
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import _recover_mixed_edges
        raw = np.full((90, 120, 3), (132, 116, 83), np.uint8)
        raw[35:40, 25:30] = (90, 160, 66)
        raw[35:40, 75:80] = (0, 255, 0)
        alpha = np.full(raw.shape[:2], 245, np.uint8)
        alpha[35:40, 25:30] = 179
        alpha[35:40, 75:80] = 0
        r, g, b = raw.astype(np.int16).transpose(2, 0, 1)
        _recover_mixed_edges(raw, raw.copy(), alpha, (0,255,0), g - np.maximum(r,b), r+255-g+b, 'green')
        self.assertGreater(alpha[37, 27], 215)
        self.assertEqual(alpha[37, 77], 0)

    def test_red_spill_in_hair_preserves_trim_and_wood(self):
        from astrbot_plugin_solis_wardrobe.core.collage import keyout_portrait_background_rgba
        raw = Image.new('RGB', (240, 240), (249, 5, 2))
        raw.paste((52, 40, 85), (20, 20, 220, 220))
        raw.paste((211, 30, 95), (24, 40, 30, 55))
        raw.paste((155, 39, 81), (24, 55, 30, 59))
        raw.paste((117, 29, 58), (23, 80, 36, 90))
        raw.paste((174, 95, 52), (23, 115, 36, 135))
        cut = Image.open(io.BytesIO(keyout_portrait_background_rgba(png(raw))))
        for pos in [(26, 45), (26, 56)]:
            self.assertEqual(cut.getpixel(pos)[3], 0)
        for pos in [(26, 85), (26, 120)]:
            self.assertEqual(cut.getpixel(pos), (*raw.getpixel(pos), 255))

    def test_denoise_preserves_straight_alpha_edge(self):
        raw = Image.new('RGBA', (36, 36))
        raw.paste((64, 48, 40, 255), (10, 10, 26, 26))
        raw.putpixel((9, 15), (26, 33, 42, 105))
        result = Image.open(io.BytesIO(denoise_anime_l0_bytes(png(raw), level='light')))
        self.assertEqual(result.getpixel((9, 15)), raw.getpixel((9, 15)))
        self.assertEqual(result.getchannel('A').tobytes(), raw.getchannel('A').tobytes())

    def test_mixed_sheets_and_fine_strands_on_all_screens(self):
        from astrbot_plugin_solis_wardrobe.core import collage
        for bg in [(0, 255, 0), (255, 0, 255), (0, 68, 255)]:
            with self.subTest(bg=bg):
                raw = Image.new("RGB", (256, 200), bg)
                raw.paste(tuple((v + 170) // 2 for v in bg), (15, 20, 110, 180))
                raw.paste((50, 45, 72), (145, 15, 207, 180))
                raw.paste(tuple((v + f) // 2 for v, f in zip(bg, (50, 45, 72))), (207, 20, 210, 150))
                mask = Image.new("RGBA", raw.size, (0, 0, 0, 255))
                for ai in (None, png(mask)):
                    out = Image.open(io.BytesIO(collage.keyout_portrait_background_rgba(png(raw), ai_rgba_bytes=ai)))
                    self.assertEqual(out.getpixel((1, 1))[3], 0)
                    self.assertEqual(out.getpixel((180, 105))[3], 255)
                    self.assertTrue(95 < out.getpixel((208, 90))[3] < 160, out.getpixel((208, 90)))
                    r, g, b, a = out.getpixel((60, 80))
                    self.assertTrue(110 < a < 145, (r, g, b, a))
                    self.assertLess(max(r, g, b) - min(r, g, b), 6)

    def test_quality_fallback_preserves_dark_detail_and_clears_crumbs(self):
        from astrbot_plugin_solis_wardrobe.core import collage
        import numpy as np
        raw = np.zeros((50, 50, 3), np.uint8)
        raw[25, 25] = (38, 69, 34)
        rgb = raw.copy()
        alpha = np.zeros((50, 50), np.uint8)
        alpha[10:40, 10:40] = 255
        alpha[25, 25] = 0
        alpha[3, 3] = 255
        dist = np.full(alpha.shape, 260, np.float32)
        dist[3, 3] = 2
        collage._audit_screen_matte(raw, rgb, alpha, dist, np.full_like(alpha, 31), np.zeros_like(alpha, dtype=bool))
        self.assertGreater(alpha[25, 25], 200)
        self.assertEqual(alpha[3, 3], 0)
        self.assertEqual(alpha[10, 10], 255)

    def test_directional_detail_preserves_ink_without_touching_alpha(self):
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import _preserve_directional_lines
        raw = np.full((400, 80, 4), 120, np.uint8)
        raw[:, 39, :3] = 80
        raw[:, :, 3] = np.arange(80, dtype=np.uint8)
        result = raw.copy()
        result[:, :, :3] = 118
        _preserve_directional_lines(raw, result[:, :, :3], .72)
        self.assertTrue(np.all(result[:, 39, 0] < 100))
        self.assertTrue(np.all(result[:, 5, 0] == 118))
        np.testing.assert_array_equal(result[:, :, 3], raw[:, :, 3])

    def test_soft_shading_survives_without_restoring_grain(self):
        import numpy as np
        from astrbot_plugin_solis_wardrobe.core.collage import _preserve_directional_lines
        y, x = np.indices((384, 80))
        shade = 180 - np.rint(12 * np.exp(-((x - 40)**2 + (y - 192)**2) / 180))
        raw = np.full((384, 80, 4), 255, np.uint8)
        raw[:, :, :3] = (shade + (x + y) % 2 * 4 - 2)[:, :, None]
        result = np.full((384, 80, 3), 180, np.uint8)
        _preserve_directional_lines(raw, result, .72)
        self.assertLess(result[189:195, 38:43].mean(), 172)
        self.assertLess(result[30:80].std(), .8)
        # Compare the same pixels with and without a strip boundary at row 192.
        centered = np.full_like(result[150:234], 180)
        _preserve_directional_lines(raw[150:234], centered, .72)
        np.testing.assert_array_equal(result[185:199], centered[35:49])

    def test_grainless_input_skips_solver(self):
        from astrbot_plugin_solis_wardrobe.core import collage
        from unittest.mock import patch
        with patch.object(collage, "_l0_smooth_rgb_rfft", side_effect=AssertionError("unexpected FFT")):
            image = Image.new("RGB", (600, 400), (91, 90, 85))
            result = Image.open(io.BytesIO(denoise_anime_l0_bytes(png(image))))
            self.assertEqual(result.tobytes(), image.tobytes())

class PortraitMemoryTests(unittest.TestCase):
    def test_worker_checks_commit_before_start(self):
        from unittest.mock import patch
        from astrbot_plugin_solis_wardrobe.core import collage
        with patch.object(collage, '_available_commit_mb', return_value=6144), \
                patch.object(collage.subprocess, 'run') as run:
            with self.assertRaises(MemoryError):
                collage._run_ort_worker(Path('model.onnx'), b'pixels')
            run.assert_not_called()

    def test_model_runs_in_disposable_process(self):
        from unittest.mock import patch
        from astrbot_plugin_solis_wardrobe.core import collage
        source = png(Image.new('RGB', (20, 30), '#555555'))
        with patch.object(collage, '_available_commit_mb', return_value=9000), \
                patch.object(collage, 'get_rembg_status', return_value={'model_ready': True, 'model_path': 'test.onnx'}), \
                patch.object(collage.subprocess, 'run') as run:
            run.return_value.returncode = 0
            run.return_value.stdout = bytes([128]) * (1024 * 1024)
            for _ in range(2):
                result = Image.open(io.BytesIO(collage.keyout_portrait_with_rembg(source)))
                self.assertEqual(result.size, (20, 30))
                self.assertEqual(result.getpixel((5, 5))[3], 128)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(len(run.call_args.kwargs['input']), 3 * 1024 * 1024)
            self.assertTrue(Path(run.call_args.args[0][2]).is_file())

    def test_tiled_denoise_bounds_and_partial_tiles(self):
        from unittest.mock import patch
        from astrbot_plugin_solis_wardrobe.core import collage
        import numpy as np
        rgb = np.arange(61 * 73 * 3).astype(np.uint8).reshape(61, 73, 3)
        with patch.object(collage, '_l0_smooth_rgb_rfft', side_effect=lambda data, **kw: data.copy()) as smooth:
            output = collage._smooth_tiles(rgb, 0.01, size=24, halo=4)
            np.testing.assert_array_equal(output, rgb)
            self.assertEqual(smooth.call_count, 12)
            self.assertTrue(all(max(c.args[0].shape) <= 32 for c in smooth.call_args_list))
