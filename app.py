import time
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit_autorefresh import st_autorefresh

from dhan_client import connect
from market_cards import get_index_card_data
from stock_scanner import scan_open_close_breadth

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="NIFTY Signal Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
:root { color-scheme: dark; }
.stApp { background: radial-gradient(ellipse at 15% 0%, #14243a 0%, #0a1220 48%, #080e19 100%); color: #e8eef8; }
.block-container { max-width: 1500px; padding: 1.8rem 1rem 1.5rem; }
h1 { font-size: 1.8rem !important; font-weight: 850 !important; color: #f5f8ff; margin: 0 !important; }
[data-testid="stHeadingWithActionElements"]:has(h1) { margin-bottom: 0 !important; padding-bottom: 0 !important; }
h3 { margin: 0 0 .45rem !important; }
[data-testid="stHeadingWithActionElements"]:has(h3) { margin-top: 0 !important; padding-top: 0 !important; }
.market-index-grid { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; }
.market-index-card { border: 1px solid #344760; border-radius: 12px; padding: 11px 12px; min-height: 112px; background: linear-gradient(145deg,#14243a,#101b2b); min-width: 0; }
.market-index-card.green { border: 1.5px solid #20f078; background: linear-gradient(145deg,#123c30,#102a29); animation: marketGreenBlink 1.35s infinite; }
.market-index-card.mixed { border: 1.5px solid #ffd43b; background: linear-gradient(145deg,#3a3216,#202719); box-shadow: 0 0 14px rgba(255,212,59,.25); }
.market-index-card.red { border: 1.5px solid #ff5268; background: linear-gradient(145deg,#421d2a,#241a29); box-shadow: 0 0 14px rgba(255,82,104,.22); }
@keyframes marketGreenBlink {
  0%, 100% { box-shadow: 0 0 0 1px rgba(34,197,94,.35), 0 0 12px rgba(34,197,94,.16); }
  50% { box-shadow: 0 0 0 2px rgba(34,197,94,.95), 0 0 23px rgba(34,197,94,.55); }
}
.market-index-name { color: #aebed2; font-size: .78rem; font-weight: 750; letter-spacing: .05em; }
.market-index-price { color: #f5f8ff; font-size: 1.35rem; font-weight: 850; margin: 7px 0 5px; }
.market-index-state { color: #20f078; font-size: .72rem; font-weight: 850; }
.market-index-mixed { color: #ffd43b; font-size: .72rem; font-weight: 850; }
.market-index-bearish { color: #ff6478; font-size: .72rem; font-weight: 850; }
.market-index-neutral { color: #aebed2; font-size: .72rem; font-weight: 700; }
.market-index-meta { color: #9aabc2; font-size: .68rem; line-height: 1.5; margin-top: 7px; }
.prayer { margin-top: 1.5rem; padding: .9rem .6rem; border: 1px solid #8b7440; border-radius: 12px; text-align: center; background: linear-gradient(110deg,#211a12,#172033); }
@media (max-width: 700px) {
  .block-container { padding: 2.1rem .5rem 1rem !important; }
  h1 { font-size: 1.45rem !important; margin: 0 !important; }
  [data-testid="stHeadingWithActionElements"]:has(h1) { margin-bottom: 0 !important; padding-bottom: 0 !important; }
  h3 { margin: 0 0 .4rem !important; }
  [data-testid="stHeadingWithActionElements"]:has(h3) { margin-top: 0 !important; padding-top: 0 !important; }
  .market-index-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
  .market-index-card { padding: 9px 8px; min-height: 92px; border-radius: 10px; }
  .market-index-name { font-size: .67rem; }
  .market-index-price { font-size: 1.05rem; margin: 5px 0 3px; }
  .market-index-state, .market-index-mixed, .market-index-neutral { font-size: .61rem; }
  .market-index-meta { font-size: .58rem; line-height: 1.35; }
}
</style>
""", unsafe_allow_html=True)

st.title("📈 NIFTY SIGNAL PRO")
st_autorefresh(interval=60_000, key="index_cards_auto_refresh")

if "market_cards_data" not in st.session_state or time.time() - st.session_state.get("market_cards_at", 0) >= 60:
    try:
        dhan = connect()
        st.session_state.market_cards_data = get_index_card_data(dhan)
        st.session_state.market_cards_error = None
    except Exception as exc:
        st.session_state.market_cards_data = {}
        st.session_state.market_cards_error = f"{type(exc).__name__}: {exc}"
    st.session_state.market_cards_at = time.time()

st.markdown("### MARKET OVERVIEW")
card_html = []
card_data = st.session_state.get("market_cards_data", {})
for label in ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "MIDCAP NIFTY"]:
    item = card_data.get(label, {})
    if item.get("error") or not item:
        card_html.append(
            f'<div class="market-index-card"><div class="market-index-name">{label}</div>'
            '<div class="market-index-neutral">DATA UNAVAILABLE</div></div>')
        continue
    price = float(item["price"])
    day_open = float(item["today_open"])
    previous_close = float(item["previous_close"])
    above_open = price > day_open
    above_previous_close = price > previous_close
    green = above_open and above_previous_close
    mixed = above_open != above_previous_close
    bearish = price < day_open and price < previous_close
    css = "green" if green else ("mixed" if mixed else ("red" if bearish else ""))
    state = "▲ BULLISH" if green else ("◆ MIXED" if mixed else ("▼ BEARISH" if bearish else "NEUTRAL"))
    state_class = ("market-index-state" if green else
                   "market-index-mixed" if mixed else
                   "market-index-bearish" if bearish else "market-index-neutral")
    card_html.append(
        f'<div class="market-index-card {css}"><div class="market-index-name">{label}</div>'
        f'<div class="market-index-price">{price:,.2f}</div>'
        f'<div class="{state_class}">{state}</div>'
        f'<div class="market-index-meta">Open {day_open:,.2f} · Prev {previous_close:,.2f}</div></div>')

st.markdown('<div class="market-index-grid">' + "".join(card_html) + '</div>', unsafe_allow_html=True)
if st.session_state.get("market_cards_error"):
    st.caption("Dhan data connection issue: " + st.session_state.market_cards_error)

st.caption("Auto-refreshes every 1 minute · Data source: Dhan")

# NSE cash-stock breadth is cached for five minutes to avoid repeatedly
# requesting 50 symbols from Dhan on every one-minute page refresh.
breadth_cache_seconds = 60 if st.session_state.get("nse_breadth_errors") else 300
if "nse_breadth_at" not in st.session_state or time.time() - st.session_state.get("nse_breadth_at", 0) >= breadth_cache_seconds:
    try:
        if "dhan" not in locals():
            dhan = connect()
        with st.spinner("Loading NSE stock OHLC and volume…"):
            bullish_stocks, bearish_stocks, breadth_errors = scan_open_close_breadth(dhan)
        st.session_state.nse_bullish_stocks = bullish_stocks
        st.session_state.nse_bearish_stocks = bearish_stocks
        st.session_state.nse_breadth_errors = breadth_errors
    except Exception as exc:
        st.session_state.nse_bullish_stocks = pd.DataFrame()
        st.session_state.nse_bearish_stocks = pd.DataFrame()
        st.session_state.nse_breadth_errors = [f"{type(exc).__name__}: {exc}"]
    st.session_state.nse_breadth_at = time.time()

bullish_table = st.session_state.get("nse_bullish_stocks")
with st.expander("NSE STOCKS ABOVE BOTH · BULLISH", expanded=False):
    st.caption("LTP above today's open and previous trading day's close.")
    if bullish_table is not None and not bullish_table.empty:
        st.dataframe(bullish_table, use_container_width=True, hide_index=True)
    else:
        st.info("No stocks currently meet both bullish conditions, or Dhan data is unavailable.")

bearish_table = st.session_state.get("nse_bearish_stocks")
with st.expander("NSE STOCKS BELOW BOTH · BEARISH", expanded=False):
    st.caption("LTP below today's open and previous trading day's close.")
    if bearish_table is not None and not bearish_table.empty:
        st.dataframe(bearish_table, use_container_width=True, hide_index=True)
    else:
        st.info("No stocks currently meet both bearish conditions, or Dhan data is unavailable.")

breadth_errors = st.session_state.get("nse_breadth_errors", [])
if breadth_errors:
    with st.expander(f"NSE data unavailable ({len(breadth_errors)})"):
        st.write(breadth_errors)
st.caption("NSE stock tables refresh every 5 minutes · OHLC and cumulative today's volume from Dhan.")

mantras = [
    ("ॐ गं गणपतये नमः", "Om Gam Ganapataye Namah", "Lord Ganesha"),
    ("ॐ श्रीं महालक्ष्म्यै नमः", "Om Shreem Mahalakshmyai Namah", "Goddess Mahalakshmi"),
]
mantra_index = int(datetime.now(IST).timestamp() // 60) % len(mantras)
devanagari, transliteration, deity = mantras[mantra_index]
st.markdown(
    f'<div class="prayer"><div style="font-size:.75rem;letter-spacing:.12em;color:#d9b96e;">🙏 DAILY PRAYER</div>'
    f'<div style="font-size:1.35rem;font-weight:700;color:#ffe2a0;margin:.35rem 0;">{devanagari}</div>'
    f'<div style="font-size:.85rem;color:#e8d5b2;">{transliteration} · {deity}</div></div>',
    unsafe_allow_html=True,
)
