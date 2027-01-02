import pandas as pd
import streamlit as st
from datetime import datetime, timedelta
from dhan_client import fetch_minutes
from engine import resample_candles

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


def select_option_expiry(expiries, today=None):
    """Use the current weekly expiry before expiry day; roll to the next on expiry day."""
    if today is None:
        today = pd.Timestamp.now(tz="Asia/Kolkata").date()
    elif isinstance(today, str):
        today = pd.Timestamp(today).date()
    elif isinstance(today, pd.Timestamp):
        today = today.date()
    parsed = sorted({pd.Timestamp(str(item)[:10]).date() for item in (expiries or []) if item and not pd.isna(pd.to_datetime(str(item)[:10], errors="coerce"))})
    eligible = [expiry for expiry in parsed if expiry > today]
    if not eligible:
        raise RuntimeError(f"No upcoming NIFTY option expiry after {today}.")
    return eligible[0].isoformat()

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
            "CE Bid Qty": ce.get("top_bid_quantity"), "CE Ask Qty": ce.get("top_ask_quantity"),
            "CE Security ID": ce.get("security_id"), "CE Delta": (ce.get("greeks") or {}).get("delta") if isinstance(ce.get("greeks"), dict) else ce.get("delta"),
            "PE LTP": pe.get("last_price"), "PE OI": pe.get("oi"), "PE Prev OI": pe.get("previous_oi"),
            "PE Vol": pe.get("volume"), "PE IV": pe.get("implied_volatility"),
            "PE Bid": pe.get("top_bid_price"), "PE Ask": pe.get("top_ask_price"),
            "PE Bid Qty": pe.get("top_bid_quantity"), "PE Ask Qty": pe.get("top_ask_quantity"),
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


def enrich_option_chain_snapshot(chain, spot, previous_snapshot=None, previous_context=None):
    """Add strike-wise intraday OI deltas and ATM volatility/straddle context."""
    x = chain.copy()
    for col in ("CE OI", "PE OI", "CE IV", "PE IV", "CE LTP", "PE LTP"):
        if col not in x:
            x[col] = float("nan")
        x[col] = pd.to_numeric(x[col], errors="coerce")
    x["CE Intraday OI Change"] = float("nan")
    x["PE Intraday OI Change"] = float("nan")
    matched = False
    if isinstance(previous_snapshot, pd.DataFrame) and not previous_snapshot.empty:
        prev = previous_snapshot.copy()
        if {"Strike", "CE OI", "PE OI"}.issubset(prev.columns):
            prev = prev.drop_duplicates("Strike").set_index("Strike")
            current = x.set_index("Strike")
            common = current.index.intersection(prev.index)
            if len(common):
                current.loc[common, "CE Intraday OI Change"] = current.loc[common, "CE OI"] - prev.loc[common, "CE OI"]
                current.loc[common, "PE Intraday OI Change"] = current.loc[common, "PE OI"] - prev.loc[common, "PE OI"]
                x = current.reset_index()
                matched = bool(x[["CE Intraday OI Change", "PE Intraday OI Change"]].dropna(how="any").shape[0])
    atm_iv = atm_straddle = None
    if spot is not None and pd.notna(spot) and float(spot) > 0 and not x.empty:
        idx = (x["Strike"] - float(spot)).abs().idxmin()
        row = x.loc[idx]
        ivs = [v for v in (row.get("CE IV"), row.get("PE IV")) if pd.notna(v) and v > 0]
        atm_iv = float(sum(ivs) / len(ivs)) if ivs else None
        premiums = [v for v in (row.get("CE LTP"), row.get("PE LTP")) if pd.notna(v) and v >= 0]
        atm_straddle = float(sum(premiums)) if len(premiums) == 2 else None
    prior_spot = (previous_context or {}).get("spot") if previous_context else None
    prior_iv = (previous_context or {}).get("atm_iv") if previous_context else None
    prior_straddle = (previous_context or {}).get("atm_straddle") if previous_context else None
    price_change = float(spot) - float(prior_spot) if spot is not None and prior_spot else None
    iv_change = atm_iv - float(prior_iv) if atm_iv is not None and prior_iv is not None else None
    straddle_change = atm_straddle - float(prior_straddle) if atm_straddle is not None and prior_straddle is not None else None
    return x, {
        "intraday_option_oi_available": matched,
        "intraday_ce_oi_change": float(x["CE Intraday OI Change"].sum()) if matched else None,
        "intraday_pe_oi_change": float(x["PE Intraday OI Change"].sum()) if matched else None,
        "atm_iv": atm_iv, "atm_straddle": atm_straddle,
        "atm_iv_change": iv_change, "atm_straddle_change": straddle_change,
        "snapshot_spot": float(spot) if spot is not None else None,
        "option_snapshot_read": "Strike-wise OI delta is available versus the prior successful same-session snapshot." if matched else "First successful snapshot for this session/expiry; intraday option OI delta will be available after the next successful refresh.",
        "volatility_read": "ATM IV and ATM straddle changes are measured against the prior successful snapshot." if iv_change is not None and straddle_change is not None else "ATM IV/straddle baseline is being established; no trend is inferred yet.",
        "atm_iv_direction": "RISING" if iv_change is not None and iv_change > 0 else "FALLING" if iv_change is not None and iv_change < 0 else "UNCHANGED / UNAVAILABLE",
        "atm_straddle_direction": "RISING" if straddle_change is not None and straddle_change > 0 else "FALLING" if straddle_change is not None and straddle_change < 0 else "UNCHANGED / UNAVAILABLE",
        "spot_snapshot_change": price_change,
    }


