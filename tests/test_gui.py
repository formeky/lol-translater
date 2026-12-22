'''Tests for the Tkinter control panel's non-GUI helpers (no windows are created).'''
import logging
import queue
import unittest

from loltrans.gui import STATUS_TEXT, _QueueLogHandler


class GuiHelperTests(unittest.TestCase):
    def test_queue_handler_forwards_formatted_log_lines(self):
        q = queue.Queue()
        handler = _QueueLogHandler(q)
        handler.setFormatter(logging.Formatter('%(levelname)s:%(message)s'))
        record = logging.LogRecord('loltrans.gui', logging.WARNING, __file__, 1,
                                   'hello %s', ('world',), None)
        handler.emit(record)
        self.assertEqual(q.get_nowait(), 'WARNING:hello world')

    def test_status_labels_cover_all_ui_states(self):
        self.assertEqual(set(STATUS_TEXT), {'idle', 'starting', 'running', 'stopping'})
        self.assertIn('运行中', STATUS_TEXT['running'])
        self.assertIn('停止中', STATUS_TEXT['stopping'])


if __name__ == '__main__':
    unittest.main()

