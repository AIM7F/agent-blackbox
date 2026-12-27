"""No child processes or credentials. Validate diagnostic framing with in-memory queues."""
import io
import json
from pathlib import Path
import queue
import sys
import unittest
from unittest.mock import Mock

if __package__:
    from .client import Client
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from client import Client


class TimeoutTests(unittest.TestCase):
    def setUp(self):
        self.client = c = Client.__new__(Client)
        c.number = c.stderr_lines = c.violations = 0
        c.outstanding = c.timeout_diagnostic = None
        c.forced_cleanup = False
        c.child = Mock(stdin=io.BytesIO())
        c.child.poll.return_value = None
        c.child.wait.return_value = 0
        c.out = queue.Queue()
        c.readers = [Mock()]
        c.readers[0].is_alive.return_value = True

    def expire(self):
        with self.assertRaises(TimeoutError):
            self.client.call("history", response_timeout=0, project="sensitive fixture")
        self.assertTrue(self.client.timeout_diagnostic["child_running"])
        self.assertTrue(self.client.timeout_diagnostic["reader_alive"])
        self.assertNotIn("sensitive", json.dumps(self.client.timeout_diagnostic))
        self.assertEqual(self.client.outstanding, 1)

    def reply(self, number):
        self.client.out.put(json.dumps({"id": number, "result": {}}).encode())

    def test_late_frame_is_consumed_only_during_shutdown(self):
        self.expire()
        self.reply(1)
        self.reply(2)
        self.client.call("shutdown")
        self.assertTrue(self.client.timeout_diagnostic["late_reply_during_shutdown"])
        self.assertIsNone(self.client.outstanding)
        self.assertEqual(self.client.number, 2)

    def test_no_retry_for_a_timed_out_write_or_read(self):
        self.expire()
        with self.assertRaisesRegex(AssertionError, "earlier reply"):
            self.client.call("protect")
        self.assertEqual(self.client.number, 1)

    def test_shutdown_cannot_skip_an_outstanding_frame(self):
        self.expire()
        self.reply(2)
        with self.assertRaisesRegex(AssertionError, "wrong request ID"):
            self.client.call("shutdown")

    def test_duplicate_late_frame_is_rejected(self):
        self.expire()
        self.reply(1)
        self.reply(1)
        with self.assertRaisesRegex(AssertionError, "wrong request ID"):
            self.client.call("shutdown")

    def test_boolean_is_not_a_request_id(self):
        self.reply(True)
        with self.assertRaisesRegex(AssertionError, "invalid reply ID"):
            self.client.call("history")

    def test_ordinary_shutdown_is_not_recorded_as_forced_cleanup(self):
        self.expire()
        self.reply(1)
        self.reply(2)
        self.client.child.poll.side_effect = [None, 0]
        self.client.close()
        self.assertFalse(self.client.forced_cleanup)
        self.client.child.kill.assert_not_called()

    def test_failed_shutdown_reports_cleanup_separately(self):
        self.expire()
        self.reply(99)
        with self.assertRaisesRegex(AssertionError, "wrong request ID"):
            self.client.close()
        self.assertTrue(self.client.forced_cleanup)
        self.client.child.kill.assert_called_once_with()

    def test_child_already_stopped_is_not_marked_as_forced_cleanup(self):
        self.expire()
        self.client.child.poll.return_value = 1
        with self.assertRaisesRegex(AssertionError, "exited unexpectedly"):
            self.client.close()
        self.client.child.kill.assert_not_called()
        self.assertFalse(self.client.forced_cleanup)


if __name__ == "__main__":
    unittest.main()
