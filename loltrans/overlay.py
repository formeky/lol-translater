'''Win32 per-pixel-alpha layered overlay (UpdateLayeredWindow).

Text and background opacity are independent because we compose one RGBA frame
ourselves and only redraw when the visible content actually changes. The Tk
root is kept only as a timer/message loop; this window is not a Tk widget.
'''
from __future__ import annotations

import ctypes
import logging
import os
import threading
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
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_KEYDOWN = 0x0100
VK_ESCAPE = 0x1B
WM_APP_MOVE_ESC = 0x8000 + 17
GWL_EXSTYLE = -20
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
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
    u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    u.SetWindowLongW.restype = ctypes.c_long
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, wintypes.UINT]
    u.SetWindowPos.restype = wintypes.BOOL
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.GetCursorPos.restype = wintypes.BOOL
    u.SetCapture.argtypes = [wintypes.HWND]
    u.SetCapture.restype = wintypes.HWND
    u.ReleaseCapture.restype = wintypes.BOOL
    u.GetForegroundWindow.restype = wintypes.HWND
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL
    u.SetFocus.argtypes = [wintypes.HWND]
    u.SetFocus.restype = wintypes.HWND
    _API_READY = True


def _clamp01(v, default: float) -> float:
    '''Clamp a numeric value to [0, 1], returning default if it is not numeric.'''
    try:
        f = float(v)
    except Exception:
        return default
    return max(0.0, min(1.0, f))


