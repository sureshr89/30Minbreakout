"""Top-of-dashboard index breadth cards using Dhan live LTP and session candles."""
import pandas as pd
from dhan_client import fetch_minutes

MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
INDEX_CARDS = [
    ("NIFTY", "NIFTY", "NSE"),
    ("BANK NIFTY", "BANKNIFTY", "NSE"),
    ("SENSEX", "SENSEX", "BSE"),
    ("FIN NIFTY", "FINNIFTY", "NSE"),
    ("NIFTY MIDCAP 150", "NIFTY MIDCAP 150", "NSE"),
]

def resolve_index_rows():
    master = pd.read_csv(MASTER_URL, low_memory=False)
    master.columns = master.columns.astype(str).str.strip()
    required = {"SEM_SMST_SECURITY_ID", "SEM_EXM_EXCH_ID", "SEM_SEGMENT",
                "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL"}
    missing = required - set(master.columns)
    if missing:
        raise RuntimeError("Dhan index master fields missing: " + ", ".join(sorted(missing)))
    for col in ("SEM_EXM_EXCH_ID", "SEM_SEGMENT", "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL"):
        master[col] = master[col].fillna("").astype(str).str.upper().str.strip()
    if "SEM_CUSTOM_SYMBOL" in master.columns:
        master["SEM_CUSTOM_SYMBOL"] = master["SEM_CUSTOM_SYMBOL"].fillna("").astype(str).str.upper().str.strip()
    indices = master[(master["SEM_SEGMENT"] == "I") &
                     (master["SEM_INSTRUMENT_NAME"] == "INDEX")]
    resolved = {}
    for label, symbol, exchange in INDEX_CARDS:
        matches = indices[(indices["SEM_EXM_EXCH_ID"] == exchange) &
                          (indices["SEM_TRADING_SYMBOL"] == symbol)]
        if label == "NIFTY MIDCAP 150" and matches.empty:
            # Match the exact index name in either Dhan trading or custom symbol;
            # never fall back to MIDCPNIFTY (Nifty Midcap Select).
            normalize = lambda values: values.astype(str).str.upper().str.replace(r"[^A-Z0-9]", "", regex=True)
            target = "NIFTYMIDCAP150"
            symbol_values = normalize(indices["SEM_TRADING_SYMBOL"])
            custom_values = normalize(indices["SEM_CUSTOM_SYMBOL"]) if "SEM_CUSTOM_SYMBOL" in indices.columns else pd.Series("", index=indices.index)
            matches = indices[(indices["SEM_EXM_EXCH_ID"] == exchange) &
                              ((symbol_values == target) | (custom_values == target))]
        if len(matches) != 1:
            resolved[label] = None
            continue
        item = matches.iloc[0]
        resolved[label] = {
            "symbol": symbol,
            "security_id": str(item["SEM_SMST_SECURITY_ID"]),
            "exchange_segment": "IDX_I",
            "instrument_type": "INDEX",
            "kind": "INDEX",
            "lot_size": 1,
        }
    return resolved

def get_index_card_data(dhan):
    rows = resolve_index_rows()
    today = pd.Timestamp.now(tz="Asia/Kolkata").date()
    output = {}
    for label, symbol, exchange in INDEX_CARDS:
        row = rows.get(label)
        if row is None:
            output[label] = {"error": f"{symbol} not found in Dhan {exchange} index master"}
            continue
        try:
            candles = fetch_minutes(dhan, row, lookback_days=7)
            candles = candles.sort_index()
            # Use only completed one-minute candles; never classify from the
            # currently forming candle. Dhan timestamps identify candle start.
            completed = candles[(candles.index + pd.Timedelta(minutes=1)) <= pd.Timestamp.now(tz="Asia/Kolkata")]
            current_day = completed[completed.index.date == today]
            previous_days = completed[completed.index.date < today]
            if current_day.empty or previous_days.empty:
                raise RuntimeError("A completed current-session candle or previous trading close is unavailable")
            day_open = float(current_day["open"].iloc[0])
            previous_close = float(previous_days.groupby(previous_days.index.date).tail(1)["close"].iloc[-1])
            # Use Dhan's live quote LTP for the session comparison, not
            # the latest candle close. If LTP is unavailable, fail closed.
            quote_result = dhan.quote_data({
                row["exchange_segment"]: [int(row["security_id"])]
            })
            quote_data = quote_result.get("data", {}) if isinstance(quote_result, dict) else {}
            segment_data = quote_data.get(row["exchange_segment"], {})
            quote = segment_data.get(str(row["security_id"]), segment_data.get(int(row["security_id"]), {}))
            current_price = float(quote["last_price"])
            if current_price <= 0:
                raise RuntimeError("Dhan returned an invalid live LTP")
            green = current_price > day_open and current_price > previous_close
            output[label] = {
                "price": current_price,
                "today_open": day_open,
                "previous_close": previous_close,
                "green": green,
                "symbol": symbol,
            }
        except Exception as exc:
            output[label] = {"error": f"{type(exc).__name__}: {exc}"}
    return output


def calculate_manual_market_breadth(card_data):
    """Summarize five index directions; never auto-select the options strategy side."""
    names = ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "NIFTY MIDCAP 150"]
    states, unavailable = {}, []
    for name in names:
        item = (card_data or {}).get(name) or {}
        if item.get("error") or not all(k in item for k in ("price", "today_open", "previous_close")):
            unavailable.append(name)
            continue
        price = float(item["price"])
        opening = float(item["today_open"])
        previous = float(item["previous_close"])
        states[name] = "BUY" if price > opening and price > previous else "SELL" if price < opening and price < previous else "MIXED"
    if unavailable or len(states) != 5:
        overall = "DATA INCOMPLETE"
    elif all(value == "BUY" for value in states.values()):
        overall = "BUY"
    elif all(value == "SELL" for value in states.values()):
        overall = "SELL"
    else:
        overall = "MIXED"
    return {"overall": overall, "states": states, "unavailable": unavailable}
