import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from streamlit_autorefresh import st_autorefresh

from dhan_client import connect, fetch_minutes
from options_dashboard import INDEXES, get_expiries, get_chain, analyse_chain, select_option_contract, resolve_near_future

IST = ZoneInfo("Asia/Kolkata")


st.set_page_config(page_title="NIFTY 50 | Market Intelligence 360", page_icon="📈", layout="wide")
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

st.title("📈 NIFTY 50 · MARKET INTELLIGENCE 360")
st.caption("ONE INDEX. DEEPER ANALYSIS. SPOT · FUTURES · OPTIONS · OPEN INTEREST · PRICE ACTION · VOLUME")
with st.sidebar:
    st.markdown("## Control room")
    refresh = st.selectbox("Auto-refresh", [60, 90, 120, 180], index=1, format_func=lambda x: f"Every {x} seconds")
    sound = st.checkbox("Sound on new signal", value=True)
    test_sound = st.button("🔔 Test sound")
    st.divider()
    st.caption("Signal-only research dashboard. No orders are placed.")
    st.caption("All market data is sourced from Dhan. No Yahoo Finance dependency.")

if test_sound:
    components.html("""<script>try{const C=window.parent;const x=new(C.AudioContext||C.webkitAudioContext)();const o=x.createOscillator(),g=x.createGain();o.connect(g);g.connect(x.destination);o.frequency.value=880;g.gain.value=.08;o.start();o.stop(x.currentTime+.3)}catch(e){}</script>""", height=0)

st_autorefresh(interval=refresh*1000, key="nifty360_refresh")

try:
    dhan = connect()
except Exception as e:
    st.error(f"Dhan connection failed: {e}")
    st.stop()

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
        if not st.session_state.nifty360_expiries:
            status.write("Loading available NIFTY option expiries…")
            expiries = get_expiries(dhan, cfg)
            st.session_state.nifty360_expiries = expiries
            if not expiries:
                raise RuntimeError("Dhan returned no NIFTY expiries.")
            time.sleep(3.1)
        expiry = st.session_state.nifty360_expiries[0]
        status.write(f"Loading option chain for expiry {expiry}…")
        chain, chain_spot = get_chain(dhan, cfg, expiry)
        progress.progress(.35, text="Option chain loaded")
        time.sleep(3.1)
        status.write("Loading NIFTY spot candles…")
        spot_row = {"symbol":"NIFTY", "security_id":"13", "exchange_segment":"IDX_I",
                    "instrument_type":"INDEX", "kind":"INDEX", "lot_size":1}
        spot_df = fetch_minutes(dhan, spot_row, lookback_days=5)
        spot_value = float(spot_df["close"].iloc[-1]) if not spot_df.empty else chain_spot
        progress.progress(.60, text="Spot data loaded")
        status.write("Resolving and loading the nearest NIFTY futures contract…")
        future_row = None
        future_df = pd.DataFrame()
        future_error = None
        try:
            future_row = resolve_near_future("NIFTY", "NSE")
            future_df = fetch_minutes(dhan, future_row, lookback_days=5)
        except Exception as fe:
            future_error = f"{type(fe).__name__}: {fe}"
        progress.progress(.78, text="Futures lookup complete")
        analysis = analyse_chain(chain, spot_value, spot_df)
        analysis["option_contract"] = select_option_contract(chain, analysis["signal"], spot_value)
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
                         "expiry":expiry, "chain":chain, "spot_df":spot_df,
                         "future_df":future_df,
                         "futures_price":float(future_df["close"].iloc[-1]) if not future_df.empty else None,
                         "futures_symbol":future_row["symbol"] if future_row else None,
                         "futures_error":future_error,
                         "updated":datetime.now(IST).strftime("%d %b %Y · %H:%M:%S IST")})
        st.session_state.nifty360_result = analysis
        sig = analysis["signal"]
        previous_sig = st.session_state.nifty360_last_signal
        if previous_sig is not None and sig != "WAIT" and sig != previous_sig:
            st.session_state.nifty360_new_alert = True
        st.session_state.nifty360_last_signal = sig
        st.session_state.nifty360_error = None
        status.update(label="NIFTY refresh completed", state="complete", expanded=False)
    except Exception as e:
        st.session_state.nifty360_error = f"{type(e).__name__}: {e}"
        status.write(st.session_state.nifty360_error)
        status.write(traceback.format_exc(limit=5))
        status.update(label="NIFTY refresh failed — details expanded", state="error", expanded=True)
    finally:
        progress.empty()

