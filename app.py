import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from streamlit_autorefresh import st_autorefresh

from dhan_client import connect, fetch_minutes
from stock_scanner import scan_nifty50
from market_cards import get_index_card_data
from options_dashboard import INDEXES, get_expiries, select_option_expiry, get_chain, analyse_chain, calculate_intraday_levels, prepare_historical_swing_levels, resolve_near_future, select_option_contract

IST = ZoneInfo("Asia/Kolkata")


st.set_page_config(page_title="NIFTY Signal Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
:root{color-scheme:dark}
.stApp{background:radial-gradient(ellipse at 15% 0%,#14243a 0%,#0a1220 48%,#080e19 100%);color:#e8eef8}
.block-container{max-width:1760px;padding:1.2rem 2rem 3rem}
section[data-testid="stSidebar"]{background:#101a2a;border-right:1px solid #26364d}
h1{font-size:2.35rem!important;font-weight:850!important;letter-spacing:-.04em;color:#f5f8ff}
h2,h3{color:#edf3ff}
[data-testid="stMetric"]{background:linear-gradient(145deg,#14243a,#101b2b);border:1px solid #293c56;padding:15px 17px;border-radius:13px;min-height:105px}
[data-testid="stMetricLabel"]{color:#9eb0c9!important;font-size:.74rem!important;text-transform:uppercase;letter-spacing:.08em}
[data-testid="stMetricValue"]{color:#f5f8ff!important;font-weight:780}
[data-testid="stMetricDelta"]{font-size:.78rem}
.stButton>button[kind="primary"]{background:#e34d61;border:1px solid #f06b7c;color:white;border-radius:9px;font-weight:700;padding:.62rem 1.05rem}
.stButton>button{border-radius:9px;border:1px solid #344760}
.hero{background:linear-gradient(110deg,#142a43,#111c2d);border:1px solid #2a405e;border-radius:16px;padding:19px 22px;margin:.3rem 0 1rem}
.hero .eyebrow{font-size:.72rem;letter-spacing:.16em;color:#9bb0ca;font-weight:700}
.hero .signal{font-size:1.7rem;font-weight:850;margin:.2rem 0;color:#f7f9fc}
.hero .detail{color:#bdc9d9;font-size:.9rem}
.pill{display:inline-block;padding:4px 9px;border-radius:99px;background:#20334c;color:#c8d8eb;font-size:.75rem;margin-right:5px}
div[data-testid="stDataFrame"]{border:1px solid #293c56;border-radius:10px;overflow:hidden}
hr{border-color:#26374d}
small{color:#9aabc2}
[data-testid="stTabs"] button{font-weight:650}
</style>
""", unsafe_allow_html=True)

st.title("📈 NIFTY SIGNAL PRO")
st.caption("ONE INDEX. DEEPER ANALYSIS. SPOT · FUTURES · OPTIONS · OPEN INTEREST · PRICE ACTION · VOLUME")
with st.sidebar:
    st.markdown("## Control room")
    refresh = 60
    sound = st.checkbox("Sound on new confirmed trigger", value=True)
    test_sound = st.button("🔔 Test sound")
    st.divider()
    st.caption("Intraday reference levels and indicative CE/PE contract shortlist. No orders are placed.")
    st.caption("All market data is sourced from Dhan. No Yahoo Finance dependency.")

if test_sound:
    components.html("""<script>
    (async () => {
      try {
        const C = window.parent;
        const AudioCtx = C.AudioContext || C.webkitAudioContext;
        const ctx = new AudioCtx();
        if (ctx.state === "suspended") await ctx.resume();
        const beep = (freq, start) => {
          const osc = ctx.createOscillator();
          const gain = ctx.createGain();
          osc.type = "sine";
          osc.frequency.value = freq;
          gain.gain.setValueAtTime(0.0001, ctx.currentTime + start);
          gain.gain.exponentialRampToValueAtTime(0.22, ctx.currentTime + start + 0.025);
          gain.gain.setValueAtTime(0.22, ctx.currentTime + start + 0.13);
          gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + start + 0.19);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(ctx.currentTime + start);
          osc.stop(ctx.currentTime + start + 0.21);
        };
        beep(880, 0); beep(1046, 0.28); beep(1318, 0.56);
      } catch (e) { console.warn("Sound test blocked by browser", e); }
    })();
    </script>""", height=0)

st_autorefresh(interval=refresh*1000, key="nifty360_refresh")

try:
    dhan = connect()
except Exception as e:
    st.error(f"Dhan connection failed: {e}")
    st.stop()

# Five market overview cards: green only when price is above BOTH today's open
# and the previous trading day's close.
if ("market_cards_data" not in st.session_state or
        time.time() - st.session_state.get("market_cards_at", 0) >= 60):
    with st.spinner("Loading five index overview cards from Dhan…"):
        try:
            st.session_state.market_cards_data = get_index_card_data(dhan)
            st.session_state.market_cards_error = None
        except Exception as card_exc:
            st.session_state.market_cards_data = {}
            st.session_state.market_cards_error = f"{type(card_exc).__name__}: {card_exc}"
        st.session_state.market_cards_at = time.time()

st.markdown("""
<style>
@keyframes marketGreenBlink {
  0%, 100% { box-shadow: 0 0 0 1px rgba(34,197,94,.35), 0 0 12px rgba(34,197,94,.16); }
  50% { box-shadow: 0 0 0 2px rgba(34,197,94,.95), 0 0 23px rgba(34,197,94,.55); }
}
.market-index-grid { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:10px; }
.market-index-card { border:1px solid #344760; border-radius:12px; padding:11px 12px; min-height:112px; background:linear-gradient(145deg,#14243a,#101b2b); min-width:0; }
@media (max-width: 700px) {
  .block-container { padding:.55rem .55rem 1.5rem !important; }
  h1 { font-size:1.55rem !important; }
  .market-index-grid { grid-template-columns:repeat(2,minmax(0,1fr)); gap:7px; }
  .market-index-card { padding:9px 8px; min-height:94px; border-radius:10px; }
  .market-index-name { font-size:.68rem; letter-spacing:.03em; }
  .market-index-price { font-size:1.05rem; margin:5px 0 3px; }
  .market-index-state,.market-index-mixed,.market-index-neutral { font-size:.62rem; }
  .market-index-meta { font-size:.59rem; line-height:1.35; }
}
.market-index-card.green { border-color:#22c55e; animation:marketGreenBlink 1.35s infinite; }
.market-index-card.mixed { border-color:#eab308; box-shadow:0 0 12px rgba(234,179,8,.22); }
.market-index-mixed { color:#eab308; font-size:.72rem; font-weight:800; }
.market-index-name { color:#aebed2; font-size:.78rem; font-weight:750; letter-spacing:.07em; }
.market-index-price { color:#f5f8ff; font-size:1.35rem; font-weight:850; margin:7px 0 5px; }
.market-index-state { color:#22c55e; font-size:.72rem; font-weight:800; }
.market-index-neutral { color:#aebed2; font-size:.72rem; font-weight:700; }
.market-index-meta { color:#9aabc2; font-size:.68rem; line-height:1.5; margin-top:7px; }
</style>
""", unsafe_allow_html=True)
st.markdown("### MARKET OVERVIEW")
card_data = st.session_state.get("market_cards_data", {})
card_html = []
for label in ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "MIDCAP NIFTY"]:
    item = card_data.get(label, {})
    if item.get("error"):
        card_html.append(
            f'<div class="market-index-card"><div class="market-index-name">{label}</div>'
            f'<div class="market-index-neutral">DATA UNAVAILABLE</div></div>')
    else:
        above_open = item["price"] > item["today_open"]
        above_previous_close = item["price"] > item["previous_close"]
        green = above_open and above_previous_close
        mixed = above_open != above_previous_close
        css = "green" if green else ("mixed" if mixed else "")
        state = ("▲ ABOVE BOTH" if green else
                 "◆ MIXED" if mixed else
                 "BELOW BOTH")
        state_class = ("market-index-state" if green else
                       "market-index-mixed" if mixed else "market-index-neutral")
        card_html.append(
            f'<div class="market-index-card {css}"><div class="market-index-name">{label}</div>'
            f'<div class="market-index-price">{item["price"]:,.2f}</div>'
            f'<div class="{state_class}">{state}</div>'
            f'<div class="market-index-meta">Open {item["today_open"]:,.2f} · Prev {item["previous_close"]:,.2f}</div></div>')
st.markdown('<div class="market-index-grid">' + "".join(card_html) + '</div>', unsafe_allow_html=True)
if st.session_state.get("market_cards_error"):
    st.caption("Index card refresh issue: " + st.session_state.market_cards_error)

if "nifty360_result" not in st.session_state:
    st.session_state.nifty360_result = None
if "nifty360_expiries" not in st.session_state:
    st.session_state.nifty360_expiries = []
if "nifty360_last_signal" not in st.session_state:
    # None prevents an alert on the first page load; alerts only on later WAIT -> BUY transitions.
    st.session_state.nifty360_last_signal = None

def refresh_nifty():
    cfg = INDEXES["NIFTY"]
    progress = st.progress(0, text="Connecting to NIFTY market data…")
    status = st.status("Building the NIFTY market picture", expanded=True)
    try:
        # Refresh expiry dates each cycle so a long-running app rolls forward on expiry day.
        status.write("Checking available NIFTY option expiries…")
        expiries = get_expiries(dhan, cfg)
        st.session_state.nifty360_expiries = expiries
        if not expiries:
            raise RuntimeError("Dhan returned no NIFTY expiries.")
        expiry = select_option_expiry(expiries)
        status.write(f"Loading option chain for expiry {expiry}…")
        chain, chain_spot = get_chain(dhan, cfg, expiry)
        progress.progress(.35, text="Option chain loaded")
        time.sleep(3.1)
        status.write("Loading NIFTY spot candles…")
        spot_row = {"symbol":"NIFTY", "security_id":"13", "exchange_segment":"IDX_I",
                    "instrument_type":"INDEX", "kind":"INDEX", "lot_size":1}
        spot_df = fetch_minutes(dhan, spot_row, lookback_days=14)
        spot_value = float(spot_df["close"].iloc[-1]) if not spot_df.empty else chain_spot
        progress.progress(.60, text="Spot data loaded")
        status.write("Resolving and loading the nearest NIFTY futures contract…")
        future_row = None
        future_df = pd.DataFrame()
        future_error = None
        try:
            future_row = resolve_near_future("NIFTY", "NSE")
            future_df = fetch_minutes(dhan, future_row, lookback_days=14, include_oi=True)
        except Exception as fe:
            future_error = f"{type(fe).__name__}: {fe}"
        progress.progress(.78, text="Futures lookup complete")
        analysis = analyse_chain(chain, spot_value, spot_df)
        def make_session_refs(frame):
            if frame is None or frame.empty:
                return {}
            daily = frame.groupby(frame.index.date).agg(
                open=("open", "first"), high=("high", "max"),
                low=("low", "min"), close=("close", "last")
            ).sort_index()
            if daily.empty:
                return {}
            latest = daily.iloc[-1]
            is_today = str(daily.index[-1]) == datetime.now(IST).date().isoformat()
            previous = daily.iloc[-2] if len(daily) >= 2 else None
            return {
                "today_open": float(latest["open"]) if is_today else None,
                "today_high": float(latest["high"]) if is_today else None,
                "today_low": float(latest["low"]) if is_today else None,
                "previous_open": float(previous["open"]) if previous is not None else None,
                "previous_high": float(previous["high"]) if previous is not None else None,
                "previous_low": float(previous["low"]) if previous is not None else None,
                "previous_close": float(previous["close"]) if previous is not None else None,
            }
        spot_refs = make_session_refs(spot_df)
        future_refs = make_session_refs(future_df)
        # Calculate confirmation metrics, then replace all trade prices with fixed prior-session swing levels.
        context_levels = calculate_intraday_levels(
            spot_df, spot_value, chain, oi_candles=future_df,
            confirmation_candles=spot_df, volume_candles=future_df, session_levels=spot_refs)
        historical_levels = prepare_historical_swing_levels(spot_df, spot_value, lookback_sessions=10)
        context_levels.update({k: historical_levels[k] for k in (
            "buy_above", "buy_sl", "buy_target", "sell_below", "sell_sl", "sell_target",
            "buy_state", "sell_state", "buy_reason", "sell_reason", "historical_levels", "reason"
        )})
        context_levels["buy_target_type"] = "next historical swing"
        context_levels["sell_target_type"] = "next historical swing"
        analysis["spot_levels"] = context_levels
        future_value = float(future_df["close"].iloc[-1]) if not future_df.empty else None
        analysis["future_levels"] = calculate_intraday_levels(
            future_df, future_value, chain, oi_candles=future_df,
            confirmation_candles=future_df, volume_candles=future_df, session_levels=future_refs) if future_value is not None else None
        spot_move = (float(spot_df["close"].iloc[-1] - spot_df["close"].iloc[-2])
                     if len(spot_df) >= 2 else None)
        future_move = (float(future_df["close"].iloc[-1] - future_df["close"].iloc[-2])
                       if len(future_df) >= 2 else None)
        analysis["spot_futures_alignment"] = (
            "Aligned upward" if spot_move is not None and future_move is not None and spot_move > 0 and future_move > 0 else
            "Aligned downward" if spot_move is not None and future_move is not None and spot_move < 0 and future_move < 0 else
            "Spot/futures disagree" if spot_move is not None and future_move is not None else
            "Alignment unavailable"
        )
        analysis["futures_oi"] = (float(future_df["open_interest"].iloc[-1])
                                  if not future_df.empty and "open_interest" in future_df
                                  and pd.notna(future_df["open_interest"].iloc[-1]) else None)
        analysis["futures_oi_change"] = (float(future_df["open_interest"].iloc[-1] - future_df["open_interest"].iloc[-2])
                                         if not future_df.empty and "open_interest" in future_df
                                         and len(future_df) >= 2 and pd.notna(future_df["open_interest"].iloc[-1])
                                         and pd.notna(future_df["open_interest"].iloc[-2]) else None)
        # Derive previous-session OHLC from Dhan intraday candles.
        session_context = None
        if not spot_df.empty:
            daily = spot_df.groupby(spot_df.index.date).agg(
                open=("open", "first"), high=("high", "max"),
                low=("low", "min"), close=("close", "last")
            ).sort_index()
            if len(daily) >= 2:
                prev = daily.iloc[-2]
                prior_close = float(daily.iloc[-3]["close"]) if len(daily) >= 3 else None
                day_change = ((float(prev["close"]) / prior_close) - 1) * 100 if prior_close else None
                session_context = {
                    "date": str(daily.index[-2]), "open": float(prev["open"]),
                    "high": float(prev["high"]), "low": float(prev["low"]),
                    "close": float(prev["close"]), "change_pct": day_change
                }
        analysis.update({"session_context": session_context,
                         "expiry":expiry, "chain":chain, "chain_fetched_at":time.time(), "spot_df":spot_df,
                         "future_df":future_df,
                         "futures_price":float(future_df["close"].iloc[-1]) if not future_df.empty else None,
                         "futures_symbol":future_row["symbol"] if future_row else None,
                         "futures_error":future_error,
                         "updated":datetime.now(IST).strftime("%d %b %Y · %H:%M:%S IST")})
        previous_result = st.session_state.get("nifty360_result")
        def triggered_signature(data):
            if not data:
                return set()
            levels = data.get("spot_levels") or {}
            return {side for side in ("buy", "sell") if levels.get(f"{side}_state") == "TRIGGERED"}
        old_triggered = triggered_signature(previous_result)
        new_triggered = triggered_signature(analysis)
        levels = analysis.get("spot_levels") or {}
        alignment_now = analysis.get("spot_futures_alignment", "Alignment unavailable")
        fifteen_now = levels.get("structure_15m", "15m confirmation unavailable")
        volume_now = levels.get("volume_ratio")
        # The completed NIFTY SPOT 5m cross is the entry event.
        # Futures alignment and 15m structure remain visible context, not hard vetoes.
        # Require fresh, usable participation data, but do not demand a high volume spike.
        eligible = set()
        if volume_now is not None and volume_now >= 0.80:
            if "buy" in new_triggered:
                eligible.add("buy")
            if "sell" in new_triggered:
                eligible.add("sell")
        active_trigger = st.session_state.get("nifty360_active_trigger")
        now_epoch = time.time()
        if eligible:
            side = "buy" if "buy" in eligible else "sell"
            active_trigger = {
                "side": side,
                "entry": levels.get("buy_above" if side == "buy" else "sell_below"),
                "stop": levels.get("buy_sl" if side == "buy" else "sell_sl"),
                "target": levels.get("buy_target" if side == "buy" else "sell_target"),
                "target_type": levels.get("buy_target_type" if side == "buy" else "sell_target_type", "target type unavailable"),
                "confirmed_at": datetime.now(IST).strftime("%d %b %Y · %H:%M:%S IST"),
                "expires_at": now_epoch + 15 * 60,
            }
            st.session_state.nifty360_new_alert = side not in (previous_result or {}).get("eligible_trigger_sides", [])
        else:
            st.session_state.nifty360_new_alert = False
            if active_trigger:
                side = active_trigger.get("side")
                stop = active_trigger.get("stop")
                spot_now = analysis.get("spot")
                invalidated = (side == "buy" and stop is not None and spot_now is not None and spot_now <= stop) or (side == "sell" and stop is not None and spot_now is not None and spot_now >= stop)
                if invalidated or now_epoch >= active_trigger.get("expires_at", 0):
                    active_trigger = None
        analysis["eligible_trigger_sides"] = sorted(eligible)
        st.session_state.nifty360_active_trigger = active_trigger
        st.session_state.nifty360_result = analysis
        st.session_state.nifty360_error = None
        status.update(label="NIFTY refresh completed", state="complete", expanded=False)
    except Exception as e:
        st.session_state.nifty360_error = f"{type(e).__name__}: {e}"
        status.write(st.session_state.nifty360_error)
        status.write(traceback.format_exc(limit=5))
        status.update(label="NIFTY refresh failed — details expanded", state="error", expanded=True)
    finally:
        progress.empty()

if st.session_state.nifty360_result is None or time.time()-st.session_state.get("nifty360_last_refresh",0)>=refresh:
    refresh_nifty()
    st.session_state.nifty360_last_refresh = time.time()

a = st.session_state.nifty360_result
if st.session_state.get("nifty360_error"):
    st.error("Latest refresh error: " + st.session_state.nifty360_error)
if a is None:
    st.info("Waiting for a successful NIFTY data refresh. Check the expanded error panel above if it fails.")
    st.stop()

st.caption(f'Last successful update: {a["updated"]} · Option expiry: {a["expiry"]} · Data source: Dhan')
spot = a.get("spot")
future = a.get("futures_price")
basis = future-spot if future is not None and spot is not None else None
basis_pct = basis/spot*100 if basis is not None and spot else None

spot_levels = a.get("spot_levels") or {}
future_levels = a.get("future_levels") or {}
s5 = spot_levels.get("structure_5m", "Mixed")
s15 = spot_levels.get("structure_15m", "15m confirmation unavailable")
alignment = a.get("spot_futures_alignment", "Alignment unavailable")
if s5 == "Rising":
    market_direction = "BULLISH" if s15 == "15m rising structure" else "MILD BULLISH"
elif s5 == "Falling":
    market_direction = "BEARISH" if s15 == "15m falling structure" else "MILD BEARISH"
elif s15 == "15m rising structure":
    market_direction = "MILD BULLISH"
elif s15 == "15m falling structure":
    market_direction = "MILD BEARISH"
else:
    market_direction = "NEUTRAL"
st.markdown("### NIFTY MARKET DIRECTION")
with st.container(border=True):
    st.subheader(market_direction)
    if market_direction in ("BULLISH", "MILD BULLISH"):
        suggestion = "Upward spot structure. Prefer BUY ABOVE setups; 15m/30m/1h historical swing levels are " + str(s15) + ". Wait for a completed 5-minute level break."
    elif market_direction in ("BEARISH", "MILD BEARISH"):
        suggestion = "Downward spot structure. Prefer SELL BELOW setups; 15m/30m/1h historical swing levels are " + str(s15) + ". Wait for a completed 5-minute level break."
    else:
        suggestion = "No clear direction. Wait for price to approach a prepared historical swing level."
    st.markdown("**Market suggestion**")
    st.write(suggestion)
st.markdown("### NIFTY intraday reference levels")
st.caption("Fixed levels come from confirmed prior-session 15m/30m/1h swings. Today's completed 5-minute candles update status only. Futures volume/OI and option OI are confirmation context; a trigger is not an order.")
def show_level_set(title, levels):
    st.markdown(f"**{title}**")
    if levels:
        state_cols = st.columns(2)
        state_cols[0].metric("BUY status", levels.get("buy_state", "WAITING"))
        state_cols[1].metric("SELL status", levels.get("sell_state", "WAITING"))
    if not levels or not any(levels.get(k) is not None for k in ["buy_above","sell_below"]):
        st.warning((levels or {}).get("reason", "Levels not clear from current price structure."))
        if levels:
            st.markdown("**Why levels are withheld**")
            st.caption("BUY: " + str(levels.get("buy_reason") or "No nearby BUY structure found."))
            st.caption("SELL: " + str(levels.get("sell_reason") or "No nearby SELL structure found."))
            if levels.get("atr") is not None:
                st.caption(f'5m ATR: {levels["atr"]:,.2f} · Maximum structural stop: 1.00 ATR')
        return
    cols = st.columns(3)
    cols[0].metric("BUY ABOVE", f'{levels["buy_above"]:,.2f}' if levels.get("buy_above") is not None else "Not clear")
    cols[1].metric("Stop-loss", f'{levels["buy_sl"]:,.2f}' if levels.get("buy_sl") is not None else "—")
    cols[2].metric("Intraday target", f'{levels["buy_target"]:,.2f}' if levels.get("buy_target") is not None else "—")
    if levels.get("buy_target") is not None: cols[2].caption(levels.get("buy_target_type", "Target"))
    cols = st.columns(3)
    cols[0].metric("SELL BELOW", f'{levels["sell_below"]:,.2f}' if levels.get("sell_below") is not None else "Not clear")
    cols[1].metric("Stop-loss", f'{levels["sell_sl"]:,.2f}' if levels.get("sell_sl") is not None else "—")
    cols[2].metric("Intraday target", f'{levels["sell_target"]:,.2f}' if levels.get("sell_target") is not None else "—")
    if levels.get("sell_target") is not None: cols[2].caption(levels.get("sell_target_type", "Target"))
    if levels.get("volume_ratio") is not None:
        st.caption(f'5m ATR: {levels["atr"]:,.2f} · Futures volume / prior 20-bar average: {levels["volume_ratio"]:.2f}x · {levels.get("volume_read", "Volume context unavailable")}')
    else:
        st.caption(f'5m ATR: {levels["atr"]:,.2f} · Volume baseline not ready')
    if levels.get("futures_oi_read") and levels["futures_oi_read"] != "Unavailable":
        st.caption("Futures OI: " + levels["futures_oi_read"])
    st.markdown("**Level checks**")
    st.caption(levels.get("buy_reason") or "BUY: not enough data to assess.")
    st.caption(levels.get("sell_reason") or "SELL: not enough data to assess.")
    st.caption("Spot/futures: " + str(a.get("spot_futures_alignment", "Unavailable")) +
               " · 15m: " + str(levels.get("structure_15m", "Unavailable")))
    with st.expander("Confirmation checks (not extra levels)", expanded=False):
        st.write("Volume:", levels.get("volume_read", "Unavailable"))
        st.write("Futures OI:", levels.get("futures_oi_read", "Unavailable"))
        st.write("CE OI resistance:", levels.get("ce_oi_wall", "Unavailable"))
        st.write("PE OI support:", levels.get("pe_oi_wall", "Unavailable"))
        st.write("Session references:", levels.get("session_context", {}))

show_level_set("NIFTY SPOT", spot_levels)

st.markdown("### NSE NIFTY 50 STOCK SCANNER")
st.caption("Yesterday's confirmed 15m/30m/1h swing levels are checked against today's completed 5-minute equity price and volume. Stock-futures OI is included only when Dhan supplies it. Missing data is shown as unavailable.")
if ("nifty50_scan_at" not in st.session_state or time.time() - st.session_state.nifty50_scan_at > 300
        or st.session_state.get("nifty50_scan_result") is None):
    with st.spinner("Scanning NIFTY 50 stocks using available Dhan data. This may take a few minutes…"):
        try:
            stock_frame, stock_errors = scan_nifty50(dhan)
            st.session_state.nifty50_scan_result = stock_frame
            st.session_state.nifty50_scan_errors = stock_errors
            st.session_state.nifty50_scan_at = time.time()
        except Exception as scan_exc:
            st.session_state.nifty50_scan_error = f"{type(scan_exc).__name__}: {scan_exc}"
            st.session_state.nifty50_scan_result = None
stock_frame = st.session_state.get("nifty50_scan_result")
if stock_frame is None:
    st.warning("Stock scan is not available: " + st.session_state.get("nifty50_scan_error", "No result returned."))
else:
    # Dhan may return no usable rows; never assume an empty frame has columns.
    required_scan_columns = ["Stock", "Price", "Signal", "Buy above", "Sell below",
                             "Stop (BUY)", "Target (BUY)", "Stop (SELL)", "Target (SELL)",
                             "5m volume x", "Futures OI", "Data"]
    for column in required_scan_columns:
        if column not in stock_frame.columns:
            stock_frame[column] = pd.Series(dtype="object")
    confirmed = stock_frame[stock_frame["Signal"].isin(["BUY", "SELL"])]
    if stock_frame.empty:
        st.warning("No NIFTY 50 stock rows could be loaded from Dhan on this scan. NIFTY index analysis remains available. Check the data issues below.")
    elif confirmed.empty:
        st.info("No stock currently passes the price-break, volume and available futures-OI confirmation checks. Showing the monitored stock levels below; WAIT means no confirmed trade.")
    else:
        st.markdown("**Top qualifying stock signals**")
        st.dataframe(confirmed.head(5)[["Stock", "Price", "Signal", "Buy above", "Sell below", "Stop (BUY)", "Target (BUY)", "Stop (SELL)", "Target (SELL)", "5m volume x", "Futures OI"]], use_container_width=True, hide_index=True)
    with st.expander("All scanned NIFTY 50 stocks and prepared levels", expanded=confirmed.empty):
        st.dataframe(stock_frame, use_container_width=True, hide_index=True)
    scan_errors = st.session_state.get("nifty50_scan_errors", [])
    st.caption(f"Scanned {len(stock_frame)} stocks · refreshed every 5 minutes · {len(scan_errors)} data issues.")
    if scan_errors:
        with st.expander("Stocks or data fields unavailable"):
            st.write(scan_errors)

# Make the primary decision explicit: futures are context, spot is the signal source.
spot_buy_triggered = spot_levels.get("buy_state") == "TRIGGERED"
spot_sell_triggered = spot_levels.get("sell_state") == "TRIGGERED"
active_trigger = st.session_state.get("nifty360_active_trigger")
if not active_trigger:
    if not spot_buy_triggered and not spot_sell_triggered:
        st.warning("PRIMARY DECISION: WAIT — no confirmed NIFTY SPOT breakout/breakdown. Ignore any futures-only TRIGGERED status for entry.")
    else:
        st.warning("PRIMARY DECISION: WAIT — the historical swing level was crossed, but futures-volume confirmation was insufficient.")
else:
    st.success("PRIMARY DECISION: Confirmed NIFTY SPOT signal. Futures are supporting context only.")

# Retain the confirmed signal for 15 minutes across refreshes.
active_trigger = st.session_state.get("nifty360_active_trigger")
if active_trigger:
    side = active_trigger.get("side")
    signal_text = "BUY CE" if side == "buy" else "BUY PE"
    st.success(f"CONFIRMED SIGNAL: {signal_text} · Entry level: {active_trigger.get('entry'):.2f}" if active_trigger.get("entry") is not None else f"CONFIRMED SIGNAL: {signal_text}")
    ac1, ac2, ac3 = st.columns(3)
    ac1.metric("Original breakout level", f'{active_trigger["entry"]:,.2f}' if active_trigger.get("entry") is not None else "—")
    ac2.metric("Stop-loss", f'{active_trigger["stop"]:,.2f}' if active_trigger.get("stop") is not None else "—")
    ac3.metric("Target", f'{active_trigger["target"]:,.2f}' if active_trigger.get("target") is not None else "Not clear")
    st.caption("Target method: " + str(active_trigger.get("target_type", "Not specified")) + ". A provisional 2R target is replaced by a valid 5-minute swing target when one becomes available.")
    st.caption(f'Confirmed at {active_trigger.get("confirmed_at", "recently")}. Signal remains visible for up to 15 minutes; check current price before considering any entry.')

# Recommend a liquid option after a fresh trigger and retain its direction with the signal.
contract = None
trigger_side = ("BUY CE" if active_trigger.get("side") == "buy" else "BUY PE") if active_trigger else None
chain_age = time.time() - a.get("chain_fetched_at", 0)
if trigger_side and a.get("chain") is not None and spot is not None and 0 <= chain_age <= 120:
    contract = select_option_contract(a["chain"], trigger_side, spot)
if trigger_side:
    st.markdown("### Indicative option contract")
    if contract and contract.get("status") == "ready":
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Suggested contract", f'NIFTY {contract["strike"]:,.0f} {contract["side"]}')
        c2.metric("Indicative ask", f'₹{contract["ask"]:,.2f}')
        c3.metric("Bid / ask spread", f'{contract["spread_pct"]:.2f}%')
        c4.metric("Delta", f'{contract["delta"]:.2f}' if contract.get("delta") is not None else "Unavailable")
        st.caption(f'Expiry: {a["expiry"]} · Volume: {contract["volume"]:,} · OI: {contract["oi"]:,}. {contract["risk_note"]} Verify live quote and liquidity before any decision.')
    else:
        st.warning((contract or {}).get("reason", "No contract passed the liquidity checks. No contract recommendation."))
elif active_trigger:
    st.warning("Confirmed spot signal is retained, but the option chain is older than 120 seconds. Waiting for fresh quotes; do not use stale contract prices.")
else:
    st.info("No completed NIFTY SPOT 5-minute break of a prepared historical swing level with adequate participation. Trend and futures alignment are context.")
with st.expander("Futures context only — not the NIFTY entry signal", expanded=False):
    st.info("Use NIFTY SPOT levels and the main confirmed-signal panel for the trade decision. Futures levels below are supporting context only; a futures TRIGGERED status does not authorize a CE/PE entry.")
    show_level_set("NIFTY FUTURES (CONTEXT ONLY)", future_levels or {})
    f_oi, f_change = st.columns(2)
    f_oi.metric("Futures open interest", f'{a["futures_oi"]:,.0f}' if a.get("futures_oi") is not None else "Not supplied by Dhan")
    f_change.metric("Latest candle OI change", f'{a["futures_oi_change"]:+,.0f}' if a.get("futures_oi_change") is not None else "Not available")
st.caption("Nearby CE/PE OI concentrations are context only. Previous-session option OI is not live intraday buildup. Futures OI is used only when Dhan supplies candle history. Any contract shown below is an indicative liquid-contract shortlist, not an instruction or order.")

with st.expander("More market data, charts and analysis", expanded=False):
    m = st.columns(4)
    m[0].metric("NIFTY SPOT", f"{spot:,.2f}" if spot is not None else "—")
    m[1].metric("NEAR FUTURES", f"{future:,.2f}" if future is not None else "Unavailable")
    m[2].metric("FUTURES BASIS", f"{basis:+,.2f}" if basis is not None else "—", f"{basis_pct:+.3f}%" if basis_pct is not None else None)
    m[3].metric("PCR · TOTAL OI", f'{a["pcr"]:.2f}' if a.get("pcr") is not None else "—")
    
    tab_overview, tab_price, tab_options, tab_futures, tab_method = st.tabs(["◈ Overview", "⌁ Price & volume", "◎ Option chain & OI", "⇄ Futures", "ⓘ Method & data quality"])
    
    with tab_overview:
        st.subheader("Market structure")
        c1,c2,c3,c4 = st.columns(4)
        c1.metric("Spot VWAP", f'{a["vwap"]:,.2f}' if a.get("vwap") is not None else "Unavailable")
        c2.metric("5-min ATR", f'{a["atr"]:,.2f}' if a.get("atr") is not None else "—")
        c3.metric("Near-ATM CE OI change", f'{a["near_ce_change"]:+,.0f}')
        c4.metric("Near-ATM PE OI change", f'{a["near_pe_change"]:+,.0f}')
        q1, q2, q3 = st.columns(3)
        q1.metric("Completed 5-min bars", f'{a.get("completed_5m_bars", 0)}/25')
        q2.metric("Latest volume / 20-bar avg", f'{a["volume_ratio"]:.2f}x' if a.get("volume_ratio") is not None else "Not ready")
        q3.metric("Spot candle freshness", f'{a["last_candle_age_seconds"]:.0f}s' if a.get("last_candle_age_seconds") is not None else "Unknown")
        st.markdown("**Price + open-interest interpretation**")
        st.info(a["oi_read"])
        st.caption("The entry, structural stop-loss and next realistic support/resistance target are displayed above. No fixed risk-reward multiple is imposed.")
        st.caption("The dashboard only displays an indicative liquid CE/PE contract after a fresh confirmed spot-level crossing. It does not place orders or prescribe an option-premium stop.")
    
    with tab_price:
        st.subheader("NIFTY spot price action")
        sdf=a["spot_df"].copy()
        if not sdf.empty:
            day=sdf[sdf.index.date==sdf.index[-1].date()].copy()
            if not day.empty:
                st.line_chart(day[["close"]], height=300, use_container_width=True)
                st.markdown("**Spot candle data**")
                st.dataframe(day.tail(40), use_container_width=True)
            else:
                st.info("No current-session spot candles returned.")
        else:
            st.warning("Spot candles unavailable.")
        fdf=a["future_df"].copy()
        if not fdf.empty:
            st.subheader("Nearest futures volume")
            fday=fdf[fdf.index.date==fdf.index[-1].date()].copy()
            if not fday.empty:
                st.bar_chart(fday[["volume"]], height=220, use_container_width=True)
                st.line_chart(fday[["close"]], height=220, use_container_width=True)
        else:
            st.warning("Futures volume/price chart unavailable: "+str(a.get("futures_error")))
    
    with tab_options:
        st.subheader("Full NIFTY option chain")
        st.caption("OI, previous OI, change in OI, traded volume, IV, bid/ask and Greeks are displayed when Dhan supplies them.")
        chain=a["chain"].copy()
        chain["CE OI change"]=chain["CE OI"]-chain["CE Prev OI"]
        chain["PE OI change"]=chain["PE OI"]-chain["PE Prev OI"]
        if spot is not None:
            width=st.selectbox("Strike range around spot",["±500","±1000","±2000","All strikes"],index=1)
            if width!="All strikes":
                radius=int(width.replace("±",""))
                chain=chain[(chain["Strike"]>=spot-radius)&(chain["Strike"]<=spot+radius)]
        st.dataframe(chain,use_container_width=True,hide_index=True)
        st.subheader("Open-interest profile")
        profile=chain.set_index("Strike")[["CE OI","PE OI"]].fillna(0)
        st.bar_chart(profile, height=360, use_container_width=True)
        st.subheader("Change in open interest")
        changes=chain.set_index("Strike")[["CE OI change","PE OI change"]].fillna(0)
        st.bar_chart(changes, height=320, use_container_width=True)
        st.caption("Dhan option-chain OI change is compared with previous OI as supplied by the API. It is not a stored tick-by-tick intraday OI history.")
    
    with tab_futures:
        st.subheader("NIFTY futures intelligence")
        if future is not None:
            st.metric("Resolved contract",a.get("futures_symbol") or "Nearest available contract",f"Basis {basis:+,.2f}" if basis is not None else None)
            fdf=a["future_df"]
            if not fdf.empty:
                st.line_chart(fdf[["close"]],height=300,use_container_width=True)
                st.bar_chart(fdf[["volume"]],height=220,use_container_width=True)
                st.dataframe(fdf.tail(60),use_container_width=True)
        else:
            st.warning("Futures feed unavailable. "+str(a.get("futures_error")))
        st.caption("Dhan futures candles are requested with OI enabled. OI is displayed only if the response includes open_interest; otherwise it is marked unavailable.")
    
    with tab_method:
        st.subheader("What the engine checks")
        st.markdown("""
        - **Price structure:** confirmed prior-session 15m/30m/1h swings determine fixed triggers. Today's 5-minute bars only update level status.
        - **Level preparation:** only prior-session data is used; today's candles cannot create or move the prepared swing levels.
        - **Stop-loss:** placed beyond the relevant prior swing low/high (structural invalidation), not at a fixed risk-reward multiple.
        - **Target:** uses the next opposing historical swing; if no clear structural target or stop exists, that side is withheld.
        - **Volume:** latest completed 5-minute futures volume is compared with its prior 20-bar average. Very light participation suppresses levels; stronger participation supports them.
        - **Futures OI:** latest completed futures OI candle change is interpreted alongside futures price change when Dhan supplies OI history.
        - **Options OI:** nearby CE/PE concentration is displayed as resistance/support context only; it does not set triggers or targets. Dhan previous-session OI is never called live intraday buildup.
        """)
        st.warning("This dashboard publishes reference levels and an indicative contract shortlist only. It does not place orders. Levels require completed, fresh candles and clear historical swing-based stop/target structure.")
        st.markdown("**Data limitations**")
        st.write("- Previous-session OHLC context is calculated from Dhan intraday candles; no Yahoo Finance data is used.")
        st.write("- Dhan option-chain fields and futures availability depend on your API entitlement and current response schema.")
        st.write("- The app does not maintain historical intraday option OI snapshots; previous-OI differences must not be described as live OI build-up.")
        st.write("- No orders are placed. Verify live quotes and risk independently before any trade.")

if st.session_state.get("nifty360_new_alert", False):
    if sound:
        # Browser audio can be blocked until the user interacts with the page.
        # The sidebar Test sound button primes the user's browser permission.
        components.html("""<script>
        try {
          const C = window.parent;
          const AudioCtx = C.AudioContext || C.webkitAudioContext;
          const ctx = new AudioCtx();
          const play = (freq, start, duration) => {
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "sine";
            osc.frequency.value = freq;
            gain.gain.setValueAtTime(0.0001, ctx.currentTime + start);
            gain.gain.exponentialRampToValueAtTime(0.12, ctx.currentTime + start + 0.025);
            gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + start + duration);
            osc.connect(gain); gain.connect(ctx.destination);
            osc.start(ctx.currentTime + start); osc.stop(ctx.currentTime + start + duration + 0.03);
          };
          ctx.resume().then(() => { play(880, 0, 0.18); play(1046, 0.23, 0.18); play(1318, 0.46, 0.24); });
        } catch (e) {}
        </script>""", height=0)
        st.toast("NIFTY market levels refreshed.", icon="📈")
    st.session_state.nifty360_new_alert = False

# A small devotional footer rotates with the 60-second dashboard refresh.
mantras = [
    ("ॐ गं गणपतये नमः", "Om Gam Ganapataye Namah", "Lord Ganesha"),
    ("ॐ श्रीं महालक्ष्म्यै नमः", "Om Shreem Mahalakshmyai Namah", "Goddess Mahalakshmi"),
]
mantra_index = int(datetime.now(IST).timestamp() // 60) % len(mantras)
devanagari, transliteration, deity = mantras[mantra_index]
st.markdown(
    f"""<div style="margin-top:1.5rem;padding:1rem;border:1px solid #8b7440;border-radius:12px;text-align:center;background:linear-gradient(110deg,#211a12,#172033);">
    <div style="font-size:0.78rem;letter-spacing:0.12em;color:#d9b96e;">🙏 DAILY PRAYER</div>
    <div style="font-size:1.45rem;font-weight:700;color:#ffe2a0;margin:0.35rem 0;">{devanagari}</div>
    <div style="font-size:0.9rem;color:#e8d5b2;">{transliteration} · {deity}</div>
    </div>""",
    unsafe_allow_html=True,
)
st.caption("A devotional reminder for wisdom and prosperity; market outcomes are never guaranteed. " +
           "NIFTY 50 only · Intraday reference-level workspace · Not investment advice · Market data timestamps and availability are provider-dependent.")
