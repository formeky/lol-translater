'''Test helper: send Unicode text to the game chat through Windows SendInput.

LoL's chat ignores the Windows clipboard (it keeps its own session clipboard),
so Ctrl+V from a browser/Notepad does not work. SendInput Unicode goes through
the normal keyboard input path and works without installing a Korean IME.
'''
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

VK_RETURN = 0x0D
VK_SHIFT = 0x10
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    '''ctypes mirror of Win32 KEYBDINPUT (keyboard SendInput record).'''
    _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                ('time', wintypes.DWORD), ('dwExtraInfo', ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    '''ctypes mirror of Win32 MOUSEINPUT (needed for the INPUT union layout).'''
    _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ULONG_PTR)]


class _INPUTUNION(ctypes.Union):
    '''ctypes union with the keyboard and mouse members of Win32 INPUT.'''
    _fields_ = [('ki', KEYBDINPUT), ('mi', MOUSEINPUT)]


class INPUT(ctypes.Structure):
    '''ctypes mirror of Win32 INPUT (type + union).'''
    _fields_ = [('type', wintypes.DWORD), ('u', _INPUTUNION)]


def _send(inputs) -> None:
    '''Send a sequence of keyboard INPUT records and verify all were accepted.'''
    arr = (INPUT * len(inputs))()
    for i, x in enumerate(inputs):
        arr[i].type = 1
        arr[i].u.ki = x
    n = ctypes.windll.user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))
    if n != len(arr):
        raise RuntimeError(f'SendInput 只发送了 {n}/{len(arr)} 个事件')


def send_unicode(text: str) -> None:
    '''Type arbitrary Unicode (Hangul etc.) as key events; no IME needed.'''
    inputs = []
    for ch in text:
        cp = ord(ch)
        inputs.append(KEYBDINPUT(0, cp, KEYEVENTF_UNICODE, 0, 0))
        inputs.append(KEYBDINPUT(0, cp, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))
    if inputs:
        _send(inputs)


def send_vk(vk: int, mods: tuple[int, ...] = ()) -> None:
    '''Send a virtual-key press; send scan code too so games polling keys see it.'''
    scan = ctypes.windll.user32.MapVirtualKeyW(vk, 0)
    inputs = []
    for m in mods:
        ms = ctypes.windll.user32.MapVirtualKeyW(m, 0)
        inputs.append(KEYBDINPUT(m, ms, 0, 0, 0))
    inputs.append(KEYBDINPUT(vk, scan, 0, 0, 0))
    inputs.append(KEYBDINPUT(vk, scan, KEYEVENTF_KEYUP, 0, 0))
    for m in reversed(mods):
        ms = ctypes.windll.user32.MapVirtualKeyW(m, 0)
        inputs.append(KEYBDINPUT(m, ms, KEYEVENTF_KEYUP, 0, 0))
    _send(inputs)


def say_in_game(text: str, open_chat: bool = True) -> None:
    '''Activate LoL, type text into the chat input (newlines via Shift+Enter), send.'''
    if sys.platform != 'win32':
        raise RuntimeError('say 只支持 Windows。')
    if not text.strip():
        raise RuntimeError('say 需要非空文字。')
    from .region_picker import activate_league_window
    activate_league_window()
    time.sleep(0.15)
    if open_chat:
        send_vk(VK_RETURN)  # Enter opens the chat input when it is closed
        time.sleep(0.35)
    parts = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    for i, part in enumerate(parts):
        if part:
            send_unicode(part)
            time.sleep(0.05)
        if i < len(parts) - 1:
            send_vk(VK_RETURN, mods=(VK_SHIFT,))  # Shift+Enter = newline in LoL chat
            time.sleep(0.2)
    time.sleep(0.2)
    send_vk(VK_RETURN)  # send
    time.sleep(0.4)

