from datetime import datetime
from zoneinfo import ZoneInfo
import time

import streamlit as st

from dhan_client import connect
from market_cards import get_index_card_data, calculate_manual_market_breadth
from options_dashboard import get_expiries, get_chain, enrich_option_chain_snapshot, analyse_manual_oi_strategy

IST = ZoneInfo("Asia/Kolkata")
INDEX_NAMES = ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "NIFTY MIDCAP 150"]

st.set_page_config(page_title="NIFTY Signal Pro", page_icon="📈", layout="wide")

st.markdown("""
<style>
:root {
  color-scheme: dark;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.stApp {
  background: radial-gradient(ellipse at 15% 0%, #14243a 0%, #0a1220 48%, #080e19 100%);
  color: #e8eef8;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
}
.stApp p, .stApp label, .stApp button, .stApp [data-testid="stMetricValue"],
.stApp [data-testid="stMetricLabel"] {
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
}
.block-container {
  width: 100%;
  max-width: 1500px;
  padding: 2.25rem clamp(1rem, 2.2vw, 2rem) 3.5rem !important;
}
h1 {
  color: #f5f8ff !important;
  font-size: 1.9rem !important;
  font-weight: 800 !important;
  line-height: 1.25 !important;
  margin: 0 0 1.6rem !important;
}
.index-grid {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 14px;
  align-items: stretch;
}
.index-card {
  min-width: 0;
  min-height: 142px;
  padding: 16px 15px;
  border: 1px solid #344760;
  border-radius: 13px;
  background: linear-gradient(145deg, #14243a, #101b2b);
  overflow-wrap: anywhere;
}
.index-card.green {
  border-color: #20c878;
  background: linear-gradient(145deg, #123c30, #102a29);
}
.index-card.mixed {
  border-color: #d6aa32;
  background: linear-gradient(145deg, #3a3216, #202719);
}
.index-card.red {
  border-color: #e34c62;
  background: linear-gradient(145deg, #421d2a, #241a29);
}
.index-name {
  color: #aebed2;
  font-size: .78rem;
  font-weight: 750;
  letter-spacing: .045em;
  line-height: 1.4;
}
.index-price {
  color: #f5f8ff;
  font-size: 1.4rem;
  font-weight: 800;
  margin: 12px 0 7px;
  line-height: 1.2;
}
.index-state {
  font-size: .75rem;
  font-weight: 800;
  letter-spacing: .025em;
}
.index-state.green { color: #43e69a; }
.index-state.mixed { color: #ffd45c; }
.index-state.red { color: #ff7183; }
.index-state.neutral { color: #aebed2; }
.index-meta {
  color: #9aabc2;
  font-size: .68rem;
  line-height: 1.5;
  margin-top: 10px;
}
.prayer {
  margin-top: 2rem;
  padding: 1.15rem 1rem 1.5rem;
  border: 1px solid #8b7440;
  border-radius: 13px;
  text-align: center;
  background: linear-gradient(110deg, #211a12, #172033);
  overflow: hidden;
}
.prayer-line {
  max-width: 100%;
  overflow-wrap: anywhere;
  white-space: normal;
}
@media (max-width: 1050px) {
  .index-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
@media (max-width: 700px) {
  .block-container { padding: 1.65rem .8rem 3rem !important; }
  h1 { font-size: 1.65rem !important; margin-bottom: 1.25rem !important; }
  .index-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .index-card { min-height: 112px; padding: 12px 10px; }
  .index-name { font-size: .68rem; }
  .index-price { font-size: 1.12rem; margin: 9px 0 5px; }
  .index-state { font-size: .65rem; }
  .index-meta { font-size: .6rem; margin-top: 7px; }
  .prayer { margin-top: 1.5rem; padding: 1rem .7rem 1.3rem; }
}
</style>
""", unsafe_allow_html=True)

st.title("📈 NIFTY SIGNAL PRO")

