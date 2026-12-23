'''Application wiring: capture thread, recognizer worker, Tk overlay, hotkeys.'''
from __future__ import annotations

import ctypes
import logging
import os
import queue
import threading
import time
import tkinter as tk
from typing import Callable

from .capture import grab, screen_size
from .config import missing_requirements, validate_config
from .detector import BandChangeDetector
from .hotkeys import HotkeyManager
from .overlay import OverlayWindow
from .pipeline import build_recognizer
from .session import Session

log = logging.getLogger('loltrans')

MODE_LABELS = {
    'cloud_ocr_llm': '云端OCR + LLM翻译',
    'vlm_direct': '大模型识图',
}


def _put_latest(q: queue.Queue, item) -> None:
    '''Put item into a size-1 queue, discarding the oldest pending item if needed.'''
    try:
        q.put_nowait(item)
    except queue.Full:
        try:
            q.get_nowait()
        except queue.Empty:
            pass
        try:
            q.put_nowait(item)
        except queue.Full:
            pass


class Application:
    '''Owns the session, recognizer, detector, queues, threads, overlay and hotkeys.'''
    def __init__(self, cfg: dict, config_path: str | None = None,
                 on_quit: Callable[[], None] | None = None):
        '''Validate the config and construct the detector, recognizer, session, queues and state.'''
        validate_config(cfg)
        problems = missing_requirements(cfg)
        if problems:
            raise ValueError('配置不完整：\n  - ' + '\n  - '.join(problems))
        self.cfg = cfg
        self.region = tuple(int(v) for v in cfg['region'])
        self.mode = cfg['mode']
        cap = cfg.get('capture') or {}
        self.poll_s = max(0.02, float(cap.get('poll_ms', 250)) / 1000.0)
        self.settle_s = max(0.0, float(cap.get('settle_ms', 90)) / 1000.0)
        llm_ctx = int((cfg.get('llm') or {}).get('context_lines', 20))
        vlm_ctx = int((cfg.get('vlm') or {}).get('context_lines', 8))
        self.session = Session(context_lines=max(llm_ctx, vlm_ctx))
        self.recognizer = build_recognizer(cfg)
        self.detector = BandChangeDetector(
            band_height=int(cap.get('band_height', 44)),
            bright_threshold=int(cap.get('bright_threshold', 170)),
            stable_frames=int(cap.get('stable_frames', 2)),
            min_text_pixels=int(cap.get('min_text_pixels', 30)),
            min_changed_pixels=int(cap.get('min_changed_pixels', 250)),
            fallback_ms=int(cap.get('fallback_ocr_ms', 0)),
        )
        ov = cfg.get('overlay') or {}
        self.max_lines = max(1, int(ov.get('max_lines', 6)))
        self.idle_minutes = float((cfg.get('session') or {}).get('idle_reset_minutes', 20))
        self.on_quit = on_quit
        self._owns_root = False
        self._started = False
        self._finished = False
        self._finish_lock = threading.Lock()
        self.inbox: queue.Queue = queue.Queue(maxsize=1)
        self.ui_queue: queue.Queue = queue.Queue()
        self.action_queue: queue.Queue = queue.Queue()
        self.stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self.hotkeys: HotkeyManager | None = None
        self.root: tk.Tk | None = None
        self.overlay: OverlayWindow | None = None
        self._last_retry = 0.0
        self._pending_backoff_until = 0.0
        self.config_path = config_path
        self._prev_foreground = 0
        self._config_mtime = None
        if config_path:
            try:
                self._config_mtime = os.stat(config_path).st_mtime_ns
            except OSError:
                pass

    # -- threading helpers --------------------------------------------
    def _default_overlay_pos(self, w: int, h: int) -> tuple[int, int]:
        '''Return the default overlay position: right of the ROI, bottom-aligned, clamped to screen.'''
        sw, sh = screen_size()
        rx1, ry1, rx2, ry2 = self.region
        x = rx2 + 16
        if x + w > sw:
            x = max(0, sw - w - 16)
        y = max(0, ry2 - h)
        if y + h > sh:
            y = max(0, sh - h)
        return x, y

    def _push_ui(self, error: str | None = None) -> None:
        '''Queue a snapshot of the session for the Tk thread to render.'''
        try:
            entries = self.session.snapshot(self.max_lines)
            total = self.session.total()
        except Exception:
            log.exception('snapshot failed')
            return
        self.ui_queue.put({'entries': entries, 'error': error, 'total': total})

    def _capture_loop(self) -> None:
        '''Background loop: grab the ROI, run change detection, submit triggered frames.'''
        log.info('capture loop started: region=%s, poll=%.0fms', self.region, self.poll_s * 1000)
        while not self.stop_event.is_set():
            t0 = time.monotonic()
            try:
                img = grab(self.region)
            except Exception as exc:
                log.error('截屏失败: %s', exc)
                self.stop_event.wait(1.0)
                continue
            try:
                trig = self.detector.update(img, now=t0)
            except Exception:
                log.exception('变化检测异常')
                trig = None
            if trig:
                if self.settle_s > 0:
                    self.stop_event.wait(self.settle_s)
                try:
                    img2 = grab(self.region)
                except Exception:
                    img2 = img
                _put_latest(self.inbox, img2)
                log.info('trigger=%s changed_px=%s', trig, self.detector.last_change_pixels)
            elapsed = time.monotonic() - t0
            self.stop_event.wait(max(0.01, self.poll_s - elapsed))
        log.info('capture loop stopped')

    def _worker_loop(self) -> None:
        '''Background loop: OCR/translate submitted frames and retry pending entries.'''
        log.info('worker loop started: mode=%s', self.mode)
        while not self.stop_event.is_set():
            img = None
            try:
                img = self.inbox.get(timeout=0.2)
            except queue.Empty:
                pass
            if img is not None and not self.stop_event.is_set():
                t0 = time.monotonic()
                try:
                    stats = self.recognizer.handle_image(img, self.session)
                    self._push_ui()
                    log.info('recognized in %.0fms: %s', (time.monotonic() - t0) * 1000, stats)
                except Exception as exc:
                    log.exception('识别/翻译失败: %s', exc)
                    self._push_ui(error=str(exc))
            now = time.monotonic()
            if self.session.maybe_reset_idle(self.idle_minutes):
                log.info('空闲超过 %.0f 分钟，已清空本局会话', self.idle_minutes)
                self._push_ui()
            if (now >= self._pending_backoff_until and now - self._last_retry >= 2.0
                    and self.session.pending_entries() and self.mode == 'cloud_ocr_llm'):
                self._last_retry = now
                try:
                    n = self.recognizer.retry_pending(self.session)
                    if n:
                        self._push_ui()
                        log.info('pending retry translated=%d', n)
                except Exception as exc:
                    self._pending_backoff_until = now + 3.0
                    log.warning('pending 重试失败: %s', exc)
                    self._push_ui(error=str(exc))
        log.info('worker loop stopped')

    # -- Tk thread -----------------------------------------------------
    def _drain_ui(self) -> None:
        '''Tk timer: render the newest queued snapshot onto the overlay.'''
        if self.stop_event.is_set():
            return
        latest = None
        try:
            while True:
                latest = self.ui_queue.get_nowait()
        except queue.Empty:
            pass
        if latest is not None and self.overlay is not None:
            self.overlay.render(latest['entries'], latest.get('error'))
        if self.root is not None and not self.stop_event.is_set():
            self.root.after(100, self._drain_ui)

    def _watch_style(self) -> None:
        '''Hot-reload overlay style, max_lines and x/y when config.json is saved.'''
        if self.stop_event.is_set():
            return
        if self.config_path:
            try:
                m = os.stat(self.config_path).st_mtime_ns
                if self._config_mtime is None:
                    self._config_mtime = m
                elif m != self._config_mtime:
                    from .config import load_config
                    c2 = load_config(self.config_path)
                    ov2 = c2.get('overlay') or {}
                    style_changed = False
                    if self.overlay is not None:
                        style_changed = self.overlay.apply_style(ov2)
                    new_max = max(1, int(ov2.get('max_lines', self.max_lines)))
                    if new_max != self.max_lines:
                        self.max_lines = new_max
                        self._push_ui()
                        log.info('max_lines 已重载: %s', new_max)
                    if style_changed:
                        log.info('样式已重载: font_size=%s background_opacity=%s text_opacity=%s',
                                 self.overlay.font_size, self.overlay.bg_opacity, self.overlay.text_opacity)
                    if self.overlay is not None:
                        nx, ny = ov2.get('x'), ov2.get('y')
                        if nx is None or ny is None:
                            tx, ty = self._default_overlay_pos(self.overlay.w, self.overlay.h)
                        else:
                            tx, ty = int(nx), int(ny)
                        if (tx, ty) != (self.overlay.x, self.overlay.y):
                            if self.overlay.move_mode:
                                self.overlay.cancel_move_mode()
                            fx, fy = self.overlay.move_to(tx, ty)
                            log.info('悬浮窗位置已重载: x=%s y=%s', fx, fy)
                    self._config_mtime = m
            except Exception as exc:
                log.warning('读取 config 失败，稍后重试: %s', exc)
        if self.root is not None and not self.stop_event.is_set():
            try:
                self.root.after(1000, self._watch_style)
            except Exception:
                pass

    def _on_overlay_moved(self, x: int, y: int) -> None:
        '''Called by OverlayWindow after a drag is committed; persist overlay.x/y.'''
        ov = self.cfg.setdefault('overlay', {})
        ov['x'] = int(x)
        ov['y'] = int(y)
        if not self.config_path:
            log.info('悬浮窗已移动: x=%d y=%d', x, y)
            return
        try:
            from .config import update_config_file
            update_config_file(self.config_path, {'overlay': {'x': int(x), 'y': int(y)}})
            log.info('悬浮窗已移动并保存: x=%d y=%d', x, y)
        except Exception:
            log.exception('保存 overlay.x/y 失败')

    def toggle_move_overlay(self) -> None:
        '''Hotkey/button handler: enter move mode, or cancel it if already active.'''
        ov = self.overlay
        if ov is None:
            return
        if ov.move_mode:
            ov.cancel_move_mode()
            log.info('已取消移动悬浮窗。')
            return
        if not ov.visible:
            ov.toggle()
        if ov.start_move_mode():
            log.info('移动模式：拖动悬浮窗，松开保存；右键/Esc/再按热键取消。')

    def reset_overlay_position(self) -> tuple[int, int] | None:
        '''Reset overlay.x/y to null (auto: right of chat box) and move immediately if running.'''
        if self.config_path:
            try:
                from .config import update_config_file
                update_config_file(self.config_path, {'overlay': {'x': None, 'y': None}})
            except Exception:
                log.exception('清除 overlay.x/y 失败')
                return None
        ov = self.cfg.setdefault('overlay', {})
        ov['x'] = None
        ov['y'] = None
        if self.overlay is None:
            return None
        if self.overlay.move_mode:
            self.overlay.cancel_move_mode()
        x, y = self._default_overlay_pos(self.overlay.w, self.overlay.h)
        self.overlay.move_to(x, y)
        log.info('悬浮窗位置已复位: x=%d y=%d', x, y)
        return x, y

    def _handle_action(self, action: str) -> None:
        '''Handle a hotkey action name: toggle overlay/move mode, reset session, or quit.'''
        if action == 'toggle_overlay' and self.overlay is not None:
            self.overlay.toggle()
        elif action == 'move_overlay':
            self.toggle_move_overlay()
        elif action == 'reset_session':
            self.session.reset()
            self._push_ui()
            log.info('已手动开始新会话')
        elif action == 'quit':
            log.info('收到退出热键')
            if self.on_quit is not None:
                self.on_quit()
            else:
                self.stop()

    def _drain_actions(self) -> None:
        '''Tk timer: process all queued hotkey actions.'''
        if self.stop_event.is_set():
            return
        try:
            while True:
                self._handle_action(self.action_queue.get_nowait())
                if self.stop_event.is_set():
                    return
        except queue.Empty:
            pass
        if self.root is not None and not self.stop_event.is_set():
            try:
                self.root.after(100, self._drain_actions)
            except Exception:
                pass

    def _restore_foreground(self) -> None:
        '''Creating Tk's hidden root can leave it as the foreground window; hand focus back.'''
        if self.stop_event.is_set():
            return
        try:
            from ctypes import wintypes
            u = ctypes.windll.user32
            fg = u.GetForegroundWindow()
            pid = wintypes.DWORD()
            if fg:
                u.GetWindowThreadProcessId(fg, ctypes.byref(pid))
            ours = (fg == 0) or (pid.value == os.getpid())
            if ours and self._prev_foreground and u.IsWindow(self._prev_foreground):
                u.SetForegroundWindow(self._prev_foreground)
                log.info('已把焦点还给原窗口（Tk 启动会短暂抢焦点）')
        except Exception:
            pass

    def start(self, root=None, *, owns_root: bool = False, withdraw_root: bool = False) -> None:
        '''Attach the overlay and hotkeys to root (or a new hidden root) and start the worker threads.'''
        if self._started or self._finished:
            raise RuntimeError('Application is already started or already stopped; create a new instance')
        if root is None:
            root = tk.Tk()
            owns_root = True
            withdraw_root = True
        self.root = root
        self._owns_root = bool(owns_root)
        self._started = True
        try:
            ov = self.cfg.get('overlay') or {}
            w = int(ov.get('width', 520))
            h = int(ov.get('height', 300))
            self.overlay = OverlayWindow(self.root, ov, MODE_LABELS.get(self.mode, self.mode),
                                         self._default_overlay_pos(w, h),
                                         withdraw_root=withdraw_root)
            self.overlay.on_moved = self._on_overlay_moved
            if not ov.get('enabled', True):
                self.overlay.toggle()
            self.overlay.render([], None)
            log.info('LoL Translator started. mode=%s hotkeys=%s', self.mode, self.cfg.get('hotkeys'))
            log.info('区域: %s。Ctrl+Alt+H 显隐，Ctrl+Alt+N 新会话，Ctrl+Alt+G 移动悬浮窗，Ctrl+Alt+Q 停止/退出。', self.region)

            for target, name in ((self._capture_loop, 'capture'), (self._worker_loop, 'worker')):
                th = threading.Thread(target=target, name=name, daemon=True)
                th.start()
                self._threads.append(th)

            hk = self.cfg.get('hotkeys') or {}
            if hk:
                self.hotkeys = HotkeyManager(hk, self.action_queue.put)
                self.hotkeys.start()

            self.root.after(100, self._drain_ui)
            self.root.after(100, self._drain_actions)
            self.root.after(1000, self._watch_style)
            if self._owns_root:
                self.root.after(200, self._restore_foreground)
                self.root.after(900, self._restore_foreground)
        except Exception:
            self.stop()
            raise

    def run(self) -> None:
        '''CLI path: create a hidden Tk root, run the main loop, and stop on exit.'''
        try:
            self._prev_foreground = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:
            self._prev_foreground = 0
        root = tk.Tk()
        try:
            self.start(root=root, owns_root=True, withdraw_root=True)
            root.mainloop()
        finally:
            self.stop()

    def request_stop(self) -> None:
        '''Non-blocking stop request: wake worker loops and hotkeys (safe to call from Tk).'''
        self.stop_event.set()
        if self.hotkeys is not None:
            try:
                self.hotkeys.stop()
            except Exception:
                log.exception('hotkey stop failed')

    def join_workers(self, timeout: float = 0.6) -> None:
        '''Join hotkey/worker threads after request_stop(); safe from a background thread.'''
        if self.hotkeys is not None:
            try:
                self.hotkeys.join(timeout=1.0)
            except Exception:
                log.exception('hotkey join failed')
        for th in self._threads:
            th.join(timeout=timeout)

    def close_resources(self) -> None:
        '''Close the overlay and (if owned) the Tk root. Must run on the Tk/creating thread.

        Windows DestroyWindow fails when called from another thread, so the GUI lets a
        worker join threads and then calls this back on the Tk thread.
        '''
        with self._finish_lock:
            if self._finished:
                return
            self._finished = True
        self.stop_event.set()
        if self.overlay is not None:
            try:
                self.overlay.close()
            except Exception:
                log.exception('overlay close failed')
            self.overlay = None
        root = self.root
        self.root = None
        self._started = False
        if self._owns_root and root is not None:
            try:
                root.destroy()
            except Exception:
                pass

    def finish_stop(self) -> None:
        '''Blocking shutdown for the CLI path: request stop, join threads, close resources (Tk thread).'''
        self.request_stop()
        self.join_workers()
        self.close_resources()

    def stop(self) -> None:
        '''Request stop and finish shutdown (blocking but idempotent).'''
        self.finish_stop()

