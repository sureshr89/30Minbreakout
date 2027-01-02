"""Live 3-minute NIFTY futures pressure estimate from Dhan WebSocket Full packets.

Dhan does not provide an exchange-confirmed aggressor-side flag. This module
classifies a single observed trade with the quote test when the cumulative
volume increment matches LTQ; otherwise that increment is kept unclassified.
The tick rule is used only when a matching trade quantity exists but usable
best-bid/best-ask prices do not.
"""
from collections import deque
from datetime import datetime, timedelta
from threading import Lock, Thread
from zoneinfo import ZoneInfo
from pathlib import Path
from contextlib import closing
import os
import sqlite3

IST = ZoneInfo("Asia/Kolkata")
DB_PATH = Path(os.environ.get("VOLUME_DELTA_DB_PATH", "data/volume_delta_history.sqlite3"))


def _db_connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(DB_PATH), timeout=10)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS volume_delta_events (
            event_time TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            volume INTEGER NOT NULL,
            direction INTEGER NOT NULL,
            method TEXT NOT NULL
        )
    """)
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_volume_delta_time ON volume_delta_events(event_time)"
    )
    return connection


def _save_event(event):
    with closing(_db_connect()) as connection:
        with connection:
            connection.execute(
                "INSERT INTO volume_delta_events(event_time, trade_date, volume, direction, method) VALUES (?, ?, ?, ?, ?)",
                (event["time"].isoformat(), event["time"].date().isoformat(),
                 int(event["volume"]), int(event["direction"]), event["method"]),
            )


def _load_window(window_start, window_end):
    with closing(_db_connect()) as connection:
        rows = connection.execute(
            "SELECT volume, direction FROM volume_delta_events WHERE event_time >= ? AND event_time < ?",
            (window_start.isoformat(), window_end.isoformat()),
        ).fetchall()
    return rows



def get_volume_delta_history(trade_date=None, limit=100):
    """Return completed 3-minute candles for one trading date, newest first."""
    trade_date = trade_date or datetime.now(IST).date()
    with closing(_db_connect()) as connection:
        rows = connection.execute(
            "SELECT event_time, volume, direction FROM volume_delta_events "
            "WHERE trade_date = ? ORDER BY event_time ASC",
            (trade_date.isoformat(),),
        ).fetchall()

    candles = {}
    for event_time, volume, direction in rows:
        timestamp = datetime.fromisoformat(event_time).astimezone(IST)
        start = timestamp.replace(
            minute=(timestamp.minute // 3) * 3, second=0, microsecond=0
        )
        candle = candles.setdefault(start, {"buy_volume": 0, "sell_volume": 0, "unclassified": 0})
        if direction > 0:
            candle["buy_volume"] += int(volume)
        elif direction < 0:
            candle["sell_volume"] += int(volume)
        else:
            candle["unclassified"] += int(volume)

    current_start = datetime.now(IST).replace(
        minute=(datetime.now(IST).minute // 3) * 3, second=0, microsecond=0
    )
    history = []
    for start, candle in sorted(candles.items(), reverse=True):
        if start >= current_start:
            continue
        buy = candle["buy_volume"]
        sell = candle["sell_volume"]
        history.append({
            "Candle": f'{start.strftime("%H:%M")}–{(start + timedelta(minutes=3)).strftime("%H:%M")}',
            "Buy Volume": buy,
            "Sell Volume": sell,
            "Delta": buy - sell,
            "Unclassified": candle["unclassified"],
        })
        if len(history) >= limit:
            break
    return history

def _purge_previous_days(today):
    with closing(_db_connect()) as connection:
        with connection:
            connection.execute(
                "DELETE FROM volume_delta_events WHERE trade_date < ?", (today.isoformat(),)
            )



def _positive_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _classify_trade(ltp, depth, previous_ltp, previous_direction):
    """Return (direction, method): +1 buy, -1 sell, 0 unknown."""
    if isinstance(depth, list) and depth:
        best = depth[0]
        if isinstance(best, dict):
            bid = _positive_float(best.get("bid_price"))
            ask = _positive_float(best.get("ask_price"))
            if bid is not None and ask is not None and bid <= ask:
                if ltp >= ask:
                    return 1, "bid_ask"
                if ltp <= bid:
                    return -1, "bid_ask"

    # Quote test inconclusive/unavailable: use the tick rule.
    if previous_ltp is not None:
        if ltp > previous_ltp:
            return 1, "tick_rule"
        if ltp < previous_ltp:
            return -1, "tick_rule"
        if previous_direction:
            return previous_direction, "tick_rule_carry"
    return 0, "unclassified"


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
            ltq = int(message.get("LTQ", 0) or 0)
            if ltp <= 0 or cumulative < 0 or ltq < 0:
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
                _purge_previous_days(now.date())

            previous_ltp = self.last_ltp
            previous_direction = self.direction
            if self.last_cumulative_volume is None or cumulative < self.last_cumulative_volume:
                # Initial snapshot/session reset: do not attribute pre-subscription volume.
                increment = 0
                self.direction = 0
            else:
                increment = cumulative - self.last_cumulative_volume

            if increment > 0:
                # Only classify when the volume change represents exactly the
                # packet's last-traded quantity. A larger jump may contain
                # multiple trades at different prices, so don't assign it LTQ's
                # price or the current depth snapshot.
                if ltq > 0 and ltq == increment:
                    direction, method = _classify_trade(
                        ltp, message.get("depth"), previous_ltp, previous_direction
                    )
                else:
                    direction, method = 0, "volume_ltq_mismatch"

                event = {
                    "time": now,
                    "volume": increment,
                    "direction": direction,
                    "method": method,
                }
                self.events.append(event)
                _save_event(event)
                self.direction = direction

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
            events = _load_window(window_start, window_end)
            buy = sum(volume for volume, direction in events if direction > 0)
            sell = sum(volume for volume, direction in events if direction < 0)
            neutral = sum(volume for volume, direction in events if direction == 0)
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