def analyse_chain(df, spot, spot_candles):
    """Conservative NIFTY signal engine using completed 5-minute candles.

    Dhan's previous_oi is a previous-session reference, not live intraday OI.
    It is therefore context only and never treated as a live buildup trigger.
    """
    x = df.copy()
    for col in ["CE OI", "PE OI", "CE Prev OI", "PE Prev OI", "CE Vol", "PE Vol"]:
        if col not in x: x[col] = 0
        x[col] = pd.to_numeric(x[col], errors="coerce").fillna(0)
    x["CE OI Change"] = x["CE OI"] - x["CE Prev OI"]
    x["PE OI Change"] = x["PE OI"] - x["PE Prev OI"]
    total_ce, total_pe = float(x["CE OI"].sum()), float(x["PE OI"].sum())
    pcr = total_pe / total_ce if total_ce > 0 else None
    if spot is None and spot_candles is not None and not spot_candles.empty:
        spot = float(spot_candles["close"].iloc[-1])
    if spot is None or spot_candles is None or spot_candles.empty:
        raise RuntimeError("No usable spot price/candles; signal suppressed.")

    # Use the strongest OI concentration on the correct side of spot.
    put_walls = x[(x["Strike"] < spot) & (x["PE OI"] > 0)].sort_values("PE OI", ascending=False)
    call_walls = x[(x["Strike"] > spot) & (x["CE OI"] > 0)].sort_values("CE OI", ascending=False)
    support = float(put_walls.iloc[0]["Strike"]) if not put_walls.empty else None
    resistance = float(call_walls.iloc[0]["Strike"]) if not call_walls.empty else None
    support_candidates = [{"strike": float(r["Strike"]), "oi": float(r["PE OI"])} for _, r in put_walls.head(3).iterrows()]
    resistance_candidates = [{"strike": float(r["Strike"]), "oi": float(r["CE OI"])} for _, r in call_walls.head(3).iterrows()]
    near = x.iloc[(x["Strike"] - spot).abs().argsort()[:7]]
    ce_change, pe_change = float(near["CE OI Change"].sum()), float(near["PE OI Change"].sum())
    ce_vol, pe_vol = float(near["CE Vol"].sum()), float(near["PE Vol"].sum())

    d = spot_candles.copy().sort_index()
    d = d[~d.index.duplicated(keep="last")]
    d = d[d.index.date == d.index[-1].date()]
    vol = d["volume"].clip(lower=0)
    vwap = float((((d["high"] + d["low"] + d["close"]) / 3) * vol).sum() / vol.sum()) if vol.sum() > 0 else None

    # Build 5-minute bars from Dhan minute candles, then keep only completed bars.
    bars_all, _ = resample_candles(d)
    # Blindly dropping the last bucket loses a valid completed bar at exact boundaries.
    if len(bars_all):
        idx_tz = bars_all.index.tz
        now = pd.Timestamp.now(tz=idx_tz) if idx_tz is not None else pd.Timestamp.now()
        bars = bars_all.loc[(bars_all.index + pd.Timedelta(minutes=5)) <= now].copy()
    else:
        bars = bars_all.copy()
    completed_count = len(bars)
    last_candle_age_seconds = None
    if len(d):
        latest_ts = d.index[-1]
        now_for_data = pd.Timestamp.now(tz=latest_ts.tz) if latest_ts.tz is not None else pd.Timestamp.now()
        last_candle_age_seconds = max(0.0, (now_for_data - latest_ts).total_seconds())
    data_fresh = last_candle_age_seconds is not None and last_candle_age_seconds <= 180
    latest_close = float(bars["close"].iloc[-1]) if completed_count else None
    ema_fast = float(bars["close"].ewm(span=9, adjust=False).mean().iloc[-1]) if completed_count >= 12 else None
    ema_slow = float(bars["close"].ewm(span=21, adjust=False).mean().iloc[-1]) if completed_count >= 25 else None

    atr = None
    if completed_count >= 15:
        pc = bars["close"].shift(1)
        tr = pd.concat([
            bars["high"] - bars["low"],
            (bars["high"] - pc).abs(),
            (bars["low"] - pc).abs()
        ], axis=1).max(axis=1)
        atr_val = tr.rolling(14, min_periods=14).mean().iloc[-1]
        if pd.notna(atr_val) and atr_val > 0:
            atr = float(atr_val)

    # Breakout must hold for two completed bars, not just a wick or one noisy close.
    prior = bars.iloc[:-2].tail(3) if completed_count >= 5 else bars.iloc[0:0]
    recent_high = float(prior["high"].max()) if len(prior) == 3 else None
    recent_low = float(prior["low"].min()) if len(prior) == 3 else None
    two = bars.tail(2)
    bull_break = recent_high is not None and len(two) == 2 and bool((two["close"] > recent_high).all())
    bear_break = recent_low is not None and len(two) == 2 and bool((two["close"] < recent_low).all())

    volume_ratio = None
    volume_ok = False
    if completed_count >= 21:
        baseline = float(bars["volume"].iloc[-21:-1].mean())
        current_volume = float(bars["volume"].iloc[-1])
        if baseline > 0:
            volume_ratio = current_volume / baseline
            volume_ok = volume_ratio >= 1.50

    price_up = completed_count >= 2 and float(bars["close"].iloc[-1]) > float(bars["close"].iloc[-2])
    price_down = completed_count >= 2 and float(bars["close"].iloc[-1]) < float(bars["close"].iloc[-2])
    intraday_oi_available = bool(
        "CE Intraday OI Change" in x and "PE Intraday OI Change" in x
        and x[["CE Intraday OI Change", "PE Intraday OI Change"]].dropna(how="any").shape[0] > 0
    )
    if intraday_oi_available:
        near_ce_intraday = float(pd.to_numeric(near["CE Intraday OI Change"], errors="coerce").fillna(0).sum())
        near_pe_intraday = float(pd.to_numeric(near["PE Intraday OI Change"], errors="coerce").fillna(0).sum())
        bull_oi = near_pe_intraday > 0 and near_pe_intraday > near_ce_intraday
        bear_oi = near_ce_intraday > 0 and near_ce_intraday > near_pe_intraday
        oi_read = ("Nearby PE OI added more than CE OI since the prior successful snapshot."
                   if price_up and bull_oi else
                   "Nearby CE OI added more than PE OI since the prior successful snapshot."
                   if price_down and bear_oi else
                   "Strike-wise intraday OI change is mixed or does not confirm price direction.")
    else:
        near_ce_intraday = near_pe_intraday = None
        bull_oi = bear_oi = False
        oi_read = "Intraday option OI baseline unavailable; waiting for a second successful same-session snapshot."

    # Require completed price history and a real intraday option-OI comparison.
    oi_reference_available = intraday_oi_available
    enough = (completed_count >= 25 and atr is not None and vwap is not None
              and pcr is not None and data_fresh and oi_reference_available)
    bull = {
        "above VWAP": latest_close is not None and vwap is not None and latest_close > vwap,
        "5m EMA trend up": ema_fast is not None and ema_slow is not None and ema_fast > ema_slow,
        "two-close breakout": bull_break,
        "PCR supportive": pcr is not None and pcr > 1.10,
        "volume expansion": volume_ok,
        "PE-side positioning": bull_oi,
    }
    bear = {
        "below VWAP": latest_close is not None and vwap is not None and latest_close < vwap,
        "5m EMA trend down": ema_fast is not None and ema_slow is not None and ema_fast < ema_slow,
        "two-close breakdown": bear_break,
        "PCR supportive": pcr is not None and pcr < 0.70,
        "volume expansion": volume_ok,
        "CE-side positioning": bear_oi,
    }
    bs, rs = sum(bool(v) for v in bull.values()), sum(bool(v) for v in bear.values())

    # High selectivity: all price/trend/volume gates plus at least one option-positioning check.
    long_ok = enough and bs >= 5 and bull["5m EMA trend up"] and bull_break and volume_ok
    short_ok = enough and rs >= 5 and bear["5m EMA trend down"] and bear_break and volume_ok
    entry = stop = t1 = t2 = None
    buffer = max(0.10 * atr, 0.5) if atr else None
    if long_ok and not short_ok:
        entry = recent_high + buffer
        stop, t1, t2 = entry - atr, entry + atr, entry + 2 * atr
        signal = "BUY CE — confirmed breakout"
        why = "Strict bullish confirmation: " + ", ".join(k for k, v in bull.items() if v)
    elif short_ok and not long_ok:
        entry = recent_low - buffer
        stop, t1, t2 = entry + atr, entry - atr, entry - 2 * atr
        signal = "BUY PE — confirmed breakdown"
        why = "Strict bearish confirmation: " + ", ".join(k for k, v in bear.items() if v)
    else:
        signal = "WAIT"
        if not enough:
            why = f"WAIT: need 25 completed 5-minute candles and valid ATR/VWAP/PCR (currently {completed_count}/25)."
        else:
            why = f"WAIT: strict confirmation not met (bull {bs}/6, bear {rs}/6); requires two completed closes beyond the range and 1.50x volume."
    trend = "BULLISH" if ema_fast is not None and ema_slow is not None and ema_fast > ema_slow else "BEARISH" if ema_fast is not None and ema_slow is not None and ema_fast < ema_slow else "SIDEWAYS / INSUFFICIENT DATA"

    # Watch levels are displayed separately and never promoted to active signals.
    bull_plan = {"entry": recent_high + buffer, "stop": recent_high + buffer - atr,
                 "target1": recent_high + buffer + atr, "target2": recent_high + buffer + 2 * atr} if recent_high is not None and atr and buffer else None
    bear_plan = {"entry": recent_low - buffer, "stop": recent_low - buffer + atr,
                 "target1": recent_low - buffer - atr, "target2": recent_low - buffer - 2 * atr} if recent_low is not None and atr and buffer else None
    return {
        "spot": spot, "vwap": vwap, "pcr": pcr, "support": support, "resistance": resistance, "support_candidates": support_candidates, "resistance_candidates": resistance_candidates,
        "bull_plan": bull_plan, "bear_plan": bear_plan,
        "ce_oi": total_ce, "pe_oi": total_pe, "near_ce_change": ce_change, "near_pe_change": pe_change,
        "near_ce_vol": ce_vol, "near_pe_vol": pe_vol, "oi_read": oi_read, "signal": signal, "why": why,
        "entry_level": entry, "stop_level": stop, "target1_level": t1, "target2_level": t2,
        "bull_score": bs, "bear_score": rs, "trend": trend, "recent_high": recent_high,
        "recent_low": recent_low, "atr": atr, "completed_5m_bars": completed_count,
        "volume_ratio": volume_ratio, "data_fresh": data_fresh, "last_candle_age_seconds": last_candle_age_seconds,
        "oi_reference_available": oi_reference_available, "intraday_ce_oi_change": near_ce_intraday, "intraday_pe_oi_change": near_pe_intraday, "bull_checks": bull, "bear_checks": bear
    }


