import time
from datetime import datetime
import streamlit as st
import pandas as pd
import streamlit.components.v1 as components
from streamlit_autorefresh import st_autorefresh
from dhan_client import connect, fetch_minutes
from options_dashboard import INDEXES, get_expiries, get_chain, analyse_chain, resolve_near_future

st.set_page_config(page_title="Index Options 360", page_icon="📊", layout="wide")
st.markdown("""
<style>
.stApp{background:#0b1220;color:#e5e7eb}.block-container{max-width:1700px;padding-top:1rem}
[data-testid="stMetric"]{background:#111c2f;padding:12px;border-radius:10px}
.signalbox{padding:16px;border:1px solid #475569;border-radius:12px;background:#111c2f}
</style>
""",unsafe_allow_html=True)
st.title("📊 INDEX OPTIONS 360")
st.caption("DhanHQ live market analysis · Spot + Futures + Option Chain · CE/PE decision support · No orders")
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
    for ix,symbol in enumerate(selected):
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
                             "updated":datetime.now().strftime("%H:%M:%S")})
            st.session_state.opt_results[symbol]=analysis
            sig=analysis["signal"]
            if sig!="WAIT" and st.session_state.opt_last_signal.get(symbol)!=sig:
                st.session_state.opt_last_signal[symbol]=sig
                st.session_state["new_alert_"+symbol]=True
            elif sig=="WAIT":
                st.session_state.opt_last_signal[symbol]="WAIT"
        except Exception as e:
            errors.append(f"{symbol}: {e}")
        time.sleep(3.1)
    st.session_state.opt_errors=errors
    st.session_state.opt_last_refresh=time.time()

st.caption(f"Last dashboard refresh: {datetime.fromtimestamp(st.session_state.get('opt_last_refresh',time.time())).strftime('%d-%b-%Y %H:%M:%S')} · Browser sound requires interaction and permission.")
for symbol in selected:
    if symbol not in st.session_state.opt_results:
        st.warning(f"{symbol}: Waiting for first successful data refresh.")
        continue
    a=st.session_state.opt_results[symbol]
    st.divider()
    st.subheader(symbol+" · "+a["expiry"])
    cols=st.columns(5)
    cols[0].metric("SPOT",f'{a["spot"]:,.2f}' if a["spot"] else "—")
    cols[1].metric("FUTURES",f'{a["futures_price"]:,.2f}' if a["futures_price"] else "Unavailable",
                   f'{a["futures_change"]:+.2f}' if a["futures_change"] is not None else None)
    cols[2].metric("PCR (OI)",f'{a["pcr"]:.2f}')
    cols[3].metric("SUPPORT (PE OI)",f'{a["support"]:,.0f}')
    cols[4].metric("RESISTANCE (CE OI)",f'{a["resistance"]:,.0f}')
    st.markdown(f'<div class="signalbox"><h3>{a["signal"]}</h3><b>What OI + price suggest:</b> {a["oi_read"]}<br/><b>Signal basis:</b> {a["why"]}<br/><b>Spot VWAP:</b> {a["vwap"]:,.2f} &nbsp; | &nbsp; <b>Near-ATM CE OI change:</b> {a["near_ce_change"]:,.0f} &nbsp; | &nbsp; <b>Near-ATM PE OI change:</b> {a["near_pe_change"]:,.0f}<br/><small>Updated {a["updated"]}. This is a rule-based indication, not a guaranteed trade.</small></div>',unsafe_allow_html=True)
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
st.caption("Support/resistance use highest strike-wise PE/CE open interest in the returned expiry. OI change is calculated against previous-day OI. Intraday OI build-up classification uses nearby aggregate OI changes and spot candle direction; interpret as context, not certainty. Data availability, entitlement and API latency depend on Dhan.")
