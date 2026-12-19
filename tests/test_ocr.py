'''Tests for the Baidu/Tencent/Google OCR adapters against mocked HTTP transports.'''
import json
import unittest
from urllib.parse import parse_qs

import httpx
from PIL import Image

from loltrans.ocr import (BaiduOcr, GoogleVisionOcr, OcrError, TencentOcr, build_ocr,
                          tencent_headers)


def img():
    return Image.new('RGB', (200, 80), (20, 20, 20))


class BaiduTests(unittest.TestCase):
    def test_token_then_recognize_and_sort(self):
        seen = {}

        def handler(req):
            if req.url.path == '/token':
                seen['token'] = dict(req.url.params)
                return httpx.Response(200, json={'access_token': 'tok', 'expires_in': 3600})
            seen['ocr_params'] = dict(req.url.params)
            seen['form'] = parse_qs(req.content.decode('utf-8'))
            return httpx.Response(200, json={'words_result': [
                {'words': '둘째 줄', 'location': {'left': 10, 'top': 50, 'width': 100, 'height': 20}},
                {'words': '첫째 줄', 'location': {'left': 10, 'top': 10, 'width': 100, 'height': 20}},
                {'words': '   ', 'location': {'left': 0, 'top': 0, 'width': 1, 'height': 1}},
            ]})

        ocr = BaiduOcr('ak', 'sk', client=httpx.Client(transport=httpx.MockTransport(handler)),
                       token_url='https://mock.test/token', endpoint='https://mock.test/ocr')
        lines = ocr.recognize(img())
        self.assertEqual([l.text for l in lines], ['첫째 줄', '둘째 줄'])
        self.assertEqual(lines[0].box, (10.0, 10.0, 100.0, 20.0))
        self.assertEqual(seen['token']['client_id'], 'ak')
        self.assertEqual(seen['ocr_params']['access_token'], 'tok')
        self.assertEqual(seen['form']['language_type'], ['KOR'])
        self.assertTrue(seen['form']['image'][0])

    def test_api_error_raises(self):
        def handler(req):
            if req.url.path == '/token':
                return httpx.Response(200, json={'access_token': 'tok', 'expires_in': 3600})
            return httpx.Response(200, json={'error_code': 17, 'error_msg': 'limit'})

        ocr = BaiduOcr('ak', 'sk', client=httpx.Client(transport=httpx.MockTransport(handler)),
                       token_url='https://mock.test/token', endpoint='https://mock.test/ocr')
        with self.assertRaises(OcrError):
            ocr.recognize(img())


    def test_basic_mode_is_default_and_parses_lines_without_location(self):
        self.assertTrue(BaiduOcr('ak', 'sk').endpoint.endswith('/accurate_basic'))
        self.assertTrue(BaiduOcr('ak', 'sk', mode='accurate').endpoint.endswith('/accurate'))

        def handler(req):
            if req.url.path == '/token':
                return httpx.Response(200, json={'access_token': 'tok', 'expires_in': 3600})
            return httpx.Response(200, json={'words_result': [{'words': '첫째 줄'}, {'words': '둘째 줄'}]})

        ocr = BaiduOcr('ak', 'sk', mode='accurate_basic',
                       client=httpx.Client(transport=httpx.MockTransport(handler)),
                       token_url='https://mock.test/token', endpoint='https://mock.test/basic')
        lines = ocr.recognize(img())
        self.assertEqual([l.text for l in lines], ['첫째 줄', '둘째 줄'])
        self.assertTrue(all(l.box is None for l in lines))


