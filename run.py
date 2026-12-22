#!/usr/bin/env python3
'''LoL Korean chat translator entry point.

Two swappable recognition modes (config.mode):
  cloud_ocr_llm  screenshot -> cloud OCR -> text LLM translation
  vlm_direct     screenshot -> vision LLM (OCR + translation in one call)
'''
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path


def _setup_stdio() -> None:
    '''Force UTF-8 on stdout/stderr so Korean text renders on Windows consoles.'''
    for name in ('stdout', 'stderr'):
        stream = getattr(sys, name)
        if stream is None:  # pythonw (no console) provides None streams
            stream = open(os.devnull, 'w', encoding='utf-8')
            setattr(sys, name, stream)
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except Exception:
            pass


def _cmd_pick(path: str) -> int:
    '''Run the region picker and write the chosen ROI into the config file.'''
    from loltrans.config import copy_default_config, update_config_file
    from loltrans.region_picker import pick_region
    p = Path(path)
    if not p.exists():
        copy_default_config(p)
    try:
        region = pick_region()
    except RuntimeError as exc:
        print(exc)
        return 2
    if not region:
        print('已取消，region 未修改。')
        return 1
    update_config_file(p, {'region': list(region)})
    print(f'已保存 region = {list(region)} 到 {p}')
    print('提示：overlay 的 x/y 为 null 时会自动放到聊天框右侧；不合适就手动改 config 里的 overlay。')
    return 0


def _cmd_capture(cfg: dict, out: str) -> int:
    '''Grab one screenshot of the configured ROI and save it as PNG.'''
    from loltrans.capture import grab
    if not cfg.get('region'):
        print('config 里没有 region，先跑: python run.py pick')
        return 2
    img = grab(cfg['region'])
    from loltrans.capture import save_image
    p = save_image(img, out)
    print(f'已保存 {p}  size={img.size}  region={cfg["region"]}')
    return 0


def _cmd_once(cfg: dict) -> int:
    '''Run one recognition pass on a fresh session and print stats/entries.'''
    from loltrans.capture import grab
    from loltrans.config import missing_requirements, validate_config
    from loltrans.pipeline import build_recognizer
    from loltrans.session import Session
    validate_config(cfg)
    problems = missing_requirements(cfg)
    if problems:
        print('配置不完整：')
        for item in problems:
            print('  - ' + item)
        return 2
    recognizer = build_recognizer(cfg)
    session = Session(context_lines=40)
    img = grab(cfg['region'])
    stats = recognizer.handle_image(img, session)
    print('stats:', json.dumps(stats, ensure_ascii=False))
    for e in session.snapshot(limit=0):
        item = {'raw': e['raw'], 'translation': e['translation'], 'status': e['status'], 'note': e['note']}
        print(json.dumps(item, ensure_ascii=False))
    return 0


def _cmd_doctor(path: str) -> int:
    '''Print config/environment information and report missing requirements.'''
    import platform
    from loltrans import __version__
    from loltrans.capture import screen_size
    from loltrans.config import load_config, missing_requirements, validate_config
    cfg = load_config(path)
    print(f'LoL Translator {__version__}  |  Python {platform.python_version()}  |  {platform.system()} {platform.release()}')
    print(f'config: {Path(path).resolve()}  exists={Path(path).exists()}')
    print(f'mode: {cfg.get("mode")}')
    print(f'region: {cfg.get("region")}')
    try:
        print(f'screen: {screen_size()}')
    except Exception as exc:
        print('screen: ?', exc)
    if cfg.get('mode') == 'cloud_ocr_llm':
        ocr = cfg.get('cloud_ocr', {})
        llm = cfg.get('llm', {})
        print(f'cloud_ocr: provider={ocr.get("provider")} endpoint_override={bool(ocr.get("endpoint"))}')
        print(f'llm: base_url={llm.get("base_url")} model={llm.get("model")}')
    else:
        vlm = cfg.get('vlm', {})
        print(f'vlm: base_url={vlm.get("base_url")} model={vlm.get("model")}')
    try:
        validate_config(cfg)
    except Exception as exc:
        print('config error:', exc)
        return 1
    problems = missing_requirements(cfg)
    if problems:
        print('missing:')
        for item in problems:
            print('  - ' + item)
    else:
        print('config looks complete (runtime not tested here).')
    return 0 if not problems else 1


