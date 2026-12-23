'''Tests for overlay frame rendering: alpha layers, premultiplied BGRA, and entry states.'''
import unittest

from PIL import Image

from loltrans.overlay_render import (premultiplied_bgra, render_frame)
from loltrans.preview import sample_frames


class OverlayRenderTests(unittest.TestCase):
    def test_background_alpha_and_rounded_corners(self):
        img = render_frame([], None, 'mode', 520, 300, 12, 0.55, 1.0)
        self.assertEqual(img.size, (520, 300))
        self.assertEqual(img.mode, 'RGBA')
        hist = img.getchannel('A').histogram()
        modal = max(range(256), key=lambda i: hist[i])
        self.assertEqual(modal, round(0.55 * 255))
        self.assertEqual(img.getpixel((0, 0))[3], 0)  # rounded corner is transparent

    def test_text_and_background_opacity_are_independent(self):
        frames = sample_frames()
        no_bg = render_frame(frames[0], None, 'mode', 520, 300, 12, 0.0, 1.0)
        a_nb = no_bg.getchannel('A').histogram()
        self.assertEqual(max(i for i, c in enumerate(a_nb) if c), 255)
        self.assertEqual(a_nb[0], 520 * 300 - sum(a_nb[1:]))  # only text pixels are non-zero

        dim_text = render_frame(frames[0], None, 'mode', 520, 300, 12, 0.0, 0.4)
        a_dt = dim_text.getchannel('A').histogram()
        self.assertEqual(max(i for i, c in enumerate(a_dt) if c), round(0.4 * 255))

        no_text = render_frame(frames[0], None, 'mode', 520, 300, 12, 0.55, 0.0)
        a_nt = no_text.getchannel('A').histogram()
        self.assertEqual(max(i for i, c in enumerate(a_nt) if c), round(0.55 * 255))

    def test_premultiplied_bgra_byte_order(self):
        img = Image.new('RGBA', (1, 1), (100, 50, 25, 128))
        raw = premultiplied_bgra(img)
        self.assertEqual(len(raw), 4)
        self.assertEqual(raw[3], 128)
        self.assertLessEqual(raw[0], 13)  # blue * alpha
        self.assertGreaterEqual(raw[0], 11)
        self.assertLess(raw[1], raw[2])   # green < red channel
        self.assertLessEqual(raw[2], 51)

    def test_moving_frame_adds_accent_border_and_hint(self):
        normal = render_frame([], None, 'mode', 520, 300, 12, 0.55, 1.0)
        moving = render_frame([], None, 'mode', 520, 300, 12, 0.55, 1.0, moving=True)
        self.assertEqual(moving.size, (520, 300))
        self.assertNotEqual(normal.tobytes(), moving.tobytes())
        self.assertEqual(moving.getpixel((2, 150))[3], 255)  # accent border is opaque

    def test_render_handles_error_and_all_entry_states(self):
        entries = [
            {'raw': '[Team] A: 미드 미아', 'translation': '中 MISS', 'status': 'done', 'note': ''},
            {'raw': '[Team] B: ㅋㅋ', 'translation': '', 'status': 'pending', 'note': ''},
            {'raw': '[Team] C: ???', 'translation': '', 'status': 'failed', 'note': ''},
        ]
        img = render_frame(entries, 'network down', 'mode', 520, 300, 12, 0.55, 1.0)
        self.assertEqual(img.size, (520, 300))
        self.assertGreater(img.getchannel('A').histogram()[255], 0)  # opaque text still rendered

