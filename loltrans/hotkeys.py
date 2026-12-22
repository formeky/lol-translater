'''Global hotkeys via Win32 RegisterHotKey (no keyboard hook).'''
from __future__ import annotations

import ctypes
import logging
import sys
import threading
from typing import Callable

log = logging.getLogger(__name__)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_NAMES = {
    'space': 0x20, 'tab': 0x09, 'enter': 0x0D, 'esc': 0x1B, 'escape': 0x1B,
    'backspace': 0x08, 'delete': 0x2E, 'insert': 0x2D, 'home': 0x24, 'end': 0x23,
    'pageup': 0x21, 'pagedown': 0x22, 'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27,
    '`': 0xC0, '~': 0xC0, '-': 0xBD, '=': 0xBB, '[': 0xDB, ']': 0xDD, ';': 0xBA,
    "'": 0xDE, ',': 0xBC, '.': 0xBE, '/': 0xBF, '\\': 0xDC,
}
for _i in range(1, 13):
    VK_NAMES[f'f{_i}'] = 0x6F + _i


def parse_hotkey(spec: str) -> tuple[int, int]:
    '''Parse "ctrl+alt+h" -> (modifiers, virtual-key). Raises ValueError.'''
    if not spec or not spec.strip():
        raise ValueError('empty hotkey')
    parts = [p.strip().lower() for p in spec.replace(' ', '').split('+') if p.strip()]
    mods = 0
    vk: int | None = None
    for p in parts:
        if p in ('ctrl', 'control'):
            mods |= MOD_CONTROL
        elif p == 'alt':
            mods |= MOD_ALT
        elif p == 'shift':
            mods |= MOD_SHIFT
        elif p in ('win', 'super', 'meta'):
            mods |= MOD_WIN
        elif p in VK_NAMES:
            vk = VK_NAMES[p]
        elif len(p) == 1 and p.isalnum():
            vk = ord(p.upper())
        else:
            raise ValueError(f'不认识的按键: {p!r} (in {spec!r})')
    if vk is None:
        raise ValueError(f'热键缺少主键: {spec!r}')
    return mods, vk


class HotkeyManager:
    '''Registers global hotkeys in a daemon thread and forwards names to a callback.'''

    def __init__(self, actions: dict[str, str], on_action: Callable[[str], None]):
        '''Store the action->hotkey mapping and the callback that receives action names.'''
        self.actions = dict(actions)
        self.on_action = on_action
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ids: dict[int, str] = {}

    def start(self) -> None:
        '''Start the daemon message-loop thread that registers hotkeys.'''
        self._thread = threading.Thread(target=self._run, name='hotkeys', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        '''Post WM_QUIT to the hotkey thread so it unregisters and exits.'''
        if self._tid and sys.platform == 'win32':
            try:
                ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)
            except Exception:
                pass

    def join(self, timeout: float = 1.0) -> None:
        '''Wait for the hotkey message-loop thread to exit (call after stop()).'''
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=timeout)

    def _run(self) -> None:
        '''Register hotkeys, pump the thread's message queue, and dispatch WM_HOTKEY actions.'''
        if sys.platform != 'win32':
            log.warning('全局热键只支持 Windows')
            return
        from ctypes import wintypes
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        self._tid = int(kernel32.GetCurrentThreadId())
        for idx, (name, spec) in enumerate(self.actions.items(), 1):
            try:
                mods, vk = parse_hotkey(spec)
            except ValueError as exc:
                log.warning('热键配置无效 %s=%r: %s', name, spec, exc)
                continue
            if not user32.RegisterHotKey(None, idx, mods | MOD_NOREPEAT, vk):
                log.warning('热键注册失败（可能被别的程序占用或权限不足）: %s = %s', name, spec)
                continue
            self._ids[idx] = name
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                name = self._ids.get(int(msg.wParam))
                if name:
                    try:
                        self.on_action(name)
                    except Exception:
                        log.exception('hotkey callback failed')
        for idx in list(self._ids):
            user32.UnregisterHotKey(None, idx)

