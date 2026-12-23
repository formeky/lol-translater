'''Tkinter/ttk control panel: start/stop the translator service without the CLI.'''
from __future__ import annotations

import logging
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from tkinter import font as tkfont

from .app import Application, MODE_LABELS
from .config import (ConfigError, copy_default_config, load_config, missing_requirements,
                     update_config_file, validate_config)
from .region_picker import activate_league_window, pick_region

log = logging.getLogger('loltrans.gui')

STATUS_COLORS = {'idle': '#666666', 'starting': '#b26a00', 'running': '#1a7f37', 'stopping': '#b26a00'}
STATUS_TEXT = {'idle': '● 未启动', 'starting': '● 启动中…', 'running': '● 运行中', 'stopping': '● 停止中…'}


class _QueueLogHandler(logging.Handler):
    '''Forward formatted log lines into a thread-safe queue read by the Tk loop.'''

    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put_nowait(self.format(record))
        except Exception:
            pass


class ControlPanel:
    '''Small Tk window that owns one shared Tk root and starts/stops Application instances on it.'''

    def __init__(self, config_path: str | Path):
        self.config_path = str(config_path)
        self.root = tk.Tk()
        self.root.title('LoL 聊天翻译')
        self.root.geometry('720x760')
        self.root.minsize(620, 480)
        self._state = 'idle'               # idle | starting | running | stopping
        self._app: Application | None = None
        self._stopping = False
        self._stop_done: queue.Queue = queue.Queue()
        self._close_after_stop = False
        self._closed = False
        self._log_queue: queue.Queue = queue.Queue()
        self._log_handler = _QueueLogHandler(self._log_queue)
        self._log_handler.setFormatter(logging.Formatter(
            '%(asctime)s %(levelname)s %(name)s: %(message)s', datefmt='%H:%M:%S'))
        self._poll_id = None

        self._configure_fonts()
        self._build_ui()
        logging.getLogger('loltrans').addHandler(self._log_handler)
        self.root.protocol('WM_DELETE_WINDOW', self._on_close)
        self._refresh_config_summary()
        self._set_state('idle')
        self._poll_id = self.root.after(120, self._poll)
        log.info('控制面板已打开。点「启动」开始；第一次使用先点「框选聊天区域」。')

    # -- UI construction ------------------------------------------------
    def _configure_fonts(self) -> None:
        '''Use a readable CJK font for the few Tk named fonts when available.'''
        for name in ('TkDefaultFont', 'TkTextFont', 'TkHeadingFont'):
            try:
                tkfont.nametofont(name).configure(family='Microsoft YaHei UI', size=10)
            except Exception:
                pass

    def _build_ui(self) -> None:
        '''Create the title, status, config summary, buttons and log pane.'''
        style = ttk.Style(self.root)
        try:
            if 'vista' in style.theme_names():
                style.theme_use('vista')
        except Exception:
            pass
        style.configure('LolTitle.TLabel', font=('Microsoft YaHei UI', 16, 'bold'))
        style.configure('LolHint.TLabel', foreground='#666666')
        style.configure('LolField.TLabel', foreground='#555555')
        style.configure('LolStatus.TLabel', font=('Microsoft YaHei UI', 12, 'bold'))
        self._style = style

        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill='both', expand=True)
        ttk.Label(outer, text='LoL 聊天翻译', style='LolTitle.TLabel').pack(anchor='w')
        ttk.Label(outer, text='韩服局内聊天翻译 · 控制台', style='LolHint.TLabel').pack(anchor='w', pady=(1, 8))

        self.status_var = tk.StringVar(value=STATUS_TEXT['idle'])
        self.mode_var = tk.StringVar(value='—')
        self.region_var = tk.StringVar(value='—')
        self.config_var = tk.StringVar(value=self.config_path)
        ttk.Label(outer, textvariable=self.status_var, style='LolStatus.TLabel').pack(anchor='w', pady=(0, 4))

        info = ttk.Frame(outer)
        info.pack(fill='x', pady=(0, 10))
        info.columnconfigure(1, weight=1)
        for row, (label, var) in enumerate((('当前模式', self.mode_var),
                                            ('聊天区域', self.region_var),
                                            ('配置文件', self.config_var))):
            ttk.Label(info, text=label, style='LolField.TLabel').grid(
                row=row, column=0, sticky='w', padx=(0, 12), pady=1)
            ttk.Label(info, textvariable=var).grid(row=row, column=1, sticky='w', pady=1)

        btns = ttk.Frame(outer)
        btns.pack(fill='x', pady=(0, 6))
        self.start_btn = ttk.Button(btns, text='启动', command=self._on_start, width=9)
        self.stop_btn = ttk.Button(btns, text='停止', command=self._on_stop, width=9)
        self.move_btn = ttk.Button(btns, text='解锁移动', command=self._on_move_overlay)
        self.reset_btn = ttk.Button(btns, text='复位悬浮窗', command=self._on_reset_overlay)
        self.start_btn.pack(side='left', padx=(0, 6))
        self.stop_btn.pack(side='left', padx=(0, 6))
        self.move_btn.pack(side='left', padx=(0, 6))
        self.reset_btn.pack(side='left')

        btns2 = ttk.Frame(outer)
        btns2.pack(fill='x', pady=(0, 10))
        self.toggle_btn = ttk.Button(btns2, text='显示/隐藏悬浮窗', command=self._on_toggle_overlay)
        self.new_session_btn = ttk.Button(btns2, text='新会话', command=self._on_new_session)
        self.pick_btn = ttk.Button(btns2, text='框选聊天区域', command=self._on_pick)
        self.open_btn = ttk.Button(btns2, text='打开 config.json', command=self._on_open_config)
        self.toggle_btn.pack(side='left', padx=(0, 6))
        self.new_session_btn.pack(side='left', padx=(0, 6))
        self.pick_btn.pack(side='left', padx=(0, 6))
        self.open_btn.pack(side='left')

        log_frame = ttk.LabelFrame(outer, text='日志', padding=6)
        log_frame.pack(fill='both', expand=True)
        self.log_text = tk.Text(log_frame, height=14, wrap='word', state='disabled',
                                relief='flat', borderwidth=0, highlightthickness=0,
                                background='#1e1e1e', foreground='#d8d8d8',
                                insertbackground='#d8d8d8')
        self.log_text.tag_configure('error', foreground='#ff7b72')
        self.log_text.tag_configure('warn', foreground='#e3b341')
        scroll = ttk.Scrollbar(log_frame, orient='vertical', command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scroll.set)
        self.log_text.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')

        ttk.Label(outer, text='位置：点「解锁移动」→ 拖动悬浮窗 → 松开自动锁定（右键取消）。不使用全局热键。',
                  style='LolHint.TLabel', wraplength=660, justify='left').pack(anchor='w', pady=(8, 0))

    # -- state ----------------------------------------------------------
    def _set_state(self, state: str) -> None:
        '''Switch UI state and enable/disable buttons accordingly.'''
        self._state = state
        self.status_var.set(STATUS_TEXT.get(state, state))
        try:
            self._style.configure('LolStatus.TLabel', foreground=STATUS_COLORS.get(state, '#666666'))
        except Exception:
            pass
        def st(btn, on):
            btn.state(['!disabled'] if on else ['disabled'])
        st(self.start_btn, state == 'idle')
        st(self.stop_btn, state == 'running')
        st(self.pick_btn, state == 'idle')
        st(self.move_btn, state == 'running')
        st(self.toggle_btn, state == 'running')
        st(self.new_session_btn, state == 'running')
        st(self.reset_btn, state in ('idle', 'running'))

    def _refresh_config_summary(self) -> None:
        '''Show the current mode and ROI from the config file (without changing them).'''
        try:
            cfg = load_config(self.config_path)
        except Exception as exc:
            self.mode_var.set('读取 config 失败')
            self.region_var.set(str(exc))
            return
        mode = cfg.get('mode', '')
        self.mode_var.set(f'{MODE_LABELS.get(mode, mode)}  ({mode})')
        region = cfg.get('region')
        self.region_var.set(str(region) if region else '未设置 — 先点「框选聊天区域」')

    def _bring_to_front(self) -> None:
        '''Show the control window again after picker/error dialogs.'''
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.attributes('-topmost', True)
            self.root.after(150, lambda: self.root.attributes('-topmost', False))
            self.root.focus_force()
        except Exception:
            pass

    def _show_error(self, title: str, text: str) -> None:
        '''Bring the panel forward before showing a modal error dialog.'''
        self._bring_to_front()
        messagebox.showerror(title, text, parent=self.root)

    # -- actions --------------------------------------------------------
    def _on_start(self) -> None:
        '''Validate config, bring the game forward, then start a fresh Application on our Tk root.'''
        if self._state != 'idle' or self._app is not None:
            return
        self._set_state('starting')
        self.root.update_idletasks()
        try:
            cfg = load_config(self.config_path)
            validate_config(cfg)
            problems = missing_requirements(cfg)
            if problems:
                raise ConfigError('配置不完整：\n  - ' + '\n  - '.join(problems))
            app = Application(cfg, config_path=self.config_path)
        except Exception as exc:
            self._set_state('idle')
            log.error('启动失败: %s', exc)
            self._show_error('无法启动', str(exc))
            return

        try:
            # Switch to the game before capture starts so the ROI sees the game, not this panel.
            try:
                activate_league_window()
            except RuntimeError as exc:
                log.warning('%s', exc)
            app.start(root=self.root, owns_root=False, withdraw_root=False)
        except Exception as exc:
            self._set_state('idle')
            log.exception('启动失败: %s', exc)
            self._show_error('无法启动', str(exc))
            try:
                app.stop()
            except Exception:
                pass
            return

        self._app = app
        self._set_state('running')
        log.info('翻译服务已启动。用「停止」按钮停止。')

    def _on_stop(self) -> None:
        '''Stop button: request an asynchronous shutdown so the Tk loop stays responsive.'''
        self._request_stop()

    def _request_stop(self) -> None:
        '''Called by the 停止 button or window close; quick part runs on the Tk thread.'''
        if self._app is None or self._stopping or self._state != 'running':
            return
        self._stopping = True
        self._set_state('stopping')
        app = self._app
        try:
            app.request_stop()
        except Exception:
            log.exception('request_stop failed')
        threading.Thread(target=self._stop_worker, args=(app,), name='gui-stop', daemon=True).start()

    def _stop_worker(self, app: Application) -> None:
        '''Background worker: wait for the capture/worker threads to exit (no Tk/Win32 window calls).'''
        try:
            app.join_workers()
        except Exception:
            log.exception('等待线程退出失败')
        finally:
            self._stop_done.put(app)

    def _check_stop_done(self) -> None:
        '''Tk timer: update state after the background stop worker has finished.'''
        while True:
            try:
                app = self._stop_done.get_nowait()
            except queue.Empty:
                break
            if app is not self._app:
                continue
            # DestroyWindow must be called on the thread that created the overlay (the Tk thread).
            try:
                app.close_resources()
            except Exception:
                log.exception('关闭悬浮窗/窗口失败')
            self._app = None
            self._stopping = False
            log.info('翻译服务已停止。')
            self._set_state('idle')
            if self._close_after_stop:
                self._close_after_stop = False
                self._finish_close()
                return

    def _on_toggle_overlay(self) -> None:
        '''Show/hide the overlay through the UI action queue (no global hotkey).'''
        if self._app is None or self._state != 'running':
            return
        self._app.action_queue.put('toggle_overlay')

    def _on_new_session(self) -> None:
        '''Reset the current match session through the UI action queue.'''
        if self._app is None or self._state != 'running':
            return
        self._app.action_queue.put('reset_session')

    def _on_pick(self) -> None:
        '''Open the existing drag picker as a Toplevel (same Tk event loop), then save the ROI.'''
        if self._state != 'idle':
            return
        try:
            region = pick_region(parent=self.root, restore_game=False)
        except RuntimeError as exc:
            log.warning('%s', exc)
            self._show_error('无法框选', str(exc))
            return
        except Exception as exc:
            log.exception('框选失败: %s', exc)
            self._show_error('框选失败', str(exc))
            return
        finally:
            self._bring_to_front()
        if region:
            try:
                update_config_file(self.config_path, {'region': list(region)})
            except Exception as exc:
                log.exception('保存 region 失败: %s', exc)
                self._show_error('保存失败', str(exc))
            else:
                log.info('已保存 region = %s 到 %s', list(region), self.config_path)
            self._refresh_config_summary()
        else:
            log.info('已取消框选，region 未修改。')

    def _on_move_overlay(self) -> None:
        '''Ask the running Application to enter (or cancel) the overlay's drag-to-move mode.'''
        if self._app is None or self._state != 'running':
            return
        self._app.action_queue.put('move_overlay')

    def _on_reset_overlay(self) -> None:
        '''Reset overlay.x/y to null (auto: right of chat) and move immediately when running.'''
        if self._app is not None and self._state == 'running':
            res = self._app.reset_overlay_position()
            if res is not None:
                log.info('已复位悬浮窗到默认位置: x=%d y=%d', res[0], res[1])
            return
        try:
            update_config_file(self.config_path, {'overlay': {'x': None, 'y': None}})
        except Exception as exc:
            log.exception('清除 overlay.x/y 失败: %s', exc)
            self._show_error('复位失败', str(exc))
            return
        log.info('已清除保存的悬浮窗位置；下次启动会回到聊天框右侧的默认位置。')

    def _on_open_config(self) -> None:
        '''Open config.json in the system editor (creating it from defaults if missing).'''
        p = Path(self.config_path)
        try:
            if not p.exists():
                copy_default_config(p)
            os.startfile(str(p))
        except Exception as exc:
            log.error('无法打开 config: %s', exc)
            self._show_error('无法打开配置', str(exc))

    def _on_close(self) -> None:
        '''Window X: confirm and stop the running service before exiting.'''
        if self._closed:
            return
        if self._state == 'stopping' or self._close_after_stop:
            self._close_after_stop = True
            return
        if self._app is not None:
            if not messagebox.askokcancel('退出', '翻译服务正在运行，停止并退出？', parent=self.root):
                return
            self._close_after_stop = True
            self._request_stop()
            return
        self._finish_close()

    def _finish_close(self) -> None:
        '''Detach logging and destroy the Tk root (window already stopped or confirmed).'''
        if self._closed:
            return
        self._closed = True
        try:
            logging.getLogger('loltrans').removeHandler(self._log_handler)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # -- polling --------------------------------------------------------
    def _append_log(self, text: str) -> None:
        '''Append formatted log lines to the read-only Text widget and keep the last 500 lines.'''
        if not text:
            return
        self.log_text.configure(state='normal')
        for line in text.splitlines() or [text]:
            if ' ERROR ' in line:
                self.log_text.insert('end', line + '\n', ('error',))
            elif ' WARNING ' in line:
                self.log_text.insert('end', line + '\n', ('warn',))
            else:
                self.log_text.insert('end', line + '\n')
        line_count = int(self.log_text.index('end-1c').split('.')[0])
        if line_count > 600:
            self.log_text.delete('1.0', f'{line_count - 500}.0')
        self.log_text.see('end')
        self.log_text.configure(state='disabled')

    def _drain_logs(self) -> None:
        '''Move queued log lines from the handler queue into the Text widget.'''
        lines: list[str] = []
        try:
            while len(lines) < 200:
                lines.append(self._log_queue.get_nowait())
        except queue.Empty:
            pass
        if lines:
            self._append_log('\n'.join(lines))

    def _poll(self) -> None:
        '''Tk timer: drain logs, detect finished stop workers, then reschedule.'''
        if self._closed:
            return
        self._drain_logs()
        self._check_stop_done()
        if self._closed:
            return
        self._poll_id = self.root.after(120, self._poll)

    def run(self) -> int:
        '''Enter the Tk main loop; on exit make sure any running service is stopped.'''
        try:
            self.root.mainloop()
        finally:
            if self._app is not None:
                try:
                    self._app.stop()
                except Exception:
                    pass
                self._app = None
            try:
                logging.getLogger('loltrans').removeHandler(self._log_handler)
            except Exception:
                pass
        return 0


def run_gui(config_path: str | Path) -> int:
    '''Entry point for `python run.py gui` / start_gui.bat.'''
    llog = logging.getLogger('loltrans')
    if llog.getEffectiveLevel() > logging.INFO:
        llog.setLevel(logging.INFO)
    return ControlPanel(config_path).run()
