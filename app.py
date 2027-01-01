from datetime import datetime, timedelta
import time
import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh
from dhan_client import connect, fetch_minutes
from engine import make_signal
from backtest import run_backtest

st.set_page_config(page_title="Breakout Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
.stApp{background:#0b1220;color:#e5e7eb}.block-container{max-width:1600px;padding-top:1rem}
[data-testid="stMetric"]{background:#111c2f;padding:14px;border-radius:12px}
.signal{background:#111c2f;border:1px solid #334155;border-radius:14px;padding:18px;margin:8px 0}
</style>""", unsafe_allow_html=True)
st.title("📈 BREAKOUT PRO")
st.caption("DHANHQ · NSE STOCK & INDEX SCANNER · SIGNAL ONLY — NO ORDERS")
STRATEGY_VERSION = "v6-live-nifty-alignment"
if st.session_state.get("bt_strategy_version") != STRATEGY_VERSION:
    for key in ("bt_trades", "bt_errors", "bt_period"):
        st.session_state.pop(key, None)
    st.session_state["bt_strategy_version"] = STRATEGY_VERSION

with st.sidebar:
    st.header("Strategy settings")
    vol_mult = st.number_input("Volume multiple",1.0,5.0,1.5,0.1)
    risk_cap = st.number_input("Maximum stock risk ₹",100,2000,2000,100)
    refresh = st.selectbox("Scan refresh (seconds)",[30,60,120],index=1)
    st.caption("30m O/C above/below EMA9 + session VWAP; 30m close above/below prior close and day open · same completed NIFTY 30m direction required · 5m close breakout · swing SL · 2R")
    st_autorefresh(interval=int(refresh) * 1000, key="breakout_auto_refresh")

from universe import build_default_watchlist

st.subheader("Backtest universe")
use_custom = st.checkbox("Use my own uploaded watchlist instead", value=False)
if use_custom:
    up = st.file_uploader("Upload custom Dhan watchlist CSV",type=["csv"])
    if up:
        watch = pd.read_csv(up)
    else:
        st.info("Upload your custom CSV, or untick this option to use the automatic full universe.")
        st.stop()
else:
    if st.button("↻ Load all 50 NIFTY stocks + 4 indices", type="secondary"):
        st.session_state.pop("auto_watchlist", None)
    if "auto_watchlist" not in st.session_state:
        with st.spinner("Downloading Dhan instrument master and resolving all symbols..."):
            try:
                st.session_state["auto_watchlist"] = build_default_watchlist(include_indices=True)
            except Exception as exc:
                st.error(str(exc))
                st.stop()
    watch = st.session_state["auto_watchlist"]

required = ["symbol","security_id","exchange_segment","instrument_type","kind","lot_size"]
if any(c not in watch.columns for c in required):
    st.error("Watchlist is missing required columns: " + ", ".join(required)); st.stop()
st.success(f"Loaded {len(watch)} instruments: {int((watch.kind == 'STOCK').sum())} stocks and {int((watch.kind == 'INDEX').sum())} indices.")
with st.expander("Instruments included"):
    st.dataframe(watch[required], use_container_width=True, hide_index=True)
try:
    dhan = connect()
except Exception as e:
    st.error(str(e)); st.info("Create .streamlit/secrets.toml locally using the example file in the repository."); st.stop()

tab_live, tab_backtest = st.tabs(["🔴 Live scanner","🧪 Backtest"])
with tab_backtest:
    st.subheader("Historical strategy backtest")
    st.caption("Backtest dates default to December 2026. Data must be available from Dhan for the selected instruments.")
    c1,c2,c3 = st.columns(3)
    start_date = c1.date_input("Start date", value=datetime(2026,12,1).date())
    end_date = c2.date_input("End date", value=datetime(2026,12,31).date())
    costs = c3.number_input("Estimated costs per completed trade (₹)", min_value=0.0, value=0.0, step=5.0)
    st.caption("Entry is at the confirmed 5-minute candle close. If stop and target are both touched in one candle, stop-loss is assumed first. Positions are closed at the session close if neither level is hit.")
    if st.button("▶ Run FRESH backtest with updated filters", type="primary"):
        if start_date > end_date:
            st.error("Start date must be on or before end date.")
        else:
            all_trades=[]; errors=[]; progress=st.progress(0)
            rows=watch.to_dict("records")
            candle_data={}
            for ix,row in enumerate(rows):
                try:
                    candle_data[str(row["symbol"]).upper()]=fetch_minutes(
                        dhan,row,from_date=f"{(start_date - timedelta(days=20))} 09:00:00",
                        to_date=f"{end_date} 16:00:00")
                except Exception as e:
                    errors.append(f'{row["symbol"]}: {e}')
                progress.progress((ix+1)/max(1,len(rows)))
            nifty_df=candle_data.get("NIFTY")
            if nifty_df is None or nifty_df.empty:
                errors.append("NIFTY benchmark data is missing: stock and index trades cannot be direction-filtered.")
            else:
                for ix,row in enumerate(rows):
                    symbol=str(row["symbol"])
                    candles=candle_data.get(symbol.upper())
                    if candles is None or candles.empty:
                        continue
                    try:
                        trades=run_backtest(symbol,str(row["kind"]),candles,
                            start_date,end_date,risk_cap=float(risk_cap),volume_multiple=float(vol_mult),
                            costs_per_trade=float(costs),lot_size=int(row["lot_size"]),
                            nifty_df=nifty_df)
                        if not trades.empty: all_trades.append(trades)
                    except Exception as e:
                        errors.append(f'{symbol}: {e}')
                    progress.progress((ix+1)/max(1,len(rows)))
            progress.empty()
            combined=pd.concat(all_trades,ignore_index=True) if all_trades else pd.DataFrame()
            st.session_state["bt_trades"]=combined
            st.session_state["bt_errors"]=errors
            st.session_state["bt_period"]=f"{start_date} to {end_date}"
            st.session_state["bt_strategy_version"]=STRATEGY_VERSION
    if "bt_trades" in st.session_state:
        st.info(f"Results: {st.session_state.get('bt_period', 'unknown period')} · Strategy {st.session_state.get('bt_strategy_version', 'unknown')} · Stock risk ₹2,000 · Prior-day close + today-open filter enabled; stock trades aligned with the same completed NIFTY 30-minute candle.")
        trades=st.session_state["bt_trades"]
        if trades.empty:
            st.warning("No trades were generated. Check data errors, date range, and watchlist symbols.")
        else:
            wins=int((trades["net_pnl"]>0).sum())
            stock_net=float(trades.loc[trades.kind=="STOCK","net_pnl"].sum())
            index_points=float(trades.loc[trades.kind=="INDEX","pnl_points"].sum())
            a,b,c,d=st.columns(4)
            a.metric("Trades",len(trades)); b.metric("Win rate",f"{wins/len(trades)*100:.1f}%")
            c.metric("Stocks net P&L",f"₹{stock_net:,.2f}")
            d.metric("Indices net points",f"{index_points:,.2f}")
            st.caption("Stock P&L is estimated in rupees using the ₹2,000 maximum risk-based quantity. Index results are shown in index points (one index unit); they are not converted to rupees or treated as option trades.")
            st.subheader("Performance by symbol")
            summary=trades.groupby(["kind","symbol","pnl_unit"]).agg(trades=("symbol","count"),win_rate=("net_pnl",lambda x:(x>0).mean()*100),net_result=("net_pnl","sum"),avg_R=("r_multiple","mean")).reset_index()
            st.dataframe(summary,use_container_width=True,hide_index=True)
            st.subheader("Trade log")
            st.dataframe(trades,use_container_width=True,hide_index=True)
            st.download_button("Download trade log CSV",trades.to_csv(index=False).encode("utf-8"),"breakout_backtest_trades.csv","text/csv")
        for err in st.session_state.get("bt_errors",[]): st.warning(err)

with tab_live:
    if "signals" not in st.session_state: st.session_state["signals"] = {}
    if st.button("↻ Scan now",type="primary") or time.time()-st.session_state.get("last_scan_epoch",0)>refresh:
        errors=[]; progress=st.progress(0)
        rows=watch.to_dict("records")
        live_candles={}
        for i,row in enumerate(rows):
            try:
                live_candles[str(row["symbol"]).upper()]=fetch_minutes(dhan,row,lookback_days=5)
            except Exception as e:
                errors.append(str(row["symbol"])+": "+str(e))
            progress.progress((i+1)/max(1,len(rows)))
            time.sleep(0.2)
        nifty_live=live_candles.get("NIFTY")
        if nifty_live is None or nifty_live.empty:
            errors.append("NIFTY benchmark candles unavailable; stock and non-NIFTY index signals are blocked by the direction filter.")
        else:
            for i,row in enumerate(rows):
                symbol=str(row["symbol"])
                candles=live_candles.get(symbol.upper())
                if candles is None or candles.empty:
                    continue
                try:
                    signal=make_signal(symbol,str(row["kind"]),candles,
                        lot_size=int(row["lot_size"]),risk_cap=float(risk_cap),
                        volume_multiple=float(vol_mult),nifty_df=nifty_live)
                    if signal:
                        key=signal.symbol+signal.side+signal.signal_time.isoformat()
                        st.session_state["signals"][key]=signal
                except Exception as e: errors.append(symbol+": "+str(e))
                progress.progress((len(rows)+i+1)/max(1,2*len(rows)))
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
        risk_label="RISK (POINTS)" if s.kind=="INDEX" else "PLANNED RISK (₹)"
        st.markdown(f"""
        <div class="signal">
        <div style="display:flex;justify-content:space-between"><h3>{s.symbol}</h3><h3 style="color:{color}">{s.side}</h3></div>
        <p>Relative volume: {s.volume_ratio:.2f}x &nbsp; | &nbsp; Expires in: {remaining}s</p>
        <div style="display:flex;gap:35px;flex-wrap:wrap">
        <div><small>ENTRY</small><h3>{s.entry:,.2f}</h3></div><div><small>STOP LOSS</small><h3>{s.stop_loss:,.2f}</h3></div>
        <div><small>TARGET</small><h3>{s.target:,.2f}</h3></div><div><small>QUANTITY</small><h3>{s.quantity}</h3></div>
        <div><small>{risk_label}</small><h3>{s.risk_rupees:,.2f}</h3></div></div>
        <p style="color:#94a3b8">{s.reason}</p></div>""",unsafe_allow_html=True)
    with st.expander("Watchlist"): st.dataframe(watch[required],use_container_width=True,hide_index=True)
    with st.expander("Data warnings"):
        for e in st.session_state.get("scan_errors",[]): st.warning(e)
st.caption("Signal-only tool. No orders are sent. Backtest results are historical simulation, not a guarantee of future performance.")