@st.fragment(run_every=180)
def render_market_cards():
    now = datetime.now(IST)
    minutes = now.hour * 60 + now.minute
    market_closed = now.weekday() >= 5 or minutes >= 15 * 60 + 30
    market_preopen = now.weekday() < 5 and minutes < 9 * 60 + 15
    
    if market_closed or market_preopen:
        card_data = {}
        data_error = None
    else:
        if ("market_cards_data" not in st.session_state
                or time.time() - st.session_state.get("market_cards_at", 0) >= 180):
            try:
                st.session_state.market_cards_data = get_index_card_data(connect())
                st.session_state.market_cards_error = None
            except Exception as exc:
                st.session_state.market_cards_data = {}
                st.session_state.market_cards_error = f"{type(exc).__name__}: {exc}"
            st.session_state.market_cards_at = time.time()
        card_data = st.session_state.get("market_cards_data", {})
        data_error = st.session_state.get("market_cards_error")
    
    cards = []
    for name in INDEX_NAMES:
        item = card_data.get(name, {})
        if market_preopen:
            cards.append(
                f'<div class="index-card"><div class="index-name">{name}</div>'
                '<div class="index-state neutral">MARKET NOT OPEN</div></div>'
            )
            continue
        if market_closed:
            cards.append(
                f'<div class="index-card"><div class="index-name">{name}</div>'
                '<div class="index-state neutral">MARKET CLOSED</div></div>'
            )
            continue
        if data_error or not item or item.get("error"):
            cards.append(
                f'<div class="index-card"><div class="index-name">{name}</div>'
                '<div class="index-state neutral">DATA UNAVAILABLE</div></div>'
            )
            continue
    
        price = float(item["price"])
        day_open = float(item["today_open"])
        previous_close = float(item["previous_close"])
        above_open = price > day_open
        above_previous = price > previous_close
        bullish = above_open and above_previous
        bearish = price < day_open and price < previous_close
        state = "BULLISH" if bullish else "BEARISH" if bearish else "MIXED"
        css = "green" if bullish else "red" if bearish else "mixed"
        cards.append(
            f'<div class="index-card {css}">'
            f'<div class="index-name">{name}</div>'
            f'<div class="index-price">{price:,.2f}</div>'
            f'<div class="index-state {css}">{state}</div>'
            f'<div class="index-meta">Open {day_open:,.2f} · Prev {previous_close:,.2f}</div>'
            '</div>'
        )
    
    breadth = calculate_manual_market_breadth(card_data)
    if market_preopen:
        breadth_label, breadth_css = "MARKET NOT OPEN", "neutral"
    elif market_closed:
        breadth_label, breadth_css = "MARKET CLOSED", "neutral"
    elif data_error:
        breadth_label, breadth_css = "DATA UNAVAILABLE", "neutral"
    else:
        breadth_label = breadth["overall"]
        breadth_css = "green" if breadth_label == "BUY" else "red" if breadth_label == "SELL" else "mixed"
    cards.append(
        f'<div class="index-card {breadth_css}">'
        '<div class="index-name">OVERALL MARKET DIRECTION</div>'
        f'<div class="index-price">{breadth_label}</div>'
        '<div class="index-state neutral">5-INDEX BREADTH</div>'
        f'<div class="index-meta">BUY {sum(v == "BUY" for v in breadth["states"].values())} · '
        f'SELL {sum(v == "SELL" for v in breadth["states"].values())} · '
        f'MIXED {sum(v == "MIXED" for v in breadth["states"].values())}</div></div>'
    )
    st.markdown('<div class="index-grid">' + "".join(cards) + '</div>', unsafe_allow_html=True)
    if data_error:
        st.caption("Market data unavailable. Please check the Dhan connection.")

render_market_cards()

# Manual direction selection: no automatic generator or technical-analysis filters.
st.divider()
st.subheader("Manual Options Strategy — OI Analysis")
st.caption("Market direction remains BUY / SELL / MIXED. Choose an independent options strategy category below.")
direction = st.radio("Options strategy category", ["BUY SIDE", "SELL SIDE", "NEUTRAL SIDE", "BREAKOUT"], horizontal=True, key="manual_oi_direction")
if st.button("Analyse OI and rank strategies", type="primary", key="run_manual_oi"):
    st.session_state["run_manual_oi_analysis"] = True
