import time
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st
import pandas as pd
import streamlit.components.v1 as components
from streamlit_autorefresh import st_autorefresh
from dhan_client import connect, fetch_minutes
from options_dashboard import INDEXES, get_expiries, get_chain, analyse_chain, select_option_contract, resolve_near_future

YAHOO_TICKERS = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "SENSEX": "^BSESN",
}

@st.cache_data(ttl=300, show_spinner=False)
def get_premarket_context(symbol):
    """Yahoo Finance daily history for previous-session context, not a live pre-open quote."""
    ticker = YAHOO_TICKERS.get(symbol)
    if not ticker:
        return None, "Yahoo Finance ticker not configured for this index."
    try:
        import yfinance as yf
        hist = yf.Ticker(ticker).history(period="10d", interval="1d", auto_adjust=False)
        if hist is None or hist.empty or len(hist) < 2:
            return None, "Yahoo Finance did not return enough daily history."
        hist = hist.dropna(subset=["Open", "High", "Low", "Close"])
        if len(hist) < 2:
            return None, "Yahoo Finance history is incomplete."
        prev = hist.iloc[-1]
        prior = hist.iloc[-2]
        change = (float(prev["Close"]) / float(prior["Close"]) - 1) * 100 if float(prior["Close"]) else None
        return {
            "date": str(hist.index[-1].date()),
            "close": float(prev["Close"]),
            "high": float(prev["High"]),
            "low": float(prev["Low"]),
            "open": float(prev["Open"]),
            "previous_close": float(prior["Close"]),
            "day_change_pct": change,
        }, None
    except Exception as exc:
        return None, f"Yahoo Finance unavailable: {exc}"

st.set_page_config(page_title="Index Options 360", page_icon="📊", layout="wide")
st.markdown("""
<style>
:root{color-scheme:dark}
.stApp{background:#0b1220;color:#e7edf7}
.block-container{max-width:1680px;padding:1.15rem 2rem 2rem}
section[data-testid="stSidebar"]{background:#211f1e;border-right:1px solid #343331}
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p{color:#c6c5c3}
h1{font-size:2.15rem!important;letter-spacing:.2px;font-weight:800!important;color:#f5f7fb}
h2,h3{color:#eef2f8}
[data-testid="stMetric"]{background:#111c2d;border:1px solid #24344b;padding:14px 16px;border-radius:11px;min-height:100px}
[data-testid="stMetricLabel"]{color:#9eabc0!important;font-size:.78rem!important;text-transform:uppercase;letter-spacing:.07em}
[data-testid="stMetricValue"]{color:#f4f7fb!important;font-weight:750}
[data-testid="stMetricDelta"]{font-size:.78rem}
.stButton>button[kind="primary"]{background:#d34459;border:1px solid #e45a6c;color:white;border-radius:8px;font-weight:650;padding:.55rem 1rem}
.stButton>button{border-radius:8px;border:1px solid #454b57}
.signalbox{padding:16px 18px;border:1px solid #293b54;border-left:4px solid #d7a93c;border-radius:10px;background:#111c2d;margin:.35rem 0 1rem}
.signalbox h3{margin:0 0 .45rem;font-size:1.18rem}
div[data-testid="stDataFrame"]{border:1px solid #26364d;border-radius:9px;overflow:hidden}
hr{border-color:#263449}
small{color:#9aa8bc}
[data-testid="stAlert"]{border-radius:9px}
</style>
""",unsafe_allow_html=True)
st.title("📊 INDEX OPTIONS 360")
st.caption("LIVE MARKET WORKSPACE  /  SPOT + FUTURES + OPTIONS  /  SIGNALS ONLY — NO ORDERS")
st.subheader("Pre-market context · Yahoo Finance")
st.caption("Previous completed trading session only. This is historical context, not a live pre-open indication or guaranteed opening forecast.")
pm_cols = st.columns(len(INDEXES))
for pm_col, pm_symbol in zip(pm_cols, INDEXES):
    pm, pm_error = get_premarket_context(pm_symbol)
    with pm_col:
        if pm:
            pm_col.metric(pm_symbol + " prev. close", f'{pm["close"]:,.2f}',
                          f'{pm["day_change_pct"]:+.2f}%' if pm["day_change_pct"] is not None else None)
            pm_col.caption(f'Prev session {pm["date"]} · H {pm["high"]:,.2f} · L {pm["low"]:,.2f}')
        else:
            pm_col.metric(pm_symbol + " prev. close", "Unavailable")
            pm_col.caption(pm_error)

with st.sidebar:
    st.header("Dashboard controls")
    selected=st.multiselect("Indices to monitor",list(INDEXES),default=list(INDEXES))
    refresh=st.selectbox("Refresh interval",[60,90,120],index=0)
    sound=st.checkbox("Enable sound alerts",value=True)
    st.caption("Option-chain requests are rate limited by Dhan. A full five-index refresh may take some time.")
    test_sound=st.button("🔔 Test alert sound")
    st_autorefresh(interval=refresh*1000,key="options_refresh")

