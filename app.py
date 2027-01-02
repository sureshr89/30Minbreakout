import time
import pandas as pd
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st
from streamlit_autorefresh import st_autorefresh

from dhan_client import connect
from market_cards import get_index_card_data
from dhan_client import fetch_minutes
from options_dashboard import INDEXES, get_expiries, select_option_expiry, get_chain, analyse_chain, resolve_near_future

IST = ZoneInfo("Asia/Kolkata")
now_ist = datetime.now(IST)
market_minutes_now = now_ist.hour * 60 + now_ist.minute

# NSE/BSE equity and equity-derivatives weekday holidays (official 2027 calendar).
# Update this list when the exchange publishes its next annual calendar.
NSE_HOLIDAYS = {
    "2027-01-26": "Republic Day",
    "2027-03-10": "Id-Ul-Fitr (Ramadan Eid)",
    "2027-03-22": "Holi",
    "2027-03-26": "Good Friday",
    "2027-04-14": "Dr. Babasaheb Ambedkar Jayanti",
    "2027-04-15": "Shri Ram Navami",
    "2027-04-19": "Shri Mahavir Jayanti",
    "2027-05-17": "Bakri Id",
    "2027-06-16": "Muharram",
    "2027-10-29": "Diwali Laxmi Pujan (special Muhurat session may be announced)",
}
market_weekend = now_ist.weekday() >= 5
market_holiday_name = NSE_HOLIDAYS.get(now_ist.date().isoformat())
market_exchange_holiday = bool(market_holiday_name)
market_closed = market_weekend or market_exchange_holiday
market_preopen = now_ist.weekday() < 5 and not market_exchange_holiday and market_minutes_now < (9 * 60 + 15)

