'''Cloud OCR adapters. Each returns top-to-bottom OcrLine objects.'''
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from PIL import Image

from .capture import png_bytes
from .textnorm import clean_line


class OcrError(RuntimeError):
    '''Raised when a cloud OCR request or response fails.'''
    pass


@dataclass
class OcrLine:
    '''One recognized text line, with optional confidence and (x, y, w, h) box.'''
    text: str
    confidence: float | None = None
    box: tuple[float, float, float, float] | None = None  # x, y, w, h


class BaseOcr:
    '''Interface for cloud OCR adapters: recognize(image) -> top-to-bottom OcrLine list.'''
    name = 'base'

    def recognize(self, image: Image.Image) -> list[OcrLine]:
        '''Recognize text lines in the image (implemented by each provider).'''
        raise NotImplementedError


def _default_client(timeout: float) -> httpx.Client:
    '''Create the default httpx.Client with the given request timeout.'''
    return httpx.Client(timeout=timeout)


class BaiduOcr(BaseOcr):
    '''Baidu OCR high precision, language_type=KOR.

    mode='accurate_basic' (default) is the cheaper no-position endpoint;
    mode='accurate' adds bounding boxes (older default).
    '''
    name = 'baidu'
    TOKEN_URL = 'https://aip.baidubce.com/oauth/2.0/token'
    OCR_URL = 'https://aip.baidubce.com/rest/2.0/ocr/v1/accurate'
    OCR_URL_BASIC = 'https://aip.baidubce.com/rest/2.0/ocr/v1/accurate_basic'

    def __init__(self, api_key: str, secret_key: str, language_type: str = 'KOR',
                 timeout: float = 15.0, endpoint: str | None = None,
                 token_url: str | None = None, client: httpx.Client | None = None,
                 mode: str = 'accurate_basic'):
        '''Configure credentials, language, endpoint/mode, and an optional test client.'''
        self.api_key = api_key
        self.secret_key = secret_key
        self.language_type = language_type
        if mode not in ('accurate_basic', 'accurate'):
            raise ValueError(f'未知 baidu_mode: {mode!r} (accurate_basic | accurate)')
        self.mode = mode
        self.endpoint = endpoint or (self.OCR_URL if mode == 'accurate' else self.OCR_URL_BASIC)
        self.token_url = token_url or self.TOKEN_URL
        self._client = client or _default_client(timeout)
        self._token: str | None = None
        self._token_exp = 0.0

    def _get_token(self) -> str:
        '''Return a cached OAuth access token for Baidu OCR, fetching it when needed.'''
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        resp = self._client.post(self.token_url, params={
            'grant_type': 'client_credentials',
            'client_id': self.api_key,
            'client_secret': self.secret_key,
        })
        if resp.status_code >= 400:
            raise OcrError(f'Baidu token HTTP {resp.status_code}: {resp.text[:300]}')
        data = resp.json()
        token = data.get('access_token')
        if not token:
            raise OcrError(f'Baidu token error: {str(data)[:300]}')
        self._token = token
        self._token_exp = time.time() + float(data.get('expires_in') or 2592000)
        return token

    def recognize(self, image: Image.Image) -> list[OcrLine]:
        '''Recognize lines with Baidu OCR; returns OcrLine objects in reading order.'''
        token = self._get_token()
        encoded = base64.b64encode(png_bytes(image)).decode('ascii')
        resp = self._client.post(self.endpoint, params={'access_token': token},
                                 data={'image': encoded, 'language_type': self.language_type,
                                       'detect_direction': 'false'})
        if resp.status_code >= 400:
            raise OcrError(f'Baidu OCR HTTP {resp.status_code}: {resp.text[:300]}')
        data = resp.json()
        if data.get('error_code'):
            raise OcrError(f"Baidu OCR error {data.get('error_code')}: {data.get('error_msg', '')}")
        out: list[OcrLine] = []
        for item in data.get('words_result') or []:
            text = clean_line(item.get('words', ''))
            if not text:
                continue
            loc = item.get('location') or {}
            box = (float(loc.get('left', 0)), float(loc.get('top', 0)),
                   float(loc.get('width', 0)), float(loc.get('height', 0))) if loc else None
            out.append(OcrLine(text=text, box=box))
        out.sort(key=lambda l: (l.box[1] if l.box else 0.0, l.box[0] if l.box else 0.0))
        return out


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    '''HMAC-SHA256 digest helper used by Tencent Cloud TC3 signing.'''
    return hmac.new(key, msg.encode('utf-8'), hashlib.sha256).digest()


