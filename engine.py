from dataclasses import dataclass
from datetime import datetime, timedelta
import pandas as pd

@dataclass
class Signal:
    symbol: str
    kind: str
    side: str
    entry: float
    stop_loss: float
    target: float
    quantity: int
    risk_rupees: float
    range_high: float
    range_low: float
    volume_ratio: float
    signal_time: datetime
    expires_at: datetime
    reason: str

def resample_candles(minute_df):
    df = minute_df.sort_index().copy()
    df = df[~df.index.duplicated(keep="last")]
    session = df.index.date
    typical = (df["high"] + df["low"] + df["close"]) / 3.0
    pv = typical * df["volume"]
    df["session_vwap"] = pv.groupby(session).cumsum() / df["volume"].groupby(session).cumsum().replace(0, float("nan"))
    agg = {"open":"first","high":"max","low":"min","close":"last","volume":"sum"}
    five = df.resample("5min", origin="start_day", offset="15min", label="left", closed="left").agg(agg).dropna()
    thirty_agg = dict(agg)
    thirty_agg["vwap_open"] = "first"
    thirty_agg["vwap_close"] = "last"
    df["vwap_open"] = df.groupby(session)["session_vwap"].shift(1).fillna(df["session_vwap"])
    df["vwap_close"] = df["session_vwap"]
    thirty = df.resample("30min", origin="start_day", offset="15min", label="left", closed="left").agg(thirty_agg).dropna()
    return five, thirty


def previous_day_and_today_open(minute_df, day):
    """Return prior trading session close and current session first open."""
    if minute_df.empty:
        return None, None
    sessions = []
    for session_day, group in minute_df.groupby(minute_df.index.date, sort=True):
        group = group.sort_index()
        sessions.append((session_day, float(group.iloc[-1]["close"]), float(group.iloc[0]["open"])))
    prior = [x for x in sessions if x[0] < day]
    current = [x for x in sessions if x[0] == day]
    if not prior or not current:
        return None, None
    return prior[-1][1], current[0][2]

def last_swing(df, side):
    x = df.tail(40).reset_index(drop=True)
    found = []
    for i in range(2, len(x)-2):
        if side == "BUY":
            v = float(x.loc[i,"low"])
            if v < x.loc[i-1,"low"] and v < x.loc[i-2,"low"] and v <= x.loc[i+1,"low"] and v <= x.loc[i+2,"low"]:
                found.append(v)
        else:
            v = float(x.loc[i,"high"])
            if v > x.loc[i-1,"high"] and v > x.loc[i-2,"high"] and v >= x.loc[i+1,"high"] and v >= x.loc[i+2,"high"]:
                found.append(v)
    return found[-1] if found else None

def _indicators(thirty):
    x = thirty.copy()
    x["ema9"] = x["close"].ewm(span=9, adjust=False, min_periods=9).mean()
    return x

def make_signal(symbol, kind, minute_df, lot_size=1, risk_cap=2000, volume_multiple=1.5, now=None, nifty_df=None):
    now = now or datetime.now().astimezone()
    five, thirty = resample_candles(minute_df)
    five = five[five.index + pd.Timedelta(minutes=5) <= pd.Timestamp(now)]
    thirty = _indicators(thirty)
    thirty = thirty[thirty.index + pd.Timedelta(minutes=30) <= pd.Timestamp(now)]
    if len(five) < 22 or len(thirty) < 10:
        return None
    cur = five.iloc[-1]
    t = five.index[-1]
    prior = thirty[(thirty.index.date == t.date()) & (thirty.index + pd.Timedelta(minutes=30) <= t)]
    if prior.empty:
        return None
    avg = float(five.iloc[-21:-1]["volume"].mean())
    ratio = float(cur["volume"] / avg) if avg > 0 else 0
    if ratio < volume_multiple:
        return None
    prev_close, close = float(five.iloc[-2]["close"]), float(cur["close"])
    prev_day_close, today_open = previous_day_and_today_open(minute_df, t.date())
    if prev_day_close is None or today_open is None:
        return None
    ref = None
    setup_side = None
    for _, candidate in prior.iterrows():
        above = (candidate["open"] > candidate["ema9"] and candidate["close"] > candidate["ema9"] and
                 candidate["open"] > candidate["vwap_open"] and candidate["close"] > candidate["vwap_close"] and
                 candidate["close"] > prev_day_close and candidate["close"] > today_open)
        below = (candidate["open"] < candidate["ema9"] and candidate["close"] < candidate["ema9"] and
                 candidate["open"] < candidate["vwap_open"] and candidate["close"] < candidate["vwap_close"] and
                 candidate["close"] < prev_day_close and candidate["close"] < today_open)
        if above or below:
            ref = candidate
            setup_side = "BUY" if above else "SELL"
            break
    if ref is None:
        return None
    # Apply the same latest-completed 30m NIFTY direction filter used by the backtest.
    if str(symbol).upper() != "NIFTY":
        if nifty_df is None or nifty_df.empty:
            return None
        _, nifty_thirty = resample_candles(nifty_df)
        nifty_thirty = _indicators(nifty_thirty)
        nifty_thirty = nifty_thirty[nifty_thirty.index + pd.Timedelta(minutes=30) <= t]
        nrefs = nifty_thirty[nifty_thirty.index.date == t.date()]
        nprev, nopen = previous_day_and_today_open(nifty_df, t.date())
        if nrefs.empty or nprev is None or nopen is None:
            return None
        nclose = float(nrefs.iloc[-1]["close"])
        if setup_side == "BUY" and not (nclose > nprev and nclose > nopen):
            return None
        if setup_side == "SELL" and not (nclose < nprev and nclose < nopen):
            return None
    if setup_side == "BUY" and close > float(ref["high"]) and prev_close <= float(ref["high"]):
        side = "BUY"
    elif setup_side == "SELL" and close < float(ref["low"]) and prev_close >= float(ref["low"]):
        side = "SELL"
    else:
        return None
    sl = last_swing(five.loc[:t], side)
    if sl is None:
        return None
    risk_points = close - sl if side == "BUY" else sl - close
    if risk_points <= 0:
        return None
    qty = 1 if kind.upper() == "INDEX" else int(risk_cap // risk_points)
    if qty < 1:
        return None
    target = close + 2*risk_points if side == "BUY" else close - 2*risk_points
    candle_close_time = t + pd.Timedelta(minutes=5)
    return Signal(symbol, kind.upper(), side, round(close,2), round(sl,2), round(target,2),
                  qty, round(qty*risk_points,2), round(float(ref["high"]),2), round(float(ref["low"]),2),
                  round(ratio,2), candle_close_time.to_pydatetime(),
                  (candle_close_time + pd.Timedelta(minutes=5)).to_pydatetime(),
                  "30m open/close above (BUY) or below (SELL) EMA9 and session VWAP; 5m close breakout with volume confirmation")
