'''Tests for the chat dataset schema and the random-interval replay script.'''
import contextlib
import io
import json
import random
import unittest
from pathlib import Path
from unittest import mock

from loltrans.textnorm import has_hangul
from tools import simulate_chat as sim

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / 'testdata' / 'lol_match_chat.json'


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.msgs = sim.load_dataset(DATASET)

    def test_schema_unique_ids_and_required_coverage(self):
        self.assertGreaterEqual(len(self.msgs), 80)
        ids = [m['id'] for m in self.msgs]
        self.assertEqual(ids, list(range(1, len(ids) + 1)))
        for m in self.msgs:
            for key in ('id', 'phase', 'category', 'channel', 'lang', 'expect', 'text', 'zh'):
                self.assertIn(key, m)
            self.assertIn(m['channel'], ('team', 'all'))
            self.assertIn(m['expect'], ('translate', 'ignore'))
            self.assertTrue(m['text'].strip())
            self.assertFalse(m['text'].startswith('/'))
        texts = [m['text'] for m in self.msgs]
        self.assertEqual(len(texts), len(set(texts)))
        self.assertGreaterEqual(len({m['category'] for m in self.msgs}), 20)
        self.assertGreaterEqual(len({m['phase'] for m in self.msgs}), 4)
        self.assertGreaterEqual(sum(1 for m in self.msgs if m['channel'] == 'all'), 4)
        self.assertGreaterEqual(sum(1 for m in self.msgs if '\n' in m['text']), 2)

    def test_expect_matches_hangul_filter(self):
        for m in self.msgs:
            expected = 'translate' if has_hangul(m['text']) else 'ignore'
            self.assertEqual(m['expect'], expected, msg=f"id={m['id']} {m['text']!r}")

    def test_select_and_filters(self):
        lane = sim.select_messages(self.msgs, phase='对线期')
        self.assertTrue(lane)
        self.assertTrue(all('对线期' in m['phase'] for m in lane))
        self.assertEqual(lane[0]['id'], 14)
        last = sim.select_messages(self.msgs, start=14, limit=3)
        self.assertEqual([m['id'] for m in last], [14, 15, 16])
        zh = sim.select_messages(self.msgs, category='中文发言')
        self.assertTrue(zh and all(m['lang'] == 'zh' for m in zh))
        ignore = sim.select_messages(self.msgs, expect='ignore')
        self.assertTrue(ignore and all(m['expect'] == 'ignore' for m in ignore))

    def test_text_to_send_all_and_team_only(self):
        a = {'channel': 'all', 'text': 'ㅎㅇㅎㅇ'}
        self.assertEqual(sim.text_to_send(a), '/all ㅎㅇㅎㅇ')
        self.assertEqual(sim.text_to_send(a, team_only=True), 'ㅎㅇㅎㅇ')
        t = {'channel': 'team', 'text': '탑 미아'}
        self.assertEqual(sim.text_to_send(t), '탑 미아')
        ml = {'channel': 'team', 'text': '바론 가자\n점멸 없음'}
        self.assertEqual(sim.text_to_send(ml), '바론 가자\n점멸 없음')

    def test_delays_are_random_but_reproducible_with_seed(self):
        a = sim.make_delays(random.Random(42), 20, 2.0, 7.0)
        b = sim.make_delays(random.Random(42), 20, 2.0, 7.0)
        self.assertEqual(a, b)
        self.assertTrue(all(2.0 <= x <= 7.0 for x in a))
        self.assertGreater(len(set(round(x, 6) for x in a)), 5)

    def test_send_loop_uses_texts_and_input_open_only_for_first(self):
        calls = []
        def fake_say(text, open_chat=True):
            calls.append((text, open_chat))
        buf = io.StringIO()
        with mock.patch('loltrans.inject.say_in_game', side_effect=fake_say), \
                mock.patch.object(sim.time, 'sleep', lambda s: None), \
                contextlib.redirect_stdout(buf):
            code = sim.main(['--start', '10', '--limit', '3', '--input-open', '--start-delay', '0',
                             '--min-gap', '0.01', '--max-gap', '0.02', '--seed', '3'])
        self.assertEqual(code, 0)
        self.assertEqual(calls, [('我去帮打野开野', False), ('/all ㅎㅇㅎㅇ', True), ('/all gl hf', True)])
        self.assertIn('完成，共发送 3 条。', buf.getvalue())

    def test_dry_run_cli_does_not_send(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = sim.main(['--dry-run', '--seed', '7', '--limit', '3', '--min-gap', '1', '--max-gap', '2'])
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn('选中 3/133 条', out)
        self.assertIn('id=  1', out)
        self.assertIn('ㅎㅇ', out)
        self.assertNotIn('/all', ''.join(line for line in out.splitlines()[:2]))


if __name__ == '__main__':
    unittest.main()