if st.button("↻ Refresh NIFTY data now", type="primary") or st.session_state.nifty360_result is None or time.time()-st.session_state.get("nifty360_last_refresh",0)>=refresh:
    refresh_nifty()
    st.session_state.nifty360_last_refresh = time.time()

a = st.session_state.nifty360_result
if st.session_state.get("nifty360_error"):
    st.error("Latest refresh error: " + st.session_state.nifty360_error)
if a is None:
    st.info("Waiting for a successful NIFTY data refresh. Check the expanded error panel above if it fails.")
    st.stop()

pm = a.get("session_context")
if pm:
    p1,p2,p3,p4 = st.columns(4)
    p1.metric("PREVIOUS SESSION CLOSE", f'{pm["close"]:,.2f}', f'{pm["change_pct"]:+.2f}%' if pm["change_pct"] is not None else None)
    p2.metric("PREVIOUS SESSION HIGH", f'{pm["high"]:,.2f}')
    p3.metric("PREVIOUS SESSION LOW", f'{pm["low"]:,.2f}')
    p4.metric("PREVIOUS SESSION OPEN", f'{pm["open"]:,.2f}')
    st.caption(f'Dhan intraday candles · Previous session: {pm["date"]}')
else:
    st.info("Previous-session OHLC appears when Dhan returns at least two sessions of spot candles.")

st.caption(f'Last successful update: {a["updated"]} · Option expiry: {a["expiry"]} · Data source: Dhan')
spot = a.get("spot")
future = a.get("futures_price")
basis = future-spot if future is not None and spot is not None else None
basis_pct = basis/spot*100 if basis is not None and spot else None

hero_title = a["signal"]
direction = a.get("trend", "SIDEWAYS / INSUFFICIENT DATA")
action = "BUY CE" if "BUY CE" in hero_title else "BUY PE" if "BUY PE" in hero_title else "WAIT"
direction_color = "#35c98a" if direction == "BULLISH" else "#f06b7c" if direction == "BEARISH" else "#e4b65c"
action_color = "#35c98a" if action == "BUY CE" else "#f06b7c" if action == "BUY PE" else "#e4b65c"
st.markdown(f"""
<div class="hero">
  <div class="eyebrow">NIFTY 50 · LIVE MARKET DIRECTION & TRADE SIGNAL</div>
  <div style="display:flex;gap:22px;flex-wrap:wrap;align-items:center;margin-top:8px">
    <div style="flex:1;min-width:220px">
      <div style="font-size:.76rem;letter-spacing:.12em;color:#9bb0ca;font-weight:750">OVERALL MARKET DIRECTION</div>
      <div style="font-size:2rem;font-weight:900;color:{direction_color}">{direction}</div>
    </div>
    <div style="flex:1;min-width:220px">
      <div style="font-size:.76rem;letter-spacing:.12em;color:#9bb0ca;font-weight:750">OPTIONS ACTION</div>
      <div style="font-size:2rem;font-weight:900;color:{action_color}">{action}</div>
      <div class="detail">{hero_title}</div>
    </div>
  </div>
  <div class="detail" style="margin-top:12px">{a["why"]}</div>
  <div style="margin-top:10px">
    <span class="pill">Bull score: {a.get("bull_score",0)}/6</span>
    <span class="pill">Bear score: {a.get("bear_score",0)}/6</span>
    <span class="pill">PCR: {a.get("pcr") if a.get("pcr") is not None else "N/A"}</span>
    <span class="pill">Trend confirmation required</span>
  </div>
</div>
""", unsafe_allow_html=True)