if test_sound:
    components.html("""<script>try { const C=window.parent; const ctx=new (C.AudioContext||C.webkitAudioContext)(); const o=ctx.createOscillator(),g=ctx.createGain();o.connect(g);g.connect(ctx.destination);o.frequency.value=880;g.gain.value=0.1;o.start();o.stop(ctx.currentTime+0.35);}catch(e){}</script>""",height=0)
if not selected:
    st.info("Select at least one index.")
    st.stop()
try:
    dhan=connect()
except Exception as e:
    st.error(f"Dhan connection failed: {e}")
    st.stop()

if "opt_expiries" not in st.session_state: st.session_state.opt_expiries={}
if "opt_last_signal" not in st.session_state: st.session_state.opt_last_signal={}
if "opt_results" not in st.session_state: st.session_state.opt_results={}

if st.button("↻ Refresh all indices now",type="primary") or time.time()-st.session_state.get("opt_last_refresh",0)>=refresh:
    errors=[]
    progress=st.progress(0, text="Starting market-data refresh…")
    status=st.status("Refreshing selected indices", expanded=True)
    for ix,symbol in enumerate(selected):
        status.write(f"Loading {symbol} ({ix+1}/{len(selected)})…")
        progress.progress(ix/len(selected), text=f"Fetching {symbol}…")
        cfg=INDEXES[symbol]
        try:
            if symbol not in st.session_state.opt_expiries:
                st.session_state.opt_expiries[symbol]=get_expiries(dhan,cfg)
                time.sleep(3.1)
            expiries=st.session_state.opt_expiries[symbol]
            if not expiries: raise RuntimeError("No active option expiries returned by Dhan.")
            expiry=expiries[0]
            chain,chain_spot=get_chain(dhan,cfg,expiry)
            st.session_state.opt_last_chain_call=time.time()
            time.sleep(3.1)
            spot_row={"symbol":symbol,"security_id":str(cfg["id"]),"exchange_segment":"IDX_I",
                      "instrument_type":"INDEX","kind":"INDEX","lot_size":1}
            spot_df=fetch_minutes(dhan,spot_row,lookback_days=3)
            spot_value=float(spot_df["close"].iloc[-1]) if not spot_df.empty else chain_spot
            analysis=analyse_chain(chain,spot_value,spot_df)
            analysis["option_contract"]=select_option_contract(chain,analysis["signal"],spot_value)
            futrow=resolve_near_future(symbol,cfg["exchange"])
            fut_price=None; fut_change=None; fut_name=None
            if futrow:
                try:
                    fdf=fetch_minutes(dhan,futrow,lookback_days=3)
                    if not fdf.empty:
                        fut_price=float(fdf["close"].iloc[-1]); fut_name=futrow["symbol"]
                        fut_change=float(fdf["close"].iloc[-1]-fdf["close"].iloc[-2]) if len(fdf)>1 else None
                except Exception as fe: errors.append(f"{symbol} futures: {fe}")
            analysis.update({"expiry":expiry,"chain":chain,"spot_df":spot_df,
                             "futures_price":fut_price,"futures_change":fut_change,"futures_symbol":fut_name,
                             "updated":datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%H:%M:%S")})
            st.session_state.opt_results[symbol]=analysis
            sig=analysis["signal"]
            if sig!="WAIT" and st.session_state.opt_last_signal.get(symbol)!=sig:
                st.session_state.opt_last_signal[symbol]=sig
                st.session_state["new_alert_"+symbol]=True
            elif sig=="WAIT":
                st.session_state.opt_last_signal[symbol]="WAIT"
        except Exception as e:
            detail = f"{symbol}: {type(e).__name__}: {repr(e)}"
            errors.append(detail)
            status.write(f"ERROR — {detail}")
            status.write(traceback.format_exc(limit=5))
        time.sleep(3.1)
        progress.progress((ix+1)/len(selected), text=f"Processed {symbol} ({ix+1}/{len(selected)})")
    st.session_state.opt_errors=errors
    st.session_state.opt_last_refresh=time.time()
    if errors:
        status.update(label="Refresh finished with data errors", state="error", expanded=True)
        for err in errors: status.write(err)
    else:
        status.update(label="All selected indices refreshed", state="complete", expanded=False)
    progress.empty()

st.caption(f"Last dashboard refresh: {datetime.fromtimestamp(st.session_state.get('opt_last_refresh',time.time())).strftime('%d-%b-%Y %H:%M:%S')} · Browser sound requires interaction and permission.")
for symbol in selected:
    if symbol not in st.session_state.opt_results:
        st.warning(f"{symbol}: Waiting for first successful data refresh.")
        continue
    a=st.session_state.opt_results[symbol]
    st.divider()
    st.subheader("▰  "+symbol+"     ·     Expiry "+a["expiry"])
    cols=st.columns(5)
    cols[0].metric("SPOT",f'{a["spot"]:,.2f}' if a["spot"] else "—")
    cols[1].metric("FUTURES",f'{a["futures_price"]:,.2f}' if a["futures_price"] else "Unavailable",
                   f'{a["futures_change"]:+.2f}' if a["futures_change"] is not None else None)
    cols[2].metric("PCR (OI)",f'{a["pcr"]:.2f}')
    cols[3].metric("SUPPORT (PE OI)",f'{a["support"]:,.0f}')
    cols[4].metric("RESISTANCE (CE OI)",f'{a["resistance"]:,.0f}')
    vwap_text=f'{a["vwap"]:,.2f}' if a.get("vwap") is not None else "Unavailable (index volume not supplied)"
    st.markdown(f'<div class="signalbox"><h3>{a["signal"]}</h3><b>Market trend:</b> {a.get("trend","Unknown")} &nbsp; | &nbsp; <b>Filter score:</b> Bull {a.get("bull_score",0)}/6 · Bear {a.get("bear_score",0)}/6<br/><b>What OI + price suggest:</b> {a["oi_read"]}<br/><b>Signal basis:</b> {a["why"]}<br/><b>Spot VWAP:</b> {vwap_text} &nbsp; | &nbsp; <b>Near-ATM CE OI Δ:</b> {a["near_ce_change"]:,.0f} &nbsp; | &nbsp; <b>Near-ATM PE OI Δ:</b> {a["near_pe_change"]:,.0f}<br/><small>Updated {a["updated"]}. Filter score is confluence, not a statistical win probability.</small></div>',unsafe_allow_html=True)
    st.markdown("**Trade plan — underlying index levels (not option premium)**")
    level_cols=st.columns(5)
    level_values=[("Entry trigger",a.get("entry_level")),("Stop-loss",a.get("stop_level")),("Target 1",a.get("target1_level")),("Target 2",a.get("target2_level")),("ATR (5m)",a.get("atr"))]
    for col,(label,value) in zip(level_cols,level_values):
        col.metric(label,f"{value:,.2f}" if value is not None else "—")
    st.caption("Entry is a spot-index breakout trigger. Select the corresponding liquid CE/PE contract separately and verify its live premium, bid/ask spread and risk before entry. If levels show —, the setup is not confirmed.")
    option= a.get("option_contract")
    st.markdown("**Suggested option contract — premium-based quote check**")
    if option is None:
        st.info("No CE/PE contract suggested because the index signal is WAIT.")
    elif option.get("status")!="ready":
        st.warning("Index signal exists, but no option contract passed liquidity checks: "+option.get("reason","Unavailable"))
    else:
        oc=st.columns(6)
        oc[0].metric("Contract",f'{option["strike"]:,.0f} {option["side"]}')
        oc[1].metric("Option LTP",f'{option["ltp"]:,.2f}')
        oc[2].metric("Buy ask",f'{option["ask"]:,.2f}')
        oc[3].metric("Premium SL",f'{option["stop_premium"]:,.2f}')
        oc[4].metric("Premium T1 / T2",f'{option["target1_premium"]:,.2f} / {option["target2_premium"]:,.2f}')
        oc[5].metric("Bid/ask spread",f'{option["spread_pct"]:.2f}%')
        st.caption(f'Option volume: {option["volume"]:,} · OI: {option["oi"]:,} · Delta: {option["delta"] if option["delta"] is not None else "not supplied"} · Security ID: {option["security_id"] or "not supplied"}')
        st.caption(option["risk_note"])

    chain=a["chain"]
    spot=a["spot"] or float(chain["Strike"].median())
    view=chain[(chain["Strike"]>=spot-1500)&(chain["Strike"]<=spot+1500)].copy()
    st.dataframe(view,use_container_width=True,hide_index=True)
    if st.session_state.get("new_alert_"+symbol,False) and sound:
        components.html("""<script>
        try { const C=window.parent; const ctx=new (C.AudioContext||C.webkitAudioContext)();
        const o=ctx.createOscillator(),g=ctx.createGain(); o.connect(g);g.connect(ctx.destination);
        o.frequency.value=880;g.gain.value=0.08;o.start();o.stop(ctx.currentTime+0.25); } catch(e) {}
        </script>""",height=0)
        st.session_state["new_alert_"+symbol]=False

for err in st.session_state.get("opt_errors",[]): st.warning(err)
st.caption("Signal filters combine 5-minute EMA trend, recent range breakout, VWAP when volume exists, option-chain PCR, nearby OI change and option volume. OI change is versus previous-day OI—not live intraday OI build-up. Support/resistance are highest-OI strikes, not guaranteed reversal points. Entry/SL/targets are underlying index levels, not option premiums. Historical/live data, entitlements and API latency depend on Dhan.")
