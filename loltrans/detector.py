'''Cheap change trigger: bright-text mask of the bottom chat band.'''
from __future__ import annotations

import hashlib
import time

from PIL import Image, ImageChops


class BandChangeDetector:
    '''Watch only the bottom band of the chat ROI.

    The background behind LoL chat is transparent and animated, so raw pixel
    diff is useless. Instead we threshold bright pixels (chat text is light on a
    dark translucent plate), hash that binary mask and require the new mask to
    persist for N consecutive frames before firing.
    '''

    def __init__(self, band_height: int = 44, bright_threshold: int = 170,
                 stable_frames: int = 2, min_text_pixels: int = 30,
                 min_changed_pixels: int = 12, fallback_ms: int = 0):
        '''Store thresholds and initialize the stable/candidate mask state.'''
        self.band_height = max(8, int(band_height))
        self.bright_threshold = int(bright_threshold)
        self.stable_frames = max(1, int(stable_frames))
        self.min_text_pixels = int(min_text_pixels)
        self.min_changed_pixels = int(min_changed_pixels)
        self.fallback_ms = int(fallback_ms or 0)
        self._stable: dict | None = None
        self._cand_sig: tuple | None = None
        self._cand_frames = 0
        self._cand_data = b''
        self._last_trigger = time.monotonic()
        self.last_change_pixels = 0

    def _band_mask(self, image: Image.Image):
        '''Threshold the bottom band's brightest channel into a 0/255 mask; return (w, h, mask).'''
        w, h = image.size
        bh = min(self.band_height, h)
        band = image.crop((0, h - bh, w, h)).convert('RGB')
        r, g, b = band.split()
        max_channel = ImageChops.lighter(ImageChops.lighter(r, g), b)
        mask = max_channel.point(lambda v: 255 if v >= self.bright_threshold else 0)
        return w, bh, mask

    @staticmethod
    def _hash(data: bytes) -> str:
        '''Short stable hash used as the binary-mask signature.'''
        return hashlib.blake2b(data, digest_size=12).hexdigest()

    def update(self, image: Image.Image, now: float | None = None) -> str | None:
        '''Return None, "change", "initial" or "interval" (if fallback_ms > 0).'''
        now = time.monotonic() if now is None else now
        w, bh, mask = self._band_mask(image)
        data = mask.tobytes()
        count = mask.histogram()[255]
        if count < self.min_text_pixels:
            # Faded out / empty band. Forget the candidate, keep the last stable mask.
            self._cand_sig = None
            self._cand_frames = 0
            return None
        sig = (w, bh, self._hash(data))
        if self._stable is not None and sig == self._stable['sig']:
            self._cand_sig = None
            self._cand_frames = 0
            if self.fallback_ms and (now - self._last_trigger) * 1000 >= self.fallback_ms:
                self._last_trigger = now
                return 'interval'
            return None
        if sig == self._cand_sig:
            self._cand_frames += 1
        else:
            self._cand_sig = sig
            self._cand_frames = 1
            self._cand_data = data
        if self._cand_frames < self.stable_frames:
            return None
        changed = 10 ** 9
        if self._stable is not None and self._stable['w'] == w and self._stable['h'] == bh:
            prev = Image.frombytes('L', (w, bh), self._stable['data'])
            cur = Image.frombytes('L', (w, bh), data)
            changed = ImageChops.difference(prev, cur).histogram()[255]
        self.last_change_pixels = changed
        if self._stable is not None and changed < self.min_changed_pixels:
            # Tiny flicker, not a new line. Absorb it as the new baseline.
            self._stable = {'sig': sig, 'data': data, 'count': count, 'w': w, 'h': bh}
            self._cand_sig = None
            self._cand_frames = 0
            return None
        reason = 'initial' if self._stable is None else 'change'
        self._stable = {'sig': sig, 'data': data, 'count': count, 'w': w, 'h': bh}
        self._cand_sig = None
        self._cand_frames = 0
        self._last_trigger = now
        return reason

