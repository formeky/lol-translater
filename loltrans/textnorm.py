'''Text normalization, Hangul detection and loose chat-line parsing.'''
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Hangul syllables + compatibility jamo + jamo blocks.
HANGUL_RE = re.compile('[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]')
_JAMO_RUN = re.compile('([\u1100-\u11ff\u3131-\u318e])\\1+')
_WS = re.compile(r'\s+')
_ZERO_WIDTH = re.compile('[\u200b-\u200f\ufeff]')
_BRACKET_RE = re.compile(r'^\[([^\]]{0,16})\]\s*')
_TIMESTAMP_RE = re.compile(r'^\d{1,2}:\d{2}\s*')
_COLON_RE = re.compile(r'^(.{1,48}?)\s*[:：]\s*(.+)$')
_CHAT_START_RE = re.compile(r'^(?:\[[^\]]{0,16}\]\s*)?[^:：]{1,40}(?:\([^()]{1,24}\)|（[^（）]{1,24}）)\s*[:：]')
_CHANNEL_COLON_RE = re.compile(r'^\[[^\]]{0,16}\]\s*[^:：]{1,40}[:：]')
_SYSTEM_END_RE = re.compile(r'(?:[!！]|습니다|합니다|됩니다|했습니다|있습니다|없습니다)\s*$')
_HAN_RE = re.compile('[\u4e00-\u9fff]')


def has_hangul(s: str | None) -> bool:
    '''True if the text contains any Hangul syllable or jamo.'''
    return bool(HANGUL_RE.search(s or ''))


def clean_line(s: str | None) -> str:
    '''Normalize spaces and strip zero-width characters; return empty string for empty input.'''
    if not s:
        return ''
    s = _ZERO_WIDTH.sub('', s).replace('\u00a0', ' ')
    return _WS.sub(' ', s).strip()


def canonical_match(s: str | None) -> str:
    '''Normalize text for duplicate comparison. Collapses runs of jamo (ㅋㅋㅋ -> ㅋㅋ).'''
    s = unicodedata.normalize('NFKC', s or '').lower()
    s = _WS.sub('', s)
    s = _JAMO_RUN.sub(lambda m: m.group(1) * 2, s)
    return s


@dataclass
class ChatParts:
    '''Parsed parts of a chat line: channel prefix, speaker, and message text.'''
    channel: str = ''
    speaker: str = ''
    text: str = ''


def parse_chat_line(raw: str) -> ChatParts:
    '''Loose parser for lines like [Team] Name (Champ): message. Never raises.'''
    s = clean_line(raw)
    s = _TIMESTAMP_RE.sub('', s, count=1)  # some clients show 04:12 timestamps in chat
    channel = ''
    m = _BRACKET_RE.match(s)
    if m:
        channel = m.group(1).strip()
        s = s[m.end():]
    speaker = ''
    text = s
    m2 = _COLON_RE.match(s)
    if m2:
        speaker = m2.group(1).strip()
        text = m2.group(2).strip()
    return ChatParts(channel=channel, speaker=speaker, text=text or s)


def looks_like_chat_start(raw: str) -> bool:
    '''True for player chat lines: optional [channel] + Name (Champion): text.'''
    s = _TIMESTAMP_RE.sub('', clean_line(raw), count=1)
    return bool(_CHAT_START_RE.match(s) or _CHANNEL_COLON_RE.match(s))


def looks_like_system_message(raw: str) -> bool:
    '''Conservative guard so system lines ("...했습니다!") are not glued to chat.'''
    s = clean_line(raw)
    if looks_like_chat_start(s):
        return False
    return bool(_SYSTEM_END_RE.search(s))


def is_empty_chat_message(raw: str) -> bool:
    '''True for a chat header with no message body: '20:20 [] Name(Champ):'.

    OCR sometimes returns only timestamp + player name (often from fading lines).
    Such a line must not become a translation entry.
    '''
    s = _TIMESTAMP_RE.sub('', clean_line(raw), count=1)
    s = _BRACKET_RE.sub('', s, count=1)
    return bool(re.match(r'^.{1,48}?\s*[:：]\s*$', s))


def looks_like_han_noise(raw: str) -> bool:
    '''Detect Chinese *message text* mis-read by the Korean OCR model.

    Only the message part is judged: a real Korean line can still carry Chinese
    OCR for its channel/champion prefix, e.g. [隊伍] truway (阿卡莉): 미드 미아.
    '''
    s = clean_line(raw)
    msg = parse_chat_line(s).text or s
    return len(_HAN_RE.findall(msg)) > len(HANGUL_RE.findall(msg))


def merge_ocr_lines(lines) -> list[str]:
    '''Merge wrapped/Shift+Enter continuation lines into the previous chat message.

    A new player message in LoL has a `[channel] Name (Champion):` prefix. A line
    without that prefix is a continuation when the previous message was a player
    chat line. System-looking lines (ending in ! or -습니다) are kept standalone.
    Orphan lines with no preceding chat line stay standalone as before.
    '''
    merged: list[str] = []
    prev_is_chat = False
    for raw0 in lines:
        raw = clean_line(raw0)
        if not raw or not has_hangul(raw):
            continue
        if looks_like_han_noise(raw):
            continue
        if looks_like_chat_start(raw):
            merged.append(raw)
            prev_is_chat = True
        elif merged and prev_is_chat and not looks_like_system_message(raw):
            merged[-1] = merged[-1] + ' ' + raw
        else:
            merged.append(raw)
            prev_is_chat = False
    return merged


def dedupe_key(raw: str) -> str:
    '''Key used to decide whether a line was already translated.'''
    parts = parse_chat_line(raw)
    return canonical_match(parts.text or raw)


def _levenshtein(a: str, b: str) -> int:
    '''Levenshtein edit distance between two strings (used for fuzzy dedupe).'''
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1]


def is_similar(a: str, b: str, threshold: float = 0.88) -> bool:
    '''Fuzzy equality for OCR variants of the same short line.'''
    if a == b:
        return True
    if not a or not b:
        return False
    la, lb = len(a), len(b)
    if min(la, lb) < 4:
        return False
    if abs(la - lb) > max(1, int(max(la, lb) * (1 - threshold))):
        return False
    dist = _levenshtein(a, b)
    return dist <= max(1, int(max(la, lb) * (1 - threshold)))
