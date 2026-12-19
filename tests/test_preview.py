'''Tests for the sample frames used by preview-overlay.'''
import unittest

from loltrans.preview import sample_frames


class PreviewTests(unittest.TestCase):
    def test_sample_frames_exercise_done_pending_and_note_styles(self):
        frames = sample_frames()
        self.assertGreaterEqual(len(frames), 3)
        statuses = {e['status'] for f in frames for e in f}
        self.assertEqual(statuses, {'done', 'pending'})
        self.assertTrue(any(e.get('note') for f in frames for e in f))
        for frame in frames:
            for e in frame:
                for key in ('raw', 'translation', 'status', 'note'):
                    self.assertIn(key, e)

