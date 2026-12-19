'''Tests for chat text normalization/merging and Session dedupe lifecycle.'''
import time
import unittest

from loltrans.session import Session, VisionItem
from loltrans.textnorm import (canonical_match, clean_line, dedupe_key, has_hangul,
                               is_empty_chat_message, is_similar, looks_like_chat_start,
                               looks_like_system_message, looks_like_han_noise, merge_ocr_lines,
                               parse_chat_line)


class TextnormTests(unittest.TestCase):
    def test_hangul(self):
        self.assertTrue(has_hangul('ㅋㅋ'))
        self.assertTrue(has_hangul('안녕하세요'))
        self.assertTrue(has_hangul('[Team] A (Lux): 미드 미아'))
        self.assertFalse(has_hangul('hello 123'))
        self.assertFalse(has_hangul(''))

    def test_canonical_collapses_jamo_runs(self):
        self.assertEqual(canonical_match('ㅋㅋㅋ ㅋ'), canonical_match('ㅋㅋ'))
        self.assertEqual(canonical_match('ㅠㅠㅠ'), canonical_match('ㅠㅠ'))
        self.assertEqual(canonical_match('미드 미아'), canonical_match('미드미아'))
        self.assertNotEqual(canonical_match('ㅋㅋ'), canonical_match('ㅎㅎ'))

    def test_parse_chat_line(self):
        p = parse_chat_line('[Team] Jack (Lux): 미드 미아')
        self.assertEqual((p.channel, p.speaker, p.text), ('Team', 'Jack (Lux)', '미드 미아'))
        p = parse_chat_line('[전체] 상대 (가렌)：안녕')
        self.assertEqual((p.channel, p.speaker, p.text), ('전체', '상대 (가렌)', '안녕'))
        p = parse_chat_line('pls ff')
        self.assertEqual((p.channel, p.speaker, p.text), ('', '', 'pls ff'))

    def test_dedupe_key_ignores_channel_and_space(self):
        self.assertEqual(dedupe_key('[Team] A (Lux): 미드 미아'), dedupe_key('[All] A (Lux): 미드미아'))

    def test_ocr_timestamp_prefix_and_han_noise(self):
        p = parse_chat_line('11:10[]truway(누)：미드미아')
        self.assertEqual(p.text, '미드미아')
        self.assertEqual(p.speaker, 'truway(누)')
        self.assertTrue(looks_like_chat_start('11:10[]truway(누)：미드미아'))
        self.assertTrue(looks_like_han_noise('04:46[]truway(누)：行行行行'))
        self.assertFalse(looks_like_han_noise('15:30 [隊伍] truway (阿卡莉): 미드 미아'))
        merged = merge_ocr_lines(['04:36 truway(누)：以瑞午日五二五日ui我',
                                  '11:10[]truway(누)：미드미아'])
        self.assertEqual(merged, ['11:10[]truway(누)：미드미아'])

    def test_header_only_ocr_line_is_detected(self):
        self.assertTrue(is_empty_chat_message('20:20[]truway(누)：'))
        self.assertTrue(is_empty_chat_message('00:20 [隊伍] truway (阿卡莉):'))
        self.assertFalse(is_empty_chat_message('20:20[]truway(누)：미드미아'))

    def test_chat_start_system_detection_and_pure_merge(self):
        self.assertTrue(looks_like_chat_start('[Team] Jack (Lux): 미드 미아'))
        self.assertTrue(looks_like_chat_start('Jack(Lux): hi'))
        self.assertFalse(looks_like_chat_start('정글 와드 좀'))
        self.assertTrue(looks_like_system_message('아군이 첫 번째 킬을 달성했습니다!'))
        self.assertFalse(looks_like_system_message('[Team] A (Lux): 미드 미아'))
        merged = merge_ocr_lines(['[Team] Jack (Lux): 미드 미아', '정글 와드 좀', '바론 가자',
                                  '[Team] 민수 (리 신): ㅋㅋ'])
        self.assertEqual(merged, ['[Team] Jack (Lux): 미드 미아 정글 와드 좀 바론 가자',
                                  '[Team] 민수 (리 신): ㅋㅋ'])
        self.assertEqual(len(merge_ocr_lines(['[Team] Jack (Lux): 미드 미아',
                                              '아군이 첫 번째 킬을 달성했습니다!', '다음 줄'])), 3)

    def test_fuzzy_similarity(self):
        self.assertTrue(is_similar('점멸빠졋', '점멸빠짐'))
        self.assertFalse(is_similar('점멸빠짐', '완전다른문장'))
        self.assertFalse(is_similar('ㅋㅋ', 'ㅎㅎ'))


