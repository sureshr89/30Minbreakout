import unittest
from collections import deque
from threading import Lock

from live_volume_pressure import LivePressureFeed


class LivePressureFeedTests(unittest.TestCase):
    def make_feed(self):
        feed = LivePressureFeed.__new__(LivePressureFeed)
        feed.security_id = "123"
        feed.client_id = "test"
        feed.access_token = "test"
        feed.lock = Lock()
        feed.events = deque(maxlen=5000)
        feed.status = "test"
        feed.last_ltp = None
        feed.last_cumulative_volume = None
        feed.direction = 0
        feed.session_date = None
        feed.last_update = None
        feed.feed = None
        return feed

    def packet(self, ltp, volume):
        return {"type": "Full Data", "LTP": str(ltp), "volume": volume}

    def test_volume_increments_classified_once_by_tick_rule(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))  # baseline only
        feed._on_message(None, self.packet(101, 1050))  # uptick: +50 buy
        feed._on_message(None, self.packet(101, 1080))  # unchanged: +30 carries buy
        feed._on_message(None, self.packet(100, 1100))  # downtick: +20 sell
        self.assertEqual([e["volume"] for e in feed.events], [50, 30, 20])
        self.assertEqual([e["direction"] for e in feed.events], [1, 1, -1])
        self.assertEqual(sum(e["volume"] for e in feed.events), 100)

    def test_duplicate_cumulative_volume_is_not_counted_twice(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1050))
        feed._on_message(None, self.packet(102, 1050))
        self.assertEqual(sum(e["volume"] for e in feed.events), 50)

    def test_cumulative_volume_reset_does_not_create_negative_delta(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1050))
        feed._on_message(None, self.packet(100, 5))
        self.assertEqual(sum(e["volume"] for e in feed.events), 50)
        self.assertEqual(feed.direction, 0)


if __name__ == "__main__":
    unittest.main()