def calculate_intraday_levels(candles, reference_price, chain=None, oi_candles=None, confirmation_candles=None, session_levels=None, volume_candles=None, max_stop_atr=1.0):
    """Build intraday levels from completed swings, volume, futures OI and option OI walls.

    Option-chain previous_oi is a prior-session reference, never treated as live intraday OI.
    """
    empty = {"buy_above": None, "buy_sl": None, "buy_target": None,
             "sell_below": None, "sell_sl": None, "sell_target": None,
             "atr": None, "volume_ratio": None, "volume_read": "Unavailable",
             "futures_oi_change": None, "futures_oi_read": "Unavailable",
             "ce_oi_wall": None, "pe_oi_wall": None, "buy_reason": None,
             "sell_reason": None, "reason": "Insufficient completed candles."}
    if candles is None or candles.empty or reference_price is None:
        return empty

    def completed_bars(frame):
        if frame is None or frame.empty:
            return pd.DataFrame()
        z = frame.copy().sort_index()
        z = z[~z.index.duplicated(keep="last")]
        z = z[z.index.date == z.index[-1].date()]
        all_bars, _ = resample_candles(z)
        # resample_candles intentionally aggregates OHLCV only; preserve the latest
        # minute-level futures OI in each 5-minute bucket separately.
        if "open_interest" in z and not all_bars.empty:
            oi_5m = pd.to_numeric(z["open_interest"], errors="coerce").resample(
                "5min", origin="start_day", offset="15min", label="left", closed="left"
            ).last()
            all_bars["open_interest"] = oi_5m.reindex(all_bars.index)
        if all_bars.empty:
            return all_bars
        tz0 = all_bars.index.tz
        now0 = pd.Timestamp.now(tz=tz0) if tz0 is not None else pd.Timestamp.now()
        return all_bars.loc[(all_bars.index + pd.Timedelta(minutes=5)) <= now0].tail(48).copy()

    bars = completed_bars(candles)
    if len(bars) < 12:
        empty["reason"] = f"Need 12 completed 5-minute candles; have {len(bars)}."
        return empty
    latest_minute = candles.index.max()
    now_minute = pd.Timestamp.now(tz=latest_minute.tz) if latest_minute.tz is not None else pd.Timestamp.now()
    candle_age = max(0.0, (now_minute - latest_minute).total_seconds())
    if candle_age > 240:
        empty["reason"] = f"Market candle data is stale ({candle_age:.0f}s old); signals are suppressed until fresh data arrives."
        empty["data_fresh"] = False
        empty["last_candle_age_seconds"] = candle_age
        return empty
    pc = bars["close"].shift(1)
    tr = pd.concat([bars["high"]-bars["low"], (bars["high"]-pc).abs(),
                    (bars["low"]-pc).abs()], axis=1).max(axis=1)
    atr_value = tr.rolling(14, min_periods=10).mean().iloc[-1]
    if pd.isna(atr_value) or atr_value <= 0:
        empty["reason"] = "ATR is not ready."
        return empty
    atr, price = float(atr_value), float(reference_price)
    max_gap = min(1.5 * atr, price * 0.0035)
    highs, lows = bars["high"].to_numpy(), bars["low"].to_numpy()
    swing_highs, swing_lows = [], []
    for i in range(2, len(bars)-2):
        if highs[i] >= max(highs[i-2:i]) and highs[i] > max(highs[i+1:i+3]):
            swing_highs.append((i, float(highs[i])))
        if lows[i] <= min(lows[i-2:i]) and lows[i] < min(lows[i+1:i+3]):
            swing_lows.append((i, float(lows[i])))
    # Select nearby completed 5m swing levels around LIVE spot, not only levels
    # that remain unbroken relative to the previous close. This keeps a recently
    # crossed level visible for context/retest while trigger status still requires
    # a fresh completed-candle cross below.
    prior_completed_close = float(bars["close"].iloc[-2])
    current_completed_close = float(bars["close"].iloc[-1])
    # Search a little wider for the nearest usable structure. The old 1.5 ATR
    # search could return no candidates in a fast trend even when a recent
    # completed 5m range edge was visible on the chart.
    candidate_gap = max(max_gap, min(1.5 * atr, price * 0.0035))
    lower_edge = price - candidate_gap
    upper_edge = price + candidate_gap
    upper = [(i, v) for i, v in swing_highs if price <= v <= upper_edge]
    lower = [(i, v) for i, v in swing_lows if lower_edge <= v <= price]

    # Session references are confirmation/context only; they never create triggers, stops or targets.
    refs = session_levels or {}
    def ref_value(name):
        try:
            value = float(refs.get(name))
            return value if pd.notna(value) and value > 0 else None
        except (TypeError, ValueError):
            return None
    # If no confirmed pivot is nearby, use a recent completed 5m range edge.
    # Exclude the latest candle so the level is not simply the current candle's extreme.
    recent_range = bars.iloc[-7:-1] if len(bars) >= 7 else bars.iloc[:-1]
    if not upper and not recent_range.empty:
        v = float(recent_range["high"].max())
        if price <= v <= upper_edge:
            upper = [(len(bars)-2, v)]
    if not lower and not recent_range.empty:
        v = float(recent_range["low"].min())
        if lower_edge <= v <= price:
            lower = [(len(bars)-2, v)]

    result = dict(empty)
    result["atr"] = atr

    # Prefer futures traded volume for confirmation when available; otherwise use this instrument.
    vol_source = volume_candles if volume_candles is not None else confirmation_candles
    vol_bars = completed_bars(vol_source) if vol_source is not None else pd.DataFrame()
    if vol_bars.empty and volume_candles is None:
        vol_bars = bars
    volume_feed_fresh = False
    if vol_source is not None and not vol_source.empty:
        volume_ts = vol_source.index.max()
        volume_now = pd.Timestamp.now(tz=volume_ts.tz) if volume_ts.tz is not None else pd.Timestamp.now()
        volume_feed_fresh = (volume_now - volume_ts).total_seconds() <= 240
    elif volume_candles is None:
        volume_feed_fresh = True
    if len(vol_bars) >= 21 and volume_feed_fresh:
        baseline = float(vol_bars["volume"].iloc[-21:-1].mean())
        latest_vol = float(vol_bars["volume"].iloc[-1])
        if baseline > 0:
            result["volume_ratio"] = latest_vol / baseline
    vr = result["volume_ratio"]
    result["volume_read"] = ("Strong participation" if vr is not None and vr >= 1.25 else
                             "Light participation" if vr is not None and vr < 0.80 else
                             "Normal participation" if vr is not None else "Volume baseline unavailable")

    # Futures OI is genuinely intraday only when Dhan returns a time series of OI candles.
    oi_bars = completed_bars(oi_candles) if oi_candles is not None else pd.DataFrame()
    oi_feed_fresh = False
    if oi_candles is not None and not oi_candles.empty:
        oi_ts = oi_candles.index.max()
        oi_now = pd.Timestamp.now(tz=oi_ts.tz) if oi_ts.tz is not None else pd.Timestamp.now()
        oi_feed_fresh = (oi_now - oi_ts).total_seconds() <= 240
    if oi_feed_fresh and not oi_bars.empty and "open_interest" in oi_bars and len(oi_bars) >= 2:
        oi_series = pd.to_numeric(oi_bars["open_interest"], errors="coerce").dropna()
        if len(oi_series) >= 2:
            oi_delta = float(oi_series.iloc[-1] - oi_series.iloc[-2])
            price_delta = float(oi_bars["close"].iloc[-1] - oi_bars["close"].iloc[-2])
            result["futures_oi_change"] = oi_delta
            result["futures_oi_read"] = (
                "Price up + futures OI up (long build-up clue)" if price_delta > 0 and oi_delta > 0 else
                "Price down + futures OI up (short build-up clue)" if price_delta < 0 and oi_delta > 0 else
                "Price up + futures OI down (short-covering clue)" if price_delta > 0 and oi_delta < 0 else
                "Price down + futures OI down (long-unwinding clue)" if price_delta < 0 and oi_delta < 0 else
                "Futures OI/price mixed or unchanged"
            )

    # Current option OI gives concentration walls; previous_oi is not intraday history.
    if chain is not None and not chain.empty and "Strike" in chain:
        x = chain.copy()
        for c in ["CE OI", "PE OI"]:
            if c not in x: x[c] = 0
            x[c] = pd.to_numeric(x[c], errors="coerce").fillna(0)
        above = x[(x["Strike"] > price) & (x["Strike"] <= price + max_gap)]
        below = x[(x["Strike"] < price) & (x["Strike"] >= price - max_gap)]
        if not above.empty and above["CE OI"].max() > 0:
            result["ce_oi_wall"] = float(above.loc[above["CE OI"].idxmax(), "Strike"])
        if not below.empty and below["PE OI"].max() > 0:
            result["pe_oi_wall"] = float(below.loc[below["PE OI"].idxmax(), "Strike"])

    # HH/HL and LH/LL are context; OI is a confirmation clue, not a guaranteed direction.
    recent = bars.tail(8)
    rising_structure = (len(recent) >= 6 and float(recent["high"].tail(3).mean()) >
                        float(recent["high"].head(3).mean()) and
                        float(recent["low"].tail(3).mean()) > float(recent["low"].head(3).mean()))
    falling_structure = (len(recent) >= 6 and float(recent["high"].tail(3).mean()) <
                         float(recent["high"].head(3).mean()) and
                         float(recent["low"].tail(3).mean()) < float(recent["low"].head(3).mean()))
    vol_support = vr is None or vr >= 0.80
    oi_read = result["futures_oi_read"]
    buy_oi_support = "long build-up" in oi_read or "short-covering" in oi_read
    sell_oi_support = "short build-up" in oi_read or "long-unwinding" in oi_read

    # Nearby option OI walls can be a target only if they are beyond the trigger.
    buy_trigger = sell_trigger = None
    buy_target = sell_target = None
    if upper:
        swing_i, swing = min(upper, key=lambda item: item[1])
        buy_trigger = swing + max(0.05 * atr, 0.5)
        # Anchor the stop to the nearest recent completed 5m swing low.
        # Older session pivots can create an unnecessarily wide stop and hide
        # an otherwise useful nearby breakout level.
        recent_prior_lows = [v for i, v in swing_lows
                             if i >= max(0, len(bars) - 13) and v < buy_trigger]
        if recent_prior_lows:
            structural_low = max(recent_prior_lows)
        else:
            # Use the nearest completed 5m support from the recent intraday window,
            # including pullbacks after the resistance pivot.
            local_lows = bars["low"].tail(8)
            below_trigger = local_lows[local_lows < buy_trigger]
            structural_low = float(below_trigger.max()) if not below_trigger.empty else None
        buy_stop = (structural_low - max(0.03 * atr, 0.5)) if structural_low is not None else None
        buy_risk = buy_trigger - buy_stop if buy_stop is not None else float("inf")
        targets = [v for _, v in swing_highs if v > buy_trigger]
        # A nearby OI wall is not automatically a usable target. Require enough
        # room to cover at least the structural risk and a meaningful fraction of ATR.
        min_buy_room = max(0.75 * atr, buy_risk) if buy_risk > 0 else 0.75 * atr
        usable_targets = [v for v in targets if min_buy_room <= v - buy_trigger <= max_gap]
        provisional_buy_target = buy_trigger + 2.0 * buy_risk if buy_risk > 0 else None
        if provisional_buy_target is not None and provisional_buy_target - buy_trigger > 2.0 * atr:
            provisional_buy_target = None
        buy_target = min(usable_targets) if usable_targets else provisional_buy_target
        buy_target_type = "5m swing target" if usable_targets else "provisional 2R target"
        buy_blockers = []
        if buy_risk <= 0: buy_blockers.append("structural stop is not valid")
        if buy_risk > max_stop_atr * atr: buy_blockers.append(f"structural stop is too wide ({buy_risk:.2f} points; maximum {max_stop_atr:.2f} ATR)")
        if buy_target is None: buy_blockers.append(f"next upside level is too close or too far; need at least {min_buy_room:.2f} points of room")
        if not vol_support: buy_blockers.append("latest volume is below 0.80x its 20-bar average")
        if buy_risk > 0 and buy_risk <= max_stop_atr * atr:
            # Keep the advance plan visible before breakout; volume is confirmation context,
            # not a reason to hide a structurally valid level.
            result.update({"buy_above": buy_trigger, "buy_sl": buy_stop, "buy_target": buy_target, "buy_target_type": buy_target_type})
            oi_text = oi_read if oi_read != "Unavailable" else "futures OI history unavailable"
            result["buy_reason"] = ("HH/HL structure present" if rising_structure else "HH/HL structure not confirmed")
            result["buy_reason"] += (f"; futures volume {vr:.2f}x" if vr is not None else "; volume baseline unavailable")
            if not vol_support:
                result["buy_reason"] += "; volume is weak — wait for participation confirmation."
            result["buy_reason"] += f"; {oi_text}; target: {buy_target_type}."
            if buy_target_type == "provisional 2R target":
                result["buy_reason"] += "; replace with the next valid 5m swing target when confirmed."
        else:
            result["buy_reason"] = "BUY levels withheld: " + "; ".join(buy_blockers or ["confirmation incomplete"])
    else:
        result["buy_reason"] = "BUY levels withheld: no confirmed swing high within the nearby intraday range."

    if lower:
        swing_i, swing = max(lower, key=lambda item: item[1])
        sell_trigger = swing - max(0.05 * atr, 0.5)
        # Mirror the BUY logic: use the nearest recent completed 5m swing high.
        recent_prior_highs = [v for i, v in swing_highs
                              if i >= max(0, len(bars) - 13) and v > sell_trigger]
        if recent_prior_highs:
            structural_high = min(recent_prior_highs)
        else:
            # Use the nearest completed 5m resistance from the recent intraday window,
            # including rebounds after the support pivot.
            local_highs = bars["high"].tail(8)
            above_trigger = local_highs[local_highs > sell_trigger]
            structural_high = float(above_trigger.min()) if not above_trigger.empty else None
        sell_stop = (structural_high + max(0.03 * atr, 0.5)) if structural_high is not None else None
        sell_risk = sell_stop - sell_trigger if sell_stop is not None else float("inf")
        targets = [v for _, v in swing_lows if v < sell_trigger]
        min_sell_room = max(0.75 * atr, sell_risk) if sell_risk > 0 else 0.75 * atr
        usable_targets = [v for v in targets if min_sell_room <= sell_trigger - v <= max_gap]
        provisional_sell_target = sell_trigger - 2.0 * sell_risk if sell_risk > 0 else None
        if provisional_sell_target is not None and sell_trigger - provisional_sell_target > 2.0 * atr:
            provisional_sell_target = None
        sell_target = max(usable_targets) if usable_targets else provisional_sell_target
        sell_target_type = "5m swing target" if usable_targets else "provisional 2R target"
        sell_blockers = []
        if sell_risk <= 0: sell_blockers.append("structural stop is not valid")
        if sell_risk > max_stop_atr * atr: sell_blockers.append(f"structural stop is too wide ({sell_risk:.2f} points; maximum {max_stop_atr:.2f} ATR)")
        if sell_target is None: sell_blockers.append(f"next downside level is too close or too far; need at least {min_sell_room:.2f} points of room")
        if not vol_support: sell_blockers.append("latest volume is below 0.80x its 20-bar average")
        if sell_risk > 0 and sell_risk <= max_stop_atr * atr:
            # Keep the advance plan visible before breakdown; volume is confirmation context,
            # not a reason to hide a structurally valid level.
            result.update({"sell_below": sell_trigger, "sell_sl": sell_stop, "sell_target": sell_target, "sell_target_type": sell_target_type})
            oi_text = oi_read if oi_read != "Unavailable" else "futures OI history unavailable"
            result["sell_reason"] = ("LH/LL structure present" if falling_structure else "LH/LL structure not confirmed")
            result["sell_reason"] += (f"; futures volume {vr:.2f}x" if vr is not None else "; volume baseline unavailable")
            if not vol_support:
                result["sell_reason"] += "; volume is weak — wait for participation confirmation."
            result["sell_reason"] += f"; {oi_text}; target: {sell_target_type}."
            if sell_target_type == "provisional 2R target":
                result["sell_reason"] += "; replace with the next valid 5m swing target when confirmed."
        else:
            result["sell_reason"] = "SELL levels withheld: " + "; ".join(sell_blockers or ["confirmation incomplete"])
    else:
        result["sell_reason"] = "SELL levels withheld: no confirmed swing low within the nearby intraday range."

    result["structure_5m"] = (
        "Rising" if rising_structure else "Falling" if falling_structure else "Mixed"
    )

    # Confirmation context: 15m structure, spot/futures alignment, OI and session references.
    confirm_bars = completed_bars(confirmation_candles) if confirmation_candles is not None else bars
    if confirm_bars.empty:
        confirm_bars = bars
    fifteen = confirm_bars.resample("15min", label="left", closed="left").agg(
        {"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna()
    if len(fifteen) >= 4:
        result["structure_15m"] = (
            "15m rising structure" if fifteen["high"].iloc[-2] > fifteen["high"].iloc[-4]
            and fifteen["low"].iloc[-2] > fifteen["low"].iloc[-4] else
            "15m falling structure" if fifteen["high"].iloc[-2] < fifteen["high"].iloc[-4]
            and fifteen["low"].iloc[-2] < fifteen["low"].iloc[-4] else "15m structure mixed"
        )
    else:
        result["structure_15m"] = "15m confirmation unavailable"
    result["session_context"] = {
        "PDH": ref_value("previous_high"), "PDL": ref_value("previous_low"),
        "Prev close": ref_value("previous_close"), "Today open": ref_value("today_open"),
        "Today high": ref_value("today_high"), "Today low": ref_value("today_low")
    }
    # State is based on completed 5m candle crossing the structural trigger.
    last_close = float(bars["close"].iloc[-1])
    prior_close = float(bars["close"].iloc[-2])
    near_distance = max(0.35 * atr, 2.0)
    buy_level, sell_level = result["buy_above"], result["sell_below"]
    result["buy_state"] = "WAITING"
    result["sell_state"] = "WAITING"
    if buy_level is not None:
        if prior_close < buy_level <= last_close:
            result["buy_state"] = "TRIGGERED"
        elif last_close < buy_level and abs(price - buy_level) <= near_distance:
            result["buy_state"] = "APPROACHING"
        elif last_close >= buy_level:
            result["buy_state"] = "ALREADY ABOVE — WAIT RETEST"
    if sell_level is not None:
        if prior_close > sell_level >= last_close:
            result["sell_state"] = "TRIGGERED"
        elif last_close > sell_level and abs(price - sell_level) <= near_distance:
            result["sell_state"] = "APPROACHING"
        elif last_close <= sell_level:
            result["sell_state"] = "ALREADY BELOW — WAIT RETEST"
    result["buy_confirmations"] = {
        "15m": result["structure_15m"],
        "volume": result["volume_read"],
        "futures OI": result["futures_oi_read"],
        "options OI resistance": result["ce_oi_wall"],
        "session references": result["session_context"]
    }
    result["sell_confirmations"] = {
        "15m": result["structure_15m"],
        "volume": result["volume_read"],
        "futures OI": result["futures_oi_read"],
        "options OI support": result["pe_oi_wall"],
        "session references": result["session_context"]
    }
    if result["buy_above"] is None and result["sell_below"] is None:
        result["reason"] = (
            "No levels passed the structural-risk filter. "
            f"Nearby 5m swing candidates: BUY={len(upper)}, SELL={len(lower)}; "
            f"maximum stop distance={max_stop_atr:.2f} ATR. "
            "Check BUY/SELL reasons below; levels are withheld rather than inventing a wide stop."
        )
    else:
        result["reason"] = "5-minute swings set levels; 15-minute structure, spot/futures, volume, OI and session references confirm or warn. Trigger requires a completed 5-minute close through the level."
    return result

def select_option_contract(chain, signal, spot):
    """Select a liquid near-ATM option; premium levels are indicative, not execution instructions."""
    if not isinstance(signal, str) or not (signal.startswith("BUY CE") or signal.startswith("BUY PE")):
        return None
    side = "CE" if signal.startswith("BUY CE") else "PE"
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
    rows=rows[(rows["spread_pct"]<=0.03)&(rows[f"{side} Vol"].fillna(0)>0)&(rows[f"{side} OI"].fillna(0)>0)]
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
        "entry_premium":entry,
        "risk_note":"Indicative quote only. No premium stop or target is prescribed because option premiums can change sharply with volatility, time decay and spreads."}


def resolve_near_future(symbol, exchange, instrument_name="FUTIDX"):
    """Resolve the nearest unexpired NIFTY index future from Dhan's security master."""
    master = pd.read_csv("https://images.dhan.co/api-data/api-scrip-master.csv", low_memory=False)
    master.columns = master.columns.astype(str).str.strip()
    required = {"SEM_EXM_EXCH_ID", "SEM_INSTRUMENT_NAME", "SEM_SMST_SECURITY_ID", "SEM_EXPIRY_DATE"}
    missing = required - set(master.columns)
    if missing:
        raise RuntimeError(f"Dhan scrip master is missing required columns: {sorted(missing)}")
    ex = master["SEM_EXM_EXCH_ID"].astype(str).str.upper().str.strip()
    inst = master["SEM_INSTRUMENT_NAME"].astype(str).str.upper().str.strip()
    m = master[(ex == exchange.upper()) & (inst == instrument_name.upper())].copy()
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
        counts = master[(ex == exchange.upper()) & (inst == instrument_name.upper())].shape[0]
        raise RuntimeError(f"No {symbol} {instrument_name} rows found in Dhan master for {exchange} (FUTIDX rows checked: {counts}).")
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
        "instrument_type": instrument_name.upper(), "kind": "INDEX" if instrument_name.upper() == "FUTIDX" else "STOCK",
        "lot_size": int(pd.to_numeric(z.get("SEM_LOT_UNITS", 1), errors="coerce") or 1)
    }