class TencentTests(unittest.TestCase):
    def test_headers_are_deterministic(self):
        a = tencent_headers('id', 'key', '{"a":1}', 'GeneralAccurateOCR', timestamp=1700000000)
        b = tencent_headers('id', 'key', '{"a":1}', 'GeneralAccurateOCR', timestamp=1700000000)
        self.assertEqual(a, b)
        self.assertIn('Credential=id/2023-11-14/ocr/tc3_request', a['Authorization'])
        c = tencent_headers('id', 'key', '{"a":2}', 'GeneralAccurateOCR', timestamp=1700000000)
        self.assertNotEqual(a['Authorization'], c['Authorization'])
        self.assertEqual(a['X-TC-Action'], 'GeneralAccurateOCR')

    def test_recognize_parses_and_sorts(self):
        seen = {}

        def handler(req):
            seen['auth'] = req.headers.get('authorization')
            seen['action'] = req.headers.get('x-tc-action')
            seen['body'] = json.loads(req.content)
            return httpx.Response(200, json={'Response': {'TextDetections': [
                {'DetectedText': '둘째', 'Confidence': 97, 'ItemPolygon': {'X': 10, 'Y': 50, 'Width': 80, 'Height': 20}},
                {'DetectedText': '첫째', 'Confidence': 99, 'ItemPolygon': {'X': 10, 'Y': 10, 'Width': 80, 'Height': 20}},
            ]}})

        ocr = TencentOcr('sid', 'skey', region='ap-guangzhou',
                         client=httpx.Client(transport=httpx.MockTransport(handler)),
                         endpoint='https://mock.test/')
        lines = ocr.recognize(img())
        self.assertEqual([l.text for l in lines], ['첫째', '둘째'])
        self.assertEqual(lines[0].confidence, 99.0)
        self.assertTrue(seen['auth'].startswith('TC3-HMAC-SHA256'))
        self.assertEqual(seen['action'], 'GeneralAccurateOCR')
        self.assertEqual(seen['body']['ConfigID'], 'MulOCR')
        self.assertTrue(seen['body']['ImageBase64'])

    def test_error_raises(self):
        def handler(req):
            return httpx.Response(200, json={'Response': {'Error': {'Code': 'FailedOperation.NoText', 'Message': 'no text'}}})

        ocr = TencentOcr('sid', 'skey', client=httpx.Client(transport=httpx.MockTransport(handler)),
                         endpoint='https://mock.test/')
        with self.assertRaises(OcrError):
            ocr.recognize(img())


class GoogleTests(unittest.TestCase):
    def test_recognize_lines_and_language_hint(self):
        seen = {}

        def handler(req):
            seen['key'] = req.url.params.get('key')
            seen['body'] = json.loads(req.content)
            return httpx.Response(200, json={'responses': [{'fullTextAnnotation': {'text': '첫 줄\n둘째 줄\n'}}]})

        ocr = GoogleVisionOcr('gkey', client=httpx.Client(transport=httpx.MockTransport(handler)),
                              endpoint='https://mock.test/vision')
        lines = ocr.recognize(img())
        self.assertEqual([l.text for l in lines], ['첫 줄', '둘째 줄'])
        self.assertEqual(seen['key'], 'gkey')
        self.assertEqual(seen['body']['requests'][0]['imageContext']['languageHints'], ['ko'])

    def test_api_error_raises(self):
        def handler(req):
            return httpx.Response(200, json={'responses': [{'error': {'message': 'bad key'}}]})

        ocr = GoogleVisionOcr('gkey', client=httpx.Client(transport=httpx.MockTransport(handler)),
                              endpoint='https://mock.test/vision')
        with self.assertRaises(OcrError):
            ocr.recognize(img())


class BuildOcrTests(unittest.TestCase):
    def test_missing_keys(self):
        cfg = {'cloud_ocr': {'provider': 'baidu', 'api_key': '', 'secret_key': ''}}
        with self.assertRaises(ValueError):
            build_ocr(cfg)
        with self.assertRaises(ValueError):
            build_ocr({'cloud_ocr': {'provider': 'nope'}})

    def test_google_builds_with_one_key(self):
        ocr = build_ocr({'cloud_ocr': {'provider': 'google', 'api_key': 'k'}})
        self.assertIsInstance(ocr, GoogleVisionOcr)

