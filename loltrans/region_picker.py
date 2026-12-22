'''Fullscreen drag-to-select region picker for the chat ROI.'''
from __future__ import annotations

import sys


def find_league_window() -> int:
    '''Return the League of Legends in-game window handle, or 0.'''
    if sys.platform != 'win32':
        return 0
    import ctypes
    h = ctypes.windll.user32.FindWindowW('RiotWindowClass', None)
    return int(h or 0)


def activate_league_window(wait_s: float = 1.0) -> int:
    '''Bring the running LoL game window to the foreground before taking the screenshot.

    This is what makes `python run.py pick` work when launched from the desktop:
    the game is behind the terminal when the command starts, and the picker needs
    a screenshot of the game, not of the desktop.
    '''
    if sys.platform != 'win32':
        raise RuntimeError('pick 只支持 Windows。')
    import ctypes
    import time
    u = ctypes.windll.user32
    h = find_league_window()
    if not h:
        raise RuntimeError('没找到英雄联盟对局窗口：请先进入对局（游戏用无边框/窗口模式）后再运行 python run.py pick。')
    u.ShowWindow(h, 9)  # SW_RESTORE in case it was minimized
    u.SetForegroundWindow(h)
    deadline = time.time() + max(0.2, wait_s)
    while time.time() < deadline and u.GetForegroundWindow() != h:
        time.sleep(0.05)
    if u.GetForegroundWindow() != h:
        # Windows sometimes refuses SetForegroundWindow from a background process.
        try:
            fg = u.GetForegroundWindow()
            tid_fg = u.GetWindowThreadProcessId(fg, None)
            tid_me = ctypes.windll.kernel32.GetCurrentThreadId()
            u.AttachThreadInput(tid_me, tid_fg, True)
            u.BringWindowToTop(h)
            u.SetForegroundWindow(h)
            u.SetFocus(h)
            u.AttachThreadInput(tid_me, tid_fg, False)
            time.sleep(0.25)
        except Exception:
            pass
    if u.GetForegroundWindow() != h:
        raise RuntimeError('无法把英雄联盟对局窗口切到前台；请手动 Alt+Tab 回游戏后再运行 python run.py pick。')
    time.sleep(0.45)  # let the game redraw after switching
    return h


def pick_region(auto_activate: bool = True, *, parent=None, restore_game: bool = True) -> tuple[int, int, int, int] | None:
    '''Activate the game, freeze a screenshot of it, drag a rectangle. Esc cancels.

    CLI mode uses its own Tk root and mainloop. The GUI passes parent=its root
    so the picker runs as a Toplevel on the existing event loop; in that mode
    restore_game=False lets the caller bring the control window back afterwards.
    '''
    import ctypes
    import tkinter as tk
    from PIL import ImageGrab, ImageTk

    game_hwnd = 0
    if auto_activate and sys.platform == 'win32':
        game_hwnd = activate_league_window()
    shot = ImageGrab.grab(all_screens=False)
    sw, sh = shot.size
    result: list[tuple[int, int, int, int]] = []

    own_root = parent is None
    root = tk.Tk() if own_root else tk.Toplevel(parent)
    root.overrideredirect(True)
    root.geometry(f'{sw}x{sh}+0+0')
    root.attributes('-topmost', True)
    root.focus_force()

    photo = ImageTk.PhotoImage(shot)
    canvas = tk.Canvas(root, width=sw, height=sh, highlightthickness=0, bd=0, cursor='crosshair')
    canvas.pack(fill='both', expand=True)
    canvas.create_image(0, 0, anchor='nw', image=photo)
    canvas.create_rectangle(16, 14, sw - 16, 58, fill='#000000', outline='')
    canvas.create_text(28, 36, anchor='w', fill='#ffffff', font=('Microsoft YaHei UI', 13),
                       text='已切到游戏截图：拖拽框选聊天消息区（只框消息，别带太多 UI）；Esc 取消')
    state: dict = {'x': 0, 'y': 0, 'rect': None}

    def clamp(v: int, hi: int) -> int:
        '''Clamp a coordinate to the inclusive range [0, hi].'''
        return max(0, min(int(v), hi))

    def on_press(e):
        '''Record the drag origin and create the selection rectangle.'''
        state['x'] = clamp(e.x, sw)
        state['y'] = clamp(e.y, sh)
        if state['rect'] is None:
            state['rect'] = canvas.create_rectangle(state['x'], state['y'], state['x'], state['y'],
                                                     outline='#ff3b30', width=3)
        canvas.coords(state['rect'], state['x'], state['y'], state['x'], state['y'])

    def on_move(e):
        '''Update the rubber-band rectangle edges while dragging.'''
        if state['rect'] is None:
            return
        canvas.coords(state['rect'], state['x'], state['y'], clamp(e.x, sw), clamp(e.y, sh))

    def on_release(e):
        '''Finish the drag: accept a rectangle >=20x15, then close the picker.'''
        if state['rect'] is None:
            return
        x2 = clamp(e.x, sw)
        y2 = clamp(e.y, sh)
        x1, x2 = sorted((state['x'], x2))
        y1, y2 = sorted((state['y'], y2))
        if x2 - x1 < 20 or y2 - y1 < 15:
            canvas.delete(state['rect'])
            state['rect'] = None
            return
        ox, oy = root.winfo_rootx(), root.winfo_rooty()
        result.append((x1 + ox, y1 + oy, x2 + ox, y2 + oy))
        root.destroy()

    canvas.bind('<ButtonPress-1>', on_press)
    canvas.bind('<B1-Motion>', on_move)
    canvas.bind('<ButtonRelease-1>', on_release)
    root.bind('<Escape>', lambda e: root.destroy())
    canvas.focus_set()
    if own_root:
        root.mainloop()
    else:
        root.wait_window()  # nested event loop on the GUI's Tk root
    if restore_game and game_hwnd:
        try:
            ctypes.windll.user32.SetForegroundWindow(game_hwnd)
        except Exception:
            pass
    return result[0] if result else None

