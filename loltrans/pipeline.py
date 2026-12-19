'''Recognition pipelines: cloud OCR + text LLM, or direct VLM on screenshot.'''
from __future__ import annotations

import json
import logging

from .config import ConfigError, missing_requirements
from .llm import LlmTranslator, OpenAICompatClient, VisionBrain
from .ocr import BaseOcr, build_ocr
from .session import Session

log = logging.getLogger('loltrans.pipeline')


class CloudOcrLlmRecognizer:
    '''Mode 1: screenshot -> cloud OCR -> text LLM translation.'''
    name = 'cloud_ocr_llm'

    def __init__(self, ocr: BaseOcr, translator: LlmTranslator, max_batch: int = 12):
        '''Store the OCR adapter, translator, and max entries per LLM batch.'''
        self.ocr = ocr
        self.translator = translator
        self.max_batch = max(1, int(max_batch))

    def handle_image(self, image, session: Session) -> dict:
        '''Recognize the image, log raw lines, ingest new entries, and translate pending ones.'''
        lines = self.ocr.recognize(image)
        log.info('OCR raw lines (%d): %s', len(lines),
                 json.dumps([line.text for line in lines], ensure_ascii=False))
        added = session.ingest_ocr_lines([line.text for line in lines])
        translated = self.retry_pending(session)
        return {'new': len(added), 'translated': translated, 'ocr_lines': len(lines)}

    def retry_pending(self, session: Session) -> int:
        '''Translate pending entries; returns the number returned by the translator.'''
        pending = session.pending_entries(limit=self.max_batch)
        if not pending:
            return 0
        context = session.context_for(pending)
        try:
            by_id, notes = self.translator.translate(pending, context)
        except Exception:
            session.record_failure([e.id for e in pending])
            raise
        missing = [e.id for e in pending if e.id not in by_id]
        if missing:
            session.record_failure(missing)
        session.apply_translations(by_id, notes)
        return len(by_id)


class VlmDirectRecognizer:
    '''Mode 2: screenshot -> vision LLM -> lines with translations in one step.'''
    name = 'vlm_direct'

    def __init__(self, brain: VisionBrain, context_lines: int = 8):
        '''Store the vision brain and the number of translated context lines.'''
        self.brain = brain
        self.context_lines = max(0, int(context_lines))

    def handle_image(self, image, session: Session) -> dict:
        '''Ask the vision model to read the image and ingest translated lines.'''
        context = session.context_for([], limit=self.context_lines)
        items = self.brain.read(image, context)
        added = session.ingest_vision_lines(items)
        return {'new': len(added), 'vlm_lines': len(items)}

    def retry_pending(self, session: Session) -> int:
        '''No separate retry stage in direct-vision mode; always returns 0.'''
        return 0


def build_recognizer(cfg: dict):
    '''Build the recognizer for cfg['mode']; raise ConfigError when settings are missing.'''
    problems = missing_requirements(cfg)
    if problems:
        raise ConfigError('配置不完整：\n  - ' + '\n  - '.join(problems))
    mode = cfg.get('mode')
    if mode == 'cloud_ocr_llm':
        ocr = build_ocr(cfg)
        llm_cfg = cfg['llm']
        client = OpenAICompatClient(llm_cfg['base_url'], llm_cfg['api_key'],
                                    timeout=float(llm_cfg.get('timeout_s', 45)))
        translator = LlmTranslator(client, model=llm_cfg['model'],
                                   temperature=float(llm_cfg.get('temperature', 0.2)),
                                   max_tokens=int(llm_cfg.get('max_tokens', 800)),
                                   json_mode=bool(llm_cfg.get('json_mode', True)))
        return CloudOcrLlmRecognizer(ocr, translator, max_batch=int(llm_cfg.get('max_batch', 12)))
    if mode == 'vlm_direct':
        vlm_cfg = cfg['vlm']
        client = OpenAICompatClient(vlm_cfg['base_url'], vlm_cfg['api_key'],
                                    timeout=float(vlm_cfg.get('timeout_s', 60)))
        brain = VisionBrain(client, model=vlm_cfg['model'],
                           temperature=float(vlm_cfg.get('temperature', 0.1)),
                           max_tokens=int(vlm_cfg.get('max_tokens', 800)),
                           json_mode=bool(vlm_cfg.get('json_mode', True)))
        return VlmDirectRecognizer(brain, context_lines=int(vlm_cfg.get('context_lines', 8)))
    raise ConfigError(f'未知 mode: {mode!r}')