option_top = a.get("option_contract")
st.markdown("### Trade levels & option to watch")
trade_top = st.columns(6)
if action == "WAIT":
    for col, label in zip(trade_top[:4], ["Active entry", "Active stop-loss", "Active target 1", "Active target 2"]):
        col.metric(label, "WAIT")
else:
    for col, (label, key) in zip(trade_top[:4], [
        ("NIFTY entry trigger", "entry_level"),
        ("NIFTY stop-loss", "stop_level"),
        ("NIFTY target 1", "target1_level"),
        ("NIFTY target 2", "target2_level"),
    ]):
        value = a.get(key)
        col.metric(label, f"{value:,.2f}" if value is not None else "—")
if option_top and option_top.get("status") == "ready":
    trade_top[4].metric("OPTION TO WATCH", f'{option_top["strike"]:,.0f} {option_top["side"]}')
    trade_top[5].metric("OPTION BUY ASK", f'{option_top["ask"]:,.2f}')
    st.caption(f'Candidate: NIFTY {option_top["strike"]:,.0f} {option_top["side"]} · LTP {option_top["ltp"]:,.2f} · Premium stop {option_top["stop_premium"]:,.2f} · Targets {option_top["target1_premium"]:,.2f} / {option_top["target2_premium"]:,.2f} · Spread {option_top["spread_pct"]:.2f}%')
elif action == "WAIT":
    trade_top[4].metric("OPTION TO WATCH", "WAIT")
    trade_top[5].metric("BUY PREMIUM", "—")
    st.info("No option strike is recommended until price, OI and volume confirm a directional setup.")
    bp, sp = a.get("bull_plan"), a.get("bear_plan")
    if bp:
        st.markdown("**Upside breakout · BUY CE watch plan (not active)**")
        cols = st.columns(4)
        for col, label, key in zip(cols, ["Entry trigger", "Stop-loss", "Target 1", "Target 2"], ["entry", "stop", "target1", "target2"]):
            col.metric(label, f'{bp[key]:,.2f}')
        st.caption("Activate only after a completed 5-minute close above the trigger with bullish EMA/VWAP, supportive PE-side OI and stronger PE volume.")
    if sp:
        st.markdown("**Downside breakdown · BUY PE watch plan (not active)**")
        cols = st.columns(4)
        for col, label, key in zip(cols, ["Entry trigger", "Stop-loss", "Target 1", "Target 2"], ["entry", "stop", "target1", "target2"]):
            col.metric(label, f'{sp[key]:,.2f}')
        st.caption("Activate only after a completed 5-minute close below the trigger with bearish EMA/VWAP, CE-side OI pressure and stronger CE volume.")
else:
    trade_top[4].metric("OPTION TO WATCH", "Unavailable")
    trade_top[5].metric("BUY PREMIUM", "—")
    st.warning("A directional signal exists, but no option passed the live quote, spread, volume and OI checks. Do not guess a strike.")

st.caption("Index entry/stop/targets are NIFTY spot levels. The option strike is a screened candidate, not an instruction to place an order. Confirm the live quote and liquidity before acting.")

