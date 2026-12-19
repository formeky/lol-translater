#!/usr/bin/env python3
'''Replay the match chat test set into the running LoL chat at random intervals.

The dataset lives separately in testdata/lol_match_chat.json. This script only
reads it, applies optional filters, then types each message into the in-game chat
via loltrans.inject (SendInput Unicode, no Windows clipboard needed).

Examples (run from the project root, while a game is in progress):
  python tools/simulate_chat.py --dry-run
  python tools/simulate_chat.py --min-gap 2 --max-gap 7
  python tools/simulate_chat.py --phase 对线期 --seed 42
  python tools/simulate_chat.py --start 20 --limit 10 --input-open
'''
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_DATASET = ROOT / 'testdata' / 'lol_match_chat.json'


def load_dataset(path: str | Path) -> tuple[dict, list[dict]]:
    '''Load the dataset JSON and return (metadata, messages); validate basic shape.'''
    p = Path(path)
    data = json.loads(p.read_text(encoding='utf-8'))
    msgs = data.get('messages')
    if not isinstance(msgs, list) or not msgs:
        raise SystemExit(f'数据集里没有 messages: {p}')
    return data, msgs


def select_messages(msgs: list[dict], *, start: int = 1, limit: int | None = None,
                    phase: str | None = None, category: str | None = None,
                    expect: str = 'all') -> list[dict]:
    '''Apply filters. `start` is the 1-based dataset id, not the filtered list index.'''
    out = []
    for m in msgs:
        if int(m.get('id', 0)) < start:
            continue
        if phase and phase not in str(m.get('phase', '')):
            continue
        if category and category not in str(m.get('category', '')):
            continue
        if expect != 'all' and m.get('expect') != expect:
            continue
        out.append(m)
    if limit is not None:
        out = out[:max(0, limit)]
    return out


def text_to_send(item: dict, *, team_only: bool = False) -> str:
    '''Add the /all chat command prefix when the dataset marks channel=all.'''
    text = str(item.get('text', ''))
    if item.get('channel') == 'all' and not team_only:
        return '/all ' + text
    return text


def make_delays(rng: random.Random, count: int, min_gap: float, max_gap: float) -> list[float]:
    '''Return count random gaps uniformly sampled from [min_gap, max_gap].'''
    return [rng.uniform(min_gap, max_gap) for _ in range(count)]


def build_parser() -> argparse.ArgumentParser:
    '''Build the argparse parser for the replay script.'''
    ap = argparse.ArgumentParser(description='按随机间隔把聊天测试集写进 LoL 对局聊天框并回车发送。')
    ap.add_argument('--dataset', default=str(DEFAULT_DATASET), help='测试集 JSON 路径')
    ap.add_argument('--min-gap', type=float, default=2.0, help='两条消息之间最短等待秒数（默认 2）')
    ap.add_argument('--max-gap', type=float, default=7.0, help='两条消息之间最长等待秒数（默认 7）')
    ap.add_argument('--seed', type=int, default=None, help='随机种子（不填则每次不同）')
    ap.add_argument('--start', type=int, default=1, help='从数据集 id 几开始（默认 1）')
    ap.add_argument('--limit', type=int, default=None, help='最多发送多少条（过滤后截取）')
    ap.add_argument('--phase', default=None, help='只选 phase 包含该子串的条目，如 对线期 / 中期团战')
    ap.add_argument('--category', default=None, help='只选 category 包含该子串的条目，如 团战沟通')
    ap.add_argument('--expect', choices=('all', 'translate', 'ignore'), default='all',
                    help='all=全部；translate=只选含韩文应翻译的；ignore=只选应忽略的')
    ap.add_argument('--team-only', action='store_true', help='把 channel=all 的条目也发到队伍频道（不加 /all）')
    ap.add_argument('--input-open', action='store_true',
                    help='聊天输入框已经打开（有光标）时加这个；只影响第一条，之后的输入框默认关闭')
    ap.add_argument('--start-delay', type=float, default=3.0, help='开始发送前的倒计时秒数（默认 3）')
    ap.add_argument('--dry-run', action='store_true', help='只打印计划，不发送、不切窗口')
    return ap


def main(argv: list[str] | None = None) -> int:
    '''Run the replay: filter messages, print or send them at random intervals.'''
    args = build_parser().parse_args(argv)
    if args.min_gap < 0 or args.max_gap < 0 or args.max_gap < args.min_gap:
        print('--min-gap/--max-gap 不合法：要求 0 <= min-gap <= max-gap', file=sys.stderr)
        return 2
    data, msgs = load_dataset(args.dataset)
    chosen = select_messages(msgs, start=args.start, limit=args.limit, phase=args.phase,
                             category=args.category, expect=args.expect)
    if not chosen:
        print('没有符合筛选条件的消息。')
        return 1
    rng = random.Random(args.seed)
    delays = make_delays(rng, len(chosen), args.min_gap, args.max_gap)
    total = sum(delays)
    print(f"测试集: {data.get('name', Path(args.dataset).name)} | 选中 {len(chosen)}/{len(msgs)} 条")
    print(f'随机间隔: {args.min_gap:g}–{args.max_gap:g}s (seed={args.seed}) | 预计等待约 {total / 60:.1f} 分钟 + 每条输入时间')
    if args.dry_run:
        t = 0.0
        for i, (m, d) in enumerate(zip(chosen, delays), 1):
            t += d
            txt = text_to_send(m, team_only=args.team_only).replace('\n', '\\n')
            print(f"  [{i:>3}/{len(chosen)}] +{d:4.1f}s (t={t:5.1f}s) id={m['id']:>3} [{m.get('phase','')}/{m.get('category','')}] {txt}")
        return 0

    from loltrans.inject import say_in_game
    print('提示：开始前请让对局里的聊天输入框处于关闭状态（没有光标）；如果已经打开，请加 --input-open。')
    if args.input_open:
        print('--input-open：第一条不按 Enter 打开输入框，直接输入。')
    for remain in range(max(0, int(round(args.start_delay))), 0, -1):
        print(f'  {remain} 秒后开始…', flush=True)
        time.sleep(1)
    first = True
    try:
        for i, (m, delay) in enumerate(zip(chosen, delays), 1):
            text = text_to_send(m, team_only=args.team_only)
            shown = text.replace('\n', '\\n')
            print(f'[{i}/{len(chosen)}] 等待 {delay:.1f}s → [{m.get("channel", "team")}] {shown}', flush=True)
            time.sleep(delay)
            say_in_game(text, open_chat=not (first and args.input_open))
            first = False
            print(f'  已发送 {time.strftime("%H:%M:%S")}', flush=True)
    except KeyboardInterrupt:
        print('\n已中止（Ctrl+C）。')
        return 130
    except RuntimeError as exc:
        print(f'\n错误: {exc}')
        return 2
    print(f'完成，共发送 {len(chosen)} 条。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
