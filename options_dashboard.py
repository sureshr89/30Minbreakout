import pandas as pd
import streamlit as st
from datetime import datetime, timedelta
from dhan_client import fetch_minutes

INDEXES = {
    "NIFTY": {"id": 13, "segment": "IDX_I", "exchange": "NSE"},
}

def get_expiries(dhan, cfg):
    r = dhan.expiry_list(under_security_id=cfg["id"], under_exchange_segment=cfg["segment"])
    if not isinstance(r, dict) or r.get("status") != "success":
        raise RuntimeError(f"Expiry API error: {r}")
    data = r.get("data")
    # Dhan documents data as a list of YYYY-MM-DD expiry strings.
    # Normalize defensive SDK/response variants and fail with a useful message.
    if isinstance(data, dict):
        data = data.get("data") or data.get("expiries") or data.get("expiry_dates") or []
    if isinstance(data, str):
        data = [data]
    if not isinstance(data, (list, tuple)):
        raise RuntimeError(f"Unexpected expiry-list data type: {type(data).__name__}; response keys: {list(r.keys())}")
    expiries = sorted({str(item)[:10] for item in data if item})
    if not expiries:
        raise RuntimeError(f"Dhan returned no expiry dates. Response: {r}")
    return expiries

def get_chain(dhan, cfg, expiry):
    # Dhan documents a minimum 3-second interval for option-chain requests.
    # Retry once for transient provider failures, without hiding the raw response.
    import time
    r = None
    for attempt in range(2):
        r = dhan.option_chain(
            under_security_id=cfg["id"],
            under_exchange_segment=cfg["segment"],
            expiry=expiry,
        )
        if isinstance(r, dict) and r.get("status") == "success":
            break
        if attempt == 0:
            time.sleep(3.2)
    if not isinstance(r, dict) or r.get("status") != "success":
        remarks = r.get("remarks") if isinstance(r, dict) else None
        detail = (remarks or {}).get("error_message") if isinstance(remarks, dict) else None
        raise RuntimeError(
            "Dhan option-chain request failed after one retry. "
            f"Underlying security ID={cfg['id']}, segment={cfg['segment']}, expiry={expiry}. "
            "Check that the Dhan Data API subscription is active and the access token was "
            "generated within the last 24 hours. If both are valid, this may be a Dhan-side "
            f"API rejection/outage. Provider response: {r}"
        )
    data = r.get("data") or {}
    # Some SDK/transport versions wrap the API envelope inside data:
    # {"status":"success","data":{"status":"success","data":{"last_price":...,"oc":...}}}
    # Unwrap only recognized envelope layers; the actual chain is expected to contain "oc".
    for _ in range(3):
        if not isinstance(data, dict) or "oc" in data:
            break
        nested = data.get("data")
        if isinstance(nested, dict):
            data = nested
        else:
            break
    if not isinstance(data, dict):
        raise RuntimeError(f"Dhan option-chain data has unexpected type: {type(data).__name__}.")
    oc = data.get("oc") or {}
    if not isinstance(oc, dict) or not oc:
        raise RuntimeError(
            "Dhan reported option-chain success but returned no strike records "
            f"(data keys: {list(data.keys())}). Check the selected expiry and Dhan option-chain access."
        )
    rows = []
    for strike, pair in oc.items():
        if not isinstance(pair, dict):
            continue
        ce, pe = pair.get("ce") or {}, pair.get("pe") or {}
        if not isinstance(ce, dict): ce = {}
        if not isinstance(pe, dict): pe = {}
        try:
            strike_value = float(strike)
        except (TypeError, ValueError):
            continue
        rows.append({
            "Strike": strike_value,
            "CE LTP": ce.get("last_price"), "CE OI": ce.get("oi"), "CE Prev OI": ce.get("previous_oi"),
            "CE Vol": ce.get("volume"), "CE IV": ce.get("implied_volatility"),
            "CE Bid": ce.get("top_bid_price"), "CE Ask": ce.get("top_ask_price"),
            "CE Security ID": ce.get("security_id"), "CE Delta": (ce.get("greeks") or {}).get("delta") if isinstance(ce.get("greeks"), dict) else ce.get("delta"),
            "PE LTP": pe.get("last_price"), "PE OI": pe.get("oi"), "PE Prev OI": pe.get("previous_oi"),
            "PE Vol": pe.get("volume"), "PE IV": pe.get("implied_volatility"),
            "PE Bid": pe.get("top_bid_price"), "PE Ask": pe.get("top_ask_price"),
            "PE Security ID": pe.get("security_id"), "PE Delta": (pe.get("greeks") or {}).get("delta") if isinstance(pe.get("greeks"), dict) else pe.get("delta"),
        })
    if not rows:
        raise RuntimeError(
            "Dhan option-chain response contained no usable strike rows "
            f"(raw strike-record count: {len(oc)})."
        )
    df = pd.DataFrame(rows).sort_values("Strike").reset_index(drop=True)
    for c in df.columns:
        if c != "Strike": df[c] = pd.to_numeric(df[c], errors="coerce")
    spot = data.get("last_price") or data.get("underlying_ltp") or data.get("underlying_price")
    return df, (float(spot) if spot is not None else None)