if st.session_state.get("run_manual_oi_analysis"):
    try:
        dhan_oi = connect()
        expiry_cfg = {"id": 13, "segment": "IDX_I", "exchange": "NSE"}
        expiries = get_expiries(dhan_oi, expiry_cfg)
        selected_expiry = st.selectbox("Option expiry", expiries, index=0, key="manual_oi_expiry")
        cache_key = f"manual_oi_chain_{selected_expiry}"
        if st.button("Refresh option chain", key="refresh_manual_oi_chain"):
            st.session_state.pop(cache_key, None)
        if cache_key not in st.session_state:
            chain_df, chain_spot = get_chain(dhan_oi, expiry_cfg, selected_expiry)
            previous_df = st.session_state.get(f"{cache_key}_previous")
            previous_context = st.session_state.get(f"{cache_key}_context")
            enriched, context = enrich_option_chain_snapshot(chain_df, chain_spot, previous_df, previous_context)
            st.session_state[f"{cache_key}_previous"] = chain_df.copy()
            st.session_state[f"{cache_key}_context"] = {
                "spot": chain_spot, "atm_iv": context.get("atm_iv"),
                "atm_straddle": context.get("atm_straddle")
            }
            st.session_state[cache_key] = (enriched, chain_spot, context)
        enriched_df, chain_spot, oi_context = st.session_state[cache_key]
        result = analyse_manual_oi_strategy(enriched_df, chain_spot, direction, selected_expiry)
        st.write(f"**Your direction:** {direction} · **NIFTY spot:** {chain_spot:,.2f} · **Expiry:** {selected_expiry}")
        if result.get("status") != "ready":
            st.warning(result.get("reason", "Insufficient options-chain data."))
        else:
            best = result["best"]
            st.success(f"Highest estimated POP candidate: {best['name']} · {best['pop_pct']:.1f}%")
            metric_cols = st.columns(4)
            metric_cols[0].metric("Estimated POP", f"{best['pop_pct']:.1f}%")
            metric_cols[1].metric("Maximum profit", "Unlimited*" if best.get("max_profit") is None else "₹" + format(best.get("max_profit"), ",.2f"))
            metric_cols[2].metric("Maximum loss", f"₹{best['max_loss']:,.2f}")
            metric_cols[3].metric("Expiry breakeven", " / ".join(f"{v:,.2f}" for v in best["breakevens"]))
            st.write(best["legs_text"])
            st.write(best["rationale"])
            st.caption(best["assumptions"])
            diag = result["diagnostics"]
            st.subheader("Option-chain diagnostics")
            dcols = st.columns(5)
            dcols[0].metric("OI PCR", f"{diag['pcr']:.2f}" if diag["pcr"] is not None else "N/A")
            dcols[1].metric("ATM strike", f"{diag['atm_strike']:,.0f}")
            dcols[2].metric("ATM IV", f"{diag['atm_iv']:.2f}%" if diag["atm_iv"] is not None else "N/A")
            dcols[3].metric("ATM straddle", f"{diag['atm_straddle']:.2f}" if diag["atm_straddle"] is not None else "N/A")
            dcols[4].metric("Max pain", f"{diag['max_pain']:,.0f}" if diag["max_pain"] is not None else "N/A")
            st.write("**OI structure:** " + diag["interpretation"])
            st.write(f"CE OI change vs previous-session reference: {diag['ce_oi_change']:,.0f} · PE OI change: {diag['pe_oi_change']:,.0f}")
            if oi_context.get("atm_iv_change") is not None:
                st.write(f"ATM IV change since previous successful snapshot: {oi_context['atm_iv_change']:.3f}")
            else:
                st.write("ATM IV change: baseline unavailable.")
            if oi_context.get("atm_straddle_change") is not None:
                st.write(f"ATM straddle change since previous successful snapshot: {oi_context['atm_straddle_change']:.3f}")
            else:
                st.write("ATM straddle change: baseline unavailable.")
            for warning in diag["warnings"]:
                st.caption("⚠️ " + warning)
            st.subheader("All qualifying strategy candidates")
            st.caption(f"{len(result['ranked'])} candidate(s) passed the live quote and liquidity checks. Candidates are ranked by modelled POP and reward/risk; this is not a trade instruction.")
            if result["ranked"]:
                st.dataframe([{
                    "Strategy": item["name"], "Estimated POP %": round(item["pop_pct"], 1),
                    "Maximum profit": ("Unlimited*" if item["max_profit"] is None else round(item["max_profit"], 2)),
                    "Maximum loss": round(item["max_loss"], 2),
                    "Breakeven": " / ".join(f"{value:.2f}" for value in item["breakevens"]),
                    "Legs": item["legs_text"]
                } for item in result["ranked"]], use_container_width=True, hide_index=True)
            st.subheader("Full strike-wise option chain")
            st.dataframe(enriched_df, use_container_width=True, hide_index=True)
            st.caption("POP is a model-derived expiry estimate using ATM IV and a lognormal terminal-price assumption; it is not a backtest or guarantee. Figures are per underlying unit before lot size, taxes and fees.")
    except Exception as exc:
        st.error(f"OI analysis unavailable: {type(exc).__name__}: {exc}")

# Retain the existing rotating daily mantra as the final page section.
mantras = [
    ("ॐ गं गणपतये नमः", "Om Gam Ganapataye Namah", "Lord Ganesha"),
    ("ॐ श्रीं महालक्ष्म्यै नमः", "Om Shreem Mahalakshmyai Namah", "Goddess Mahalakshmi"),
]
mantra_index = int(datetime.now(IST).timestamp() // 60) % len(mantras)
devanagari, transliteration, deity = mantras[mantra_index]
st.markdown(
    f'<div class="prayer">'
    '<div style="font-size:.75rem;letter-spacing:.12em;color:#d9b96e;">🙏 DAILY PRAYER</div>'
    f'<div class="prayer-line" style="font-size:1.35rem;font-weight:700;color:#ffe2a0;margin:.45rem 0;">{devanagari}</div>'
    f'<div class="prayer-line" style="font-size:.85rem;color:#e8d5b2;">{transliteration} · {deity}</div>'
    '</div>',
    unsafe_allow_html=True,
)
