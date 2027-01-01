import pandas as pd
import streamlit as st
from datetime import datetime, timedelta
from dhan_client import fetch_minutes

INDEXES = {
    "NIFTY": {"id": 13, "segment": "IDX_I", "exchange": "NSE"},
    "BANKNIFTY": {"id": 25, "segment": "IDX_I", "exchange": "NSE"},
    "FINNIFTY": {"id": 27, "segment": "IDX_I", "exchange": "NSE"},
    "MIDCPNIFTY": {"id": 442, "segment": "IDX_I", "exchange": "NSE"},
    "SENSEX": {"id": 51, "segment": "IDX_I", "exchange": "BSE"},
}

def get_expiries(dhan, cfg):
    r = dhan.expiry_list(under_security_id=cfg["id"], under_exchange_segment=cfg["segment"])
    if not isinstance(r, dict) or r.get("status") != "success":
        raise RuntimeError(f"Expiry API error: {r}")
    return r.get("data") or []

def get_chain(dhan, cfg, expiry):
    r = dhan.option_chain(under_security_id=cfg["id"], under_exchange_segment=cfg["segment"], expiry=expiry)
    if not isinstance(r, dict) or r.get("status") != "success":
        raise RuntimeError(f"Option-chain API error: {r}")
    data = r.get("data") or {}
    oc = data.get("oc") or {}
    rows = []
    for strike, pair in oc.items():
        ce, pe = pair.get("ce") or {}, pair.get("pe") or {}
        rows.append({
            "Strike": float(strike),
            "CE LTP": ce.get("last_price"), "CE OI": ce.get("oi"), "CE Prev OI": ce.get("previous_oi"),
            "CE Vol": ce.get("volume"), "CE IV": ce.get("implied_volatility"),
            "CE Bid": ce.get("top_bid_price"), "CE Ask": ce.get("top_ask_price"),
            "PE LTP": pe.get("last_price"), "PE OI": pe.get("oi"), "PE Prev OI": pe.get("previous_oi"),
            "PE Vol": pe.get("volume"), "PE IV": pe.get("implied_volatility"),
            "PE Bid": pe.get("top_bid_price"), "PE Ask": pe.get("top_ask_price"),
        })
    df = pd.DataFrame(rows).sort_values("Strike").reset_index(drop=True)
    if df.empty:
        raise RuntimeError("Dhan returned an empty option chain.")
    for c in df.columns:
        if c != "Strike": df[c] = pd.to_numeric(df[c], errors="coerce")
    spot = data.get("last_price") or data.get("underlying_ltp") or data.get("underlying_price")
    return df, (float(spot) if spot is not None else None)

