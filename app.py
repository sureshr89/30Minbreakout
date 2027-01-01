import time
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit_autorefresh import st_autorefresh

from dhan_client import connect
from market_cards import get_index_card_data
from dhan_client import fetch_minutes
from options_dashboard import INDEXES, get_expiries, select_option_expiry, get_chain, analyse_chain

IST = ZoneInfo("Asia/Kolkata")

st.set_page_config(page_title="NIFTY Signal Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
:root { color-scheme: dark; }
.stApp { background: radial-gradient(ellipse at 15% 0%, #14243a 0%, #0a1220 48%, #080e19 100%); color: #e8eef8; }
.block-container { max-width: 1500px; padding: 2.4rem 1rem 1.5rem; }
.stMainBlockContainer [data-testid="stVerticalBlock"] { gap: .35rem !important; }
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
  .block-container { padding: 2.8rem .5rem 1rem !important; }
  .stMainBlockContainer [data-testid="stVerticalBlock"] { gap: .25rem !important; }
  h1 { font-size: 1.45rem !important; margin: 0 !important; line-height: 1.2 !important; }
  [data-testid="stHeadingWithActionElements"]:has(h1) { margin-top: 0 !important; margin-bottom: 0 !important; padding-bottom: 0 !important; }
  h3 { margin: 0 0 .35rem !important; }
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
manual_refresh = st.button("🔄 Refresh market analysis & get latest strategy", type="primary", use_container_width=True)

if manual_refresh or "market_cards_data" not in st.session_state or time.time() - st.session_state.get("market_cards_at", 0) >= 60:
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

# NIFTY CE/PE master analysis. The 9:30 pass is preliminary; 10:00 is the
# primary confirmation pass. Dhan previous_oi is a prior-session reference,
# not live intraday OI buildup.
now_ist = datetime.now(IST)
market_minutes = now_ist.hour * 60 + now_ist.minute
analysis_due = now_ist.weekday() < 5 and market_minutes >= 570 and market_minutes <= 870
analysis_slot = "10:00 MAIN" if market_minutes >= 600 else "09:30 PRELIMINARY"
if (analysis_due or manual_refresh) and (
    manual_refresh
    or st.session_state.get("option_analysis_slot") != analysis_slot
    or time.time() - st.session_state.get("option_analysis_at", 0) >= 180
):
    try:
        dhan = connect()
        cfg = INDEXES["NIFTY"]
        expiries = get_expiries(dhan, cfg)
        expiry = select_option_expiry(expiries)
        chain, chain_spot = get_chain(dhan, cfg, expiry)
        spot_row = {"symbol":"NIFTY", "security_id":"13", "exchange_segment":"IDX_I",
                    "instrument_type":"INDEX", "kind":"INDEX", "lot_size":1}
        spot_candles = fetch_minutes(dhan, spot_row, lookback_days=3)
        analysis = analyse_chain(chain, chain_spot, spot_candles)
        st.session_state.option_analysis = analysis
        st.session_state.option_chain_master = chain
        st.session_state.option_analysis_error = None
        st.session_state.option_analysis_slot = analysis_slot
        st.session_state.option_analysis_at = time.time()
        st.session_state.option_analysis_expiry = expiry
    except Exception as exc:
        st.session_state.option_analysis_error = f"{type(exc).__name__}: {exc}"
        st.session_state.option_analysis_at = time.time()

opt = st.session_state.get("option_analysis")
if opt:
    sig = opt.get("signal", "WAIT")
    available_cards = [v for v in st.session_state.get("market_cards_data", {}).values() if not v.get("error") and all(k in v for k in ("price","today_open","previous_close"))]
    all_bullish = len(available_cards) == 5 and all(v["price"] > v["today_open"] and v["price"] > v["previous_close"] for v in available_cards)
    all_bearish = len(available_cards) == 5 and all(v["price"] < v["today_open"] and v["price"] < v["previous_close"] for v in available_cards)
    bullish = sig.startswith("BUY CE") and all_bullish
    bearish = sig.startswith("BUY PE") and all_bearish
    pcr_now = opt.get("pcr")
    spot_now, support_now, resistance_now = opt.get("spot"), opt.get("support"), opt.get("resistance")
    sideways = (opt.get("trend") == "SIDEWAYS / INSUFFICIENT DATA"
                and pcr_now is not None and 0.90 <= pcr_now <= 1.10
                and spot_now is not None and support_now is not None and resistance_now is not None
                and support_now < spot_now < resistance_now
                and opt.get("data_fresh", False))
    neutral = not all_bullish and not all_bearish and sideways and sig == "WAIT"
    signal_title = ("BULLISH — BULL PUT SPREAD CANDIDATE" if bullish else
                    "BEARISH — BEAR CALL SPREAD CANDIDATE" if bearish else
                    "NEUTRAL — IRON CONDOR CANDIDATE" if neutral else
                    "WAIT — CONDITIONS NOT CONFIRMED")
    signal_color = "#20f078" if bullish else ("#ff6478" if bearish else ("#ffd43b" if neutral else "#aebed2"))
    st.markdown(
        f'<div class="market-index-card" style="margin-top:10px;border:1.5px solid {signal_color};">'
        f'<div class="market-index-name">NIFTY OPTION SELLING SIGNAL · {st.session_state.get("option_analysis_slot","ANALYSIS")}</div>'
        f'<div style="font-size:1.05rem;font-weight:850;color:{signal_color};margin:7px 0;">{signal_title}</div>'
        f'<div class="market-index-meta">{opt.get("why","")}</div></div>',
        unsafe_allow_html=True)
    pcr_value = opt.get("pcr")
    pcr_text = f"{pcr_value:.2f}" if pcr_value is not None else "Unavailable"
    if neutral:
        st.caption("Neutral setup: range and PCR filters pass. Iron Condor is only a candidate; check expiry-specific strike liquidity, bid/ask, IV and defined max loss before any trade.")
    st.caption(f'PCR {pcr_text} · CE OI {opt.get("ce_oi",0):,.0f} · PE OI {opt.get("pe_oi",0):,.0f} · Near-ATM CE OI reference change {opt.get("near_ce_change",0):+,.0f} · PE OI reference change {opt.get("near_pe_change",0):+,.0f} · Expiry {st.session_state.get("option_analysis_expiry","—")}')
elif st.session_state.get("option_analysis_error"):
    st.warning("Option analysis unavailable: " + st.session_state.option_analysis_error)
else:
    st.info("NIFTY option-selling analysis starts at 9:30 AM. The 9:30 result is preliminary; the 10:00 result is the main confirmation. Use Refresh to request a fresh analysis when you return late.")

with st.expander("MASTER ANALYSIS · CE & PE OPTION CHAIN", expanded=False):
    if opt:
        st.write("CE and PE positioning, premiums, IV, volume, bid/ask and OI are shown where Dhan supplies them.")
        st.dataframe(st.session_state.option_chain_master, use_container_width=True, hide_index=True)
        left, right = st.columns(2)
        left.metric("CE OI", f'{opt.get("ce_oi",0):,.0f}')
        right.metric("PE OI", f'{opt.get("pe_oi",0):,.0f}')
        left.metric("CE near-ATM OI reference change", f'{opt.get("near_ce_change",0):+,.0f}')
        right.metric("PE near-ATM OI reference change", f'{opt.get("near_pe_change",0):+,.0f}')
        st.caption("Important: Dhan previous_oi is compared with current OI and is a previous-session reference, not live intraday OI buildup. No signal is based on this field alone.")
    else:
        st.info("Waiting for the scheduled NIFTY CE/PE analysis or valid Dhan data.")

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
