'''Tests for BandChangeDetector state transitions (stable masks, flicker, fade, fallback).'''
import unittest

from PIL import Image, ImageDraw

from loltrans.detector import BandChangeDetector


def blank():
    return Image.new('RGB', (600, 300), (16, 16, 16))


def with_bars(img, bars):
    out = img.copy()
    d = ImageDraw.Draw(out)
    for (x, y, w, h) in bars:
        d.rectangle([x, y, x + w, y + h], fill=(240, 240, 240))
    return out


class DetectorTests(unittest.TestCase):
    def make(self, **kw):
        opts = dict(band_height=44, bright_threshold=170, stable_frames=2,
                    min_text_pixels=30, min_changed_pixels=12)
        opts.update(kw)
        return BandChangeDetector(**opts)

    def test_ignores_blank_and_fires_only_after_stable_text(self):
        det = self.make()
        base = blank()
        self.assertIsNone(det.update(base, 0.0))
        self.assertIsNone(det.update(base, 0.1))
        text = with_bars(base, [(20, 270, 120, 12)])
        self.assertIsNone(det.update(text, 0.2))
        self.assertEqual(det.update(text, 0.3), 'initial')
        self.assertIsNone(det.update(text, 0.4))

    def test_transient_background_flicker_does_not_trigger(self):
        det = self.make()
        base = with_bars(blank(), [(20, 270, 120, 12)])
        det.update(base, 0.0)
        self.assertEqual(det.update(base, 0.1), 'initial')
        noisy = with_bars(base, [(300, 270, 100, 20)])
        self.assertIsNone(det.update(noisy, 0.2))
        self.assertIsNone(det.update(base, 0.3))  # back to stable mask
        self.assertIsNone(det.update(base, 0.4))

    def test_new_stable_line_triggers_once(self):
        det = self.make()
        a = with_bars(blank(), [(20, 270, 120, 12)])
        det.update(a, 0.0)
        self.assertEqual(det.update(a, 0.1), 'initial')
        b = with_bars(a, [(20, 250, 250, 12)])
        self.assertIsNone(det.update(b, 10.0))
        self.assertEqual(det.update(b, 10.1), 'change')
        self.assertGreaterEqual(det.last_change_pixels, 12)
        self.assertIsNone(det.update(b, 10.2))

    def test_fade_to_blank_keeps_stable_and_no_trigger(self):
        det = self.make()
        base = blank()
        text = with_bars(base, [(20, 270, 120, 12)])
        det.update(text, 0.0)
        self.assertEqual(det.update(text, 0.1), 'initial')
        self.assertIsNone(det.update(base, 0.2))
        self.assertIsNone(det.update(base, 0.3))
        self.assertIsNone(det.update(text, 0.4))  # same as stable mask: already OCR'd

    def test_fallback_interval_only_when_configured(self):
        det = self.make(fallback_ms=500)
        t = with_bars(blank(), [(20, 270, 120, 12)])
        det.update(t, 10.0)
        self.assertEqual(det.update(t, 10.1), 'initial')
        self.assertIsNone(det.update(t, 10.3))
        self.assertEqual(det.update(t, 10.7), 'interval')
        self.assertIsNone(det.update(t, 10.8))

