'''RGBA frame renderer for the per-pixel-alpha overlay (no Win32 here).'''
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

BG_RGB = (11, 16, 22)
FG_RGB = (242, 246, 250)
MUTED_RGB = (143, 163, 184)
ACCENT_RGB = (127, 209, 255)
ERROR_RGB = (255, 138, 128)

PAD_X = 12
PAD_TOP = 9
PAD_BOTTOM = 8
BLOCK_GAP = 7
LINE_GAP = 1
CORNER_RADIUS = 10

_FONT_DIR = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
_FONT_FILES = {
    'zh': ('msyh.ttc', 'msyh.ttf', 'msjh.ttc', 'simsun.ttc', 'simhei.ttf'),
    'zhb': ('msyhbd.ttc', 'msyhbd.ttf', 'msyh.ttc', 'simhei.ttf'),
    'ko': ('malgun.ttf', 'gulim.ttc', 'batang.ttc', 'malgunbd.ttf'),
    'kob': ('malgunbd.ttf', 'malgun.ttf', 'gulim.ttc'),
}
_KOREAN_RE = re.compile('[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]')
_TOKEN_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.@#-]*|\s+|.')


@lru_cache(maxsize=64)
def get_font(script: str, size: int, bold: bool = False):
    '''Load a cached TrueType font for a script. script is zh or ko.'''
    key = ('zhb' if bold else 'zh') if script == 'zh' else ('kob' if bold else 'ko')
    for name in _FONT_FILES[key]:
        p = _FONT_DIR / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), int(size))
            except Exception:
                continue
    return ImageFont.load_default()


def _split_runs(text: str):
    '''Split text into (run, script) where script is ko for Hangul, zh otherwise.'''
    runs = []
    cur = ''
    cur_script = None
    for ch in text:
        script = 'ko' if _KOREAN_RE.match(ch) else 'zh'
        if script != cur_script and cur:
            runs.append((cur, cur_script))
            cur = ''
        cur_script = script
        cur += ch
    if cur:
        runs.append((cur, cur_script))
    return runs


@lru_cache(maxsize=8192)
def text_width(text: str, size: int, bold: bool = False) -> float:
    '''Rendered pixel width of text using font fallback for each script run.'''
    total = 0.0
    for run, script in _split_runs(text):
        total += get_font(script, size, bold).getlength(run)
    return total


def wrap_text(text: str, size: int, bold: bool, max_width: float) -> list[str]:
    '''Greedy wrap. CJK breaks per char; Latin-ish words stay together when possible.'''
    text = re.sub(r'\s+', ' ', (text or '').strip())
    if not text:
        return []
    lines: list[str] = []
    cur = ''
    for tok in _TOKEN_RE.findall(text):
        if tok.isspace():
            if cur and not cur.endswith(' '):
                cur += ' '
            continue
        if cur and text_width((cur + tok).rstrip(), size, bold) > max_width:
            lines.append(cur.rstrip())
            cur = ''
        if not cur and text_width(tok, size, bold) > max_width:
            part = ''
            for ch in tok:
                if part and text_width(part + ch, size, bold) > max_width:
                    lines.append(part)
                    part = ''
                part += ch
            cur = part
        else:
            cur += tok
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def _line_metrics(text: str, size: int, bold: bool):
    '''Return (ascent, descent) for text using the max metrics across its script runs.'''
    asc = desc = 0
    for _run, script in _split_runs(text):
        f = get_font(script, size, bold)
        a, d = f.getmetrics()
        asc = max(asc, a)
        desc = max(desc, d)
    if asc == 0:
        f = get_font('zh', size, bold)
        asc, desc = f.getmetrics()
    return asc, desc


def _truncate_to_width(text: str, size: int, bold: bool, max_width: float) -> str:
    '''Shorten text with a trailing ellipsis so it fits within max_width pixels.'''
    text = re.sub(r'\s+', ' ', (text or '').strip())
    if text_width(text, size, bold) <= max_width:
        return text
    ell = '…'
    while text and text_width(text + ell, size, bold) > max_width:
        text = text[:-1]
    return text.rstrip() + ell


def _entry_texts(e: dict):
    '''Return (shown translation/status line, raw original line) for an entry.'''
    status = e.get('status', '')
    tr = (e.get('translation') or '').strip()
    if status == 'done' and tr:
        shown = tr + (f"  [{e['note']}]" if e.get('note') else '')
    elif status == 'skipped':
        note = (e.get('note') or '').strip()
        shown = ('（' + note + '）') if note else '（无内容，跳过）'
    elif status == 'failed':
        shown = '（翻译失败，见控制台日志）'
    else:
        shown = '… 翻译中'
    return shown, (e.get('raw') or '').strip()


