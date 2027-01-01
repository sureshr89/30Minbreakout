import os
from datetime import datetime, timedelta
import pandas as pd

def connect():
    import streamlit as st
    from dhanhq import DhanContext, dhanhq
    client_id = st.secrets.get("DHAN_CLIENT_ID", os.getenv("DHAN_CLIENT_ID", ""))
    token = st.secrets.get("DHAN_ACCESS_TOKEN", os.getenv("DHAN_ACCESS_TOKEN", ""))
    if not client_id or not token:
        raise RuntimeError("Add Dhan credentials to .streamlit/secrets.toml (never commit the file).")
    return dhanhq(DhanContext(client_id, token))

def fetch_minutes(dhan, row, lookback_days=5, from_date=None, to_date=None, include_oi=False):
    end = datetime.now()
    start = end - timedelta(days=int(lookback_days))
    from_value = from_date or start.strftime("%Y-%m-%d %H:%M:%S")
    to_value = to_date or end.strftime("%Y-%m-%d %H:%M:%S")
    result = dhan.intraday_minute_data(
        security_id=str(row["security_id"]),
        exchange_segment=str(row["exchange_segment"]),
        instrument_type=str(row["instrument_type"]),
        from_date=from_value,
        to_date=to_value,
        interval=1, oi=bool(include_oi))
    if not isinstance(result, dict) or result.get("status") != "success" or not result.get("data"):
        raise RuntimeError("Dhan returned no intraday candles: " + str(result))
    data = result["data"]
    df = pd.DataFrame(data)
    needed = {"timestamp","open","high","low","close","volume"}
    if not needed.issubset(df.columns):
        raise RuntimeError("Unexpected Dhan candle fields: " + str(list(df.columns)))
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s", utc=True).dt.tz_convert("Asia/Kolkata")
    df = df.set_index("timestamp")
    for c in ["open","high","low","close","volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    oi_col = next((c for c in ["open_interest", "oi", "openInterest"] if c in df.columns), None)
    if oi_col:
        df["open_interest"] = pd.to_numeric(df[oi_col], errors="coerce")
    return df.dropna(subset=["open","high","low","close","volume"]).sort_index()