m = st.columns(6)
m[0].metric("NIFTY SPOT", f"{spot:,.2f}" if spot is not None else "—")
m[1].metric("NEAR FUTURES", f"{future:,.2f}" if future is not None else "Unavailable")
m[2].metric("FUTURES BASIS", f"{basis:+,.2f}" if basis is not None else "—", f"{basis_pct:+.3f}%" if basis_pct is not None else None)
m[3].metric("PCR · TOTAL OI", f'{a["pcr"]:.2f}' if a.get("pcr") is not None else "—")
m[4].metric("MAX PE OI SUPPORT", f'{a["support"]:,.0f}' if a.get("support") is not None else "—")
m[5].metric("MAX CE OI RESISTANCE", f'{a["resistance"]:,.0f}' if a.get("resistance") is not None else "—")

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
    st.markdown("**Underlying index trade levels**")
    lv = st.columns(5)
    for col,(label,key) in zip(lv,[("Entry trigger","entry_level"),("Stop-loss","stop_level"),("Target 1","target1_level"),("Target 2","target2_level"),("ATR","atr")]):
        val=a.get(key)
        col.metric(label, f"{val:,.2f}" if val is not None else "—")
    st.caption("These are NIFTY index levels, not option premiums. A WAIT signal means no setup passed the current confirmation rules.")
    if a.get("signal") == "WAIT":
        bp, sp = a.get("bull_plan"), a.get("bear_plan")
        if bp or sp:
            st.markdown("**Conditional OI + price + volume plans (not active signals)**")
            if bp: st.write(f'Upside breakout / CE watch: entry {bp["entry"]:,.2f} · SL {bp["stop"]:,.2f} · T1 {bp["target1"]:,.2f} · T2 {bp["target2"]:,.2f}')
            if sp: st.write(f'Downside breakdown / PE watch: entry {sp["entry"]:,.2f} · SL {sp["stop"]:,.2f} · T1 {sp["target1"]:,.2f} · T2 {sp["target2"]:,.2f}')
    option=a.get("option_contract")
    st.markdown("**Potential option contract**")
    if not option:
        st.info("No option candidate: the current signal is WAIT.")
    elif option.get("status")!="ready":
        st.warning(option.get("reason","No option contract passed liquidity checks."))
    else:
        o=st.columns(6)
        o[0].metric("Strike / side",f'{option["strike"]:,.0f} {option["side"]}')
        o[1].metric("Option LTP",f'{option["ltp"]:,.2f}')
        o[2].metric("Buy ask",f'{option["ask"]:,.2f}')
        o[3].metric("Premium stop",f'{option["stop_premium"]:,.2f}')
        o[4].metric("Premium targets",f'{option["target1_premium"]:,.2f} / {option["target2_premium"]:,.2f}')
        o[5].metric("Spread",f'{option["spread_pct"]:.2f}%')
        st.caption(f'Volume {option["volume"]:,} · OI {option["oi"]:,} · Delta {option["delta"] if option["delta"] is not None else "not supplied"} · {option["risk_note"]}')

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
    st.caption("Futures volume is from Dhan intraday candles. Intraday futures OI is not currently requested or stored by this app.")

with tab_method:
    st.subheader("What the engine checks")
    st.markdown("""
    - **Trend:** 5-minute EMA 9 versus EMA 21.
    - **Price action:** two consecutive completed 5-minute closes beyond the prior three-bar range; the forming candle is excluded.
    - **Trend:** 5-minute EMA 9/21 alignment and spot VWAP alignment.
    - **Participation:** latest completed 5-minute volume must be at least 1.25x the prior 20-bar average.
    - **Option positioning:** PCR, highest-OI strikes and nearby CE/PE OI/volume are context filters.
    - **OI limitation:** Dhan previous_oi is a previous-session reference, not live intraday OI buildup; the engine does not pretend otherwise.
    - **Futures context:** nearest resolved futures contract, spot-futures basis, price and volume.
    """)
    st.warning("A six-filter score is a confluence score, not a measured probability of profit. OI and volume snapshots can be delayed or incomplete. Signals are not backtested guarantees.")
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
          ctx.resume().then(() => { play(880, 0, 0.18); play(1175, 0.23, 0.24); });
        } catch (e) {}
        </script>""", height=0)
        st.toast("New NIFTY signal detected: " + str(a["signal"]), icon="🔔")
    st.session_state.nifty360_new_alert = False

st.caption("NIFTY 50 only · Signal research workspace · Not investment advice · Market data timestamps and availability are provider-dependent.")