def prepare_historical_swing_levels(candles, reference_price, lookback_sessions=10):
    """Prepare fixed prior-session swing zones; today's candles only update status."""
    empty = {"buy_above": None, "buy_sl": None, "buy_target": None,
             "sell_below": None, "sell_sl": None, "sell_target": None,
             "buy_state": "UNAVAILABLE", "sell_state": "UNAVAILABLE",
             "buy_reason": "No confirmed historical swing level.",
             "sell_reason": "No confirmed historical swing level.",
             "volume_ratio": None, "volume_read": "Unavailable", "atr": None,
             "structure_15m": "Unavailable", "structure_5m": "Unavailable",
             "historical_levels": [], "reason": "Insufficient prior-session candles."}
    if candles is None or candles.empty or reference_price is None:
        return empty
    z = candles.copy().sort_index()
    z = z[~z.index.duplicated(keep="last")]
    if z.index.tz is None:
        z.index = z.index.tz_localize("Asia/Kolkata")
    else:
        z.index = z.index.tz_convert("Asia/Kolkata")
    today = pd.Timestamp.now(tz="Asia/Kolkata").date()
    prior = z[z.index.date < today]
    if prior.empty:
        empty["reason"] = "Waiting for previous-session history; today's candles are not used to build levels."
        return empty
    sessions = sorted(set(prior.index.date))[-max(1, int(lookback_sessions)):]
    prior = prior[[ts.date() in sessions for ts in prior.index]]
    found = []
    # Confirm pivots with one completed bar on either side. Evaluate each
    # timeframe separately within each session to avoid overnight gaps.
    for minutes, weight in ((15, 1.0), (30, 1.5), (60, 2.0)):
        for session_date, day in prior.groupby(prior.index.date):
            day = day.between_time("09:15", "15:30")
            if day.empty:
                continue
            bars = day.resample(f"{minutes}min", origin="start_day", offset="15min",
                                label="left", closed="left").agg(
                {"open":"first", "high":"max", "low":"min",
                 "close":"last", "volume":"sum"}).dropna(subset=["high", "low", "close"])
            if len(bars) < 3:
                continue
            highs, lows = bars["high"].to_numpy(), bars["low"].to_numpy()
            for i in range(1, len(bars)-1):
                if highs[i] > highs[i-1] and highs[i] >= highs[i+1]:
                    found.append({"price": float(highs[i]), "kind":"high",
                                  "tf":minutes, "weight":weight, "date":str(session_date)})
                if lows[i] < lows[i-1] and lows[i] <= lows[i+1]:
                    found.append({"price": float(lows[i]), "kind":"low",
                                  "tf":minutes, "weight":weight, "date":str(session_date)})
    if not found:
        empty["reason"] = "No confirmed 15m/30m/1h swing pivots found in the available prior sessions."
        return empty

    zones = []
    tolerance = max(0.01, float(reference_price) * 0.00015)
    for item in sorted(found, key=lambda x:x["price"]):
        match = next((g for g in zones if g["kind"] == item["kind"]
                      and abs(g["price"] - item["price"]) <= tolerance), None)
        if match is None:
            zones.append(dict(item))
        elif (item["weight"], item["date"]) > (match["weight"], match["date"]):
            match.update(item)

    price = float(reference_price)
    highs = sorted((g for g in zones if g["kind"] == "high"), key=lambda x:x["price"])
    lows = sorted((g for g in zones if g["kind"] == "low"), key=lambda x:x["price"])
    above = [g for g in highs if g["price"] > price]
    below = [g for g in lows if g["price"] < price]
    result = dict(empty)
    result["historical_levels"] = sorted(zones, key=lambda x:x["price"])
    result["reason"] = "Fixed levels use confirmed prior-session swings only; today's candles do not move them."
    result["buy_state"] = "WAITING"
    result["sell_state"] = "WAITING"

    if above:
        entry_zone = above[0]
        entry = entry_zone["price"]
        stops = [g for g in lows if g["price"] < entry]
        targets = [g for g in highs if g["price"] > entry]
        stop = max(stops, key=lambda g:g["price"]) if stops else None
        target = min(targets, key=lambda g:g["price"]) if targets else None
        if stop and target and stop["price"] < price < entry < target["price"]:
            result.update({"buy_above":entry, "buy_sl":stop["price"], "buy_target":target["price"],
                           "buy_reason":f"Prior-session {entry_zone['tf']}m confirmed swing high; stop and target use historical swing zones."})
        else:
            result["buy_reason"] = "A swing high exists, but a complete historical stop/target structure is not available."

    if below:
        entry_zone = below[-1]
        entry = entry_zone["price"]
        stops = [g for g in highs if g["price"] > entry]
        targets = [g for g in lows if g["price"] < entry]
        stop = min(stops, key=lambda g:g["price"]) if stops else None
        target = max(targets, key=lambda g:g["price"]) if targets else None
        if stop and target and target["price"] < entry < price < stop["price"]:
            result.update({"sell_below":entry, "sell_sl":stop["price"], "sell_target":target["price"],
                           "sell_reason":f"Prior-session {entry_zone['tf']}m confirmed swing low; stop and target use historical swing zones."})
        else:
            result["sell_reason"] = "A swing low exists, but a complete historical stop/target structure is not available."

    today_data = z[z.index.date == today]
    if not today_data.empty:
        bars = today_data.resample("5min", origin="start_day", offset="15min",
                                   label="left", closed="left").agg(
            {"open":"first", "high":"max", "low":"min", "close":"last",
             "volume":"sum"}).dropna(subset=["close"])
        bars = bars[(bars.index + pd.Timedelta(minutes=5)) <= pd.Timestamp.now(tz="Asia/Kolkata")]
        if len(bars) >= 2:
            previous, last = float(bars["close"].iloc[-2]), float(bars["close"].iloc[-1])
            for side, level_key, state_key in (("buy","buy_above","buy_state"),
                                                ("sell","sell_below","sell_state")):
                level = result[level_key]
                if level is None:
                    continue
                if side == "buy":
                    state = ("TRIGGERED" if previous < level <= last else
                             "ALREADY ABOVE — WAIT RETEST" if last >= level else
                             "APPROACHING" if abs(price-level) <= max(10, price*0.0005) else "WAITING")
                else:
                    state = ("TRIGGERED" if previous > level >= last else
                             "ALREADY BELOW — WAIT RETEST" if last <= level else
                             "APPROACHING" if abs(price-level) <= max(10, price*0.0005) else "WAITING")
                result[state_key] = state
    return result