def analyse_chain(df, spot, spot_candles):
    x = df.copy()
    x["CE OI Change"] = x["CE OI"].fillna(0) - x["CE Prev OI"].fillna(0)
    x["PE OI Change"] = x["PE OI"].fillna(0) - x["PE Prev OI"].fillna(0)
    total_ce, total_pe = x["CE OI"].fillna(0).sum(), x["PE OI"].fillna(0).sum()
    pcr = total_pe / total_ce if total_ce else 0
    resistance = float(x.loc[x["CE OI"].fillna(0).idxmax(), "Strike"])
    support = float(x.loc[x["PE OI"].fillna(0).idxmax(), "Strike"])
    if spot is None:
        spot = float(spot_candles["close"].iloc[-1]) if spot_candles is not None and not spot_candles.empty else None
    vwap = None
    if spot_candles is not None and not spot_candles.empty:
        d = spot_candles.copy()
        d = d[d.index.date == d.index[-1].date()]
        vol = d["volume"].clip(lower=0)
        vwap = float((((d["high"]+d["low"]+d["close"])/3)*vol).sum()/vol.sum()) if vol.sum() else None
    near = x.iloc[(x["Strike"]-spot).abs().argsort()[:7]] if spot is not None else x
    ce_change = near["CE OI Change"].fillna(0).sum()
    pe_change = near["PE OI Change"].fillna(0).sum()
    price_up = bool(len(spot_candles)>1 and spot_candles["close"].iloc[-1] > spot_candles["close"].iloc[-2]) if spot_candles is not None else False
    price_down = bool(len(spot_candles)>1 and spot_candles["close"].iloc[-1] < spot_candles["close"].iloc[-2]) if spot_candles is not None else False
    if price_up and pe_change > ce_change:
        oi_read = "Price rising with stronger nearby PE OI addition: bullish positioning / possible put writing."
    elif price_down and ce_change > pe_change:
        oi_read = "Price falling with stronger nearby CE OI addition: bearish positioning / possible call writing."
    elif price_up and ce_change < 0:
        oi_read = "Price rising while nearby CE OI falls: possible short covering."
    elif price_down and pe_change < 0:
        oi_read = "Price falling while nearby PE OI falls: possible long unwinding."
    else:
        oi_read = "Mixed OI and price signals; wait for confirmation."
    bullish = spot is not None and vwap is not None and spot > vwap and pcr > 1 and pe_change > ce_change
    bearish = spot is not None and vwap is not None and spot < vwap and pcr < 1 and ce_change > pe_change
    entry = stop = target = None
    if bullish:
        signal, why = "BUY CE (confirmation needed)", "Spot above intraday VWAP, PCR above 1 and nearby PE OI addition stronger than CE."
        bars = spot_candles.resample("5min").agg({"high":"max","low":"min","close":"last"}).dropna() if spot_candles is not None else pd.DataFrame()
        if len(bars):
            entry = float(bars["high"].iloc[-1])
            stop = min(float(vwap), support) if min(float(vwap), support) < entry else float(bars["low"].iloc[-1])
            if stop < entry: target = entry + 2*(entry-stop)
    elif bearish:
        signal, why = "BUY PE (confirmation needed)", "Spot below intraday VWAP, PCR below 1 and nearby CE OI addition stronger than PE."
        bars = spot_candles.resample("5min").agg({"high":"max","low":"min","close":"last"}).dropna() if spot_candles is not None else pd.DataFrame()
        if len(bars):
            entry = float(bars["low"].iloc[-1])
            stop = max(float(vwap), resistance) if max(float(vwap), resistance) > entry else float(bars["high"].iloc[-1])
            if stop > entry: target = entry - 2*(stop-entry)
    else:
        signal, why = "WAIT", "Price, VWAP, PCR and nearby OI are not aligned."
    return {"spot":spot,"vwap":vwap,"pcr":pcr,"support":support,"resistance":resistance,
            "ce_oi":total_ce,"pe_oi":total_pe,"near_ce_change":ce_change,"near_pe_change":pe_change,
            "oi_read":oi_read,"signal":signal,"why":why,"entry_level":entry,"stop_level":stop,"target_level":target}

def resolve_near_future(symbol, exchange):
    try:
        master = pd.read_csv("https://images.dhan.co/api-data/api-scrip-master.csv", low_memory=False)
        col = "SEM_TRADING_SYMBOL"
        name = master[col].astype(str).str.upper()
        seg = master["SEM_SEGMENT"].astype(str).str.upper()
        inst = master["SEM_INSTRUMENT_NAME"].astype(str).str.upper()
        ex = master["SEM_EXM_EXCH_ID"].astype(str).str.upper()
        m = master[(name.str.startswith(symbol)) & (seg == "D") & (inst.str.contains("FUT")) & (ex == exchange)].copy()
        if m.empty: return None
        expiry_col = next((c for c in m.columns if "EXPIRY" in c.upper()), None)
        if expiry_col:
            m["_expiry"] = pd.to_datetime(m[expiry_col], errors="coerce")
            m = m[m["_expiry"] >= pd.Timestamp.now().normalize()].sort_values("_expiry")
        if m.empty: return None
        z=m.iloc[0]
        return {"symbol":str(z[col]),"security_id":str(z["SEM_SMST_SECURITY_ID"]),
                "exchange_segment":"NSE_FNO" if exchange=="NSE" else "BSE_FNO",
                "instrument_type":"FUTIDX","kind":"INDEX","lot_size":int(z.get("SEM_LOT_UNITS",1) or 1)}
    except Exception:
        return None
