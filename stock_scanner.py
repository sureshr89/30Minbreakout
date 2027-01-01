"""NIFTY 50 stock scanner using Dhan candles and available stock-futures OI."""
import pandas as pd
import time
from dhan_client import fetch_minutes
from options_dashboard import prepare_historical_swing_levels, resolve_near_future

SCAN_COLUMNS = [
    "Stock", "Price", "Signal", "Buy above", "Sell below",
    "Stop (BUY)", "Target (BUY)", "Stop (SELL)", "Target (SELL)",
    "5m volume x", "Futures OI", "Data",
]

NIFTY50 = """ADANIENT ADANIPORTS APOLLOHOSP ASIANPAINT AXISBANK BAJAJ-AUTO BAJFINANCE BAJAJFINSV BEL BHARTIARTL CIPLA COALINDIA DRREDDY EICHERMOT ETERNAL GRASIM HCLTECH HDFCBANK HDFCLIFE HEROMOTOCO HINDALCO HINDUNILVR ICICIBANK INDUSINDBK INFY ITC JIOFIN JSWSTEEL KOTAKBANK LT M&M MARUTI NESTLEIND NTPC ONGC POWERGRID RELIANCE SBILIFE SBIN SHRIRAMFIN SUNPHARMA TATACONSUM TATASTEEL TCS TECHM TITAN TRENT ULTRACEMCO WIPRO""".split()

def _equity_rows():
    master = pd.read_csv("https://images.dhan.co/api-data/api-scrip-master.csv", low_memory=False)
    master.columns = master.columns.astype(str).str.strip()

    # Dhan's compact master contains both the exchange trading symbol and a
    # display/company-name field. Match the trading symbol first; the previous
    # code preferred SM_SYMBOL_NAME, which is not reliably the NSE ticker.
    needed = {"SEM_EXM_EXCH_ID", "SEM_INSTRUMENT_NAME", "SEM_SMST_SECURITY_ID"}
    if not needed.issubset(master.columns):
        raise RuntimeError("Dhan security master is missing required equity fields: " +
                           ", ".join(sorted(needed - set(master.columns))))

    symbol_columns = [name for name in
                      ["SEM_TRADING_SYMBOL", "SM_SYMBOL_NAME", "SEM_CUSTOM_SYMBOL"]
                      if name in master.columns]
    if not symbol_columns:
        raise RuntimeError("Dhan security master has no recognized stock-symbol field.")

    rows = master[
        (master["SEM_EXM_EXCH_ID"].astype(str).str.upper().str.strip() == "NSE") &
        (master["SEM_INSTRUMENT_NAME"].astype(str).str.upper().str.strip() == "EQUITY")
    ].copy()

    # Restrict cash equities to the equity segment and normal EQ series when
    # those columns are present, excluding warrants/other series.
    if "SEM_SEGMENT" in rows.columns:
        rows = rows[rows["SEM_SEGMENT"].astype(str).str.upper().str.strip() == "E"]
    if "SEM_SERIES" in rows.columns:
        rows = rows[rows["SEM_SERIES"].astype(str).str.upper().str.strip() == "EQ"]

    rows["symbol"] = ""
    for column in symbol_columns:
        candidate = rows[column].fillna("").astype(str).str.upper().str.strip()
        rows["symbol"] = rows["symbol"].where(rows["symbol"] != "", candidate)

    # Ignore non-ticker display strings and retain only the requested universe.
    rows = rows[rows["symbol"].isin(NIFTY50)].drop_duplicates("symbol")
    out = {}
    for _, row in rows.iterrows():
        out[row["symbol"]] = {
            "symbol": row["symbol"], "security_id": str(row["SEM_SMST_SECURITY_ID"]),
            "exchange_segment": "NSE_EQ", "instrument_type": "EQUITY",
            "kind": "STOCK", "lot_size": 1
        }
    missing = sorted(set(NIFTY50) - set(out))
    return out, missing

