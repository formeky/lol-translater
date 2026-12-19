'''Standalone overlay preview: sample data only, no capture / OCR / API calls.'''
from __future__ import annotations

import logging
import os
import queue

from .capture import screen_size
from .config import load_config
from .hotkeys import HotkeyManager
from .overlay import OverlayWindow

log = logging.getLogger('loltrans.preview')


def sample_frames() -> list[list[dict]]:
    '''A few static snapshots that exercise done / note / pending styles.'''
    base = [
        {'raw': '[Team] Jack (Lux): 미드 미아', 'translation': '中单 MISS', 'status': 'done', 'note': ''},
        {'raw': '[전체] 하늘 (가렌): ㅋㅋㅋㅋ', 'translation': '哈哈哈哈', 'status': 'done', 'note': ''},
        {'raw': '[Team] 민수 (리 신): 바론 가자 점멸 없다', 'translation': '去大龙，对面没闪', 'status': 'done', 'note': 'ocr?'},
    ]
    pending = {'raw': '[Team] Jack (Lux): 탑 로밍 조심', 'translation': '', 'status': 'pending', 'note': ''}
    done = {'raw': '[Team] Jack (Lux): 탑 로밍 조심', 'translation': '上路游走，小心', 'status': 'done', 'note': ''}
    more = {'raw': '[전체] 하늘 (가렌): ㅅㄱ', 'translation': '辛苦了', 'status': 'done', 'note': ''}
    extras = [
        {'raw': '[Team] 민수 (리 신): 정글 미아', 'translation': '打野 MISS', 'status': 'done', 'note': ''},
        {'raw': '[전체] 하늘 (가렌): 용 먹고 바론', 'translation': '拿完小龙去大龙', 'status': 'done', 'note': ''},
        {'raw': '[Team] Jack (Lux): 와드 박아', 'translation': '插个眼', 'status': 'done', 'note': ''},
        {'raw': '[전체] 하늘 (가렌): ㅈㅅ', 'translation': '抱歉', 'status': 'done', 'note': ''},
        {'raw': '[Team] 민수 (리 신): 탑 다이브 조심', 'translation': '小心上路越塔', 'status': 'done', 'note': ''},
        {'raw': '[Team] Jack (Lux): 점멸 없다', 'translation': '没闪', 'status': 'done', 'note': ''},
    ]
    frames = [[dict(x) for x in base],
              [dict(x) for x in base] + [dict(pending)],
              [dict(x) for x in base] + [dict(done)],
              [dict(x) for x in base] + [dict(done), dict(more)]]
    acc = [dict(x) for x in base] + [dict(done), dict(more)]
    for ex in extras:
        acc = acc + [dict(ex)]
        frames.append([dict(x) for x in acc])
    return frames


def run_preview(config_path: str, seconds: float = 0.0, font_size: int | None = None,
                max_lines: int | None = None) -> int:
    '''Show the real OverlayWindow with canned entries; hotkeys still work.'''

    def load_overlay():
        '''Load config and apply optional CLI font-size/max-lines overrides for preview.'''
        c = load_config(config_path)
        o = dict(c.get('overlay') or {})
        if font_size:
            o['font_size'] = int(font_size)
        if max_lines:
            o['max_lines'] = int(max_lines)
        return c, o

    cfg, ov = load_overlay()
    w = int(ov.get('width', 520))
    h = int(ov.get('height', 300))
    try:
        sw, sh = screen_size()
    except Exception:
        sw, sh = 1920, 1080
    x = ov.get('x')
    y = ov.get('y')
    x = int(max(0, sw - w - 80) if x is None else x)
    y = int(max(0, (sh - h) // 2 - 100) if y is None else y)
    ov['x'] = x
    ov['y'] = y

    import tkinter as tk
    root = tk.Tk()
    overlay = OverlayWindow(root, ov, '悬浮窗预览（示例数据）', (x, y))
    frames = sample_frames()
    state = {'i': 0, 'closed': False, 'max_lines': max(1, int(ov.get('max_lines', 6)))}
    try:
        state['mtime'] = os.stat(config_path).st_mtime_ns
    except OSError:
        state['mtime'] = None

    def step() -> None:
        '''Tk timer: hot-reload style fields, draw the next sample frame, schedule again.'''
        if state['closed']:
            return
        # preview only: watch config.json and hot-reload style fields (font size / opacities)
        try:
            m = os.stat(config_path).st_mtime_ns
            if m != state.get('mtime'):
                _cfg2, ov2 = load_overlay()
                state['mtime'] = m
                if overlay.apply_style(ov2):
                    print(f'[预览] 已重载样式: font_size={overlay.font_size} '
                          f'background_opacity={overlay.bg_opacity:g} text_opacity={overlay.text_opacity:g}')
                new_max = max(1, int(ov2.get('max_lines', state['max_lines'])))
                if new_max != state['max_lines']:
                    state['max_lines'] = new_max
                    print(f'[预览] max_lines={new_max}')
        except Exception as exc:
            print(f'[预览] 读取 config 失败，稍后重试: {exc}')
        frame = frames[state['i'] % len(frames)]
        overlay.render(frame[-state['max_lines']:], None)
        state['i'] += 1
        root.after(2500, step)

    def close() -> None:
        '''Stop hotkeys, close the overlay and destroy the Tk root.'''
        state['closed'] = True
        try:
            if hotkeys is not None:
                hotkeys.stop()
        except Exception:
            pass
        try:
            overlay.close()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass

    hk_cfg = cfg.get('hotkeys') or {}
    hk_actions = {k: v for k, v in hk_cfg.items() if k in ('toggle_overlay', 'quit')}
    actions: queue.Queue = queue.Queue()
    hotkeys = HotkeyManager(hk_actions, actions.put) if hk_actions else None
    if hotkeys:
        hotkeys.start()

    def poll_actions() -> None:
        '''Tk timer: process queued toggle/quit hotkey actions.'''
        try:
            while True:
                act = actions.get_nowait()
                if act == 'toggle_overlay':
                    overlay.toggle()
                elif act == 'quit':
                    close()
                    return
        except queue.Empty:
            pass
        if not state['closed']:
            root.after(100, poll_actions)

    print('悬浮窗预览：只用 overlay 配置显示示例数据，不截屏、不调用任何 API。')
    print(f'当前样式: font_size={overlay.font_size} background_opacity={overlay.bg_opacity:g} '
          f'text_opacity={overlay.text_opacity:g} max_lines={state["max_lines"]}')
    print('改 config.json 的 overlay.font_size / *opacity / max_lines 并保存，最多 2.5 秒会自动重载；'
          '也可以用 --font-size 24 / --max-lines 2 临时覆盖。')
    toggle_hk = hk_actions.get('toggle_overlay', '')
    quit_hk = hk_actions.get('quit', '')
    print(f'热键沿用 config.hotkeys：{toggle_hk or "(未配置)"} 显隐｜{quit_hk or "(未配置)"} 退出')
    if seconds and seconds > 0:
        print(f'将在 {seconds:g} 秒后自动关闭。')
        root.after(int(seconds * 1000), close)
    else:
        print('也可以在终端按 Ctrl+C 结束。')

    root.after(50, step)
    root.after(100, poll_actions)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        close()
    return 0
