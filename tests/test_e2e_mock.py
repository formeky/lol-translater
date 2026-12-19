'''End-to-end wiring tests: real HTTP client classes against a mock transport.'''
import json
import unittest

import httpx
from PIL import Image

from loltrans.llm import LlmTranslator, OpenAICompatClient, VisionBrain
from loltrans.ocr import BaiduOcr
from loltrans.pipeline import CloudOcrLlmRecognizer, VlmDirectRecognizer
from loltrans.session import Session


class E2EMockTests(unittest.TestCase):
    def test_cloud_ocr_plus_llm_translation_over_mock_http(self):
        calls = {'chat': 0}

        def handler(req: httpx.Request):
            if req.url.path == '/token':
                return httpx.Response(200, json={'access_token': 'tok', 'expires_in': 3600})
            if req.url.path == '/ocr':
                return httpx.Response(200, json={'words_result': [
                    {'words': '[Team] Jack (Lux): 미드 미아', 'location': {'left': 1, 'top': 1, 'width': 100, 'height': 20}},
                    {'words': '[팀] 하늘 (가렌): ㅋㅋㅋ', 'location': {'left': 1, 'top': 30, 'width': 100, 'height': 20}},
                ]})
            if req.url.path.endswith('/chat/completions'):
                calls['chat'] += 1
                body = json.loads(req.content)
                user = body['messages'][-1]['content']
                assert '[1] [Team] Jack (Lux): 미드 미아' in user
                return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({
                    'translations': [{'id': 1, 'text': '中 MISS', 'note': ''},
                                     {'id': 2, 'text': '哈哈', 'note': ''}]},
                    ensure_ascii=False)}}]})
            return httpx.Response(404, text='nope')

        transport = httpx.MockTransport(handler)
        ocr = BaiduOcr('ak', 'sk', client=httpx.Client(transport=transport),
                       token_url='https://mock.test/token', endpoint='https://mock.test/ocr')
        client = OpenAICompatClient('https://mock.test/v1', 'k', client=httpx.Client(transport=transport))
        rec = CloudOcrLlmRecognizer(ocr, LlmTranslator(client, model='mock-chat'))
        s = Session()
        im = Image.new('RGB', (400, 80), (10, 10, 10))
        stats = rec.handle_image(im, s)
        self.assertEqual(stats, {'new': 2, 'translated': 2, 'ocr_lines': 2})
        self.assertEqual([e.translation for e in s.entries], ['中 MISS', '哈哈'])
        self.assertEqual(calls['chat'], 1)
        stats2 = rec.handle_image(im, s)
        self.assertEqual(stats2['new'], 0)
        self.assertEqual(calls['chat'], 1)

    def test_direct_vlm_over_mock_http(self):
        calls = {'chat': 0}

        def handler(req: httpx.Request):
            if req.url.path.endswith('/chat/completions'):
                calls['chat'] += 1
                body = json.loads(req.content)
                content = body['messages'][-1]['content']
                self.assertIsInstance(content, list)
                self.assertTrue(content[1]['image_url']['url'].startswith('data:image/png;base64,'))
                return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({
                    'lines': [{'channel': 'Team', 'speaker': 'Jack (Lux)', 'text': '미드 미아',
                               'translation': '中 MISS'}]}, ensure_ascii=False)}}]})
            return httpx.Response(404, text='nope')

        client = OpenAICompatClient('https://mock.test/v1', 'k',
                                    client=httpx.Client(transport=httpx.MockTransport(handler)))
        rec = VlmDirectRecognizer(VisionBrain(client, model='mock-vl'), context_lines=8)
        s = Session()
        im = Image.new('RGB', (400, 80), (10, 10, 10))
        stats = rec.handle_image(im, s)
        self.assertEqual(stats, {'new': 1, 'vlm_lines': 1})
        self.assertEqual(s.entries[0].translation, '中 MISS')
        self.assertEqual(s.entries[0].raw, '[Team] Jack (Lux): 미드 미아')
        self.assertEqual(calls['chat'], 1)

