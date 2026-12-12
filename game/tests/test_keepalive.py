import unittest
from datetime import datetime, timedelta, timezone
from game.services.keepalive import keepalive_deadline


class KeepaliveTests(unittest.TestCase):
    def test_fixed_window(self):
        start = datetime(2026, 12, 13, tzinfo=timezone.utc)
        history = [{'kind': 'initiate', 'initiated_at': start.isoformat()}]
        for elapsed in (0, 1, 7):
            self.assertEqual(keepalive_deadline(history, now=start + timedelta(hours=elapsed), initiated=True, finished=False), start + timedelta(hours=8))
        self.assertIsNone(keepalive_deadline(history, now=start + timedelta(hours=8), initiated=True, finished=False))
        self.assertIsNone(keepalive_deadline(history, now=start, initiated=True, finished=True))
        self.assertIsNone(keepalive_deadline(history, now=start, initiated=False, finished=False))
        self.assertIsNone(keepalive_deadline([{'kind': 'initiate'}], now=start, initiated=True, finished=False))

    def test_invalid_or_future_timestamp(self):
        now = datetime(2026, 12, 13, tzinfo=timezone.utc)
        for timestamp in ('bad', '2026-12-13T00:00:00', (now+timedelta(hours=1)).isoformat(), None, 5):
            self.assertIsNone(keepalive_deadline([{'kind': 'initiate', 'initiated_at': timestamp}], now=now, initiated=True, finished=False))
