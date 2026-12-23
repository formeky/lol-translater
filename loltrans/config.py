'''Configuration defaults, loading and helpers.'''
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

DEFAULT_CONFIG: dict[str, Any] = {
    'mode': 'cloud_ocr_llm',  # or 'vlm_direct'
    'region': None,           # [x1, y1, x2, y2] screen pixels; use `python run.py pick`
    'capture': {
        'poll_ms': 250,
        'band_height': 44,
        'bright_threshold': 170,
        'stable_frames': 2,
        'min_text_pixels': 30,
        'min_changed_pixels': 250,
        'settle_ms': 90,
        'fallback_ocr_ms': 0,
    },
    'cloud_ocr': {
        'provider': 'baidu',  # baidu | tencent | google
        'api_key': 'env:BAIDU_OCR_API_KEY',
        'secret_key': 'env:BAIDU_OCR_SECRET_KEY',
        'region': 'ap-guangzhou',
        'language_type': 'KOR',
        'baidu_mode': 'accurate_basic',  # accurate_basic (cheaper) | accurate (with boxes)
        'endpoint': '',
        'timeout_s': 15,
    },
    'llm': {
        'base_url': 'https://api.deepseek.com/v1',
        'api_key': 'env:DEEPSEEK_API_KEY',
        'model': 'deepseek-flash',
        'temperature': 0.2,
        'max_tokens': 800,
        'timeout_s': 45,
        'context_lines': 20,
        'max_batch': 12,
        'json_mode': True,
    },
    'vlm': {
        'base_url': 'https://api.deepseek.com/v1',
        'api_key': 'env:DEEPSEEK_API_KEY',
        'model': 'deepseek-flash',
        'temperature': 0.1,
        'max_tokens': 800,
        'timeout_s': 60,
        'context_lines': 8,
        'json_mode': True,
    },
    'overlay': {
        'enabled': True,
        'x': None,
        'y': None,
        'width': 520,
        'height': 300,
        'background_opacity': 0.55,
        'text_opacity': 1.0,
        'max_lines': 6,
        'font_size': 16,
        'click_through': True,
    },
    'hotkeys': {
        'toggle_overlay': 'ctrl+alt+h',
        'reset_session': 'ctrl+alt+n',
        'move_overlay': 'ctrl+alt+g',
        'quit': 'ctrl+alt+q',
    },
    'session': {'idle_reset_minutes': 20},
}

MODES = ('cloud_ocr_llm', 'vlm_direct')


class ConfigError(ValueError):
    '''Raised when config JSON or a config value is invalid.'''
    pass


def deep_merge(base: dict, extra: dict) -> dict:
    '''Merge extra into base (nested dicts), returning base.'''
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = copy.deepcopy(value)
    return base


def _resolve_env(value: Any) -> Any:
    '''Recursively replace env:VAR strings with environment values (missing -> empty).'''
    import os
    if isinstance(value, str) and value.startswith('env:'):
        return os.environ.get(value[4:], '')
    if isinstance(value, dict):
        return {k: _resolve_env(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_env(v) for v in value]
    return value


def load_config(path: str | Path) -> dict:
    '''Load JSON config merged over defaults, and resolve env:VAR references.'''
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    p = Path(path)
    if p.exists():
        try:
            user = json.loads(p.read_text(encoding='utf-8-sig'))
        except json.JSONDecodeError as exc:
            raise ConfigError(f'config JSON 解析失败: {exc}') from exc
        if not isinstance(user, dict):
            raise ConfigError('config 顶层必须是 JSON 对象')
        deep_merge(cfg, user)
    return _resolve_env(cfg)


def validate_config(cfg: dict) -> None:
    '''Validate the basic shape of mode, region and capture settings; raise ConfigError.'''
    if cfg.get('mode') not in MODES:
        raise ConfigError(f"mode 必须是 {MODES} 之一，当前为 {cfg.get('mode')!r}")
    region = cfg.get('region')
    if region is not None:
        if (not isinstance(region, (list, tuple)) or len(region) != 4 or
                not all(isinstance(v, (int, float)) for v in region)):
            raise ConfigError('region 必须是 [x1, y1, x2, y2] 四个数字')
        if region[2] <= region[0] or region[3] <= region[1]:
            raise ConfigError('region 需要 x2>x1 且 y2>y1')
    if int(cfg.get('capture', {}).get('stable_frames', 2)) < 1:
        raise ConfigError('capture.stable_frames 至少为 1')


def _blank(value) -> bool:
    '''Empty or still-unresolved env:VAR reference counts as missing.'''
    return (not value) or (isinstance(value, str) and value.startswith('env:'))


def missing_requirements(cfg: dict) -> list[str]:
    '''Return human-readable list of missing keys/settings for the active mode.'''
    problems: list[str] = []
    if _blank(cfg.get('region')):
        problems.append('region 未设置：先跑 python run.py pick 框选聊天框')
    mode = cfg.get('mode')
    if mode == 'cloud_ocr_llm':
        ocr = cfg.get('cloud_ocr', {})
        provider = str(ocr.get('provider', 'baidu')).lower()
        if provider in ('baidu', 'tencent'):
            if _blank(ocr.get('api_key')): problems.append(f'缺少 cloud_ocr.api_key（{provider} 的 AK/SecretId）')
            if _blank(ocr.get('secret_key')): problems.append(f'缺少 cloud_ocr.secret_key（{provider} 的 SK/SecretKey）')
        elif provider == 'google':
            if _blank(ocr.get('api_key')): problems.append('缺少 cloud_ocr.api_key（Google Vision API key）')
        else:
            problems.append(f'未知 cloud_ocr.provider: {provider}')
        llm = cfg.get('llm', {})
        if _blank(llm.get('api_key')): problems.append('缺少 llm.api_key（环境变量 DEEPSEEK_API_KEY 或 config）')
        if _blank(llm.get('base_url')): problems.append('缺少 llm.base_url')
        if _blank(llm.get('model')): problems.append('缺少 llm.model')
    elif mode == 'vlm_direct':
        vlm = cfg.get('vlm', {})
        if _blank(vlm.get('api_key')): problems.append('缺少 vlm.api_key（环境变量 DEEPSEEK_API_KEY 或 config）')
        if _blank(vlm.get('base_url')): problems.append('缺少 vlm.base_url')
        if _blank(vlm.get('model')): problems.append('缺少 vlm.model')
    return problems


def update_config_file(path: str | Path, updates: dict) -> None:
    '''Write partial updates without resolving env: references.'''
    p = Path(path)
    raw: dict = {}
    if p.exists():
        raw = json.loads(p.read_text(encoding='utf-8-sig'))
    deep_merge(raw, updates)
    p.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def copy_default_config(path: str | Path) -> None:
    '''Write the current DEFAULT_CONFIG as pretty JSON to the path.'''
    Path(path).write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
