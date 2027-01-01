import pandas as pd

# NIFTY 50 constituents in force for the December 2026 backtest.
NIFTY50 = [
    "ADANIENT","ADANIPORTS","APOLLOHOSP","ASIANPAINT","AXISBANK",
    "BAJAJ-AUTO","BAJFINANCE","BAJAJFINSV","BEL","BHARTIARTL",
    "CIPLA","COALINDIA","DRREDDY","EICHERMOT","ETERNAL",
    "GRASIM","HCLTECH","HDFCBANK","HDFCLIFE","HINDALCO",
    "HINDUNILVR","ICICIBANK","INDIGO","INFY","ITC",
    "JIOFIN","JSWSTEEL","KOTAKBANK","LT","M&M",
    "MARUTI","MAXHEALTH","NESTLEIND","NTPC","ONGC",
    "POWERGRID","RELIANCE","SBILIFE","SBIN","SHRIRAMFIN",
    "SUNPHARMA","TCS","TATACONSUM","TMPV","TATASTEEL",
    "TECHM","TITAN","TRENT","ULTRACEMCO","BSE"
]
INDEX_SYMBOLS = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]
MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"

def build_default_watchlist(include_indices=True):
    """Resolve cash equities and index spot symbols from Dhan's live instrument master."""
    try:
        master = pd.read_csv(MASTER_URL, low_memory=False)
    except Exception as exc:
        raise RuntimeError(f"Could not download Dhan instrument master: {exc}") from exc

    required = {"SEM_SMST_SECURITY_ID","SEM_EXM_EXCH_ID","SEM_SEGMENT",
                "SEM_INSTRUMENT_NAME","SEM_TRADING_SYMBOL","SEM_LOT_UNITS"}
    missing = required - set(master.columns)
    if missing:
        raise RuntimeError(f"Dhan instrument master columns changed; missing: {sorted(missing)}")

    master["SEM_TRADING_SYMBOL"] = master["SEM_TRADING_SYMBOL"].astype(str).str.strip()
    master["SEM_EXM_EXCH_ID"] = master["SEM_EXM_EXCH_ID"].astype(str).str.upper()
    master["SEM_SEGMENT"] = master["SEM_SEGMENT"].astype(str).str.upper()
    master["SEM_INSTRUMENT_NAME"] = master["SEM_INSTRUMENT_NAME"].astype(str).str.upper()

    rows = []
    cash = master[(master["SEM_EXM_EXCH_ID"] == "NSE") &
                  (master["SEM_SEGMENT"] == "E") &
                  (master["SEM_INSTRUMENT_NAME"] == "EQUITY")]
    for symbol in NIFTY50:
        matches = cash[cash["SEM_TRADING_SYMBOL"] == symbol]
        if matches.empty:
            # Handle punctuation variations in symbols only when the normalized match is unique.
            norm = symbol.replace("&", "").replace("-", "").replace(" ", "")
            candidates = cash[cash["SEM_TRADING_SYMBOL"].str.replace(r"[-& ]", "", regex=True) == norm]
            matches = candidates if len(candidates) == 1 else matches
        if len(matches) != 1:
            raise RuntimeError(f"Could not uniquely resolve NIFTY 50 stock {symbol} in Dhan master.")
        item = matches.iloc[0]
        rows.append({"symbol":symbol,"security_id":str(item["SEM_SMST_SECURITY_ID"]),
                     "exchange_segment":"NSE_EQ","instrument_type":"EQUITY","kind":"STOCK",
                     "lot_size":1})

    if include_indices:
        idx = master[(master["SEM_EXM_EXCH_ID"] == "NSE") &
                     (master["SEM_SEGMENT"] == "I") &
                     (master["SEM_INSTRUMENT_NAME"] == "INDEX")]
        for symbol in INDEX_SYMBOLS:
            matches = idx[idx["SEM_TRADING_SYMBOL"] == symbol]
            if len(matches) != 1:
                raise RuntimeError(f"Could not uniquely resolve index {symbol} in Dhan master.")
            item = matches.iloc[0]
            rows.append({"symbol":symbol,"security_id":str(item["SEM_SMST_SECURITY_ID"]),
                         "exchange_segment":"IDX_I","instrument_type":"INDEX","kind":"INDEX",
                         "lot_size":1})
    return pd.DataFrame(rows)