def tencent_headers(secret_id: str, secret_key: str, payload: str, action: str,
                    timestamp: int | None = None, region: str = 'ap-guangzhou',
                    host: str = 'ocr.tencentcloudapi.com', version: str = '2018-11-19') -> dict[str, str]:
    '''TC3-HMAC-SHA256 headers for a Tencent Cloud POST request.'''
    ts = int(time.time()) if timestamp is None else int(timestamp)
    date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%d')
    service = 'ocr'
    content_type = 'application/json; charset=utf-8'
    canonical_headers = (f'content-type:{content_type}\nhost:{host}\n'

                         f'x-tc-action:{action.lower()}\n')
    signed_headers = 'content-type;host;x-tc-action'
    hashed_payload = hashlib.sha256(payload.encode('utf-8')).hexdigest()
    canonical_request = (f'POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}')
    credential_scope = f'{date}/{service}/tc3_request'
    string_to_sign = (f'TC3-HMAC-SHA256\n{ts}\n{credential_scope}\n'

                      f'{hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()}')
    secret_date = _hmac_sha256(('TC3' + secret_key).encode('utf-8'), date)
    secret_service = _hmac_sha256(secret_date, service)
    secret_signing = _hmac_sha256(secret_service, 'tc3_request')
    signature = hmac.new(secret_signing, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()
    authorization = (f'TC3-HMAC-SHA256 Credential={secret_id}/{credential_scope}, '

                     f'SignedHeaders={signed_headers}, Signature={signature}')
    return {
        'Authorization': authorization,
        'Content-Type': content_type,
        'Host': host,
        'X-TC-Action': action,
        'X-TC-Timestamp': str(ts),
        'X-TC-Version': version,
        'X-TC-Region': region,
    }


class TencentOcr(BaseOcr):
    '''Tencent GeneralAccurateOCR with ConfigID=MulOCR (multilingual incl. Korean).'''
    name = 'tencent'
    HOST = 'ocr.tencentcloudapi.com'
    ENDPOINT = 'https://ocr.tencentcloudapi.com/'

    def __init__(self, secret_id: str, secret_key: str, region: str = 'ap-guangzhou',
                 timeout: float = 15.0, endpoint: str | None = None,
                 client: httpx.Client | None = None, config_id: str = 'MulOCR',
                 action: str = 'GeneralAccurateOCR'):
        '''Configure TC3 credentials, region, OCR action and config ID (MulOCR).'''
        self.secret_id = secret_id
        self.secret_key = secret_key
        self.region = region
        self.endpoint = endpoint or self.ENDPOINT
        self.host = urlparse(self.endpoint).hostname or self.HOST
        self.config_id = config_id
        self.action = action
        self._client = client or _default_client(timeout)

    def recognize(self, image: Image.Image) -> list[OcrLine]:
        '''Recognize lines with Tencent GeneralAccurateOCR; returns reading-order lines.'''
        encoded = base64.b64encode(png_bytes(image)).decode('ascii')
        params: dict[str, Any] = {'ImageBase64': encoded}
        if self.config_id:
            params['ConfigID'] = self.config_id
        payload = json.dumps(params, ensure_ascii=False, separators=(',', ':'))
        headers = tencent_headers(self.secret_id, self.secret_key, payload, self.action,
                                  region=self.region, host=self.host)
        resp = self._client.post(self.endpoint, content=payload.encode('utf-8'), headers=headers)
        if resp.status_code >= 400:
            raise OcrError(f'Tencent OCR HTTP {resp.status_code}: {resp.text[:300]}')
        body = resp.json()
        data = body.get('Response', body)
        if data.get('Error'):
            err = data['Error']
            raise OcrError(f"Tencent OCR error {err.get('Code')}: {err.get('Message', '')}")
        out: list[OcrLine] = []
        for item in data.get('TextDetections') or []:
            text = clean_line(item.get('DetectedText', ''))
            if not text:
                continue
            poly = item.get('ItemPolygon') or {}
            box = None
            if poly:
                box = (float(poly.get('X', 0)), float(poly.get('Y', 0)),
                       float(poly.get('Width', 0)), float(poly.get('Height', 0)))
            conf = item.get('Confidence')
            out.append(OcrLine(text=text, confidence=float(conf) if conf is not None else None, box=box))
        out.sort(key=lambda l: (l.box[1] if l.box else 0.0, l.box[0] if l.box else 0.0))
        return out


class GoogleVisionOcr(BaseOcr):
    '''Google Cloud Vision TEXT_DETECTION with Korean language hint.'''
    name = 'google'
    ENDPOINT = 'https://vision.googleapis.com/v1/images:annotate'

    def __init__(self, api_key: str, timeout: float = 15.0,
                 endpoint: str | None = None, client: httpx.Client | None = None):
        '''Configure the Vision API key, endpoint override, and an optional test client.'''
        self.api_key = api_key
        self.endpoint = endpoint or self.ENDPOINT
        self._client = client or _default_client(timeout)

    def recognize(self, image: Image.Image) -> list[OcrLine]:
        '''Call Vision TEXT_DETECTION with a Korean language hint and split lines.'''
        encoded = base64.b64encode(png_bytes(image)).decode('ascii')
        body = {'requests': [{
            'image': {'content': encoded},
            'features': [{'type': 'TEXT_DETECTION', 'maxResults': 1}],
            'imageContext': {'languageHints': ['ko']},
        }]}
        resp = self._client.post(self.endpoint, params={'key': self.api_key}, json=body)
        if resp.status_code >= 400:
            raise OcrError(f'Google Vision HTTP {resp.status_code}: {resp.text[:300]}')
        data = resp.json()
        results = data.get('responses') or []
        if not results:
            raise OcrError(f'Google Vision empty response: {str(data)[:300]}')
        result = results[0]
        if result.get('error'):
            raise OcrError(f"Google Vision error: {result['error'].get('message', '')}")
        full = (result.get('fullTextAnnotation') or {}).get('text', '')
        if not full:
            anns = result.get('textAnnotations') or []
            full = anns[0].get('description', '') if anns else ''
        out: list[OcrLine] = []
        for line in full.splitlines():
            text = clean_line(line)
            if text:
                out.append(OcrLine(text=text))
        return out


def build_ocr(cfg: dict) -> BaseOcr:
    '''Create the configured cloud OCR adapter. Raises ConfigError-like ValueError.'''
    c = cfg.get('cloud_ocr') or {}
    provider = str(c.get('provider', 'baidu')).lower()
    timeout = float(c.get('timeout_s', 15))
    endpoint = c.get('endpoint') or None
    if provider == 'baidu':
        if not c.get('api_key') or not c.get('secret_key'):
            raise ValueError('Baidu OCR 需要 cloud_ocr.api_key 与 secret_key')
        return BaiduOcr(api_key=c['api_key'], secret_key=c['secret_key'],
                        language_type=c.get('language_type', 'KOR'),
                        timeout=timeout, endpoint=endpoint,
                        mode=c.get('baidu_mode', 'accurate_basic'))
    if provider == 'tencent':
        if not c.get('api_key') or not c.get('secret_key'):
            raise ValueError('Tencent OCR 需要 cloud_ocr.api_key (SecretId) 与 secret_key (SecretKey)')
        return TencentOcr(secret_id=c['api_key'], secret_key=c['secret_key'],
                          region=c.get('region', 'ap-guangzhou'),
                          timeout=timeout, endpoint=endpoint)
    if provider == 'google':
        if not c.get('api_key'):
            raise ValueError('Google Vision OCR 需要 cloud_ocr.api_key')
        return GoogleVisionOcr(api_key=c['api_key'], timeout=timeout, endpoint=endpoint)
    raise ValueError(f'未知 cloud_ocr.provider: {provider!r} (可选 baidu/tencent/google)')

