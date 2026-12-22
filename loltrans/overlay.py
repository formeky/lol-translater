'''Win32 per-pixel-alpha layered overlay (UpdateLayeredWindow).

Text and background opacity are independent because we compose one RGBA frame
ourselves and only redraw when the visible content actually changes. The Tk
root is kept only as a timer/message loop; this window is not a Tk widget.
'''
from __future__ import annotations

import ctypes
import logging
import os
from ctypes import wintypes

from .overlay_render import premultiplied_bgra, render_frame

log = logging.getLogger('loltrans.overlay')

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
WM_NCHITTEST = 0x0084
WM_ERASEBKGND = 0x0014
HTTRANSPARENT = -1
HTCLIENT = 1
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
ULW_ALPHA = 2
DIB_RGB_COLORS = 0

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    '''ctypes mirror of Win32 WNDCLASSW for registering the overlay window class.'''
    _fields_ = [
        ('style', wintypes.UINT), ('lpfnWndProc', ctypes.c_void_p),
        ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int),
        ('hInstance', ctypes.c_void_p), ('hIcon', ctypes.c_void_p),
        ('hCursor', ctypes.c_void_p), ('hbrBackground', ctypes.c_void_p),
        ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR),
    ]


class BLENDFUNCTION(ctypes.Structure):
    '''ctypes mirror of Win32 BLENDFUNCTION for UpdateLayeredWindow.'''
    _fields_ = [('BlendOp', ctypes.c_ubyte), ('BlendFlags', ctypes.c_ubyte),
                ('SourceConstantAlpha', ctypes.c_ubyte), ('AlphaFormat', ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    '''ctypes mirror of Win32 BITMAPINFOHEADER for the top-down DIB.'''
    _fields_ = [
        ('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
        ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD),
        ('biCompression', wintypes.DWORD), ('biSizeImage', wintypes.DWORD),
        ('biXPelsPerMeter', wintypes.LONG), ('biYPelsPerMeter', wintypes.LONG),
        ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    '''ctypes mirror of Win32 BITMAPINFO (header + one colour entry).'''
    _fields_ = [('bmiHeader', BITMAPINFOHEADER), ('bmiColors', wintypes.DWORD * 3)]


_API_READY = False


def _init_api() -> None:
    '''Configure ctypes prototypes for the Win32/GDI functions used by the overlay (once).'''
    global _API_READY
    if _API_READY:
        return
    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    k = ctypes.windll.kernel32
    u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.DefWindowProcW.restype = LRESULT
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                  wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                                  wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    u.RegisterClassW.restype = wintypes.ATOM
    u.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    u.UnregisterClassW.restype = wintypes.BOOL
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.ShowWindow.restype = wintypes.BOOL
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.DestroyWindow.restype = wintypes.BOOL
    u.GetDC.argtypes = [wintypes.HWND]
    u.GetDC.restype = wintypes.HDC
    u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    u.ReleaseDC.restype = ctypes.c_int
    u.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
                                      ctypes.POINTER(wintypes.SIZE), wintypes.HDC,
                                      ctypes.POINTER(wintypes.POINT), wintypes.COLORREF,
                                      ctypes.c_void_p, wintypes.DWORD]
    u.UpdateLayeredWindow.restype = wintypes.BOOL
    g.CreateCompatibleDC.argtypes = [wintypes.HDC]
    g.CreateCompatibleDC.restype = wintypes.HDC
    g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    g.CreateDIBSection.restype = wintypes.HBITMAP
    g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    g.SelectObject.restype = wintypes.HGDIOBJ
    g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    g.DeleteObject.restype = wintypes.BOOL
    g.DeleteDC.argtypes = [wintypes.HDC]
    g.DeleteDC.restype = wintypes.BOOL
    k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    k.GetModuleHandleW.restype = wintypes.HMODULE
    _API_READY = True


def _clamp01(v, default: float) -> float:
    '''Clamp a numeric value to [0, 1], returning default if it is not numeric.'''
    try:
        f = float(v)
    except Exception:
        return default
    return max(0.0, min(1.0, f))


class OverlayWindow:
    '''Per-pixel-alpha, click-through, topmost overlay window.

    API is compatible with the previous Tk overlay: render(entries, error),
    toggle(), close(), .visible. In the CLI path `root` is withdrawn (used only as
    the Tk timer loop); the GUI passes withdraw_root=False to keep its window visible.
    '''

    def __init__(self, root, overlay_cfg: dict, mode_label: str, default_pos: tuple[int, int],
                 *, withdraw_root: bool = True):
        '''Resolve geometry/style, register the window class, and create the layered window and DIB.'''
        _init_api()
        self.root = root
        self.mode_label = mode_label
        self.w = max(80, int(overlay_cfg.get('width', 520)))
        self.h = max(40, int(overlay_cfg.get('height', 300)))
        x = overlay_cfg.get('x')
        y = overlay_cfg.get('y')
        self.x = int(default_pos[0] if x is None else x)
        self.y = int(default_pos[1] if y is None else y)
        self.font_size = int(overlay_cfg.get('font_size', 12))
        # New split settings; old `opacity` is honoured as background fallback.
        self.bg_opacity = _clamp01(overlay_cfg.get('background_opacity',
                                               overlay_cfg.get('opacity', 0.55)), 0.55)
        self.text_opacity = _clamp01(overlay_cfg.get('text_opacity', 1.0), 1.0)
        self.click_through = bool(overlay_cfg.get('click_through', True))
        self.visible = True
        self._closed = False
        self._dirty = False
        self._last_sig = None
        self._latest_entries: list[dict] = []
        self._latest_error: str | None = None
        self._hwnd = 0
        self._memdc = 0
        self._dib = 0
        self._old_bmp = 0
        self._bits_ptr = 0
        self._hinstance = 0
        self._class_name = f'LolTransOverlay_{os.getpid()}_{id(self) & 0xffffff:x}'
        self._wndproc_cb = None

        if root is not None and withdraw_root:
            try:
                root.withdraw()  # CLI mode: Tk is only our timer/message loop now
            except Exception:
                pass

        u = ctypes.windll.user32
        g = ctypes.windll.gdi32
        k = ctypes.windll.kernel32
        self._hinstance = int(k.GetModuleHandleW(None) or 0)

        self._wndproc_cb = WNDPROC(self._wndproc)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(self._wndproc_cb, ctypes.c_void_p).value
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = self._hinstance
        wc.hIcon = 0
        wc.hCursor = 0
        wc.hbrBackground = 0
        wc.lpszMenuName = None
        wc.lpszClassName = self._class_name
        if not u.RegisterClassW(ctypes.byref(wc)):
            raise ctypes.WinError(ctypes.get_last_error())

        ex = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self.click_through:
            ex |= WS_EX_TRANSPARENT
        self._hwnd = u.CreateWindowExW(ex, self._class_name, 'LoL Translator', WS_POPUP,
                                       self.x, self.y, self.w, self.h,
                                       None, None, self._hinstance, None)
        if not self._hwnd:
            raise ctypes.WinError(ctypes.get_last_error())

        # One reusable 32bpp top-down DIB + memory DC. No GDI allocation per frame.
        self._memdc = g.CreateCompatibleDC(None)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.w
        bmi.bmiHeader.biHeight = -self.h  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        ppv = ctypes.c_void_p()
        self._dib = g.CreateDIBSection(self._memdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                       ctypes.byref(ppv), None, 0)
        if not self._dib:
            raise ctypes.WinError(ctypes.get_last_error())
        self._bits_ptr = int(ppv.value or 0)
        self._old_bmp = g.SelectObject(self._memdc, self._dib)
        self._last_sig = None
        self.render([], None)
        if self._hwnd:
            u.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        '''Window procedure for the overlay window; Win32 requires this callback.'''
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT if self.click_through else HTCLIENT
        if msg == WM_ERASEBKGND:
            return 1
        return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    @staticmethod
    def _signature(entries: list[dict], error: str | None):
        '''Content cache key derived from entries and the current error text.'''
        return ((error or '')[:200],
                tuple((e.get('raw', ''), e.get('translation', ''), e.get('status', ''),
                       e.get('note', '')) for e in (entries or [])))

    def render(self, entries: list[dict], error: str | None = None) -> None:
        '''Accept new content; redraw only when visible and the signature changed.'''
        if self._closed:
            return
        self._latest_entries = entries or []
        self._latest_error = error
        sig = self._signature(self._latest_entries, error)
        if sig == self._last_sig:
            return
        if not self.visible:
            self._dirty = True
            return
        self._draw(sig)

    def _draw(self, sig=None) -> None:
        '''Render the frame and submit it to UpdateLayeredWindow (with signature caching).'''
        if self._closed or not self._hwnd:
            return
        if sig is None:
            sig = self._signature(self._latest_entries, self._latest_error)
        frame = render_frame(self._latest_entries, self._latest_error, self.mode_label,
                             self.w, self.h, self.font_size, self.bg_opacity, self.text_opacity)
        raw = premultiplied_bgra(frame)
        expected = self.w * self.h * 4
        if len(raw) != expected:
            raise RuntimeError(f'frame byte size {len(raw)} != {expected}')
        ctypes.memmove(self._bits_ptr, raw, expected)
        u = ctypes.windll.user32
        hdc_screen = u.GetDC(None)
        try:
            pt_dst = wintypes.POINT(self.x, self.y)
            pt_src = wintypes.POINT(0, 0)
            size = wintypes.SIZE(self.w, self.h)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
            ok = u.UpdateLayeredWindow(self._hwnd, hdc_screen, ctypes.byref(pt_dst),
                                       ctypes.byref(size), self._memdc, ctypes.byref(pt_src),
                                       0, ctypes.byref(blend), ULW_ALPHA)
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            u.ReleaseDC(None, hdc_screen)
        self._last_sig = sig
        self._dirty = False

    def toggle(self) -> None:
        '''Show or hide the overlay in response to the hotkey.'''
        if self._closed or not self._hwnd:
            return
        u = ctypes.windll.user32
        if self.visible:
            u.ShowWindow(self._hwnd, SW_HIDE)
            self.visible = False
            return
        u.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
        self.visible = True
        if self._dirty:
            self._draw()

    def apply_style(self, overlay_cfg: dict) -> bool:
        '''Hot-reload font size / split opacities (preview uses this; main app can too).'''
        fs = max(8, int(overlay_cfg.get('font_size', self.font_size)))
        bg = _clamp01(overlay_cfg.get('background_opacity',
                       overlay_cfg.get('opacity', self.bg_opacity)), self.bg_opacity)
        tx = _clamp01(overlay_cfg.get('text_opacity', self.text_opacity), self.text_opacity)
        if (fs, bg, tx) == (self.font_size, self.bg_opacity, self.text_opacity):
            return False
        self.font_size, self.bg_opacity, self.text_opacity = fs, bg, tx
        self._last_sig = None  # force a redraw even when content is unchanged
        self._dirty = True
        if self.visible:
            self._draw()
        return True

    def close(self) -> None:
        '''Release GDI and window resources and unregister the window class.'''
        if self._closed:
            return
        self._closed = True
        u = ctypes.windll.user32
        g = ctypes.windll.gdi32
        if self._hwnd:
            try:
                u.DestroyWindow(self._hwnd)
            except Exception:
                pass
            self._hwnd = 0
        if self._memdc:
            if self._old_bmp:
                try:
                    g.SelectObject(self._memdc, self._old_bmp)
                except Exception:
                    pass
                self._old_bmp = 0
            try:
                g.DeleteDC(self._memdc)
            except Exception:
                pass
            self._memdc = 0
        if self._dib:
            try:
                g.DeleteObject(self._dib)
            except Exception:
                pass
            self._dib = 0
        self._bits_ptr = 0
        if self._class_name and self._hinstance:
            try:
                u.UnregisterClassW(self._class_name, self._hinstance)
            except Exception:
                pass
        self._wndproc_cb = None