def _manual_oi_num(value):
    try:
        number = float(value)
        return number if pd.notna(number) else None
    except (TypeError, ValueError):
        return None


def _manual_normal_cdf(value):
    import math
    return 0.5 * (1.0 + math.erf(float(value) / (2.0 ** 0.5)))


def _manual_expiry_pop(spot, breakevens, iv_pct, years):
    import math
    if not iv_pct or iv_pct <= 0 or years <= 0:
        return None
    sigma = iv_pct / 100.0
    drift = -0.5 * sigma * sigma * years
    deviation = sigma * math.sqrt(years)

    def below(level):
        if level <= 0:
            return 0.0
        z = (math.log(level / spot) - drift) / deviation
        return _manual_normal_cdf(z)

    if len(breakevens) == 1:
        be = breakevens[0]
        return below(be) if be < spot else 1.0 - below(be)
    lower, upper = sorted(breakevens[:2])
    return max(0.0, min(1.0, below(lower) + 1.0 - below(upper)))


def analyse_manual_oi_strategy(chain, spot, direction, expiry):
    """Rank OI-placed defined-risk credit spreads using IV-implied expiry POP."""
    if chain is None or chain.empty or spot is None or float(spot) <= 0:
        return {"status": "unavailable", "reason": "A valid live option chain and underlying price are required."}

    x = chain.copy()
    x["Strike"] = pd.to_numeric(x["Strike"], errors="coerce")
    for side in ("CE", "PE"):
        for suffix in ("OI", "Prev OI", "Vol", "IV", "LTP", "Bid", "Ask"):
            col = f"{side} {suffix}"
            if col not in x:
                x[col] = float("nan")
            x[col] = pd.to_numeric(x[col], errors="coerce")
    x = x.dropna(subset=["Strike"]).sort_values("Strike").reset_index(drop=True)
    if len(x) < 5:
        return {"status": "unavailable", "reason": "Too few option strikes for a defined-risk spread."}

    x["CE OI Change"] = x["CE OI"] - x["CE Prev OI"]
    x["PE OI Change"] = x["PE OI"] - x["PE Prev OI"]
    total_ce = float(x["CE OI"].fillna(0).sum())
    total_pe = float(x["PE OI"].fillna(0).sum())
    pcr = total_pe / total_ce if total_ce > 0 else None

    atm_idx = (x["Strike"] - float(spot)).abs().idxmin()
    atm = x.loc[atm_idx]
    atm_strike = float(atm["Strike"])
    atm_ivs = [v for v in (_manual_oi_num(atm["CE IV"]), _manual_oi_num(atm["PE IV"])) if v and v > 0]
    atm_iv = sum(atm_ivs) / len(atm_ivs) if atm_ivs else None
    ce_ltp, pe_ltp = _manual_oi_num(atm["CE LTP"]), _manual_oi_num(atm["PE LTP"])
    atm_straddle = ce_ltp + pe_ltp if ce_ltp is not None and pe_ltp is not None else None

    pain = []
    for settlement in x["Strike"]:
        call_pain = ((settlement - x["Strike"]).clip(lower=0) * x["CE OI"].fillna(0)).sum()
        put_pain = ((x["Strike"] - settlement).clip(lower=0) * x["PE OI"].fillna(0)).sum()
        pain.append(float(call_pain + put_pain))
    max_pain = float(x.loc[int(pd.Series(pain).idxmin()), "Strike"]) if pain else None

    below, above = x[x["Strike"] < float(spot)], x[x["Strike"] > float(spot)]
    support = float(below.loc[below["PE OI"].idxmax(), "Strike"]) if not below.empty and below["PE OI"].fillna(0).max() > 0 else None
    resistance = float(above.loc[above["CE OI"].idxmax(), "Strike"]) if not above.empty and above["CE OI"].fillna(0).max() > 0 else None

    warnings = []
    if atm_iv is None:
        warnings.append("ATM IV unavailable; probability of profit is not calculated.")
    if "CE Intraday OI Change" not in x or "PE Intraday OI Change" not in x:
        warnings.append("Intraday OI baseline is unavailable. Previous-session OI is not treated as live buildup.")
    years = max(60.0, (pd.Timestamp(str(expiry)[:10] + " 15:30:00", tz="Asia/Kolkata") -
                        pd.Timestamp.now(tz="Asia/Kolkata")).total_seconds()) / (365 * 24 * 60 * 60)
    strikes = sorted(set(float(v) for v in x["Strike"]))
    ranked = []

    def option_quote(side, strike):
        match = x.loc[x["Strike"] == float(strike)]
        if match.empty:
            return None
        row = match.iloc[0]
        bid = _manual_oi_num(row[f"{side} Bid"])
        ask = _manual_oi_num(row[f"{side} Ask"])
        ltp = _manual_oi_num(row[f"{side} LTP"])
        volume = _manual_oi_num(row[f"{side} Vol"])
        oi = _manual_oi_num(row[f"{side} OI"])
        bid_qty = _manual_oi_num(row.get(f"{side} Bid Qty"))
        ask_qty = _manual_oi_num(row.get(f"{side} Ask Qty"))
        if (bid is None or ask is None or ltp is None or bid <= 0 or ask < bid or ltp <= 0
                or volume is None or oi is None or bid_qty is None or ask_qty is None
                or volume <= 0 or oi <= 0 or bid_qty <= 0 or ask_qty <= 0):
            return None
        mid = (bid + ask) / 2.0
        spread_pct = (ask - bid) / mid * 100 if mid > 0 else 999
        if spread_pct > 8:
            return None
        return mid

    def add_credit_spread(title, side, short_k, hedge_k, rationale):
        short_mid = option_quote(side, short_k)
        hedge_mid = option_quote(side, hedge_k)
        if short_mid is None or hedge_mid is None:
            return
        credit = short_mid - hedge_mid
        width = abs(short_k - hedge_k)
        max_loss = width - credit
        if credit <= 0 or credit >= width or max_loss <= 0:
            return
        breakeven = short_k - credit if side == "PE" else short_k + credit
        pop = _manual_expiry_pop(float(spot), [breakeven], atm_iv, years)
        if pop is None or credit / max_loss < 0.08:
            return
        ranked.append({
            "name": title, "max_profit": credit, "max_loss": max_loss,
            "breakevens": [breakeven], "pop_pct": pop * 100,
            "reward_risk": credit / max_loss,
            "legs_text": f"Sell {side} {short_k:.0f} · Buy {side} {hedge_k:.0f} · Net credit ≈ {credit:.2f} points",
            "rationale": rationale + f" Modelled reward/risk {credit / max_loss:.2f}:1; midpoint quotes.",
            "assumptions": "POP is an IV-implied expiry estimate under a lognormal, zero-drift and constant-volatility model. Not backtested or guaranteed; excludes charges, slippage, IV skew changes and early exits. Values are per underlying unit before lot multiplier."
        })


    def option_prices(side, strike):
        match = x.loc[x["Strike"] == float(strike)]
        if match.empty:
            return None
        row = match.iloc[0]
        bid, ask = _manual_oi_num(row.get(f"{side} Bid")), _manual_oi_num(row.get(f"{side} Ask"))
        mid = option_quote(side, strike)
        return {"bid": bid, "ask": ask, "mid": mid} if mid is not None else None

    def add_long_option(title, side, strike, rationale):
        q = option_prices(side, strike)
        if q is None or atm_iv is None:
            return
        debit = q["ask"]
        be = strike + debit if side == "CE" else strike - debit
        pop = _manual_expiry_pop(float(spot), [be], atm_iv, years)
        if pop is None:
            return
        ranked.append({"name": title, "max_profit": None, "max_loss": debit,
            "breakevens": [be], "pop_pct": pop * 100, "reward_risk": pop / max(debit, 0.01),
            "legs_text": f"Buy {side} {strike:.0f} · Maximum debit ≈ {debit:.2f} points",
            "rationale": rationale + " Long premium only; maximum loss is the premium paid.",
            "assumptions": "IV-modelled expiry probability; not guaranteed. Excludes charges, slippage and IV changes; per underlying unit. Profit can be substantial; long call upside is theoretically unlimited."})

    def add_debit_spread(title, side, long_k, short_k, rationale):
        long_q, short_q = option_prices(side, long_k), option_prices(side, short_k)
        if long_q is None or short_q is None or atm_iv is None:
            return
        debit = long_q["ask"] - short_q["bid"]
        width = abs(short_k - long_k)
        if debit <= 0 or debit >= width:
            return
        be = long_k + debit if side == "CE" else long_k - debit
        pop = _manual_expiry_pop(float(spot), [be], atm_iv, years)
        if pop is None:
            return
        ranked.append({"name": title, "max_profit": width - debit, "max_loss": debit,
            "breakevens": [be], "pop_pct": pop * 100, "reward_risk": (width-debit)/debit,
            "legs_text": f"Buy {side} {long_k:.0f} · Sell {side} {short_k:.0f} · Net debit ≈ {debit:.2f} points",
            "rationale": rationale + " Both legs are protected; maximum loss is net debit.",
            "assumptions": "IV-modelled expiry probability; excludes charges, slippage and IV changes; per underlying unit."})

    if direction == "BUY SIDE":
        candidates = x[x["Strike"] < float(spot)]
        for _, row in candidates.iterrows():
            k = float(row["Strike"])
            if support is not None and k > support:
                continue
            idx = strikes.index(k)
            if idx > 0:
                add_credit_spread("Bull Put Credit Spread", "PE", k, strikes[idx - 1],
                                  "Manually selected BUY side; short put placed at or below the largest Put OI support.")
        add_long_option("Buy Call", "CE", atm_strike, "Bullish directional debit strategy.")
        if atm_strike in strikes and strikes.index(atm_strike) < len(strikes)-1:
            add_debit_spread("Bull Call Debit Spread", "CE", atm_strike, strikes[strikes.index(atm_strike)+1],
                             "Bullish defined-risk call debit spread.")
    elif direction == "SELL SIDE":
        candidates = x[x["Strike"] > float(spot)]
        for _, row in candidates.iterrows():
            k = float(row["Strike"])
            if resistance is not None and k < resistance:
                continue
            idx = strikes.index(k)
            if idx < len(strikes) - 1:
                add_credit_spread("Bear Call Credit Spread", "CE", k, strikes[idx + 1],
                                  "Manually selected SELL side; short call placed at or above the largest Call OI resistance.")
        add_long_option("Buy Put", "PE", atm_strike, "Bearish directional debit strategy.")
        if atm_strike in strikes and strikes.index(atm_strike) > 0:
            add_debit_spread("Bear Put Debit Spread", "PE", atm_strike, strikes[strikes.index(atm_strike)-1],
                             "Bearish defined-risk put debit spread.")
    elif direction == "NEUTRAL SIDE":
        puts = x[x["Strike"] < float(spot)].sort_values("Strike", ascending=False)
        calls = x[x["Strike"] > float(spot)].sort_values("Strike")
        for _, prow in puts.iterrows():
            pk = float(prow["Strike"])
            if support is not None and pk > support:
                continue
            pi = strikes.index(pk)
            if pi == 0:
                continue
            pl = strikes[pi - 1]
            pshort, phedge = option_quote("PE", pk), option_quote("PE", pl)
            if pshort is None or phedge is None:
                continue
            pcredit, pwidth = pshort - phedge, pk - pl
            if pcredit <= 0 or pcredit >= pwidth:
                continue
            for _, crow in calls.iterrows():
                ck = float(crow["Strike"])
                if resistance is not None and ck < resistance:
                    continue
                ci = strikes.index(ck)
                if ci >= len(strikes) - 1:
                    continue
                cl = strikes[ci + 1]
                cshort, chedge = option_quote("CE", ck), option_quote("CE", cl)
                if cshort is None or chedge is None:
                    continue
                ccredit, cwidth = cshort - chedge, cl - ck
                if ccredit <= 0 or ccredit >= cwidth:
                    continue
                credit = pcredit + ccredit
                max_loss = max(pwidth, cwidth) - credit
                if max_loss <= 0:
                    continue
                lower_be, upper_be = pk - credit, ck + credit
                pop = _manual_expiry_pop(float(spot), [lower_be, upper_be], atm_iv, years)
                if pop is None or credit / max_loss < 0.08:
                    continue
                ranked.append({
                    "name": "Iron Condor", "max_profit": credit, "max_loss": max_loss,
                    "breakevens": [lower_be, upper_be], "pop_pct": pop * 100,
                    "reward_risk": credit / max_loss,
                    "legs_text": f"Sell PE {pk:.0f} · Buy PE {pl:.0f} · Sell CE {ck:.0f} · Buy CE {cl:.0f} · Net credit ≈ {credit:.2f} points",
                    "rationale": "Neutral iron condor outside the largest Put and Call OI concentrations.",
                    "assumptions": "POP is IV-implied under a lognormal terminal-price model using constant ATM IV. Excludes charges, slippage, IV skew changes and early exits; per underlying unit."
                })
        # Iron Butterfly: short ATM straddle protected by one OTM wing on each side.
        ai = strikes.index(atm_strike)
        if 0 < ai < len(strikes)-1:
            pk, pl, ck, cl = atm_strike, strikes[ai-1], atm_strike, strikes[ai+1]
            qs = [option_prices("PE", pk), option_prices("PE", pl),
                  option_prices("CE", ck), option_prices("CE", cl)]
            if all(q is not None for q in qs):
                credit = qs[0]["bid"]-qs[1]["ask"]+qs[2]["bid"]-qs[3]["ask"]
                width = max(pk-pl, cl-ck)
                loss = width-credit
                if 0 < credit < width and atm_iv is not None:
                    bes = [atm_strike-credit, atm_strike+credit]
                    pop = _manual_expiry_pop(float(spot), bes, atm_iv, years)
                    if pop is not None:
                        ranked.append({"name":"Iron Butterfly","max_profit":credit,"max_loss":loss,
                            "breakevens":bes,"pop_pct":pop*100,"reward_risk":credit/loss,
                            "legs_text":f"Sell ATM CE/PE {atm_strike:.0f} · Buy PE {pl:.0f} · Buy CE {cl:.0f} · Net credit ≈ {credit:.2f} points",
                            "rationale":"Defined-risk neutral iron butterfly; both short ATM options have protective wings.",
                            "assumptions":"IV-modelled expiry probability; excludes charges, slippage and IV changes; per underlying unit."})
        # Long call butterfly (1:2:1), all legs individually liquidity checked.
        if 0 < ai < len(strikes)-1:
            lo, mid, hi = strikes[ai-1], strikes[ai], strikes[ai+1]
            qs = [option_prices("CE", lo), option_prices("CE", mid), option_prices("CE", hi)]
            if all(q is not None for q in qs):
                debit = qs[0]["ask"] + qs[2]["ask"] - 2*qs[1]["bid"]
                width = min(mid-lo, hi-mid)
                if 0 < debit < width and atm_iv is not None:
                    bes = [lo+debit, hi-debit]
                    outside_pop = _manual_expiry_pop(float(spot), bes, atm_iv, years)
                    pop = 1.0 - outside_pop if outside_pop is not None else None
                    if pop is not None:
                        ranked.append({"name":"Long Call Butterfly","max_profit":width-debit,"max_loss":debit,
                            "breakevens":bes,"pop_pct":pop*100,"reward_risk":(width-debit)/debit,
                            "legs_text":f"Buy CE {lo:.0f} · Sell 2 CE {mid:.0f} · Buy CE {hi:.0f} · Net debit ≈ {debit:.2f} points",
                            "rationale":"Defined-risk 1:2:1 call butterfly; maximum loss is the debit.",
                            "assumptions":"IV-modelled expiry probability; excludes charges, slippage and IV changes; per underlying unit."})
    elif direction == "BREAKOUT":
        # Debit-only long straddle: both option legs are bought, so risk is capped at premium paid.
        atm_k = atm_strike
        atm_row = x.loc[x["Strike"] == atm_k].iloc[0]
        quotes = []
        for side in ("CE", "PE"):
            bid = _manual_oi_num(atm_row[f"{side} Bid"])
            ask = _manual_oi_num(atm_row[f"{side} Ask"])
            volume = _manual_oi_num(atm_row[f"{side} Vol"])
            oi = _manual_oi_num(atm_row[f"{side} OI"])
            bid_qty = _manual_oi_num(atm_row.get(f"{side} Bid Qty"))
            ask_qty = _manual_oi_num(atm_row.get(f"{side} Ask Qty"))
            if (bid is None or ask is None or bid <= 0 or ask < bid
                    or volume is None or oi is None or bid_qty is None or ask_qty is None
                    or volume <= 0 or oi <= 0 or bid_qty <= 0 or ask_qty <= 0):
                quotes = []
                break
            mid = (bid + ask) / 2
            if mid <= 0 or (ask - bid) / mid * 100 > 8:
                quotes = []
                break
            quotes.append(ask)
        if len(quotes) == 2 and atm_iv is not None:
            debit = sum(quotes)
            lower_be, upper_be = atm_k - debit, atm_k + debit
            pop = _manual_expiry_pop(float(spot), [lower_be, upper_be], atm_iv, years)
            if pop is not None:
                ranked.append({"name": "Long Straddle", "max_profit": None, "max_loss": debit,
                    "breakevens": [lower_be, upper_be], "pop_pct": pop * 100, "reward_risk": pop / max(debit, 0.01),
                    "legs_text": f"Buy CE {atm_k:.0f} · Buy PE {atm_k:.0f} · Maximum debit ≈ {debit:.2f} points",
                    "rationale": "Debit-only volatility candidate. Both legs are bought; maximum loss is premium paid.",
                    "assumptions": "IV-modelled expiry probability outside breakevens; not a breakout detector or guarantee. Excludes charges, slippage and IV changes. Upside profit is theoretically unlimited."})
        # Long strangle: buy OTM put and call; both legs must pass liquidity checks.
        ai = strikes.index(atm_k)
        if ai > 0 and ai < len(strikes)-1 and atm_iv is not None:
            pk, ck = strikes[ai-1], strikes[ai+1]
            pq, cq = option_prices("PE", pk), option_prices("CE", ck)
            if pq is not None and cq is not None:
                debit = pq["ask"] + cq["ask"]
                bes = [pk-debit, ck+debit]
                pop = _manual_expiry_pop(float(spot), bes, atm_iv, years)
                if pop is not None:
                    ranked.append({"name":"Long Strangle","max_profit":None,"max_loss":debit,
                        "breakevens":bes,"pop_pct":pop*100,"reward_risk":pop/max(debit,0.01),
                        "legs_text":f"Buy PE {pk:.0f} · Buy CE {ck:.0f} · Maximum debit ≈ {debit:.2f} points",
                        "rationale":"Debit-only volatility strategy; both OTM options are bought, capping loss at premium paid.",
                        "assumptions":"IV-modelled expiry probability; excludes charges, slippage and IV changes; per underlying unit."})
        # Call ratio backspread: sell one nearer call, buy two farther OTM calls.
        if ai < len(strikes)-2 and atm_iv is not None:
            sk, lk = strikes[ai+1], strikes[ai+2]
            sq, lq = option_prices("CE", sk), option_prices("CE", lk)
            if sq is not None and lq is not None:
                debit = 2*lq["ask"] - sq["bid"]
                width = lk-sk
                if debit > 0:
                    be = lk + width + debit
                    pop = _manual_expiry_pop(float(spot), [be], atm_iv, years)
                    if pop is not None:
                        ranked.append({"name":"Call Ratio Backspread","max_profit":None,"max_loss":width+debit,
                            "breakevens":[be],"pop_pct":pop*100,"reward_risk":pop/max(width+debit,0.01),
                            "legs_text":f"Sell CE {sk:.0f} · Buy 2 CE {lk:.0f} · Net debit ≈ {debit:.2f} points",
                            "rationale":"Upside breakout backspread with two long calls against one short call; maximum loss is capped at the middle-strike valley.",
                            "assumptions":"Expiry payoff approximation; excludes charges, slippage and IV changes; per underlying unit. Upside profit is theoretically unlimited."})
    else:
        return {"status": "unavailable", "reason": "Choose BUY SIDE, SELL SIDE, NEUTRAL SIDE or BREAKOUT."}

    if not ranked:
        return {"status": "unavailable", "reason": "No candidate passed live quote, liquidity, IV and minimum reward/risk checks. No trade is preferable to a forced recommendation."}
    ranked.sort(key=lambda item: (
        item["pop_pct"], item["reward_risk"],
        item["max_profit"] if item["max_profit"] is not None else float("-inf")
    ), reverse=True)
    diagnostics = {
        "pcr": pcr, "atm_strike": atm_strike, "atm_iv": atm_iv,
        "atm_straddle": atm_straddle, "max_pain": max_pain,
        "support": support, "resistance": resistance,
        "ce_oi_change": float(x["CE OI Change"].fillna(0).sum()),
        "pe_oi_change": float(x["PE OI Change"].fillna(0).sum()),
        "interpretation": "; ".join([
            f"OI PCR {pcr:.2f}" if pcr is not None else "OI PCR unavailable",
            f"Put OI support {support:.0f}" if support is not None else "Put OI support unavailable",
            f"Call OI resistance {resistance:.0f}" if resistance is not None else "Call OI resistance unavailable",
            f"Max pain {max_pain:.0f}" if max_pain is not None else "Max pain unavailable"
        ]),
        "warnings": warnings
    }
    return {"status": "ready", "best": ranked[0], "ranked": ranked, "diagnostics": diagnostics}