st.set_page_config(page_title="NIFTY Signal Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
:root {
  color-scheme: dark;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 14px;
}
.stApp {
  background: radial-gradient(ellipse at 15% 0%, #14243a 0%, #0a1220 48%, #080e19 100%);
  color: #e8eef8;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 14px;
}
.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea,
.stApp button, .stApp [data-testid="stMetricValue"], .stApp [data-testid="stMetricLabel"] {
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  line-height: 1.4;
}
.block-container { max-width: 1500px; padding: 1.25rem 1rem 2rem; }
.stMainBlockContainer [data-testid="stVerticalBlock"] { gap: .5rem !important; }
.stMarkdown, [data-testid="stCaptionContainer"], [data-testid="stAlert"], [data-testid="stExpander"] {
  margin-bottom: .15rem !important;
}
.stMarkdown p, .stMarkdown li, [data-testid="stCaptionContainer"] p,
[data-testid="stAlert"] p, [data-testid="stExpander"] p {
  font-size: 14px !important;
  line-height: 1.4 !important;
  margin-top: .15rem !important;
  margin-bottom: .15rem !important;
}
[data-testid="stAlert"] { padding: .75rem .9rem !important; }
[data-testid="stAlert"] p { font-size: 15px !important; }
[data-testid="stExpander"] { margin-top: .2rem !important; }
[data-testid="stExpander"] summary,
[data-testid="stExpander"] [data-testid="stExpanderToggleIcon"] {
  min-height: 2.75rem;
  line-height: 1.35 !important;
}
[data-testid="stExpander"] summary p {
  font-size: 14px !important;
  line-height: 1.35 !important;
  margin: 0 !important;
}
[data-testid="stDataFrame"] { margin-top: .25rem; margin-bottom: .45rem; }
h1, h2, h3, h4, h5, h6 {
  line-height: 1.25 !important;
  margin-top: .25rem !important;
  margin-bottom: .3rem !important;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
}
h1 { font-size: 1.8rem !important; font-weight: 800 !important; color: #f5f8ff; margin: 0 0 .35rem !important; }
h2 { font-size: 1.45rem !important; }
h3 { font-size: 1.25rem !important; font-weight: 750 !important; }
[data-testid="stHeadingWithActionElements"] { margin: 0 !important; padding: 0 !important; }
.market-index-grid { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; }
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
.prayer { margin-top: 1rem; padding: .9rem .8rem 1.4rem; border: 1px solid #8b7440; border-radius: 12px; text-align: center; background: linear-gradient(110deg,#211a12,#172033); min-width: 0; overflow: hidden; }
.prayer-line { max-width: 100%; padding: 0 .5rem; box-sizing: border-box; overflow-wrap: anywhere; white-space: normal; }
@media (max-width: 700px) {
  .block-container { padding: 2.6rem .65rem 2.5rem !important; }
  .stMainBlockContainer [data-testid="stVerticalBlock"] { gap: .4rem !important; }
  .stMarkdown, [data-testid="stCaptionContainer"], [data-testid="stAlert"], [data-testid="stExpander"] { margin-bottom: .1rem !important; }
  h1 { font-size: 1.65rem !important; line-height: 1.22 !important; margin-bottom: .3rem !important; }
  h2 { font-size: 1.35rem !important; }
  h3 { font-size: 1.18rem !important; }
  .stMarkdown p, .stMarkdown li, [data-testid="stCaptionContainer"] p { font-size: 13.5px !important; line-height: 1.38 !important; }
  [data-testid="stAlert"] { padding: .65rem .75rem !important; }
  [data-testid="stAlert"] p { font-size: 14px !important; line-height: 1.4 !important; }
  [data-testid="stExpander"] summary { min-height: 2.6rem; padding: .55rem .7rem !important; }
  [data-testid="stExpander"] summary p { font-size: 13.5px !important; line-height: 1.35 !important; }
  .market-index-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; }
  .live-combo-grid { grid-template-columns: repeat(2, minmax(0, 1fr)) !important; }
  .market-index-card { padding: 9px 8px; min-height: 76px; border-radius: 10px; }
  .market-index-name { font-size: .67rem; }
  .market-index-price { font-size: 1.05rem; margin: 5px 0 3px; }
  .market-index-state, .market-index-mixed, .market-index-neutral { font-size: .61rem; }
  .market-index-meta { font-size: .58rem; line-height: 1.35; }
  .prayer { padding: .85rem .55rem 2rem; margin-bottom: .75rem; }
  .prayer-line { font-size: .82rem !important; line-height: 1.4 !important; padding: 0 1rem; }
}
</style>
""", unsafe_allow_html=True)

st.title("📈 NIFTY SIGNAL PRO")
st_autorefresh(interval=60_000, key="index_cards_auto_refresh")
manual_refresh = st.button("🔄 Refresh now · Recalculate strategy & strikes", type="primary", use_container_width=True)

if market_preopen or market_closed:
    # Do not request or classify live signals before the regular session opens.
    st.session_state.market_cards_data = {}
    st.session_state.market_cards_error = None
elif manual_refresh or "market_cards_data" not in st.session_state or time.time() - st.session_state.get("market_cards_at", 0) >= 60:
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

# India VIX is card six and a volatility filter, not a directional vote.
vix_item = card_data.get("INDIA VIX", {})
vix_filter_available = bool(vix_item and not vix_item.get("error") and
                            all(k in vix_item for k in ("price", "today_open", "previous_close")))
vix_filter_state = "VIX DATA UNAVAILABLE"
if vix_filter_available:
    vix_value = float(vix_item["price"])
    vix_open = float(vix_item["today_open"])
    vix_previous_close = float(vix_item["previous_close"])
    vix_rising_now = vix_value > vix_open and vix_value > vix_previous_close
    vix_falling_now = vix_value < vix_open and vix_value < vix_previous_close
    if vix_rising_now:
        vix_filter_state, vix_css = "▲ RISING VOLATILITY", "red"
        vix_note = "LTP is above today's open and previous close."
    elif vix_falling_now:
        vix_filter_state, vix_css = "▼ FALLING VOLATILITY", "green"
        vix_note = "LTP is below today's open and previous close."
    else:
        vix_filter_state, vix_css = "◆ MIXED VOLATILITY", "mixed"
        vix_note = "LTP is between the two reference conditions."
else:
    vix_css = ""

for label in ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "NIFTY MIDCAP 150", "INDIA VIX"]:
    item = card_data.get(label, {})
    if label == "INDIA VIX":
        if vix_filter_available:
            card_html.append(
                f'<div class="market-index-card {vix_css}">'
                '<div class="market-index-name">INDIA VIX · VOLATILITY FILTER</div>'
                f'<div class="market-index-price">{vix_value:.2f}</div>'
                f'<div class="market-index-state">{vix_filter_state}</div>'
                f'<div class="market-index-meta">Open {vix_open:.2f} · Prev {vix_previous_close:.2f}<br>{vix_note}</div></div>')
        else:
            card_html.append(
                '<div class="market-index-card"><div class="market-index-name">INDIA VIX</div>'
                f'<div class="market-index-neutral">{ "MARKET NOT OPEN" if market_preopen else "MARKET CLOSED" if market_closed else "DATA UNAVAILABLE" }</div></div>')
        continue
    if item.get("error") or not item:
        card_html.append(
            f'<div class="market-index-card"><div class="market-index-name">{label}</div>'
            f'<div class="market-index-neutral">{ "MARKET NOT OPEN" if market_preopen else "MARKET CLOSED" if market_closed else "DATA UNAVAILABLE" }</div></div>')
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

# Combined market direction: all five indices plus the VIX filter.
combo_labels = ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "NIFTY MIDCAP 150"]
combo_states = {}
combo_complete = True
for combo_name in combo_labels:
    combo_row = card_data.get(combo_name, {})
    if not combo_row or combo_row.get("error") or any(k not in combo_row for k in ("price", "today_open", "previous_close")):
        combo_complete = False
        combo_states[combo_name] = "UNAVAILABLE"
        continue
    combo_price, combo_open, combo_prev = (float(combo_row["price"]), float(combo_row["today_open"]), float(combo_row["previous_close"]))
    combo_states[combo_name] = "BUY" if combo_price > combo_open and combo_price > combo_prev else "SELL" if combo_price < combo_open and combo_price < combo_prev else "MIXED"
combo_vix_state = "FALLING" if vix_filter_available and vix_value < vix_open and vix_value < vix_previous_close else "RISING" if vix_filter_available and vix_value > vix_open and vix_value > vix_previous_close else "MIXED" if vix_filter_available else "UNAVAILABLE"
if market_preopen or market_closed:
    combo_index_signal = "NOT OPEN" if market_preopen else "CLOSED"
    combo_vix_state = "NOT OPEN" if market_preopen else "CLOSED"
    combo_direction = "UNAVAILABLE"
    combo_css = "mixed"
elif not combo_complete or combo_vix_state == "UNAVAILABLE":
    combo_direction, combo_css = "DATA UNAVAILABLE", "mixed"
elif all(v == "BUY" for v in combo_states.values()) and combo_vix_state == "FALLING":
    combo_direction, combo_css = "BUY", "green"
elif all(v == "SELL" for v in combo_states.values()) and combo_vix_state == "RISING":
    combo_direction, combo_css = "SELL", "red"
else:
    combo_direction, combo_css = "MIXED", "mixed"
combo_details = " · ".join(f"{name}: {combo_states[name]}" for name in combo_labels) + f" · INDIA VIX: {combo_vix_state}"
combo_index_signal = ("NOT OPEN" if market_preopen else
                      "CLOSED" if market_closed else
                      "BUY" if combo_complete and all(v == "BUY" for v in combo_states.values()) else
                      "SELL" if combo_complete and all(v == "SELL" for v in combo_states.values()) else "MIXED")
if not combo_complete or combo_vix_state == "UNAVAILABLE":
    combo_condition = "DATA INCOMPLETE"
    combo_action = "WAIT — do not act on an incomplete market reading."
    dashboard_action = "Refresh market data; strategy recommendation stays blocked until required data is available."
elif combo_index_signal == "BUY" and combo_vix_state == "FALLING":
    combo_condition = "BULLISH TREND CONFIRMED BY INDEX + VIX COMBINATION"
    combo_action = "BUY BIAS — consider bullish setups only after NIFTY price-action and option-liquidity confirmation."
    dashboard_action = "Rank eligible bullish strategies; show NO TRADE if NIFTY confirmation or risk checks fail."
elif combo_index_signal == "SELL" and combo_vix_state == "RISING":
    combo_condition = "BEARISH TREND CONFIRMED BY INDEX + VIX COMBINATION"
    combo_action = "SELL BIAS — consider bearish setups only after NIFTY price-action and option-liquidity confirmation."
    dashboard_action = "Rank eligible bearish strategies; show NO TRADE if NIFTY confirmation or risk checks fail."
elif combo_index_signal == "BUY" and combo_vix_state == "RISING":
    combo_condition = "BULLISH INDEXES, RISING VOLATILITY — REVERSAL RISK"
    combo_action = "WAIT — avoid treating the bullish index reading as a confirmed entry."
    dashboard_action = "Check NIFTY swing structure, VWAP, volume and option-chain positioning for confirmation."
elif combo_index_signal == "SELL" and combo_vix_state == "FALLING":
    combo_condition = "BEARISH INDEXES, FALLING VOLATILITY — MOVE MAY BE PAUSING"
    combo_action = "WAIT — bearish bias only; do not treat this as a confirmed SELL entry."
    dashboard_action = "Check whether price remains below VWAP and whether downside structure and volume persist."
elif combo_index_signal == "MIXED" and combo_vix_state == "FALLING":
    combo_condition = "SIDEWAYS / CONSOLIDATING"
    combo_action = "WAIT — avoid directional entries until the indices align."
    dashboard_action = "Evaluate range strategies only if support, resistance, PCR and option liquidity validate them."
elif combo_index_signal == "MIXED" and combo_vix_state == "RISING":
    combo_condition = "VOLATILE / UNSETTLED — REVERSAL RISK"
    combo_action = "WAIT — avoid assuming a direction while indices disagree."
    dashboard_action = "Check for a confirmed breakout or breakdown; otherwise show NO TRADE."
else:
    combo_condition = "MIXED / CHOPPY MARKET"
    combo_action = "WAIT — no clear directional edge."
    dashboard_action = "Continue monitoring; only rank a strategy if its own setup and risk checks pass."
combo_direction = ("UNAVAILABLE" if market_preopen or market_closed else
                  combo_index_signal if ((combo_index_signal == "BUY" and combo_vix_state == "FALLING") or (combo_index_signal == "SELL" and combo_vix_state == "RISING")) else "MIXED")
combo_css = "green" if combo_direction == "BUY" else "red" if combo_direction == "SELL" else "mixed"

# Show exactly one of the nine live combinations on the card.
combo_condition_map = {
    ("BUY", "FALLING"): "STRONG BULLISH TREND",
    ("BUY", "MIXED"): "BULLISH BIAS — WAIT",
    ("BUY", "RISING"): "REVERSAL RISK",
    ("MIXED", "FALLING"): "SIDEWAYS MARKET",
    ("MIXED", "MIXED"): "CHOPPY MARKET",
    ("MIXED", "RISING"): "VOLATILE MARKET — REVERSAL RISK",
    ("SELL", "FALLING"): "BEARISH MOVE PAUSING",
    ("SELL", "MIXED"): "BEARISH BIAS — WAIT",
    ("SELL", "RISING"): "STRONG BEARISH TREND",
}
combo_condition = ("MARKET NOT OPEN" if market_preopen else
                   "MARKET CLOSED" if market_closed else
                   combo_condition_map.get((combo_index_signal, combo_vix_state), "DATA INCOMPLETE"))
st.markdown(
    f'<div class="market-index-card {combo_css}" style="margin-top:10px;min-height:0">'
    '<div class="market-index-name">ALL INDICES + INDIA VIX · LIVE COMBINATION</div>'
    '<div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:12px" class="live-combo-grid">'
    f'<div><div class="market-index-name">INDICES</div><div class="market-index-price" style="font-size:1.2rem">{combo_index_signal}</div></div>'
    f'<div><div class="market-index-name">INDIA VIX</div><div class="market-index-price" style="font-size:1.2rem">{combo_vix_state}</div></div>'
    f'<div><div class="market-index-name">FINAL SIGNAL</div><div class="market-index-price" style="font-size:1.2rem">{combo_direction}</div></div>'
    f'<div><div class="market-index-name">MARKET CONDITION</div><div class="market-index-state" style="font-size:.9rem">{combo_condition}</div></div>'
    '</div></div>',
    unsafe_allow_html=True
)

if st.session_state.get("market_cards_error"):
    st.caption("Dhan data connection issue: " + st.session_state.market_cards_error)

st.caption("Auto-refreshes every 1 minute · Data source: Dhan")

# NIFTY CE/PE master analysis. The 9:30 pass is preliminary; 10:00 is the
# primary confirmation pass. Dhan previous_oi is a prior-session reference,
# not live intraday OI buildup.
now_ist = datetime.now(IST)
market_minutes = now_ist.hour * 60 + now_ist.minute
if not market_closed and now_ist.weekday() < 5 and market_minutes >= 15 * 60:
    st.warning("SQUARE-OFF REMINDER: review and close intraday positions through your broker. This dashboard cannot place exit orders.")
elif not market_closed and now_ist.weekday() < 5 and market_minutes >= 14 * 60:
    st.warning("NO NEW ENTRIES after 2:00 PM IST. Review and manage any existing positions.")
analysis_due = now_ist.weekday() < 5 and market_minutes >= 570 and market_minutes <= 920
analysis_slot = "10:00 MAIN" if market_minutes >= 600 else "09:30 PRELIMINARY"
if (not market_preopen and not market_closed) and (analysis_due or manual_refresh) and (
    manual_refresh
    or st.session_state.get("option_analysis_slot") != analysis_slot
    or time.time() - st.session_state.get("option_analysis_at", 0) >= 60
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
        st.session_state.option_analysis_fetched_at = time.time()
        st.session_state.option_analysis_error = None
        st.session_state.option_analysis_slot = analysis_slot
        st.session_state.option_analysis_at = time.time()
        st.session_state.option_analysis_expiry = expiry
    except Exception as exc:
        st.session_state.pop("option_analysis", None)
        st.session_state.pop("option_chain_master", None)
        st.session_state.pop("option_analysis_fetched_at", None)
        st.session_state.option_analysis_error = f"{type(exc).__name__}: {exc}"
        st.session_state.option_analysis_at = time.time()

def liquid_option_leg(chain, side, spot, role="short", beyond_strike=None, oi_wall=None):
    """Select a liquid option leg using executable-side depth, spread, volume, OI and delta."""
    required = ["Strike", f"{side} LTP", f"{side} Bid", f"{side} Ask", f"{side} Vol", f"{side} OI", f"{side} Bid Qty", f"{side} Ask Qty"]
    if chain is None or any(c not in chain.columns for c in required) or spot is None: return None
    delta_col = f"{side} Delta"
    z = chain[required + ([delta_col] if delta_col in chain.columns else [])].copy()
    for c in required[1:] + ([delta_col] if delta_col in z.columns else []): z[c] = pd.to_numeric(z[c], errors="coerce")
    z = z.dropna(subset=required)
    z = z[(z[f"{side} LTP"] > 0) & (z[f"{side} Bid"] > 0) & (z[f"{side} Ask"] >= z[f"{side} Bid"]) & (z[f"{side} Vol"] > 0) & (z[f"{side} OI"] > 0)]
    z["mid"] = (z[f"{side} Ask"] + z[f"{side} Bid"]) / 2
    z["spread_pct"] = (z[f"{side} Ask"] - z[f"{side} Bid"]) / z["mid"].replace(0, pd.NA)
    z = z[z["spread_pct"] <= 0.02]
    if side == "PE":
        z = z[z["Strike"] < float(spot)]
        if role == "short" and oi_wall is not None: z = z[z["Strike"] < float(oi_wall)]
        if role == "hedge" and beyond_strike is not None: z = z[z["Strike"] < float(beyond_strike)]
    else:
        z = z[z["Strike"] > float(spot)]
        if role == "short" and oi_wall is not None: z = z[z["Strike"] > float(oi_wall)]
        if role == "hedge" and beyond_strike is not None: z = z[z["Strike"] > float(beyond_strike)]
    if z.empty: return None
    depth_col = f"{side} Bid Qty" if role == "short" else f"{side} Ask Qty"
    z = z[z[depth_col] > 0]
    if z.empty: return None
    if role == "short":
        if delta_col not in z.columns: return None
        z["abs_delta"] = z[delta_col].abs()
        z = z[z["abs_delta"].between(0.10, 0.25)]
        if z.empty: return None
        z = z.sort_values([depth_col, f"{side} Vol", f"{side} OI", "spread_pct"], ascending=[False, False, False, True])
    else:
        z["_distance"] = (z["Strike"] - float(beyond_strike)).abs()
        z = z.sort_values(["_distance", depth_col, f"{side} Vol", "spread_pct"], ascending=[True, False, False, True])
    r = z.iloc[0]
    return {"side": side, "role": role, "strike": float(r["Strike"]), "ltp": float(r[f"{side} LTP"]), "bid": float(r[f"{side} Bid"]), "ask": float(r[f"{side} Ask"]), "volume": int(r[f"{side} Vol"]), "oi": int(r[f"{side} OI"]), "bid_qty": int(r[f"{side} Bid Qty"]), "ask_qty": int(r[f"{side} Ask Qty"]), "delta": float(r[delta_col]) if delta_col in r and pd.notna(r[delta_col]) else None, "spread_pct": float(r["spread_pct"] * 100)}


def build_credit_strategy(legs):
    """Conservative quote-based credit and risk per underlying unit, before costs."""
    if not legs or any(x is None for x in legs): return None
    credit = sum(x["bid"] if x["role"] == "short" else -x["ask"] for x in legs)
    widths = []
    for side in ("CE", "PE"):
        short = next((x for x in legs if x["side"] == side and x["role"] == "short"), None)
        hedge = next((x for x in legs if x["side"] == side and x["role"] == "hedge"), None)
        if short and hedge: widths.append(abs(short["strike"] - hedge["strike"]))
    if credit <= 0 or not widths or credit >= max(widths): return None
    ce = next((x for x in legs if x["side"] == "CE" and x["role"] == "short"), None)
    pe = next((x for x in legs if x["side"] == "PE" and x["role"] == "short"), None)
    return {"net_credit": credit, "max_profit": credit, "max_loss": max(0.0, max(widths) - credit), "upper_be": ce["strike"] + credit if ce else None, "lower_be": pe["strike"] - credit if pe else None}

opt = st.session_state.get("option_analysis")
option_age_seconds = (time.time() - st.session_state.get("option_analysis_fetched_at", 0)) if opt else None
if opt and (option_age_seconds is None or option_age_seconds > 90):
    opt = None
    st.warning("Strategy signal hidden: option-chain/market analysis is older than 90 seconds. Press Refresh for fresh data.")
if opt:
    sig = opt.get("signal", "WAIT")
    market_data = st.session_state.get("market_cards_data", {})
    directional_labels = ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "NIFTY MIDCAP 150"]
    directional_rows = [market_data.get(name, {}) for name in directional_labels]
    indices_complete = all(row and not row.get("error") and
                           all(k in row for k in ("price", "today_open", "previous_close"))
                           for row in directional_rows)
    index_states = []
    if indices_complete:
        for row in directional_rows:
            price, day_open, prev_close = (float(row["price"]), float(row["today_open"]),
                                           float(row["previous_close"]))
            index_states.append("BUY" if price > day_open and price > prev_close else
                                "SELL" if price < day_open and price < prev_close else "NEUTRAL")
    five_index_signal = ("BUY" if indices_complete and all(x == "BUY" for x in index_states) else
                         "SELL" if indices_complete and all(x == "SELL" for x in index_states) else
                         "NEUTRAL")
    available_cards = [market_data.get(name, {}) for name in directional_labels
                       if market_data.get(name) and not market_data[name].get("error")]
    all_bullish = five_index_signal == "BUY"
    all_bearish = five_index_signal == "SELL"
    mixed_indices = five_index_signal == "NEUTRAL"
    vix_rising = bool(vix_filter_available and vix_value > vix_open and vix_value > vix_previous_close)
    vix_falling = bool(vix_filter_available and vix_value < vix_open and vix_value < vix_previous_close)
    vix_direction = "RISING" if vix_rising else "FALLING" if vix_falling else "MIXED"
    # NIFTY futures are the execution-timing confirmation for options, not a
    # separate futures trade recommendation. Use only completed 5-minute bars.
    future_confirm_signal = "UNAVAILABLE"
    future_confirm_reason = "NIFTY futures confirmation has not been fetched."
    future_confirm_price = future_confirm_ema = future_confirm_vwap = future_volume_ratio = None
    future_contract = None
    try:
        future_contract = resolve_near_future("NIFTY", "NSE", "FUTIDX")
        future_candles = fetch_minutes(connect(), future_contract, lookback_days=3)
        f = future_candles.sort_index().copy()
        if f.index.tz is None:
            f.index = f.index.tz_localize(IST)
        else:
            f.index = f.index.tz_convert(IST)
        f = f[f.index.date == now_ist.date()].between_time("09:15", "15:30")
        fb = f.resample("5min", origin="start_day", offset="15min",
                        label="left", closed="left").agg(
            {"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna()
        fb = fb[(fb.index + pd.Timedelta(minutes=5)) <= pd.Timestamp.now(tz=IST)]
        if len(fb) >= 11:
            fc = fb["close"]
            fe = fc.ewm(span=9, adjust=False).mean()
            fv = (((fb["high"] + fb["low"] + fc) / 3) * fb["volume"]).cumsum() / fb["volume"].cumsum().replace(0, pd.NA)
            fl = fb.iloc[-1]
            future_confirm_price = float(fl["close"])
            future_confirm_ema = float(fe.iloc[-1])
            future_confirm_vwap = float(fv.iloc[-1])
            baseline_volume = float(fb["volume"].iloc[-11:-1].mean())
            future_volume_ratio = float(fl["volume"]) / baseline_volume if baseline_volume > 0 else 0.0
            future_buy = (future_confirm_price > float(fl["open"])
                          and future_confirm_price > future_confirm_ema
                          and future_confirm_price > future_confirm_vwap
                          and future_confirm_price > float(fb["close"].iloc[-2])
                          and future_volume_ratio >= 1.5)
            future_sell = (future_confirm_price < float(fl["open"])
                           and future_confirm_price < future_confirm_ema
                           and future_confirm_price < future_confirm_vwap
                           and future_confirm_price < float(fb["close"].iloc[-2])
                           and future_volume_ratio >= 1.5)
            future_confirm_signal = "BUY" if future_buy else "SELL" if future_sell else "MIXED"
            future_confirm_reason = (
                f"Completed 5m future candle; close {future_confirm_price:.2f}, "
                f"EMA9 {future_confirm_ema:.2f}, VWAP {future_confirm_vwap:.2f}, "
                f"volume {future_volume_ratio:.2f}x previous 10 bars."
            )
        else:
            future_confirm_reason = f"Waiting for 11 completed NIFTY futures 5m candles; available {len(fb)}."
    except Exception as future_exc:
        future_confirm_signal = "UNAVAILABLE"
        future_confirm_reason = f"{type(future_exc).__name__}: {future_exc}"
    entry_window_open = now_ist.weekday() < 5 and (9 * 60 + 30) <= market_minutes < (14 * 60)
    # The five-index/VIX matrix selects the strategy family. NIFTY's own
    # completed-candle signal remains a required price-action confirmation.
    bullish = (five_index_signal == "BUY" and vix_direction == "FALLING"
               and future_confirm_signal == "BUY" and sig.startswith("BUY CE") and entry_window_open)
    bearish = (five_index_signal == "SELL" and vix_direction == "RISING"
               and future_confirm_signal == "SELL" and sig.startswith("BUY PE") and entry_window_open)
    pcr_now = opt.get("pcr")
    spot_now, support_now, resistance_now = opt.get("spot"), opt.get("support"), opt.get("resistance")
    neutral_range = (
        spot_now is not None and support_now is not None and resistance_now is not None
        and min(support_now, resistance_now) <= spot_now <= max(support_now, resistance_now)
    )
    # Range-bound strategies require a mixed index basket, falling VIX,
    # NIFTY WAIT, mixed futures and spot bounded by OI support/resistance.
    market_cards_age = time.time() - st.session_state.get("market_cards_at", 0)
    market_cards_fresh = market_cards_age <= 90
    option_data_fresh = option_age_seconds is not None and option_age_seconds <= 90
    neutral = bool(
        entry_window_open and market_cards_fresh and option_data_fresh
        and indices_complete and five_index_signal == "NEUTRAL"
        and vix_direction == "FALLING" and future_confirm_signal == "MIXED"
        and sig == "WAIT" and neutral_range
        and pcr_now is not None and support_now is not None and resistance_now is not None
        and support_now < spot_now < resistance_now
    )
    # A VIX uptick alone cannot qualify a long-volatility trade. Event calendar,
    # IV history/percentile and realised-vs-implied move data are not integrated.
    volatile = bool(
        entry_window_open and market_cards_fresh and option_data_fresh
        and indices_complete and five_index_signal == "NEUTRAL"
        and vix_direction == "RISING" and sig == "WAIT"
    )
    buy_ce_mode = bullish and vix_direction == "FALLING"
    bull_call_mode = bullish and vix_direction in ("RISING", "MIXED")
    buy_pe_mode = bearish and vix_direction == "RISING"
    bear_put_mode = bearish and vix_direction in ("FALLING", "MIXED")
    signal_title = ("BUY CE — FIVE INDICES BUY + VIX FALLING" if buy_ce_mode else
                    "BULL CALL DEBIT SPREAD — FIVE INDICES BUY + VIX " + vix_direction if bull_call_mode else
                    "BUY PE — FIVE INDICES SELL + VIX RISING" if buy_pe_mode else
                    "BEAR PUT DEBIT SPREAD — FIVE INDICES SELL + VIX " + vix_direction if bear_put_mode else
                    "IRON CONDOR CANDIDATE — CONFIRMED RANGE" if neutral else
                    "VOLATILE / EVENT WATCH — EVENT AND IV HISTORY REQUIRED" if volatile else
                    "WAIT — NEUTRAL + VIX RISING" if five_index_signal == "NEUTRAL" and vix_direction == "RISING" else
                    "NO NEW ENTRIES — ENTRY WINDOW CLOSED" if not entry_window_open else
                    "WAIT — FIVE-INDEX / NIFTY PRICE ACTION NOT CONFIRMED")
    signal_color = "#20f078" if bullish else ("#ff6478" if bearish else ("#ffd43b" if neutral else "#aebed2"))
    chain_for_sell = st.session_state.get("option_chain_master")
    spot_for_sell = opt.get("spot")
    sell_legs = []
    if bullish:
        short_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "short", oi_wall=support_now)
        hedge_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "hedge", beyond_strike=short_pe["strike"]) if short_pe else None
        candidate = [short_pe, hedge_pe]
        sell_legs = candidate if all(candidate) else []
    elif bearish:
        short_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "short", oi_wall=resistance_now)
        hedge_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "hedge", beyond_strike=short_ce["strike"]) if short_ce else None
        candidate = [short_ce, hedge_ce]
        sell_legs = candidate if all(candidate) else []
    elif neutral:
        short_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "short", oi_wall=resistance_now)
        short_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "short", oi_wall=support_now)
        hedge_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "hedge", beyond_strike=short_ce["strike"]) if short_ce else None
        hedge_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "hedge", beyond_strike=short_pe["strike"]) if short_pe else None
        candidate = [short_ce, hedge_ce, short_pe, hedge_pe]
        sell_legs = candidate if all(candidate) else []
    strategy_metrics = build_credit_strategy(sell_legs) if sell_legs else None
    st.info("NIFTY FUTURES ENTRY FILTER: " + future_confirm_signal + " · " + future_confirm_reason)
    st.markdown(
        f'<div class="market-index-card" style="margin-top:10px;border:1.5px solid {signal_color};">'
        f'<div class="market-index-name">NIFTY OPTION SELLING SIGNAL · {st.session_state.get("option_analysis_slot","ANALYSIS")}</div>'
        f'<div style="font-size:1.05rem;font-weight:850;color:{signal_color};margin:7px 0;">{signal_title}</div>'
        f'<div class="market-index-meta">{opt.get("why","")}</div></div>',
        unsafe_allow_html=True)
    if bullish or bearish or neutral or volatile:
        # Display the complete strategy menu for the active direction. Only strategies
        # with fully validated live legs are eligible for ranking; others are explained.
        strategy_menu = []
        direction = "BULLISH" if bullish else ("BEARISH" if bearish else "NEUTRAL" if neutral else "VOLATILE")

        def find_long_leg(side, target_delta=0.50, min_delta=0.35, max_delta=0.70, min_strike=None, max_strike=None, exclude_strikes=None):
            if chain_for_sell is None or chain_for_sell.empty:
                return None
            cols = ["Strike", f"{side} LTP", f"{side} Bid", f"{side} Ask",
                    f"{side} Vol", f"{side} OI", f"{side} Bid Qty", f"{side} Ask Qty", f"{side} Delta"]
            if any(c not in chain_for_sell.columns for c in cols):
                return None
            z = chain_for_sell[cols].copy()
            for c in cols[1:]:
                z[c] = pd.to_numeric(z[c], errors="coerce")
            z = z.dropna(subset=cols)
            z = z[(z[f"{side} LTP"] > 0) & (z[f"{side} Bid"] > 0)
                  & (z[f"{side} Ask"] >= z[f"{side} Bid"])
                  & (z[f"{side} Vol"] > 0) & (z[f"{side} OI"] > 0)
                  & (z[f"{side} Bid Qty"] > 0) & (z[f"{side} Ask Qty"] > 0)
                  & (z[f"{side} Delta"].abs().between(min_delta, max_delta))]
            if side == "CE":
                z = z[z["Strike"] >= float(spot_for_sell)]
            else:
                z = z[z["Strike"] <= float(spot_for_sell)]
            if min_strike is not None: z = z[z["Strike"] >= float(min_strike)]
            if max_strike is not None: z = z[z["Strike"] <= float(max_strike)]
            if exclude_strikes: z = z[~z["Strike"].isin([float(v) for v in exclude_strikes])]
            if z.empty:
                return None
            z["spread_pct"] = (z[f"{side} Ask"] - z[f"{side} Bid"]) / ((z[f"{side} Ask"] + z[f"{side} Bid"]) / 2)
            z = z[z["spread_pct"] <= 0.02]
            if z.empty:
                return None
            z["_delta_distance"] = (z[f"{side} Delta"].abs() - target_delta).abs()
            z["_atm_distance"] = (z["Strike"] - float(spot_for_sell)).abs()
            r = z.sort_values(["_delta_distance", "spread_pct", f"{side} Ask Qty", f"{side} Vol"],
                              ascending=[True, True, False, False]).iloc[0]
            return {"side": side, "role": "long", "strike": float(r["Strike"]),
                    "ltp": float(r[f"{side} LTP"]), "bid": float(r[f"{side} Bid"]),
                    "ask": float(r[f"{side} Ask"]), "volume": int(r[f"{side} Vol"]),
                    "oi": int(r[f"{side} OI"]), "bid_qty": int(r[f"{side} Bid Qty"]),
                    "ask_qty": int(r[f"{side} Ask Qty"]),
                    "delta": float(r[f"{side} Delta"]),
                    "spread_pct": float(r["spread_pct"] * 100)}

        def debit_spread_metrics(long_leg, short_leg):
            if not long_leg or not short_leg or long_leg["side"] != short_leg["side"]:
                return None
            if long_leg["side"] == "CE" and short_leg["strike"] <= long_leg["strike"]:
                return None
            if long_leg["side"] == "PE" and short_leg["strike"] >= long_leg["strike"]:
                return None
            debit = long_leg["ask"] - short_leg["bid"]
            width = abs(long_leg["strike"] - short_leg["strike"])
            if debit <= 0 or debit >= width:
                return None
            return {"net_debit": debit, "max_profit": width - debit,
                    "max_loss": debit, "breakeven": long_leg["strike"] + debit if long_leg["side"] == "CE" else long_leg["strike"] - debit}

        def add_strategy(name, legs, metrics, reason, kind):
            if legs and metrics:
                strategy_menu.append({"name": name, "legs": legs, "metrics": metrics,
                                      "reason": reason, "kind": kind})

        def build_ratio_backspread(side):
            # 1 short nearer-ATM option + 2 farther-OTM long options, same expiry.
            short = liquid_option_leg(chain_for_sell, side, spot_for_sell, "short")
            if not short: return
            if side == "CE":
                long = find_long_leg(side, 0.20, 0.10, 0.30, min_strike=short["strike"] + 0.01)
            else:
                long = find_long_leg(side, 0.20, 0.10, 0.30, max_strike=short["strike"] - 0.01)
            if not long: return
            net_debit = 2 * long["ask"] - short["bid"]
            if net_debit <= 0: return
            width = abs(long["strike"] - short["strike"])
            if side == "CE":
                max_loss = width + net_debit
                metrics = {"net_debit":net_debit, "max_loss":max_loss, "max_profit":None,
                           "breakeven":2*long["strike"] - short["strike"] + net_debit}
                name = "Call Ratio Backspread (1:2)"
                reason = "Sell 1 nearer-OTM call and buy 2 farther-OTM calls. Upside profit is theoretically unlimited; downside risk is limited to the premium debit and the spread valley."
            else:
                max_profit = max(0.0, 2 * long["strike"] - short["strike"] - net_debit)
                max_loss = width + net_debit
                metrics = {"net_debit":net_debit, "max_loss":max_loss, "max_profit":max_profit,
                           "breakeven":2 * long["strike"] - short["strike"] - net_debit,
                           "upper_be":short["strike"] + net_debit}
                name = "Put Ratio Backspread (1:2)"
                reason = "Sell 1 nearer-OTM put and buy 2 farther-OTM puts. Maximum downside payoff is capped by the underlying reaching zero; verify the calculated worst-case loss."
            legs = [dict(short, quantity=1), dict(long, quantity=2)]
            add_strategy(name, legs, metrics, reason, "backspread")

        def build_long_call_butterfly():
            lower = find_long_leg("CE", 0.35, 0.25, 0.45)
            if not lower: return
            middle = find_long_leg("CE", 0.50, 0.40, 0.60, min_strike=lower["strike"] + 0.01)
            if not middle: return
            upper = find_long_leg("CE", 0.20, 0.10, 0.30, min_strike=middle["strike"] + 0.01)
            if not upper: return
            lower_width, upper_width = middle["strike"]-lower["strike"], upper["strike"]-middle["strike"]
            if lower_width <= 0 or upper_width <= 0: return
            if abs(lower_width-upper_width) / max(lower_width,upper_width) > 0.15: return
            debit = lower["ask"] + upper["ask"] - 2*middle["bid"]
            if debit <= 0 or debit >= min(lower_width,upper_width): return
            legs = [dict(lower,quantity=1),dict(middle,role="short",quantity=2),dict(upper,quantity=1)]
            metrics = {"net_debit":debit,"max_loss":debit,
                       "max_profit":lower_width-debit,
                       "breakeven":lower["strike"]+debit,
                       "upper_be":middle["strike"]+lower_width-debit}
            add_strategy("Long Call Butterfly (1:2:1)", legs, metrics,
                         "Buy 1 lower-strike call, sell 2 middle-strike calls and buy 1 higher-strike call. Same expiry, near-symmetric wings and defined debit risk.", "debit")

        if bullish:
            short = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "short", oi_wall=support_now)
            hedge = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "hedge", beyond_strike=short["strike"]) if short else None
            credit_legs = [short, hedge] if short and hedge else []
            credit_metrics = build_credit_strategy(credit_legs) if credit_legs else None
            add_strategy("Bull Put Credit Spread", credit_legs, credit_metrics,
                         "Defined-risk bullish credit strategy; short put is below the support OI wall and passed delta, spread, volume, OI and bid-depth checks.", "credit")
            long = find_long_leg("CE")
            if long:
                add_strategy("Buy Call (CE)", [long],
                             {"net_debit": long["ask"], "max_profit": None, "max_loss": long["ask"],
                              "breakeven": long["strike"] + long["ask"]},
                             "Directional upside exposure; loss is limited to premium, but time decay and volatility can erode value.", "long")
            long = find_long_leg("CE")
            short_call = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "short")
            debit_metrics = debit_spread_metrics(long, short_call)
            add_strategy("Bull Call Debit Spread", [long, short_call] if long and short_call else [], debit_metrics,
                         "Defined-risk bullish debit spread; requires both a liquid long call and a farther-OTM short call.", "debit")
            build_ratio_backspread("CE")
        elif bearish:
            short = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "short", oi_wall=resistance_now)
            hedge = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "hedge", beyond_strike=short["strike"]) if short else None
            credit_legs = [short, hedge] if short and hedge else []
            credit_metrics = build_credit_strategy(credit_legs) if credit_legs else None
            add_strategy("Bear Call Credit Spread", credit_legs, credit_metrics,
                         "Defined-risk bearish credit strategy; short call is above the resistance OI wall and passed delta, spread, volume, OI and bid-depth checks.", "credit")
            long = find_long_leg("PE")
            if long:
                add_strategy("Buy Put (PE)", [long],
                             {"net_debit": long["ask"], "max_profit": long["strike"] - long["ask"],
                              "max_loss": long["ask"], "breakeven": long["strike"] - long["ask"]},
                             "Directional downside exposure; loss is limited to premium, with time-decay and volatility risk.", "long")
            long = find_long_leg("PE")
            short_put = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "short")
            debit_metrics = debit_spread_metrics(long, short_put)
            add_strategy("Bear Put Debit Spread", [long, short_put] if long and short_put else [], debit_metrics,
                         "Defined-risk bearish debit spread; requires a liquid long put and a farther-OTM short put.", "debit")
            build_ratio_backspread("PE")
        elif neutral:
            if neutral:
                short_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "short", oi_wall=resistance_now)
                short_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "short", oi_wall=support_now)
                hedge_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "hedge", beyond_strike=short_ce["strike"]) if short_ce else None
                hedge_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "hedge", beyond_strike=short_pe["strike"]) if short_pe else None
                condor_legs = [short_ce, hedge_ce, short_pe, hedge_pe] if all([short_ce, hedge_ce, short_pe, hedge_pe]) else []
                condor_metrics = build_credit_strategy(condor_legs) if condor_legs else None
                add_strategy("Iron Condor", condor_legs, condor_metrics,
                             "Defined-risk range strategy; both short strikes sit beyond their OI walls and all four legs pass liquidity checks.", "credit")

            # Protected ATM short straddle (Iron Butterfly).
            def find_atm_short(side):
                cols = ["Strike", f"{side} LTP", f"{side} Bid", f"{side} Ask",
                        f"{side} Vol", f"{side} OI", f"{side} Bid Qty", f"{side} Ask Qty", f"{side} Delta"]
                if chain_for_sell is None or any(col not in chain_for_sell.columns for col in cols):
                    return None
                z = chain_for_sell[cols].copy()
                for col in cols[1:]:
                    z[col] = pd.to_numeric(z[col], errors="coerce")
                z = z.dropna(subset=cols)
                z = z[(z[f"{side} LTP"] > 0) & (z[f"{side} Bid"] > 0)
                      & (z[f"{side} Ask"] >= z[f"{side} Bid"])
                      & (z[f"{side} Vol"] > 0) & (z[f"{side} OI"] > 0)
                      & (z[f"{side} Bid Qty"] > 0)
                      & (z[f"{side} Delta"].abs().between(0.35, 0.65))]
                mid = (z[f"{side} Ask"] + z[f"{side} Bid"]) / 2
                z["spread_pct"] = (z[f"{side} Ask"] - z[f"{side} Bid"]) / mid.replace(0, pd.NA)
                z = z[z["spread_pct"] <= 0.02]
                if z.empty:
                    return None
                z["_atm"] = (z["Strike"] - float(spot_for_sell)).abs()
                r = z.sort_values(["_atm", "spread_pct", f"{side} Bid Qty", f"{side} Vol"],
                                  ascending=[True, True, False, False]).iloc[0]
                return {"side":side,"role":"short","strike":float(r["Strike"]),
                        "ltp":float(r[f"{side} LTP"]),"bid":float(r[f"{side} Bid"]),
                        "ask":float(r[f"{side} Ask"]),"volume":int(r[f"{side} Vol"]),
                        "oi":int(r[f"{side} OI"]),"bid_qty":int(r[f"{side} Bid Qty"]),
                        "ask_qty":int(r[f"{side} Ask Qty"]),"delta":float(r[f"{side} Delta"]),
                        "spread_pct":float(r["spread_pct"]*100)}

            if neutral:
                atm_ce, atm_pe = find_atm_short("CE"), find_atm_short("PE")
                wing_ce = find_long_leg("CE", target_delta=0.20, min_delta=0.10, max_delta=0.35)
                wing_pe = find_long_leg("PE", target_delta=0.20, min_delta=0.10, max_delta=0.35)
                butterfly_legs = [atm_ce, wing_ce, atm_pe, wing_pe] if all([atm_ce, wing_ce, atm_pe, wing_pe]) else []
                butterfly_metrics = build_credit_strategy(butterfly_legs) if butterfly_legs else None
                add_strategy("Iron Butterfly", butterfly_legs, butterfly_metrics,
                             "ATM call and put are sold with OTM protective wings; all four legs need valid quotes, positive credit and liquidity.", "credit")
                build_long_call_butterfly()

            # Long volatility: buy both sides where the market is mixed and a
            # directional or range-selling setup has not been confirmed.
            straddle_ce = find_long_leg("CE", target_delta=0.50, min_delta=0.35, max_delta=0.70)
            straddle_pe = find_long_leg("PE", target_delta=0.50, min_delta=0.35, max_delta=0.70)
            if neutral and straddle_ce and straddle_pe:
                debit = straddle_ce["ask"] + straddle_pe["ask"]
                metrics = {"net_debit":debit,"max_loss":debit,"max_profit":None,
                           "breakeven":straddle_ce["strike"]+debit,
                           "upper_be":straddle_ce["strike"]+debit,
                           "lower_be":straddle_pe["strike"]-debit}
                add_strategy("Long Straddle", [straddle_ce, straddle_pe], metrics,
                             "Buy near-ATM CE and PE for a large move either way; premium decay and implied-volatility crush are important risks.", "long")

            strangle_ce = find_long_leg("CE", target_delta=0.25, min_delta=0.15, max_delta=0.35)
            strangle_pe = find_long_leg("PE", target_delta=0.25, min_delta=0.15, max_delta=0.35)
            if neutral and strangle_ce and strangle_pe:
                debit = strangle_ce["ask"] + strangle_pe["ask"]
                metrics = {"net_debit":debit,"max_loss":debit,"max_profit":None,
                           "breakeven":strangle_ce["strike"]+debit,
                           "upper_be":strangle_ce["strike"]+debit,
                           "lower_be":strangle_pe["strike"]-debit}
                add_strategy("Long Strangle", [strangle_ce, strangle_pe], metrics,
                             "Buy OTM CE and PE for a larger-than-implied move; lower cost than a straddle but needs a larger move.", "long")

        # Keep every fully validated candidate for the current confirmed market
        # regime. Rank candidates instead of forcing one matrix-mapped strategy.

        st.markdown("### STRATEGY COMPARISON · ALL QUALIFIED CANDIDATES")
        st.caption(f"Five-index signal: {five_index_signal} · INDIA VIX: {vix_direction} · NIFTY Futures 5m confirmation: {future_confirm_signal} · NIFTY spot option-chain signal: {sig}. Futures confirmation requires a completed 5m candle, EMA9, VWAP and volume ≥1.5x the previous 10 completed candles.")
        st.caption("Coverage note: covered calls are held back until the app can confirm owned NIFTY-equivalent holdings and quantity. Unhedged short straddles/strangles are deliberately excluded because their loss and margin exposure are not bounded by the current risk model.")
        if strategy_menu:
            # Best is the highest conservative max-profit/max-loss ratio among
            # eligible defined-risk candidates; tie-break on tighter aggregate spreads.
            def strategy_score(item):
                m = item["metrics"]
                if item["kind"] == "long":
                    return (0.0, -sum(x["spread_pct"] for x in item["legs"]))
                reward = m.get("max_profit")
                risk = m.get("max_loss")
                ratio = (reward / risk) if reward is not None and risk and risk > 0 else 0.0
                return (ratio, -sum(x["spread_pct"] for x in item["legs"]))
            best = max(strategy_menu, key=strategy_score)
            st.success(f"BEST ELIGIBLE STRATEGY: {best['name']}")
            st.write("**Why this is best:** " + best["reason"])
            st.caption("Ranking prioritises defined-risk reward-to-risk, then tighter combined bid-ask spreads. A long option is not ranked above a defined-risk spread by default because its payoff and time-decay profile differ.")
            for item in strategy_menu:
                with st.expander(("⭐ BEST — " if item is best else "") + item["name"], expanded=(item is best)):
                    rows = []
                    for leg in item["legs"]:
                        action = "BUY" if leg["role"] == "long" or leg["role"] == "hedge" else "SELL"
                        quote = leg["ask"] if action == "BUY" else leg["bid"]
                        depth = leg["ask_qty"] if action == "BUY" else leg["bid_qty"]
                        rows.append({"Action": action, "Qty ratio": leg.get("quantity", 1), "Option": leg["side"], "Strike": leg["strike"],
                                     "Indicative quote ₹": quote, "Bid ₹": leg["bid"], "Ask ₹": leg["ask"],
                                     "Spread %": round(leg["spread_pct"], 2),
                                     "Executable-side depth": depth, "Volume": leg["volume"],
                                     "OI": leg["oi"], "Delta": round(leg["delta"], 3) if leg["delta"] is not None else None})
                    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
                    m = item["metrics"]
                    if item["kind"] == "credit":
                        st.write(f"Net credit: **{m['net_credit']:.2f} points** · Maximum profit: **{m['max_profit']:.2f} points** · Maximum loss: **{m['max_loss']:.2f} points**")
                        if m.get("upper_be") is not None: st.write(f"Upper expiry breakeven: **{m['upper_be']:.2f}**")
                        if m.get("lower_be") is not None: st.write(f"Lower expiry breakeven: **{m['lower_be']:.2f}**")
                        st.caption("Indicative exit plan: consider taking profit near 50% of max profit; review/exit if loss approaches 50% of max loss. These are planning thresholds, not guaranteed stop fills.")
                    elif item["kind"] in ("debit", "backspread"):
                        st.write(f"Net debit: **{m['net_debit']:.2f} points** · Maximum profit: **{m['max_profit']:.2f} points** · Maximum loss: **{m['max_loss']:.2f} points** · Expiry breakeven: **{m['breakeven']:.2f}**")
                        if item["kind"] == "backspread" and m.get("upper_be") is not None:
                            st.write(f"Second expiry breakeven: **{m['upper_be']:.2f}**")
                        st.caption("Indicative exit plan: consider taking profit near 50% of max profit; review/exit if loss approaches 50% of max loss. Premium quotes can move quickly.")
                    else:
                        st.write(f"Entry premium: **{m['net_debit']:.2f} points** · Maximum loss: **{m['max_loss']:.2f} points** · Expiry breakeven: **{m['breakeven']:.2f}**")
                        if m.get("max_profit") is None: st.write("Maximum profit: **Unlimited in theory** (call); practical profit depends on remaining time and market movement.")
                        else: st.write(f"Maximum profit: **{m['max_profit']:.2f} points**")
                        st.caption("Indicative exit plan: consider taking profit near 50% of premium paid; review/exit if premium loss approaches 30–40%. These are illustrative risk controls, not guaranteed stop fills.")
                    st.write("**Why it qualifies:** " + item["reason"])
            st.warning("All amounts are option points per underlying unit before charges and lot multiplier. Quotes are indicative; legs may fill at different prices. Stop/target thresholds are planning rules, not live broker orders. Check lot size and execution with your broker.")
        else:
            st.warning("NO TRADE — none of the supported strategies passed every required live quote, liquidity, depth, OI and risk check. Do not force an entry.")
    pcr_value = opt.get("pcr")
    pcr_text = f"{pcr_value:.2f}" if pcr_value is not None else "Unavailable"
    st.caption(f'PCR {pcr_text} · CE OI {opt.get("ce_oi",0):,.0f} · PE OI {opt.get("pe_oi",0):,.0f} · Near-ATM CE OI reference change {opt.get("near_ce_change",0):+,.0f} · PE OI reference change {opt.get("near_pe_change",0):+,.0f} · Expiry {st.session_state.get("option_analysis_expiry","—")}')
elif st.session_state.get("option_analysis_error"):
    st.warning("Option analysis unavailable: " + st.session_state.option_analysis_error)
else:
    st.info("Automatic strategy analysis starts at 9:30 AM (preliminary), with the main analysis from 10:00 AM. Press Refresh now whenever you want a fresh market, option-chain, strategy and strike analysis.")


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


# NSE cash-equity 5-minute breakout scanner. The universe is a bounded
# liquid large-cap list to keep Dhan request volume controlled.
NSE_SCAN_SYMBOLS = [
    "RELIANCE","HDFCBANK","ICICIBANK","INFY","TCS","ITC","LT","SBIN","BHARTIARTL",
    "AXISBANK","KOTAKBANK","HINDUNILVR","BAJFINANCE","MARUTI","SUNPHARMA","TITAN",
    "ULTRACEMCO","NTPC","TATAMOTORS","M&M","POWERGRID","TATASTEEL","ONGC","ADANIENT",
    "JSWSTEEL","COALINDIA","WIPRO","HCLTECH","TECHM","GRASIM","BAJAJFINSV","NESTLEIND",
    "INDUSINDBK","DRREDDY","CIPLA","EICHERMOT","APOLLOHOSP","DIVISLAB","HEROMOTOCO",
    "BRITANNIA","BPCL","HINDALCO","SBILIFE","HDFCLIFE","ASIANPAINT","TRENT","BEL",
    "ADANIPORTS","SHRIRAMFIN","TATACONSUM"
]
NSE_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"

def resolve_nse_cash_stocks():
    master = pd.read_csv(NSE_MASTER_URL, low_memory=False)
    master.columns = master.columns.astype(str).str.strip()
    required = {"SEM_SMST_SECURITY_ID", "SEM_EXM_EXCH_ID", "SEM_SEGMENT",
                "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL"}
    if not required.issubset(master.columns):
        raise RuntimeError("Dhan scrip master is missing NSE cash-equity fields.")
    for col in ("SEM_EXM_EXCH_ID", "SEM_SEGMENT", "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL"):
        master[col] = master[col].fillna("").astype(str).str.upper().str.strip()
    cash = master[(master["SEM_EXM_EXCH_ID"] == "NSE") &
                  (master["SEM_SEGMENT"] == "E") &
                  (master["SEM_INSTRUMENT_NAME"].isin(["EQUITY", ""]))].copy()
    resolved = {}
    for symbol in NSE_SCAN_SYMBOLS:
        matches = cash[cash["SEM_TRADING_SYMBOL"] == symbol]
        if len(matches) == 1:
            item = matches.iloc[0]
            resolved[symbol] = {"symbol":symbol, "security_id":str(item["SEM_SMST_SECURITY_ID"]),
                "exchange_segment":"NSE_EQ", "instrument_type":"EQUITY", "kind":"STOCK", "lot_size":1}
    return resolved

def evaluate_nse_breakout(symbol, candles, direction):
    z = candles.sort_index().copy()
    if z.index.tz is None: z.index = z.index.tz_localize(IST)
    else: z.index = z.index.tz_convert(IST)
    z = z.between_time("09:15", "15:30")
    bars = z.resample("5min", origin="start_day", offset="15min", label="left", closed="left").agg(
        {"open":"first","high":"max","low":"min","close":"last","volume":"sum"}).dropna()
    now = pd.Timestamp.now(tz=IST)
    bars = bars[(bars.index + pd.Timedelta(minutes=5)) <= now]
    today = now.date()
    today_bars = bars[bars.index.date == today]
    prior_bars = bars[bars.index.date < today]
    if len(today_bars) < 11 or prior_bars.empty: return None
    last = today_bars.iloc[-1]
    prev_close = float(prior_bars.groupby(prior_bars.index.date).tail(1)["close"].iloc[-1])
    today_open = float(today_bars["open"].iloc[0])
    closes = today_bars["close"]
    ema9 = closes.ewm(span=9, adjust=False).mean()
    typical = (today_bars["high"] + today_bars["low"] + closes) / 3
    vol_cum = today_bars["volume"].cumsum()
    vwap = (typical * today_bars["volume"]).cumsum() / vol_cum.replace(0, pd.NA)
    ema_now, vwap_now = float(ema9.iloc[-1]), float(vwap.iloc[-1])
    op, hi, lo, close = (float(last[k]) for k in ("open","high","low","close"))
    # Only the breakout candle is assessed: it opens on one side of both
    # indicator values, trades through both, and closes beyond both.
    cross_up = op < ema_now and op < vwap_now and hi >= max(ema_now,vwap_now) and close > ema_now and close > vwap_now
    cross_down = op > ema_now and op > vwap_now and lo <= min(ema_now,vwap_now) and close < ema_now and close < vwap_now
    average_volume = float(today_bars["volume"].iloc[-11:-1].mean())
    volume_ratio = float(last["volume"]) / average_volume if average_volume > 0 else 0
    if volume_ratio < 1.5: return None
    if direction == "BUY":
        if not (cross_up and close > today_open and close > prev_close): return None
        stop = lo
    else:
        if not (cross_down and close < prev_close): return None
        stop = hi
    risk = abs(close-stop)
    if risk <= 0: return None
    qty = int(1500 // risk)
    if qty < 1: return None
    target = close + 2*risk if direction == "BUY" else close - 2*risk
    return {"Stock":symbol,"Signal":direction,"Entry ₹":round(close,2),
        "Stop loss ₹":round(stop,2),"Target ₹ (1:2)":round(target,2),
        "Risk/share ₹":round(risk,2),"Quantity":qty,"Planned risk ₹":round(qty*risk,2),
        "Latest 5m volume":int(last["volume"]),"Previous 10 avg volume":round(average_volume,0),
        "Volume multiple":round(volume_ratio,2),"EMA 9 ₹":round(ema_now,2),"VWAP ₹":round(vwap_now,2),
        "Breakout high ₹":round(hi,2),"Breakout low ₹":round(lo,2)}

def run_nse_stock_scan(dhan, direction):
    if direction not in ("BUY","SELL"): return pd.DataFrame(), "All five indices must agree BUY or SELL."
    master = pd.read_csv(NSE_MASTER_URL, low_memory=False)
    master.columns = master.columns.astype(str).str.strip()
    for col in ("SEM_EXM_EXCH_ID","SEM_SEGMENT","SEM_INSTRUMENT_NAME","SEM_TRADING_SYMBOL"):
        master[col] = master[col].fillna("").astype(str).str.upper().str.strip()
    cash = master[(master["SEM_EXM_EXCH_ID"]=="NSE") & (master["SEM_SEGMENT"]=="E") &
                  (master["SEM_INSTRUMENT_NAME"].isin(["EQUITY",""])) ]
    rows = {str(r["SEM_TRADING_SYMBOL"]):r for _,r in cash.iterrows()}
    results, errors = [], []
    for symbol in NSE_SCAN_SYMBOLS:
        row = rows.get(symbol)
        if row is None: continue
        try:
            instrument = {"symbol":symbol,"security_id":str(row["SEM_SMST_SECURITY_ID"]),
                "exchange_segment":"NSE_EQ","instrument_type":"EQUITY","kind":"STOCK","lot_size":1}
            candles = fetch_minutes(dhan, instrument, lookback_days=7)
            result = evaluate_nse_breakout(symbol,candles,direction)
            if result: results.append(result)
        except Exception as exc:
            errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
    frame = pd.DataFrame(results)
    if not frame.empty: frame = frame.sort_values(["Volume multiple","Planned risk ₹"],ascending=[False,True])
    return frame, f"Scanned {len(NSE_SCAN_SYMBOLS)} selected large-cap NSE shares; {len(errors)} data errors; {len(frame)} qualifying."

# Scanner data is fetched at most once every five minutes; the one-minute
# Streamlit rerun only redraws the cached result. Manual refresh forces a scan.
if not market_preopen and not market_closed and market_minutes_now >= 570:
    scan_direction = combo_index_signal if combo_complete else "MIXED"
    scan_due = time.time() - st.session_state.get("stock_scan_at", 0) >= 300
    if manual_refresh or "stock_scan_data" not in st.session_state or scan_due:
        try:
            scan_dhan = connect()
            scan_frame, scan_note = run_nse_stock_scan(scan_dhan, scan_direction)
            st.session_state.stock_scan_data = scan_frame
            st.session_state.stock_scan_note = scan_note
            st.session_state.stock_scan_direction = scan_direction
            st.session_state.stock_scan_error = None
        except Exception as exc:
            st.session_state.stock_scan_data = pd.DataFrame()
            st.session_state.stock_scan_error = f"{type(exc).__name__}: {exc}"
        st.session_state.stock_scan_at = time.time()

st.markdown("### NSE STOCK BREAKOUT · MASTER SIGNAL TABLE")
st.caption("Selected 50 liquid large-cap NSE cash shares · Completed 5-minute candles · Same breakout candle must open below/above BOTH EMA 9 and VWAP, cross both, and close beyond both. Volume ≥ 1.5× previous 10 completed candles. Risk cap ₹1,500 per share position; target 1:2.")
if market_preopen or market_closed:
    st.info("Stock scanner is paused while the NSE cash market is closed.")
elif combo_index_signal not in ("BUY","SELL") or not combo_complete:
    st.warning("NO TRADE — all five indices are not aligned in one direction. Stock BUY/SELL scanning is blocked.")
elif st.session_state.get("stock_scan_error"):
    st.error("Stock scanner unavailable: " + st.session_state.stock_scan_error)
else:
    scan_df = st.session_state.get("stock_scan_data", pd.DataFrame())
    st.caption(st.session_state.get("stock_scan_note","Waiting for the first five-minute scan.") + " · Refresh cadence: 5 minutes.")
    if scan_df is not None and not scan_df.empty:
        st.dataframe(scan_df,use_container_width=True,hide_index=True)
    else:
        st.info("NO QUALIFYING STOCK SIGNAL — none of the selected shares passed every breakout, volume, index-alignment and risk rule.")


mantras = [
    ("ॐ गं गणपतये नमः", "Om Gam Ganapataye Namah", "Lord Ganesha"),
    ("ॐ श्रीं महालक्ष्म्यै नमः", "Om Shreem Mahalakshmyai Namah", "Goddess Mahalakshmi"),
]
mantra_index = int(datetime.now(IST).timestamp() // 60) % len(mantras)
devanagari, transliteration, deity = mantras[mantra_index]
st.markdown(
    f'<div class="prayer"><div style="font-size:.75rem;letter-spacing:.12em;color:#d9b96e;">🙏 DAILY PRAYER</div>'
    f'<div class="prayer-line" style="font-size:1.35rem;font-weight:700;color:#ffe2a0;margin:.35rem 0;">{devanagari}</div>'
    f'<div class="prayer-line" style="font-size:.85rem;color:#e8d5b2;">{transliteration} · {deity}</div></div>',
    unsafe_allow_html=True,
)
