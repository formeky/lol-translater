'''Global hotkeys via GetAsyncKeyState polling (works while LoL holds raw-input focus).'''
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


MOD_VKS = {
    MOD_ALT: (0x12, 0xA4, 0xA5),       # VK_MENU, VK_LMENU, VK_RMENU
    MOD_CONTROL: (0x11, 0xA2, 0xA3),   # VK_CONTROL, VK_LCONTROL, VK_RCONTROL
    MOD_SHIFT: (0x10, 0xA0, 0xA1),     # VK_SHIFT, VK_LSHIFT, VK_RSHIFT
    MOD_WIN: (0x5B, 0x5C),             # VK_LWIN, VK_RWIN
}


class HotkeyManager:
    '''Poll global hotkey state with GetAsyncKeyState and forward action names to a callback.

    RegisterHotKey/WM_HOTKEY is swallowed while League of Legends holds foreground
    raw-input focus, so we poll instead. No keyboard hook is installed.
    '''
    POLL_S = 0.025

    def __init__(self, actions: dict[str, str], on_action: Callable[[str], None]):
        '''Store the action->hotkey mapping, parse specs, and remember the callback.'''
        self.actions = dict(actions)
        self.on_action = on_action
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._specs: list[tuple[str, int, int]] = []
        for name, spec in self.actions.items():
            try:
                mods, vk = parse_hotkey(spec)
            except ValueError as exc:
                log.warning('热键配置无效 %s=%r: %s', name, spec, exc)
                continue
            self._specs.append((name, mods, vk))
        self._held = {name: False for name, _, _ in self._specs}

    def start(self) -> None:
        '''Start the daemon polling thread.'''
        self._stop_event.clear()
        for name in self._held:
            self._held[name] = False
        self._thread = threading.Thread(target=self._run, name='hotkeys', daemon=True)
        self._thread.start()

    def stop(self) -> None:
        '''Ask the polling thread to exit.'''
        self._stop_event.set()

    def join(self, timeout: float = 1.0) -> None:
        '''Wait for the polling thread to exit (call after stop()).'''
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=timeout)

    def _run(self) -> None:
        '''Poll GetAsyncKeyState; fire each action once per press (rising edge).'''
        if sys.platform != 'win32':
            log.warning('全局热键只支持 Windows')
            return
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short

        def is_down(vk: int) -> bool:
            return bool(user32.GetAsyncKeyState(int(vk)) & 0x8000)

        def mods_down(mods: int) -> bool:
            for bit, vks in MOD_VKS.items():
                if mods & bit and not any(is_down(v) for v in vks):
                    return False
            return True

        while not self._stop_event.wait(self.POLL_S):
            for name, mods, vk in self._specs:
                down = bool(mods_down(mods) and is_down(vk))
                if down and not self._held.get(name, False):
                    self._held[name] = True
                    try:
                        self.on_action(name)
                    except Exception:
                        log.exception('hotkey callback failed')
                elif not down:
                    self._held[name] = False

