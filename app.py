from datetime import datetime
import time
import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh
from dhan_client import connect, fetch_minutes
from engine import make_signal

st.set_page_config(page_title="Breakout Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
.stApp{background:#0b1220;color:#e5e7eb}.block-container{max-width:1600px;padding-top:1rem}
[data-testid="stMetric"]{background:#111c2f;padding:14px;border-radius:12px}
.signal{background:#111c2f;border:1px solid #334155;border-radius:14px;padding:18px;margin:8px 0}
</style>""", unsafe_allow_html=True)
st.title("📈 BREAKOUT PRO")
st.caption("DHANHQ · NSE SCANNER · SIGNAL ONLY — NO ORDERS")
with st.sidebar:
    st.header("Strategy settings")
    vol_mult = st.number_input("Volume multiple",1.0,5.0,1.5,0.1)
    risk_cap = st.number_input("Maximum stock risk ₹",100,1000,1000,100)
    refresh = st.selectbox("Scan refresh (seconds)",[30,60,120],index=1)
    st.caption("30m reference range · 5m breakout close · 5m swing stop · 2R target · 5m expiry")
    st_autorefresh(interval=int(refresh) * 1000, key="breakout_auto_refresh")
up = st.file_uploader("Upload your Dhan watchlist CSV",type=["csv"])
if up:
    st.session_state["watchlist"] = pd.read_csv(up)
if "watchlist" not in st.session_state:
    st.info("Upload a CSV with: symbol, security_id, exchange_segment, instrument_type, kind, lot_size")
    st.code("symbol,security_id,exchange_segment,instrument_type,kind,lot_size\nNIFTY,13,IDX_I,INDEX,INDEX,1\nRELIANCE,2885,NSE_EQ,EQUITY,STOCK,1")
    st.stop()
watch = st.session_state["watchlist"]
required = ["symbol","security_id","exchange_segment","instrument_type","kind","lot_size"]
if any(c not in watch.columns for c in required):
    st.error("Your CSV must contain: " + ", ".join(required)); st.stop()
try:
    dhan = connect()
except Exception as e:
    st.error(str(e)); st.info("Create .streamlit/secrets.toml locally using the example file in the repository."); st.stop()
if "signals" not in st.session_state: st.session_state["signals"] = {}
if st.button("↻ Scan now",type="primary") or time.time()-st.session_state.get("last_scan_epoch",0)>refresh:
    errors=[]; progress=st.progress(0)
    for i,row in enumerate(watch.to_dict("records")):
        try:
            candles=fetch_minutes(dhan,row)
            signal=make_signal(str(row["symbol"]),str(row["kind"]),candles,
                lot_size=int(row["lot_size"]),risk_cap=float(risk_cap),volume_multiple=float(vol_mult))
            if signal:
                key=signal.symbol+signal.side+signal.signal_time.isoformat()
                st.session_state["signals"][key]=signal
        except Exception as e: errors.append(str(row["symbol"])+": "+str(e))
        progress.progress((i+1)/max(1,len(watch)))
        time.sleep(0.2)
    progress.empty(); st.session_state["last_scan_epoch"]=time.time()
    st.session_state["last_scan"]=datetime.now().strftime("%H:%M:%S")
    st.session_state["scan_errors"]=errors
now=datetime.now().astimezone()
active=[]
for k,s in list(st.session_state["signals"].items()):
    if now <= s.expires_at: active.append(s)
    else: del st.session_state["signals"][k]
buys=sum(s.side=="BUY" for s in active); sells=sum(s.side=="SELL" for s in active)
a,b,c,d=st.columns(4); a.metric("ACTIVE BUY",buys); b.metric("ACTIVE SELL",sells)
c.metric("WATCHLIST",len(watch)); d.metric("LAST SCAN",st.session_state.get("last_scan","—"))
st.subheader("⚡ Live signal cards")
if not active: st.info("No active confirmed signals right now.")
for s in sorted(active,key=lambda x:x.signal_time,reverse=True):
    color="#22c55e" if s.side=="BUY" else "#ef4444"
    remaining=max(0,int((s.expires_at-now).total_seconds()))
    st.markdown(f"""
    <div class="signal">
    <div style="display:flex;justify-content:space-between"><h3>{s.symbol}</h3><h3 style="color:{color}">{s.side}</h3></div>
    <p>Relative volume: {s.volume_ratio:.2f}x &nbsp; | &nbsp; Expires in: {remaining}s</p>
    <div style="display:flex;gap:35px;flex-wrap:wrap">
    <div><small>ENTRY</small><h3>{s.entry:,.2f}</h3></div>
    <div><small>STOP LOSS</small><h3>{s.stop_loss:,.2f}</h3></div>
    <div><small>TARGET</small><h3>{s.target:,.2f}</h3></div>
    <div><small>QUANTITY</small><h3>{s.quantity}</h3></div>
    <div><small>PLANNED RISK</small><h3>₹{s.risk_rupees:,.2f}</h3></div></div>
    <p style="color:#94a3b8">{s.reason}</p></div>""",unsafe_allow_html=True)
with st.expander("Watchlist"): st.dataframe(watch[required],use_container_width=True,hide_index=True)
with st.expander("Data warnings"):
    for e in st.session_state.get("scan_errors",[]): st.warning(e)
st.caption("Signal-only tool. No orders are sent. Option contract selection and option-premium risk sizing are not enabled until the live option-chain schema and instrument master are verified.")