def analyse_chain(df, spot, spot_candles):
    """Conservative signal filter. All price levels refer to the underlying index, not option premium."""
    x=df.copy()
    for col in ["CE OI","PE OI","CE Prev OI","PE Prev OI","CE Vol","PE Vol"]:
        if col not in x: x[col]=0
        x[col]=pd.to_numeric(x[col],errors="coerce").fillna(0)
    x["CE OI Change"]=x["CE OI"]-x["CE Prev OI"]
    x["PE OI Change"]=x["PE OI"]-x["PE Prev OI"]
    total_ce,total_pe=float(x["CE OI"].sum()),float(x["PE OI"].sum())
    pcr=total_pe/total_ce if total_ce>0 else None
    if spot is None and spot_candles is not None and not spot_candles.empty:
        spot=float(spot_candles["close"].iloc[-1])
    if spot is None or spot_candles is None or spot_candles.empty:
        raise RuntimeError("No usable spot price/candles; signal suppressed.")
    support=float(x.loc[x["PE OI"].idxmax(),"Strike"]) if total_pe else None
    resistance=float(x.loc[x["CE OI"].idxmax(),"Strike"]) if total_ce else None
    near=x.iloc[(x["Strike"]-spot).abs().argsort()[:7]]
    ce_change=float(near["CE OI Change"].sum()); pe_change=float(near["PE OI Change"].sum())
    ce_vol=float(near["CE Vol"].sum()); pe_vol=float(near["PE Vol"].sum())
    d=spot_candles.copy().sort_index()
    d=d[~d.index.duplicated(keep="last")]
    d=d[d.index.date==d.index[-1].date()]
    close=float(d["close"].iloc[-1])
    vol=d["volume"].clip(lower=0)
    vwap=float((((d["high"]+d["low"]+d["close"])/3)*vol).sum()/vol.sum()) if vol.sum()>0 else None
    bars=d.resample("5min").agg({"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna(subset=["open","high","low","close"])
    ema_fast=float(bars["close"].ewm(span=9,adjust=False).mean().iloc[-1]) if len(bars)>=9 else None
    ema_slow=float(bars["close"].ewm(span=21,adjust=False).mean().iloc[-1]) if len(bars)>=21 else None
    prev=bars.iloc[:-1].tail(3) if len(bars)>=4 else bars.iloc[0:0]
    recent_high=float(prev["high"].max()) if len(prev)==3 else None
    recent_low=float(prev["low"].min()) if len(prev)==3 else None
    atr=None
    # Use a shorter warm-up at the start of a session so watch levels are still
    # available before 15 completed 5-minute bars. Never label these as confirmed signals.
    if len(bars)>=4:
        pc=bars["close"].shift(1)
        tr=pd.concat([bars["high"]-bars["low"],(bars["high"]-pc).abs(),(bars["low"]-pc).abs()],axis=1).max(axis=1)
        valid_tr=tr.dropna()
        if len(valid_tr)>=3:
            atr=float(valid_tr.tail(14).mean())
    price_up=len(d)>=2 and close>float(d["close"].iloc[-2])
    price_down=len(d)>=2 and close<float(d["close"].iloc[-2])
    bull_oi=pe_change>0 and pe_change>ce_change
    bear_oi=ce_change>0 and ce_change>pe_change
    oi_read=("Price rising with stronger nearby PE OI addition (possible put writing)." if price_up and bull_oi else
             "Price falling with stronger nearby CE OI addition (possible call writing)." if price_down and bear_oi else
             "Mixed price/OI. OI change is versus previous-day OI, not live intraday build-up.")
    bull={"above VWAP":vwap is not None and close>vwap,
          "5m EMA trend up":ema_fast is not None and ema_slow is not None and ema_fast>ema_slow,
          "range breakout":recent_high is not None and close>recent_high,
          "PCR > 1.05":pcr is not None and pcr>1.05,
          "PE OI addition":bull_oi,"PE volume stronger":pe_vol>ce_vol}
    bear={"below VWAP":vwap is not None and close<vwap,
          "5m EMA trend down":ema_fast is not None and ema_slow is not None and ema_fast<ema_slow,
          "range breakdown":recent_low is not None and close<recent_low,
          "PCR < 0.95":pcr is not None and pcr<0.95,
          "CE OI addition":bear_oi,"CE volume stronger":ce_vol>pe_vol}
    bs=sum(bool(v) for v in bull.values()); rs=sum(bool(v) for v in bear.values())
    long_ok=bs>=5 and bull["5m EMA trend up"] and bull["range breakout"]
    short_ok=rs>=5 and bear["5m EMA trend down"] and bear["range breakdown"]
    entry=stop=t1=t2=None
    if long_ok and not short_ok and atr and atr>0:
        signal="BUY CE — trigger confirmation"
        why="Bullish filters: "+", ".join(k for k,v in bull.items() if v)
        entry=max(recent_high,close); stop=entry-atr; t1=entry+atr; t2=entry+2*atr
    elif short_ok and not long_ok and atr and atr>0:
        signal="BUY PE — trigger confirmation"
        why="Bearish filters: "+", ".join(k for k,v in bear.items() if v)
        entry=min(recent_low,close); stop=entry+atr; t1=entry-atr; t2=entry-2*atr
    else:
        signal="WAIT"
        why=f"No high-confluence setup (bull {bs}/6, bear {rs}/6). Wait for trend, breakout and option-chain confirmation."
    trend="BULLISH" if ema_fast is not None and ema_slow is not None and ema_fast>ema_slow else "BEARISH" if ema_fast is not None and ema_slow is not None and ema_fast<ema_slow else "SIDEWAYS / INSUFFICIENT DATA"
    # Always calculate conditional breakout/breakdown plans when price structure and ATR exist.
    # These are watch levels only while the main signal remains WAIT.
    bull_plan = None
    bear_plan = None
    if recent_high is not None and atr is not None and atr > 0:
        bull_plan = {"entry": recent_high, "stop": recent_high-atr,
                     "target1": recent_high+atr, "target2": recent_high+2*atr}
    if recent_low is not None and atr is not None and atr > 0:
        bear_plan = {"entry": recent_low, "stop": recent_low+atr,
                     "target1": recent_low-atr, "target2": recent_low-2*atr}
    return {"spot":spot,"vwap":vwap,"pcr":pcr,"support":support,"resistance":resistance,
            "bull_plan":bull_plan,"bear_plan":bear_plan,
            "ce_oi":total_ce,"pe_oi":total_pe,"near_ce_change":ce_change,"near_pe_change":pe_change,
            "near_ce_vol":ce_vol,"near_pe_vol":pe_vol,"oi_read":oi_read,"signal":signal,"why":why,
            "entry_level":entry,"stop_level":stop,"target1_level":t1,"target2_level":t2,
            "bull_score":bs,"bear_score":rs,"trend":trend,"recent_high":recent_high,"recent_low":recent_low,"atr":atr}

def select_option_contract(chain, signal, spot):
    """Select a liquid near-ATM option; premium levels are indicative, not execution instructions."""
    if signal not in ("BUY CE — trigger confirmation", "BUY PE — trigger confirmation"):
        return None
    side = "CE" if "CE" in signal else "PE"
    rows = chain.copy()
    cols = [f"{side} LTP", f"{side} Bid", f"{side} Ask", f"{side} Vol", f"{side} OI"]
    if any(col not in rows for col in cols):
        return {"status":"unavailable", "reason":"Required option quote fields are missing."}
    for col in cols:
        rows[col] = pd.to_numeric(rows[col], errors="coerce")
    rows = rows.dropna(subset=[f"{side} LTP",f"{side} Bid",f"{side} Ask"])
    rows = rows[(rows[f"{side} LTP"]>0)&(rows[f"{side} Bid"]>0)&(rows[f"{side} Ask"]>=rows[f"{side} Bid"])]
    if rows.empty:
        return {"status":"unavailable", "reason":"No valid live bid/ask quotes."}
    rows["spread_pct"]=(rows[f"{side} Ask"]-rows[f"{side} Bid"])/((rows[f"{side} Ask"]+rows[f"{side} Bid"])/2)
    rows=rows[(rows["spread_pct"]<=0.03)&(rows[f"{side} Vol"]>0)&(rows[f"{side} OI"]>0)]
    if rows.empty:
        return {"status":"unavailable", "reason":"No contract passed the spread (3%), volume and OI liquidity checks."}
    delta_col=f"{side} Delta"
    if delta_col in rows:
        rows[delta_col]=pd.to_numeric(rows[delta_col],errors="coerce")
        rows["_delta_penalty"]=(rows[delta_col].abs()-0.55).abs()
        rows.loc[rows[delta_col].isna(),"_delta_penalty"]=0.25
    else:
        rows["_delta_penalty"]=0.25
    rows["_atm_distance"]=(rows["Strike"]-float(spot)).abs()
    chosen=rows.sort_values(["_delta_penalty","_atm_distance","spread_pct",f"{side} Vol"],ascending=[True,True,True,False]).iloc[0]
    ltp=float(chosen[f"{side} LTP"]); bid=float(chosen[f"{side} Bid"]); ask=float(chosen[f"{side} Ask"])
    sid=chosen.get(f"{side} Security ID")
    entry=ask
    return {"status":"ready","side":side,"strike":float(chosen["Strike"]),
        "security_id":str(int(sid)) if pd.notna(sid) and str(sid).strip() else None,
        "ltp":ltp,"bid":bid,"ask":ask,"spread_pct":float(chosen["spread_pct"])*100,
        "volume":int(chosen[f"{side} Vol"]),"oi":int(chosen[f"{side} OI"]),
        "delta":float(chosen[delta_col]) if delta_col in chosen and pd.notna(chosen[delta_col]) else None,
        "entry_premium":entry,"stop_premium":round(entry*0.80,2),
        "target1_premium":round(entry*1.20,2),"target2_premium":round(entry*1.40,2),
        "risk_note":"Indicative only: entry at ask, 20% premium stop, +20%/+40% targets. Actual fills, slippage and option volatility can differ."}


def resolve_near_future(symbol, exchange):
    """Resolve the nearest unexpired NIFTY index future from Dhan's security master."""
    master = pd.read_csv("https://images.dhan.co/api-data/api-scrip-master.csv", low_memory=False)
    master.columns = master.columns.astype(str).str.strip()
    required = {"SEM_EXM_EXCH_ID", "SEM_INSTRUMENT_NAME", "SEM_SMST_SECURITY_ID", "SEM_EXPIRY_DATE"}
    missing = required - set(master.columns)
    if missing:
        raise RuntimeError(f"Dhan scrip master is missing required columns: {sorted(missing)}")
    ex = master["SEM_EXM_EXCH_ID"].astype(str).str.upper().str.strip()
    inst = master["SEM_INSTRUMENT_NAME"].astype(str).str.upper().str.strip()
    m = master[(ex == exchange.upper()) & (inst == "FUTIDX")].copy()
    if "SEM_SEGMENT" in m.columns:
        m = m[m["SEM_SEGMENT"].astype(str).str.upper().str.strip() == "D"]
    # Prefer the canonical underlying symbol; fall back to the display/trading symbol.
    symbol_cols = [c for c in ["SM_SYMBOL_NAME", "SEM_CUSTOM_SYMBOL", "SEM_TRADING_SYMBOL"] if c in m.columns]
    if not symbol_cols:
        raise RuntimeError("Dhan scrip master has no symbol/display columns for futures matching.")
    masks = []
    for col in symbol_cols:
        values = m[col].astype(str).str.upper().str.strip()
        masks.append(values.eq(symbol.upper()) | values.str.startswith(symbol.upper() + " "))
    matched = pd.Series(False, index=m.index)
    for mask in masks:
        matched = matched | mask
    m = m[matched].copy()
    if m.empty:
        counts = master[(ex == exchange.upper()) & (inst == "FUTIDX")].shape[0]
        raise RuntimeError(f"No {symbol} FUTIDX rows found in Dhan master for {exchange} (FUTIDX rows checked: {counts}).")
    m["_expiry"] = pd.to_datetime(m["SEM_EXPIRY_DATE"], errors="coerce", dayfirst=True)
    today = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None).normalize()
    m = m[m["_expiry"].notna() & (m["_expiry"] >= today)].sort_values("_expiry")
    if m.empty:
        raise RuntimeError(f"Dhan master contained {symbol} futures, but none had a valid unexpired expiry date.")
    z = m.iloc[0]
    return {
        "symbol": str(z.get("SEM_TRADING_SYMBOL") or z.get("SEM_CUSTOM_SYMBOL") or symbol),
        "security_id": str(z["SEM_SMST_SECURITY_ID"]),
        "exchange_segment": "NSE_FNO" if exchange.upper() == "NSE" else "BSE_FNO",
        "instrument_type": "FUTIDX", "kind": "INDEX",
        "lot_size": int(pd.to_numeric(z.get("SEM_LOT_UNITS", 1), errors="coerce") or 1)
    }