def _volume_ratio(frame):
    if frame.empty:
        return None
    day = frame[frame.index.date == frame.index[-1].date()]
    bars = day.resample("5min", origin="start_day", offset="15min", label="left", closed="left").agg(
        {"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna()
    now = pd.Timestamp.now(tz=bars.index.tz) if bars.index.tz is not None else pd.Timestamp.now()
    bars = bars[(bars.index + pd.Timedelta(minutes=5)) <= now]
    if len(bars) < 6:
        return None
    baseline_bars = bars["volume"].iloc[-21:-1] if len(bars) >= 21 else bars["volume"].iloc[:-1]
    baseline = float(baseline_bars.mean()) if len(baseline_bars) else 0
    return float(bars["volume"].iloc[-1] / baseline) if baseline > 0 else None

def _oi_read(frame):
    if frame is None or frame.empty or "open_interest" not in frame:
        return "Unavailable", None
    oi = pd.to_numeric(frame["open_interest"], errors="coerce").dropna()
    if len(oi) < 2 or len(frame) < 2:
        return "Unavailable", None
    delta = float(oi.iloc[-1] - oi.iloc[-2])
    p0, p1 = float(frame["close"].iloc[-2]), float(frame["close"].iloc[-1])
    if delta > 0 and p1 > p0:
        return "Long buildup", "LONG"
    if delta > 0 and p1 < p0:
        return "Short buildup", "SHORT"
    if delta < 0 and p1 > p0:
        return "Short covering", "OTHER"
    if delta < 0 and p1 < p0:
        return "Long unwinding", "OTHER"
    return "Flat / mixed", "OTHER"

def scan_nifty50(dhan):
    rows, missing = _equity_rows()
    results, errors = [], []
    for symbol in NIFTY50:
        row = rows.get(symbol)
        if row is None:
            errors.append(f"{symbol}: not found in Dhan NSE equity master")
            continue
        try:
            spot_df = fetch_minutes(dhan, row, lookback_days=14)
            if spot_df.empty:
                raise RuntimeError("No equity candles")
            price = float(spot_df["close"].iloc[-1])
            levels = prepare_historical_swing_levels(spot_df, price, lookback_sessions=10)
            vr = _volume_ratio(spot_df)
            oi_text, oi_side = "Unavailable", None
            try:
                future_row = resolve_near_future(symbol, "NSE", instrument_name="FUTSTK")
                future_df = fetch_minutes(dhan, future_row, lookback_days=3, include_oi=True)
                oi_text, oi_side = _oi_read(future_df)
            except Exception as exc:
                oi_text = "Unavailable (" + type(exc).__name__ + ")"
            buy = levels.get("buy_state") == "TRIGGERED"
            sell = levels.get("sell_state") == "TRIGGERED"
            direction = "WAIT"
            if buy and oi_side == "LONG" and vr is not None and vr >= 1.0:
                direction = "BUY"
            elif sell and oi_side == "SHORT" and vr is not None and vr >= 1.0:
                direction = "SELL"
            results.append({
                "Stock": symbol, "Price": round(price, 2), "Signal": direction,
                "Buy above": levels.get("buy_above"), "Sell below": levels.get("sell_below"),
                "Stop (BUY)": levels.get("buy_sl"), "Target (BUY)": levels.get("buy_target"),
                "Stop (SELL)": levels.get("sell_sl"), "Target (SELL)": levels.get("sell_target"),
                "5m volume x": round(vr, 2) if vr is not None else None,
                "Futures OI": oi_text, "Data": "Available",
            })
        except Exception as exc:
            errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
    # Keep a stable schema even when Dhan returns no usable stock candles.
    frame = pd.DataFrame(results, columns=SCAN_COLUMNS)
    if not frame.empty:
        frame["_rank"] = frame.apply(lambda x: (2 if x["Signal"] != "WAIT" else 0) + (min(float(x["5m volume x"] or 0), 5) / 10), axis=1)
        frame = frame.sort_values(["_rank", "Stock"], ascending=[False, True]).drop(columns="_rank")
    return frame, errors


def scan_open_close_breadth(dhan):
    """Split NIFTY 50 NSE cash stocks by live price vs today's open and prior close."""
    rows, missing = _equity_rows()
    bullish, bearish, errors = [], [], []
    for symbol in NIFTY50:
        row = rows.get(symbol)
        if row is None:
            errors.append(f"{symbol}: not found in Dhan NSE equity master")
            continue
        try:
            # Dhan applies per-user request limits. Space requests and retry
            # rate-limit responses with backoff instead of firing 50 calls at once.
            time.sleep(0.5)
            candles = None
            for attempt in range(4):
                try:
                    candles = fetch_minutes(dhan, row, lookback_days=7)
                    break
                except RuntimeError as request_error:
                    message = str(request_error)
                    if "DH-904" not in message and "Rate_Limit" not in message:
                        raise
                    if attempt == 3:
                        raise
                    time.sleep(2 ** (attempt + 1))
            if candles is None or candles.empty:
                raise RuntimeError("No OHLCV candles")
            today = pd.Timestamp.now(tz="Asia/Kolkata").date()
            today_candles = candles[candles.index.date == today]
            prior_candles = candles[candles.index.date < today]
            if today_candles.empty or prior_candles.empty:
                raise RuntimeError("Today's or previous trading day's candles unavailable")
            previous_close = float(prior_candles.groupby(prior_candles.index.date).tail(1)["close"].iloc[-1])
            day_open = float(today_candles["open"].iloc[0])
            latest = today_candles.iloc[-1]
            price = float(latest["close"])
            record = {
                "Stock": symbol,
                "LTP": round(price, 2),
                "Open": round(day_open, 2),
                "High": round(float(today_candles["high"].max()), 2),
                "Low": round(float(today_candles["low"].min()), 2),
                "Prev Close": round(previous_close, 2),
                "Volume": int(today_candles["volume"].sum()),
            }
            if price > day_open and price > previous_close:
                bullish.append(record)
            elif price < day_open and price < previous_close:
                bearish.append(record)
        except Exception as exc:
            errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
    columns = ["Stock", "LTP", "Open", "High", "Low", "Prev Close", "Volume"]
    return (pd.DataFrame(bullish, columns=columns).sort_values("Stock").reset_index(drop=True),
            pd.DataFrame(bearish, columns=columns).sort_values("Stock").reset_index(drop=True),
            errors)