def main(argv: list[str] | None = None) -> int:
    '''Parse CLI arguments and dispatch to the selected subcommand.'''
    _setup_stdio()
    parser = argparse.ArgumentParser(prog='run.py', description='LoL 韩服聊天翻译（两套可切换识别方案）')
    parser.add_argument('--config', default=str(Path(__file__).with_name('config.json')),
                        help='config 路径（默认脚本旁的 config.json）')
    parser.add_argument('--verbose', action='store_true')
    sub = parser.add_subparsers(dest='command')
    sub.add_parser('run', help='启动悬浮窗（默认）')
    sub.add_parser('gui', help='打开可视化控制面板（启动/停止服务）')
    sub.add_parser('pick', help='截屏后拖拽框选聊天区域并写入 config')
    pc = sub.add_parser('capture', help='保存当前 ROI 截图')
    pc.add_argument('--out', default='roi_capture.png')
    sub.add_parser('once', help='对当前屏幕识别一次并打印结果')
    sub.add_parser('doctor', help='检查配置与环境')
    ps = sub.add_parser('say', help='测试用：模拟键盘把一段文字输入对局聊天并发送（绕过系统剪贴板）')
    ps.add_argument('text', help='要发送的文字（可用引号包住，支持 \\n 换行）')
    ps.add_argument('--no-enter', action='store_true', help='不先按 Enter（聊天输入框已经手动打开时用）')
    pv = sub.add_parser('preview-overlay', help='只显示悬浮窗（示例数据，不截屏不调 API）')
    pv.add_argument('--seconds', type=float, default=0.0, help='N 秒后自动关闭；0=不自动关闭')
    pv.add_argument('--font-size', type=int, default=0, help='临时覆盖 overlay.font_size（不改 config）；0=用 config')
    pv.add_argument('--max-lines', type=int, default=0, help='临时覆盖 overlay.max_lines（只影响预览）；0=用 config')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format='%(asctime)s %(levelname)s %(name)s: %(message)s', datefmt='%H:%M:%S')
    # httpx logs full request URLs at INFO, which include Baidu client_secret/access_token.
    for noisy in ('httpx', 'httpcore'):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    from loltrans.capture import set_dpi_awareness
    set_dpi_awareness()
    cmd = args.command or 'run'

    if cmd == 'gui':
        from loltrans.gui import run_gui
        return run_gui(args.config)
    if cmd == 'pick':
        return _cmd_pick(args.config)
    if cmd == 'doctor':
        return _cmd_doctor(args.config)
    if cmd == 'say':
        from loltrans.inject import say_in_game
        try:
            say_in_game(args.text, open_chat=not args.no_enter)
        except RuntimeError as exc:
            print(exc)
            return 2
        print('已发送测试消息。')
        return 0
    if cmd == 'preview-overlay':
        from loltrans.config import ConfigError
        from loltrans.preview import run_preview
        try:
            return run_preview(args.config, float(getattr(args, 'seconds', 0.0) or 0.0),
                               int(getattr(args, 'font_size', 0) or 0) or None,
                               int(getattr(args, 'max_lines', 0) or 0) or None)
        except ConfigError as exc:
            print('配置错误:', exc)
            return 2

    from loltrans.config import ConfigError, load_config, missing_requirements, validate_config
    try:
        cfg = load_config(args.config)
        validate_config(cfg)
    except ConfigError as exc:
        print('配置错误:', exc)
        return 2

    if cmd == 'capture':
        return _cmd_capture(cfg, args.out)
    if cmd == 'once':
        try:
            return _cmd_once(cfg)
        except Exception as exc:
            logging.getLogger('loltrans').exception('once 失败: %s', exc)
            return 1

    problems = missing_requirements(cfg)
    if problems:
        print('还不能启动，配置不完整：')
        for item in problems:
            print('  - ' + item)
        print('提示：API key 建议放环境变量（config 里用 env:VAR 引用），然后重开终端。')
        return 2
    from loltrans.app import Application
    app = Application(cfg, config_path=args.config)
    try:
        app.run()
    except KeyboardInterrupt:
        app.stop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