def _draw_runs(draw: ImageDraw.ImageDraw, x: float, baseline: float, text: str,
               size: int, bold: bool, rgba: tuple[int, int, int, int]) -> None:
    '''Draw mixed-script text runs at baseline x with the right font for each script.'''
    for run, script in _split_runs(text):
        f = get_font(script, size, bold)
        draw.text((x, baseline), run, font=f, fill=rgba, anchor='ls')
        x += f.getlength(run)


def render_frame(entries: list[dict], error: str | None, mode_label: str,
                 width: int, height: int, font_size: int = 12,
                 background_opacity: float = 0.55, text_opacity: float = 1.0,
                 moving: bool = False) -> Image.Image:
    '''Return a straight-alpha RGBA frame (width x height).

    moving=True draws the move-mode hint in the header plus an accent border.
    '''
    w = max(80, int(width))
    h = max(40, int(height))
    fs = max(8, int(font_size))
    bg_a = max(0, min(255, int(round(float(background_opacity) * 255))))
    tx_a = max(0, min(255, int(round(float(text_opacity) * 255))))
    bg = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    if bg_a > 0:
        d = ImageDraw.Draw(bg)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=min(CORNER_RADIUS, h // 4),
                            fill=(BG_RGB[0], BG_RGB[1], BG_RGB[2], bg_a))
    layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    left = PAD_X
    max_w = w - PAD_X * 2
    header_size = max(8, fs - 1)
    if moving:
        head = '拖动移动 · 松开保存 · 右键/Esc 取消'
    else:
        head = f'LoL 翻译 · {mode_label}'
        if error:
            head += '  ⚠ ' + str(error).replace('\n', ' ')[:90]
    head = _truncate_to_width(head, header_size, True, max_w)
    h_asc, h_desc = _line_metrics(head, header_size, True)
    y = PAD_TOP
    _draw_runs(draw, left, y + h_asc, head, header_size, True,
               (*((ACCENT_RGB if (moving or not error) else ERROR_RGB)), tx_a))
    header_bottom = y + h_asc + h_desc
    if tx_a > 0:
        draw.line((left, header_bottom + 3, w - PAD_X, header_bottom + 3),
                  fill=(*ACCENT_RGB, int(tx_a * 0.32)), width=1)
    content_top = header_bottom + 10
    content_bottom = h - PAD_BOTTOM
    zh_size = fs
    ko_size = max(8, fs - 2)
    blocks = []
    for e in entries or []:
        zh, ko = _entry_texts(e)
        block = []
        for line in wrap_text(zh, zh_size, False, max_w):
            a, d = _line_metrics(line, zh_size, False)
            block.append((line, zh_size, False, FG_RGB, a, d))
        if ko:
            for line in wrap_text(ko, ko_size, False, max_w):
                a, d = _line_metrics(line, ko_size, False)
                block.append((line, ko_size, False, MUTED_RGB, a, d))
            # keep a tiny separator so the next translation reads as a new message
            block.append(('', ko_size, False, MUTED_RGB, 0, 4))
        blocks.append(block)

    def block_height(block):
        '''Total pixel height of one wrapped entry block.'''
        return sum((it[4] + it[5] + LINE_GAP) for it in block)

    if blocks:
        chosen: list[list] = []
        cursor = content_bottom
        for block in reversed(blocks):
            bh = block_height(block)
            if cursor - bh < content_top:
                break
            chosen.append(block)
            cursor -= bh + BLOCK_GAP
        chosen.reverse()
        used = sum(block_height(b) for b in chosen) + BLOCK_GAP * max(0, len(chosen) - 1)
        y = max(content_top, content_bottom - used)
        for block in chosen:
            for (line, size, bold, rgb, a, d) in block:
                if line and tx_a:
                    _draw_runs(draw, left, y + a, line, size, bold, (*rgb, tx_a))
                y += a + d + LINE_GAP
            y += BLOCK_GAP
    elif tx_a:
        hint_lines = ['等待聊天…', 'Ctrl+Alt+H 显隐 · Ctrl+Alt+G 移动 · Ctrl+Alt+Q 停止']
        hy = content_top + 4
        for i, line in enumerate(hint_lines):
            size = zh_size if i == 0 else max(8, fs - 2)
            a, d = _line_metrics(line, size, False)
            _draw_runs(draw, left, hy + a, line, size, False, (*MUTED_RGB, tx_a))
            hy += a + d + 4

    if moving:
        draw.rounded_rectangle((1, 1, w - 2, h - 2), radius=min(CORNER_RADIUS, h // 4),
                               outline=(*ACCENT_RGB, 255), width=2)

    return Image.alpha_composite(bg, layer)


def premultiplied_bgra(image: Image.Image) -> bytes:
    '''Straight RGBA -> premultiplied BGRA bytes for UpdateLayeredWindow.'''
    rgba = image.convert('RGBA')
    r, g, b, a = rgba.split()
    r = ImageChops.multiply(r, a)
    g = ImageChops.multiply(g, a)
    b = ImageChops.multiply(b, a)
    return Image.merge('RGBA', (b, g, r, a)).tobytes()

