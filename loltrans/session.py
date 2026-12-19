'''Per-match transcript: dedupe, pending queue, context for prompts.'''
from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Iterable

from .textnorm import (canonical_match, clean_line, has_hangul, is_empty_chat_message,
                       is_similar, merge_ocr_lines, parse_chat_line)

MAX_ATTEMPTS = 3


@dataclass
class Entry:
    '''One message tracked in this match: raw OCR, cleaned text, translation state.'''
    id: int
    raw: str
    text: str
    speaker: str = ''
    channel: str = ''
    canon: str = ''
    translation: str = ''
    note: str = ''
    status: str = 'pending'  # pending | done | failed
    attempts: int = 0
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        '''Return a plain dict copy for the overlay and logs.'''
        return asdict(self)


@dataclass
class VisionItem:
    '''One already-translated line returned by the direct vision model.'''
    text: str
    translation: str
    speaker: str = ''
    channel: str = ''
    note: str = ''


class Session:
    '''One match = one Session. Holds first-seen order and translation cache in memory.'''

    def __init__(self, context_lines: int = 20, fuzzy: bool = True):
        '''Create an empty thread-safe session with its context window and fuzzy flag.'''
        self._lock = threading.RLock()
        self.context_lines = context_lines
        self.fuzzy = fuzzy
        self.entries: list[Entry] = []
        self._by_key: dict[str, Entry] = {}
        self._next_id = 1
        self.created_at = time.time()
        self.last_activity = time.time()

    # -- lifecycle -----------------------------------------------------
    def reset(self) -> None:
        '''Clear entries, dedupe keys and the id counter for a new match.'''
        with self._lock:
            self.entries.clear()
            self._by_key.clear()
            self._next_id = 1
            self.created_at = time.time()
            self.last_activity = self.created_at

    def maybe_reset_idle(self, idle_minutes: float) -> bool:
        '''Reset when idle longer than the given minutes; return True if reset.'''
        if idle_minutes and idle_minutes > 0:
            with self._lock:
                if time.time() - self.last_activity > idle_minutes * 60:
                    self.reset()
                    return True
        return False

    # -- lookup --------------------------------------------------------
    def _find_existing(self, canon: str) -> Entry | None:
        '''Find an existing entry by exact canonical key or fuzzy similarity.'''
        hit = self._by_key.get(canon)
        if hit is not None:
            return hit
        if not self.fuzzy:
            return None
        for e in reversed(self.entries[-80:]):
            if abs(len(e.canon) - len(canon)) > 4:
                continue
            if is_similar(e.canon, canon):
                return e
        return None

    # -- cloud OCR path ------------------------------------------------
    def ingest_ocr_lines(self, lines: Iterable[str]) -> list[Entry]:
        '''Add never-seen Korean lines. Returns the newly added entries only.'''
        added: list[Entry] = []
        with self._lock:
            for raw0 in merge_ocr_lines(list(lines)):
                raw = clean_line(raw0)
                if not raw or not has_hangul(raw):
                    continue
                if is_empty_chat_message(raw):
                    continue
                parts = parse_chat_line(raw)
                canon = canonical_match(parts.text or raw)
                if not canon:
                    continue
                old = self._find_existing(canon)
                if old is not None:
                    self._by_key.setdefault(canon, old)
                    continue
                e = Entry(id=self._next_id, raw=raw, text=parts.text or raw,
                          speaker=parts.speaker, channel=parts.channel, canon=canon)
                self._next_id += 1
                self.entries.append(e)
                self._by_key[canon] = e
                added.append(e)
            if added:
                self.last_activity = time.time()
        return added

    def pending_entries(self, limit: int | None = None) -> list[Entry]:
        '''Return pending entries, optionally only the newest limit of them.'''
        with self._lock:
            items = [e for e in self.entries if e.status == 'pending' and e.attempts < MAX_ATTEMPTS]
        if limit is not None and limit > 0:
            items = items[-limit:]
        return items

    def context_for(self, batch: Iterable[Entry], limit: int | None = None) -> list[str]:
        '''Recent finished lines, excluding the batch being translated.'''
        ids = {e.id for e in batch}
        n = self.context_lines if limit is None else limit
        with self._lock:
            done = [e for e in self.entries if e.status == 'done' and e.translation and e.id not in ids]
        if n is not None and n > 0:
            done = done[-n:]
        return [f'{e.raw} → {e.translation}' for e in done]

    def apply_translations(self, by_id: dict[int, str], notes: dict[int, str] | None = None) -> None:
        '''Store translations/notes; mark entries done, skipped (note only), or leave pending.'''
        with self._lock:
            index = {e.id: e for e in self.entries}
            for eid, text in by_id.items():
                e = index.get(eid)
                if e is None:
                    continue
                e.translation = clean_line(text)
                if notes and notes.get(eid):
                    e.note = clean_line(notes[eid])
                if e.translation:
                    e.status = 'done'
                    self._by_key.setdefault(e.canon, e)
                elif e.note:
                    # The model saw only a timestamp/name or OCR noise and said so.
                    # Keep the note for the overlay but stop retrying it.
                    e.status = 'skipped'

    def record_failure(self, ids: Iterable[int]) -> None:
        '''Count a failed attempt per id; mark entries failed after MAX_ATTEMPTS.'''
        idset = set(ids)
        with self._lock:
            for e in self.entries:
                if e.id in idset:
                    e.attempts += 1
                    if e.attempts >= MAX_ATTEMPTS:
                        e.status = 'failed'

    # -- direct VLM path -----------------------------------------------
    def ingest_vision_lines(self, items: Iterable[VisionItem]) -> list[Entry]:
        '''Merge VLM-returned lines that already include a translation.'''
        added: list[Entry] = []
        with self._lock:
            for it in items:
                text = clean_line(it.text)
                if not text or not has_hangul(text):
                    continue
                canon = canonical_match(text)
                if not canon:
                    continue
                old = self._find_existing(canon)
                tr = clean_line(it.translation)
                if old is not None:
                    if not old.translation and tr:
                        old.translation = tr
                        old.status = 'done'
                    self._by_key.setdefault(canon, old)
                    continue
                ch = clean_line(it.channel)
                sp = clean_line(it.speaker)
                raw = ''
                if ch:
                    raw += f'[{ch}] '
                if sp:
                    raw += f'{sp}: '
                raw += text
                e = Entry(id=self._next_id, raw=raw, text=text, speaker=sp, channel=ch,
                          canon=canon, translation=tr, note=clean_line(it.note),
                          status='done' if tr else 'failed')
                self._next_id += 1
                self.entries.append(e)
                self._by_key[canon] = e
                added.append(e)
            if added:
                self.last_activity = time.time()
        return added

    # -- output --------------------------------------------------------
    def snapshot(self, limit: int = 6) -> list[dict]:
        '''Return the newest limit entries as dicts (limit <= 0 means all).'''
        with self._lock:
            items = self.entries[-limit:] if limit and limit > 0 else self.entries
            return [e.to_dict() for e in items]

    def total(self) -> int:
        '''Return the number of entries currently stored.'''
        with self._lock:
            return len(self.entries)

