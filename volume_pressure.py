"""Dhan-only 3-minute buyer/seller pressure estimate.

Uses the tick rule on 1-minute candle closes as a proxy. It is not
exchange-confirmed trade aggressor-side volume.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
_REQUIRED = {"open", "high", "low", "close", "volume"}


def calculate_three_minute_pressure(candles, now=None):
    """Return the latest complete 3-minute candle's estimated buy/sell pressure."""
    if candles is None or candles.empty or not _REQUIRED.issubset(candles.columns):
        raise RuntimeError("Dhan did not return the required NIFTY futures candle fields.")
    bars = candles.copy().sort_index()
    if not isinstance(bars.index, pd.DatetimeIndex):
        raise RuntimeError("Dhan candle timestamps are not a DatetimeIndex.")
    bars.index = bars.index.tz_localize(IST) if bars.index.tz is None else bars.index.tz_convert(IST)
    bars = bars[~bars.index.duplicated(keep="last")]
    for col in _REQUIRED:
        bars[col] = pd.to_numeric(bars[col], errors="coerce")
    bars = bars.dropna(subset=list(_REQUIRED))
    if (bars["volume"] < 0).any():
        raise RuntimeError("Dhan returned negative candle volume.")
    current = pd.Timestamp(now or datetime.now(IST))
    current = current.tz_localize(IST) if current.tzinfo is None else current.tz_convert(IST)
    # Dhan candle timestamps are treated as the start of each one-minute bar.
    bars = bars[(bars.index + pd.Timedelta(minutes=1)) <= current]
    bars = bars.between_time("09:14", "15:29")
    if bars.empty:
        raise RuntimeError("Waiting for completed one-minute NIFTY futures candles.")
    latest = bars.index[-1]
    # Never carry tick direction across an overnight/session boundary.
    bars = bars[bars.index.date == latest.date()]
    latest = bars.index[-1]
    elapsed = latest.hour * 60 + latest.minute - (9 * 60 + 15)
    bucket_minute = 9 * 60 + 15 + (elapsed // 3) * 3
    start = latest.normalize() + pd.Timedelta(minutes=bucket_minute)
    end = start + pd.Timedelta(minutes=3)
    if end > current:
        start -= pd.Timedelta(minutes=3)
        end -= pd.Timedelta(minutes=3)
    if start.time() < pd.Timestamp("09:15").time():
        raise RuntimeError("Waiting for the first complete 3-minute candle.")
    minute_bars = bars[(bars.index >= start) & (bars.index < end)]
    expected = pd.date_range(start, periods=3, freq="1min")
    if len(minute_bars) != 3 or not minute_bars.index.equals(expected):
        raise RuntimeError("The latest 3-minute candle is incomplete: one or more Dhan 1-minute bars are missing.")
    prior = bars[bars.index < start].tail(1)
    previous_close = float(prior["close"].iloc[-1]) if not prior.empty else None
    direction = 0
    buy = sell = neutral = 0.0
    for _, row in minute_bars.iterrows():
        close, volume = float(row["close"]), float(row["volume"])
        if previous_close is not None:
            if close > previous_close:
                direction = 1
            elif close < previous_close:
                direction = -1
        if direction > 0:
            buy += volume
        elif direction < 0:
            sell += volume
        else:
            neutral += volume
        previous_close = close
    classified = buy + sell
    return {
        "start": start, "end": end,
        "open": float(minute_bars["open"].iloc[0]),
        "close": float(minute_bars["close"].iloc[-1]),
        "total_volume": buy + sell + neutral,
        "buy_volume": buy, "sell_volume": sell, "neutral_volume": neutral,
        "delta": buy - sell,
        "buy_pct": buy / classified * 100.0 if classified else None,
        "sell_pct": sell / classified * 100.0 if classified else None,
    }