class SessionTests(unittest.TestCase):
    def test_ingest_dedupes_exact_and_fuzzy_variants(self):
        s = Session()
        a = s.ingest_ocr_lines(['[Team] A (Lux): 미드 미아', '[Team] A (Lux): ㅋㅋㅋ', 'hello 123', '   '])
        self.assertEqual([e.text for e in a], ['미드 미아', 'ㅋㅋㅋ'])
        b = s.ingest_ocr_lines(['[Team] A (Lux): 미드 미아', '[Team] A (Lux): ㅋㅋ',
                                '[Team] A (Lux): 미드미아', '[Team] B (Yasuo): ㅎㅎ'])
        self.assertEqual([e.text for e in b], ['ㅎㅎ'])
        self.assertEqual(len(s.entries), 3)

    def test_multiline_message_merges_into_one_entry_and_dedupes(self):
        s = Session()
        lines = ['[Team] Jack (Lux): 미드 미아', '정글 와드 좀', '바론 가자 점멸 없다',
                 '[Team] 민수 (리 신): ㅋㅋㅋ']
        added = s.ingest_ocr_lines(lines)
        self.assertEqual(len(added), 2)
        self.assertEqual(added[0].text, '미드 미아 정글 와드 좀 바론 가자 점멸 없다')
        self.assertEqual(added[1].text, 'ㅋㅋㅋ')
        self.assertEqual(added[0].speaker, 'Jack (Lux)')
        self.assertEqual(s.ingest_ocr_lines(lines), [])

    def test_system_like_line_is_not_glued_to_previous_chat(self):
        s = Session()
        added = s.ingest_ocr_lines(['[Team] Jack (Lux): 미드 미아',
                                    '아군이 첫 번째 킬을 달성했습니다!', '다음 줄'])
        self.assertEqual([e.text for e in added],
                         ['미드 미아', '아군이 첫 번째 킬을 달성했습니다!', '다음 줄'])

    def test_pending_context_and_apply(self):
        s = Session(context_lines=2)
        e1 = s.ingest_ocr_lines(['첫줄 미아'])[0]
        self.assertEqual(s.context_for([e1]), [])
        s.apply_translations({e1.id: '第一行 MISS'})
        self.assertEqual(e1.status, 'done')
        self.assertEqual(s.pending_entries(), [])
        e2 = s.ingest_ocr_lines(['둘째줄 점멸'])[0]
        pending = s.pending_entries()
        self.assertEqual([e.id for e in pending], [e2.id])
        self.assertEqual(s.context_for(pending), ['첫줄 미아 → 第一行 MISS'])

    def test_header_only_line_is_not_ingested_and_empty_translation_becomes_skipped(self):
        s = Session()
        self.assertEqual(s.ingest_ocr_lines(['20:20[]truway(누)：']), [])
        e = s.ingest_ocr_lines(['[Team] A (Lux): 미드 미아'])[0]
        s.apply_translations({e.id: ''}, {e.id: 'ocr? 仅有时间与玩家名，无聊天内容'})
        self.assertEqual(e.status, 'skipped')
        self.assertEqual(e.note, 'ocr? 仅有时间与玩家名，无聊天内容')
        self.assertEqual(s.pending_entries(), [])
        self.assertEqual(s.context_for([]), [])

    def test_record_failure_gives_up_after_three_attempts(self):
        s = Session()
        e = s.ingest_ocr_lines(['미드 미아'])[0]
        for _ in range(2):
            s.record_failure([e.id])
            self.assertEqual(len(s.pending_entries()), 1)
        s.record_failure([e.id])
        self.assertEqual(s.pending_entries(), [])
        self.assertEqual(e.status, 'failed')

    def test_reset_and_idle(self):
        s = Session()
        s.ingest_ocr_lines(['미드 미아'])
        s.last_activity = time.time() - 120
        self.assertTrue(s.maybe_reset_idle(1))
        self.assertEqual(s.total(), 0)
        self.assertFalse(s.maybe_reset_idle(1))

    def test_vision_ingest_keeps_done_translations_and_dedupes(self):
        s = Session()
        items = [
            VisionItem(text='미드 미아', translation='中 MISS', speaker='A (Lux)', channel='Team'),
            VisionItem(text='hello', translation='你好'),
            VisionItem(text='ㅋㅋ', translation='哈哈'),
        ]
        added = s.ingest_vision_lines(items)
        self.assertEqual([e.text for e in added], ['미드 미아', 'ㅋㅋ'])
        self.assertEqual(added[0].raw, '[Team] A (Lux): 미드 미아')
        self.assertEqual(added[0].status, 'done')
        again = s.ingest_vision_lines([VisionItem(text='미드미아', translation='其他译法')])
        self.assertEqual(again, [])
        self.assertEqual(s.entries[0].translation, '中 MISS')

