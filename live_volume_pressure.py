"""Live 3-minute NIFTY futures pressure estimate from Dhan WebSocket Full packets.

Dhan provides LTP, LTQ and cumulative traded volume, but no exchange aggressor-side
flag. New cumulative-volume increments are therefore classified with a tick-rule
proxy and explicitly remain estimates.
"""
from collections import deque
from datetime import datetime, timedelta
from threading import Lock, Thread
from zoneinfo import ZoneInfo
import time

IST = ZoneInfo("Asia/Kolkata")


class LivePressureFeed:
    def __init__(self, security_id, client_id, access_token):
        self.security_id = str(security_id)
        self.client_id = client_id
        self.access_token = access_token
        self.lock = Lock()
        self.events = deque(maxlen=5000)
        self.status = "Starting Dhan WebSocket..."
        self.last_ltp = None
        self.last_cumulative_volume = None
        self.direction = 0
        self.session_date = None
        self.last_update = None
        self.feed = None
        self.thread = Thread(target=self._run, name=f"dhan-pressure-{self.security_id}", daemon=True)
        self.thread.start()

    def _on_message(self, _feed, message):
        if isinstance(message, list):
            for item in message:
                self._on_message(_feed, item)
            return
        if not isinstance(message, dict) or message.get("type") != "Full Data":
            return
        try:
            ltp = float(message["LTP"])
            cumulative = int(message["volume"])
            if ltp <= 0 or cumulative < 0:
                return
        except (KeyError, TypeError, ValueError):
            return

        now = datetime.now(IST)
        with self.lock:
            if self.session_date != now.date():
                self.events.clear()
                self.last_ltp = None
                self.last_cumulative_volume = None
                self.direction = 0
                self.session_date = now.date()

            if self.last_cumulative_volume is None or cumulative < self.last_cumulative_volume:
                # Initial snapshot/session reset: do not attribute pre-subscription volume.
                increment = 0
                self.direction = 0
            else:
                increment = cumulative - self.last_cumulative_volume
                if ltp > (self.last_ltp or ltp):
                    self.direction = 1
                elif ltp < (self.last_ltp or ltp):
                    self.direction = -1

            if increment > 0:
                self.events.append({
                    "time": now,
                    "volume": increment,
                    "direction": self.direction,
                })
            self.last_ltp = ltp
            self.last_cumulative_volume = cumulative
            self.last_update = now
            self.status = "Connected · receiving live Full packets"

    def _on_connect(self, _feed):
        with self.lock:
            self.status = "Connected · subscribed to NIFTY futures"

    def _on_error(self, _feed, error):
        with self.lock:
            self.status = f"WebSocket reconnecting: {type(error).__name__}: {error}"

    def _on_close(self, _feed):
        with self.lock:
            self.status = "WebSocket disconnected; SDK will attempt reconnect"

    def _run(self):
        try:
            from dhanhq import DhanContext, MarketFeed
            context = DhanContext(self.client_id, self.access_token)
            self.feed = MarketFeed(
                context,
                [(MarketFeed.NSE_FNO, self.security_id, MarketFeed.Full)],
                "v2",
                on_connect=self._on_connect,
                on_message=self._on_message,
                on_close=self._on_close,
                on_error=self._on_error,
            )
            self.feed.run()
        except Exception as exc:
            with self.lock:
                self.status = f"WebSocket failed: {type(exc).__name__}: {exc}"

    def snapshot(self):
        now = datetime.now(IST)
        window_start = now.replace(minute=(now.minute // 3) * 3, second=0, microsecond=0)
        window_end = window_start + timedelta(minutes=3)
        with self.lock:
            if self.last_update is None:
                return None
            if (now - self.last_update).total_seconds() > 15:
                self.status = "No live packet received in the last 15 seconds"
                return None
            events = [e for e in self.events if window_start <= e["time"] < window_end]
            buy = sum(e["volume"] for e in events if e["direction"] > 0)
            sell = sum(e["volume"] for e in events if e["direction"] < 0)
            neutral = sum(e["volume"] for e in events if e["direction"] == 0)
            total = buy + sell + neutral
            classified = buy + sell
            return {
                "start": window_start,
                "end": window_end,
                "buy_volume": buy,
                "sell_volume": sell,
                "neutral_volume": neutral,
                "total_volume": total,
                "classified_volume": classified,
                "delta": buy - sell,
                "buy_pct": buy / classified * 100.0 if classified else 0.0,
                "sell_pct": sell / classified * 100.0 if classified else 0.0,
                "last_update": self.last_update,
            }


_FEEDS = {}
_FEEDS_LOCK = Lock()


def get_live_pressure_feed(security_id, client_id, access_token):
    """Return one shared background feed per account/contract in this app process."""
    key = (str(client_id), str(security_id))
    with _FEEDS_LOCK:
        feed = _FEEDS.get(key)
        if feed is None or not feed.thread.is_alive():
            feed = LivePressureFeed(security_id, client_id, access_token)
            _FEEDS[key] = feed
        return feed
