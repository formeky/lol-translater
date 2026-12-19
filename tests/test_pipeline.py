'''Tests for the cloud-OCR-to-LLM and VLM-to-Session pipelines with fake adapters.'''
import unittest

from PIL import Image

from loltrans.ocr import OcrLine
from loltrans.pipeline import CloudOcrLlmRecognizer, VlmDirectRecognizer
from loltrans.session import Session, VisionItem


class FakeOcr:
    def __init__(self, lines):
        self.lines = list(lines)
        self.calls = 0

    def recognize(self, image):
        self.calls += 1
        return [OcrLine(t) for t in self.lines]


class FakeTranslator:
    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def translate(self, entries, context):
        self.calls.append(([e.id for e in entries], list(context)))
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError('boom')
        return {e.id: '译:' + e.text for e in entries}, {}


class FakeBrain:
    def __init__(self, responses):
        self.responses = list(responses)
        self.contexts = []

    def read(self, image, context):
        self.contexts.append(list(context))
        return self.responses.pop(0) if self.responses else []


class CloudPipelineTests(unittest.TestCase):
    def test_ingest_translate_dedupe_and_context(self):
        ocr = FakeOcr(['[Team] A (Lux): 미드 미아', '[Team] B (Yasuo): ㅋㅋ'])
        tr = FakeTranslator()
        rec = CloudOcrLlmRecognizer(ocr, tr)
        s = Session()
        img = Image.new('RGB', (10, 10))
        stats = rec.handle_image(img, s)
        self.assertEqual(stats['new'], 2)
        self.assertEqual(stats['translated'], 2)
        self.assertEqual(len(tr.calls), 1)
        self.assertEqual(s.entries[0].translation, '译:미드 미아')
        stats2 = rec.handle_image(img, s)
        self.assertEqual(stats2['new'], 0)
        self.assertEqual(stats2['translated'], 0)
        self.assertEqual(len(tr.calls), 1)
        photo = Image.new('RGB', (10, 10))
        ocr.lines = ['[Team] B (Yasuo): ㅋㅋ', '[Team] A (Lux): 미드 미아',
                     '[Team] C (Annie): 새로운 줄 점멸']
        stats3 = rec.handle_image(photo, s)
        self.assertEqual(stats3['new'], 1)
        self.assertEqual(len(tr.calls), 2)
        self.assertIn('译:미드 미아', ' '.join(tr.calls[1][1]))
        self.assertNotIn('새로운 줄 점멸', ' '.join(tr.calls[1][1]))

    def test_ocr_raw_lines_are_logged(self):
        ocr = FakeOcr(['[Team] A (Lux): 미드 미아', '[Team] B (Yasuo): ㅋㅋ'])
        rec = CloudOcrLlmRecognizer(ocr, FakeTranslator())
        with self.assertLogs('loltrans.pipeline', level='INFO') as cm:
            rec.handle_image(Image.new('RGB', (10, 10)), Session())
        joined = '\n'.join(cm.output)
        self.assertIn('OCR raw lines (2)', joined)
        self.assertIn('미드 미아', joined)

    def test_wrapped_message_arrives_as_one_entry(self):
        ocr = FakeOcr(['[Team] A (Lux): 미드 미아', '정글 와드 좀', '[Team] B (Yasuo): ㅋㅋ'])
        tr = FakeTranslator()
        rec = CloudOcrLlmRecognizer(ocr, tr)
        s = Session()
        stats = rec.handle_image(Image.new('RGB', (10, 10)), s)
        self.assertEqual(stats['new'], 2)
        self.assertEqual(s.entries[0].text, '미드 미아 정글 와드 좀')
        self.assertEqual(len(tr.calls), 1)
        self.assertEqual(len(tr.calls[0][0]), 2)

    def test_translate_failure_keeps_pending_then_retry_succeeds(self):
        ocr = FakeOcr(['미드 미아'])
        tr = FakeTranslator(fail_first=True)
        rec = CloudOcrLlmRecognizer(ocr, tr)
        s = Session()
        img = Image.new('RGB', (10, 10))
        with self.assertRaises(RuntimeError):
            rec.handle_image(img, s)
        self.assertEqual(len(s.pending_entries()), 1)
        self.assertEqual(s.entries[0].attempts, 1)
        n = rec.retry_pending(s)
        self.assertEqual(n, 1)
        self.assertEqual(s.entries[0].status, 'done')


class VlmPipelineTests(unittest.TestCase):
    def test_direct_vlm_adds_and_dedupes_with_context(self):
        brain = FakeBrain([
            [VisionItem(text='미드 미아', translation='中 MISS', speaker='A (Lux)', channel='Team'),
             VisionItem(text='ㅋㅋ', translation='哈哈')],
            [VisionItem(text='미드 미아', translation='中 MISS', speaker='A (Lux)', channel='Team'),
             VisionItem(text='ㅋㅋ', translation='哈哈')],
            [VisionItem(text='ㅋㅋ', translation='哈哈'), VisionItem(text='바론 가자', translation='去大龙')],
        ])
        rec = VlmDirectRecognizer(brain, context_lines=8)
        s = Session()
        img = Image.new('RGB', (10, 10))
        self.assertEqual(rec.handle_image(img, s)['new'], 2)
        self.assertEqual(rec.handle_image(img, s)['new'], 0)
        self.assertEqual(rec.handle_image(img, s)['new'], 1)
        self.assertTrue(any('미드 미아 → 中 MISS' in line for line in brain.contexts[1]))
        self.assertEqual(s.entries[-1].translation, '去大龙')
        self.assertEqual(rec.retry_pending(s), 0)

