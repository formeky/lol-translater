'''Tests for LLM JSON parsing, prompt/message builders, HTTP client behavior, and logging.'''
import json
import unittest

import httpx
from PIL import Image

from loltrans.llm import (LlmError, LlmTranslator, OpenAICompatClient, build_translate_messages,
                          build_vision_messages, extract_json, parse_translations, parse_vision)
from loltrans.session import Entry, VisionItem


class FakeClient:
    def __init__(self, content):
        self.content = content
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return self.content


class ParserTests(unittest.TestCase):
    def test_extract_json_variants(self):
        self.assertEqual(extract_json('{"a": 1}'), {'a': 1})
        self.assertEqual(extract_json('```json\n{"a": 2}\n```'), {'a': 2})
        self.assertEqual(extract_json('好的：{"a": 3} 完毕'), {'a': 3})
        with self.assertRaises(LlmError):
            extract_json('not json at all')

    def test_parse_translations_object_array_and_notes(self):
        txt, notes = parse_translations(
            '{"translations":[{"id":1,"text":"中 MISS","note":""},{"id":2,"text":"笑","note":"ocr?"},{"id":9,"text":"ignored"}]}',
            [1, 2])
        self.assertEqual(txt, {1: '中 MISS', 2: '笑'})
        self.assertEqual(notes, {2: 'ocr?'})
        txt, _ = parse_translations('[{"id": "1", "translation": "闪现交了"}]', [1])
        self.assertEqual(txt, {1: '闪现交了'})

    def test_parse_translations_accepts_empty_text_with_note(self):
        txt, notes = parse_translations(
            '{"translations":[{"id":1,"text":"","note":"ocr? 仅有时间与玩家名，无聊天内容"}]}', [1])
        self.assertEqual(txt, {1: ''})
        self.assertIn('仅有时间', notes[1])

    def test_parse_translations_rejects_empty(self):
        with self.assertRaises(LlmError):
            parse_translations('{"translations": []}', [1])
        with self.assertRaises(LlmError):
            parse_translations('{"translations": [{"id": 7, "text": "x"}]}', [1])

    def test_parse_vision_aliases(self):
        items = parse_vision('{"lines":[{"channel":"Team","speaker":"A (Lux)","text":"미드 미아","translation":"中 MISS"},{"original":"ㅋㅋ","zh":"笑"}]}')
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].text, '미드 미아')
        self.assertEqual(items[0].translation, '中 MISS')
        self.assertEqual(items[0].speaker, 'A (Lux)')
        self.assertEqual(items[1].translation, '笑')
        self.assertIsInstance(items[0], VisionItem)


class MessageBuilderTests(unittest.TestCase):
    def test_translate_messages_number_new_lines_and_include_context(self):
        es = [Entry(id=5, raw='[Team] A (Lux): 미드 미아', text='미드 미아'),
              Entry(id=9, raw='ㅋㅋ', text='ㅋㅋ')]
        msgs = build_translate_messages(es, ['[Team] B: 바론 → 大龙'])
        self.assertEqual(msgs[0]['role'], 'system')
        user = msgs[1]['content']
        self.assertIn('[1] [Team] A (Lux): 미드 미아', user)
        self.assertIn('[2] ㅋㅋ', user)
        self.assertIn('바론 → 大龙', user)
        self.assertIn('json', msgs[0]['content'].lower())

    def test_translator_maps_local_numbering_back_to_entry_ids(self):
        fake = FakeClient('{"translations":[{"id":1,"text":"中 MISS"},{"id":2,"text":"笑"}]}')
        tr = LlmTranslator(fake, model='m')
        es = [Entry(id=5, raw='a 미드 미아', text='미드 미아'), Entry(id=9, raw='ㅋㅋ', text='ㅋㅋ')]
        texts, notes = tr.translate(es, [])
        self.assertEqual(texts, {5: '中 MISS', 9: '笑'})
        self.assertEqual(len(fake.calls), 1)
        self.assertEqual(fake.calls[0][1]['model'], 'm')

    def test_vision_messages_embed_png_data_url(self):
        im = Image.new('RGB', (40, 20), (10, 10, 10))
        msgs = build_vision_messages(im, ['旧行 → 旧译'])
        self.assertEqual(msgs[0]['role'], 'system')
        parts = msgs[1]['content']
        self.assertEqual(parts[0]['type'], 'text')
        self.assertIn('旧行 → 旧译', parts[0]['text'])
        self.assertIn('折成多行', msgs[0]['content'])
        self.assertTrue(parts[1]['image_url']['url'].startswith('data:image/png;base64,'))


class ClientTests(unittest.TestCase):
    def test_json_mode_falls_back_when_provider_rejects_it(self):
        calls = []

        def handler(req):
            body = json.loads(req.content)
            calls.append(body)
            if 'response_format' in body:
                return httpx.Response(400, json={'error': {'message': 'response_format is not supported'}})
            return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok": true}'}}]})

        client = OpenAICompatClient('https://mock.test/v1', 'key',
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))
        out = client.chat([{'role': 'user', 'content': 'hi'}], model='m')
        self.assertEqual(out, '{"ok": true}')
        self.assertEqual(len(calls), 2)
        self.assertIn('response_format', calls[0])
        self.assertNotIn('response_format', calls[1])

    def test_raw_llm_response_is_logged(self):
        def handler(req):
            return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok": true}'}}]})

        client = OpenAICompatClient('https://mock.test/v1', 'key',
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))
        with self.assertLogs('loltrans.llm', level='INFO') as cm:
            out = client.chat([{'role': 'user', 'content': 'hi'}], model='mock-model')
        self.assertEqual(out, '{"ok": true}')
        self.assertTrue(any('LLM raw response (mock-model)' in m and '{"ok": true}' in m for m in cm.output))

    def test_http_error_raises_llm_error(self):
        def handler(req):
            return httpx.Response(500, text='boom')

        client = OpenAICompatClient('https://mock.test/v1', 'key',
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))
        with self.assertRaises(LlmError):
            client.chat([{'role': 'user', 'content': 'hi'}], model='m')

    def test_empty_choices_raises(self):
        def handler(req):
            return httpx.Response(200, json={'choices': []})

        client = OpenAICompatClient('https://mock.test/v1', 'key',
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))
        with self.assertRaises(LlmError):
            client.chat([{'role': 'user', 'content': 'hi'}], model='m')