def _clamp_overlay_pos(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    '''Keep the overlay inside the virtual desktop (all monitors), even after resolution changes.'''
    u = ctypes.windll.user32
    left = int(u.GetSystemMetrics(SM_XVIRTUALSCREEN))
    top = int(u.GetSystemMetrics(SM_YVIRTUALSCREEN))
    width = int(u.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    height = int(u.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    if width <= 0 or height <= 0:  # fallback to the primary screen
        left = top = 0
        width = int(u.GetSystemMetrics(0)) or 1920
        height = int(u.GetSystemMetrics(1)) or 1080
    max_x = max(left, left + width - int(w))
    max_y = max(top, top + height - int(h))
    return max(left, min(int(x), max_x)), max(top, min(int(y), max_y))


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
        self.x, self.y = _clamp_overlay_pos(self.x, self.y, self.w, self.h)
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
        self._move_mode = False
        self._dragging = False
        self._esc_stop: threading.Event | None = None
        self._esc_thread: threading.Thread | None = None
        self._drag_offset = (0, 0)
        self._move_origin = (self.x, self.y)
        self._move_prev_foreground = 0
        self._base_exstyle = 0
        self.on_moved = None  # optional callback(x, y) after a drag is committed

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
        self._base_exstyle = ex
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

    # -- move mode -----------------------------------------------------
    @property
    def move_mode(self) -> bool:
        '''True while the overlay is in interactive drag-to-move mode.'''
        return self._move_mode

    def _apply_move_exstyle(self, moving: bool) -> None:
        '''Clear click-through/no-activate in move mode so mouse drags and Esc reach the window.'''
        if not self._hwnd:
            return
        ex = self._base_exstyle
        if moving:
            ex &= ~(WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
        try:
            ctypes.windll.user32.SetWindowLongW(self._hwnd, GWL_EXSTYLE, ex)
        except Exception:
            log.exception('设置移动模式窗口样式失败')

    def start_move_mode(self) -> bool:
        '''Enter move mode: show the hint border, accept drags; returns False if unavailable.'''
        if self._closed or not self._hwnd or self._move_mode:
            return False
        u = ctypes.windll.user32
        if not self.visible:
            u.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
            self.visible = True
        self._move_origin = (self.x, self.y)
        try:
            self._move_prev_foreground = int(u.GetForegroundWindow() or 0)
        except Exception:
            self._move_prev_foreground = 0
        self._move_mode = True
        self._dragging = False
        self._apply_move_exstyle(True)
        self._start_esc_poll()
        self._draw()
        return True

    def _start_esc_poll(self) -> None:
        '''Poll Esc with GetAsyncKeyState in a tiny thread (RegisterHotKey is swallowed by LoL).'''
        self._stop_esc_poll()
        stop = threading.Event()
        self._esc_stop = stop
        hwnd = self._hwnd

        def poll() -> None:
            u = ctypes.windll.user32
            while not stop.wait(0.025):
                if not self._move_mode:
                    break
                if u.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
                    try:
                        u.PostMessageW(hwnd, WM_APP_MOVE_ESC, 0, 0)
                    except Exception:
                        pass
                    break

        self._esc_thread = threading.Thread(target=poll, name='overlay-esc', daemon=True)
        self._esc_thread.start()

    def _stop_esc_poll(self) -> None:
        '''Stop the move-mode Esc poller (safe to call from the Tk thread or a callback).'''
        stop = self._esc_stop
        self._esc_stop = None
        if stop is not None:
            stop.set()
        th = self._esc_thread
        self._esc_thread = None
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=0.3)

    def cancel_move_mode(self) -> None:
        '''Leave move mode and restore the position from before the drag started.'''
        if not self._move_mode:
            return
        self._dragging = False
        try:
            ctypes.windll.user32.ReleaseCapture()
        except Exception:
            pass
        ox, oy = self._move_origin
        if (self.x, self.y) != (ox, oy):
            self._move_window_to(ox, oy)
        self._end_move_mode()

    def _end_move_mode(self) -> None:
        '''Restore normal styles/focus/redraw after move mode ends.'''
        self._move_mode = False
        self._dragging = False
        self._stop_esc_poll()
        self._apply_move_exstyle(False)
        try:
            self._draw()
        except Exception:
            log.exception('重绘悬浮窗失败')
        try:
            u = ctypes.windll.user32
            if self._move_prev_foreground and u.GetForegroundWindow() == self._hwnd:
                if u.IsWindow(self._move_prev_foreground):
                    u.SetForegroundWindow(self._move_prev_foreground)
        except Exception:
            pass
        self._move_prev_foreground = 0

    def _finish_drag(self) -> None:
        '''Mouse released: keep the new position, exit move mode, notify the owner.'''
        self._dragging = False
        try:
            ctypes.windll.user32.ReleaseCapture()
        except Exception:
            pass
        x, y = self.x, self.y
        self._end_move_mode()
        cb = self.on_moved
        if cb is not None:
            try:
                cb(x, y)
            except Exception:
                log.exception('on_moved callback failed')

    def _move_window_to(self, x: int, y: int) -> tuple[int, int]:
        '''Move the layered window (clamped to the virtual desktop) and update self.x/y.'''
        nx, ny = _clamp_overlay_pos(x, y, self.w, self.h)
        if self._hwnd:
            ctypes.windll.user32.SetWindowPos(self._hwnd, None, nx, ny, 0, 0,
                                              SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        self.x, self.y = nx, ny
        return nx, ny

    def move_to(self, x: int, y: int) -> tuple[int, int]:
        '''Move programmatically (config hot-reload / Reset position); returns the clamped x, y.'''
        if self._closed or not self._hwnd:
            return self.x, self.y
        return self._move_window_to(int(x), int(y))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        '''Window procedure: hit-testing, plus drag/right-click/Esc handling in move mode.'''
        if msg == WM_NCHITTEST:
            return HTCLIENT if (self._move_mode or not self.click_through) else HTTRANSPARENT
        if msg == WM_ERASEBKGND:
            return 1
        if self._move_mode:
            try:
                if msg == WM_APP_MOVE_ESC:
                    self.cancel_move_mode()
                    return 0
                if msg == WM_LBUTTONDOWN and not self._dragging:
                    pt = wintypes.POINT()
                    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                    self._drag_offset = (int(pt.x) - self.x, int(pt.y) - self.y)
                    self._dragging = True
                    ctypes.windll.user32.SetCapture(hwnd)
                    return 0
                if msg == WM_MOUSEMOVE and self._dragging:
                    pt = wintypes.POINT()
                    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                    self._move_window_to(int(pt.x) - self._drag_offset[0],
                                         int(pt.y) - self._drag_offset[1])
                    return 0
                if msg == WM_LBUTTONUP and self._dragging:
                    self._finish_drag()
                    return 0
                if msg == WM_RBUTTONDOWN:
                    self.cancel_move_mode()
                    return 0
                if msg == WM_KEYDOWN and int(wparam) == VK_ESCAPE:
                    self.cancel_move_mode()
                    return 0
            except Exception:
                log.exception('悬浮窗移动模式消息处理失败')
        return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    @staticmethod
    def _signature(entries: list[dict], error: str | None, moving: bool = False):
        '''Content cache key derived from entries, the current error text and move-mode state.'''
        return (bool(moving), (error or '')[:200],
                tuple((e.get('raw', ''), e.get('translation', ''), e.get('status', ''),
                       e.get('note', '')) for e in (entries or [])))

    def render(self, entries: list[dict], error: str | None = None) -> None:
        '''Accept new content; redraw only when visible and the signature changed.'''
        if self._closed:
            return
        self._latest_entries = entries or []
        self._latest_error = error
        sig = self._signature(self._latest_entries, error, self._move_mode)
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
            sig = self._signature(self._latest_entries, self._latest_error, self._move_mode)
        frame = render_frame(self._latest_entries, self._latest_error, self.mode_label,
                             self.w, self.h, self.font_size, self.bg_opacity, self.text_opacity,
                             moving=self._move_mode)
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
        if self._move_mode:
            self.cancel_move_mode()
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
        if self._move_mode:
            self._move_mode = False
            self._dragging = False
            try:
                ctypes.windll.user32.ReleaseCapture()
            except Exception:
                pass
        self._stop_esc_poll()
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

