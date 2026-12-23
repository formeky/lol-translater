'''Tests for config loading/validation/env resolution and hotkey parsing.'''
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from loltrans.config import (DEFAULT_CONFIG, ConfigError, load_config, missing_requirements,
                             update_config_file, validate_config)
from loltrans.hotkeys import MOD_ALT, MOD_CONTROL, parse_hotkey


class ConfigTests(unittest.TestCase):
    def test_defaults_and_env_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'cfg.json'
            p.write_text(json.dumps({'mode': 'vlm_direct', 'vlm': {'model': 'my-vlm'}}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'env-key'}, clear=False):
                cfg = load_config(p)
            self.assertEqual(cfg['mode'], 'vlm_direct')
            self.assertEqual(cfg['vlm']['model'], 'my-vlm')
            self.assertEqual(cfg['vlm']['api_key'], 'env-key')
            self.assertEqual(cfg['llm']['model'], DEFAULT_CONFIG['llm']['model'])

    def test_default_hotkeys_include_move_overlay(self):
        self.assertEqual(DEFAULT_CONFIG['hotkeys']['move_overlay'], 'ctrl+alt+g')
        self.assertEqual(parse_hotkey(DEFAULT_CONFIG['hotkeys']['move_overlay']),
                         (MOD_CONTROL | MOD_ALT, ord('G')))

    def test_missing_requirements_mentions_region_and_keys(self):
        probs = missing_requirements(DEFAULT_CONFIG)
        joined = ' '.join(probs)
        self.assertIn('region', joined)
        self.assertIn('cloud_ocr.api_key', joined)
        self.assertIn('llm.api_key', joined)

    def test_validate_rejects_bad_mode_and_region(self):
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        cfg['mode'] = 'nope'
        with self.assertRaises(ConfigError):
            validate_config(cfg)
        cfg['mode'] = 'cloud_ocr_llm'
        cfg['region'] = [10, 10, 5, 20]
        with self.assertRaises(ConfigError):
            validate_config(cfg)
        cfg['region'] = [10, 10, 500, 200]
        validate_config(cfg)

    def test_update_config_file_preserves_env_refs(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / 'cfg.json'
            p.write_text(json.dumps({'region': None, 'llm': {'api_key': 'env:DEEPSEEK_API_KEY'}}), encoding='utf-8')
            update_config_file(p, {'region': [1, 2, 300, 200]})
            raw = json.loads(p.read_text(encoding='utf-8'))
            self.assertEqual(raw['region'], [1, 2, 300, 200])
            self.assertEqual(raw['llm']['api_key'], 'env:DEEPSEEK_API_KEY')


class HotkeyTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey('ctrl+alt+q'), (MOD_CONTROL | MOD_ALT, ord('Q')))
        self.assertEqual(parse_hotkey('Ctrl + Shift + F9')[1], 0x78)
        self.assertEqual(parse_hotkey('ctrl+alt+h')[1], ord('H'))
        with self.assertRaises(ValueError):
            parse_hotkey('ctrl+alt+notakey')
        with self.assertRaises(ValueError):
            parse_hotkey('ctrl')

