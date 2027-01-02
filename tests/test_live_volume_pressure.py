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

    def packet(self, ltp, volume, ltq=0, bid=None, ask=None):
        depth = []
        if bid is not None and ask is not None:
            depth = [{"bid_price": str(bid), "ask_price": str(ask)}]
        return {
            "type": "Full Data", "LTP": str(ltp), "volume": volume,
            "LTQ": ltq, "depth": depth,
        }

    def test_bid_ask_classification_precedes_tick_rule(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1050, 50, bid=100, ask=101))
        feed._on_message(None, self.packet(99, 1070, 20, bid=99, ask=100))
        self.assertEqual([e["direction"] for e in feed.events], [1, -1])
        self.assertEqual([e["method"] for e in feed.events], ["bid_ask", "bid_ask"])

    def test_tick_rule_fallback_when_quote_is_not_decisive(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1050, 50, bid=100.5, ask=101.5))
        feed._on_message(None, self.packet(101, 1080, 30, bid=100.5, ask=101.5))
        feed._on_message(None, self.packet(100, 1100, 20, bid=99.5, ask=100.5))
        self.assertEqual([e["volume"] for e in feed.events], [50, 30, 20])
        self.assertEqual([e["direction"] for e in feed.events], [1, 1, -1])
        self.assertEqual(feed.events[1]["method"], "tick_rule_carry")

    def test_mismatched_cumulative_increment_and_ltq_is_unclassified(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1080, 20, bid=100, ask=101))
        self.assertEqual(feed.events[0]["volume"], 80)
        self.assertEqual(feed.events[0]["direction"], 0)
        self.assertEqual(feed.events[0]["method"], "volume_ltq_mismatch")

    def test_duplicate_cumulative_volume_is_not_counted_twice(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1050, 50, bid=100, ask=101))
        feed._on_message(None, self.packet(102, 1050, 50, bid=101, ask=102))
        self.assertEqual(sum(e["volume"] for e in feed.events), 50)

    def test_cumulative_volume_reset_does_not_create_negative_delta(self):
        feed = self.make_feed()
        feed._on_message(None, self.packet(100, 1000))
        feed._on_message(None, self.packet(101, 1050, 50, bid=100, ask=101))
        feed._on_message(None, self.packet(100, 5, 5, bid=99, ask=100))
        self.assertEqual(sum(e["volume"] for e in feed.events), 50)
        self.assertEqual(feed.direction, 0)


if __name__ == "__main__":
    unittest.main()
