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
.block-container { max-width: 1500px; padding: 2.4rem 1rem 4.5rem; }
.stMainBlockContainer [data-testid="stVerticalBlock"] { gap: .75rem !important; }
.stMarkdown, [data-testid="stCaptionContainer"], [data-testid="stAlert"], [data-testid="stExpander"] { margin-bottom: .35rem !important; }
p, li { line-height: 1.55 !important; }
[data-testid="stDataFrame"] { margin-top: .5rem; margin-bottom: 1rem; }
h1 { font-size: 1.8rem !important; font-weight: 850 !important; color: #f5f8ff; margin: 0 !important; }
[data-testid="stHeadingWithActionElements"]:has(h1) { margin-bottom: 0 !important; padding-bottom: 0 !important; }
h3 { margin: 0 0 .45rem !important; }
[data-testid="stHeadingWithActionElements"]:has(h3) { margin-top: 0 !important; padding-top: 0 !important; }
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
.prayer { margin-top: 1.5rem; padding: .9rem .6rem; border: 1px solid #8b7440; border-radius: 12px; text-align: center; background: linear-gradient(110deg,#211a12,#172033); }
@media (max-width: 700px) {
  .block-container { padding: 2.8rem .65rem 4.5rem !important; }
  .stMainBlockContainer [data-testid="stVerticalBlock"] { gap: .6rem !important; }
  .stMarkdown, [data-testid="stCaptionContainer"], [data-testid="stAlert"], [data-testid="stExpander"] { margin-bottom: .25rem !important; }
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

# India VIX is card six and a volatility filter, not a directional vote.
vix_item = card_data.get("INDIA VIX", {})
vix_filter_available = bool(vix_item and not vix_item.get("error") and
                            all(k in vix_item for k in ("price", "today_open", "previous_close")))
vix_selling_ok = False
vix_filter_state = "VIX DATA UNAVAILABLE — OPTION SELLING BLOCKED"
if vix_filter_available:
    vix_value = float(vix_item["price"])
    vix_open = float(vix_item["today_open"])
    vix_previous_close = float(vix_item["previous_close"])
    vix_below_open = vix_value < vix_open
    vix_below_previous_close = vix_value < vix_previous_close
    # The existing option-selling filter requires VIX to be below today's open.
    vix_selling_ok = vix_below_open
    if vix_below_open and vix_below_previous_close:
        vix_filter_state, vix_css = "FAVOURABLE — BELOW OPEN & PREVIOUS CLOSE", "green"
        vix_note = "Volatility is below both references. Selling may be considered after all other checks pass."
    elif vix_below_open and not vix_below_previous_close:
        vix_filter_state, vix_css = "POTENTIAL WINDOW — BELOW OPEN, ABOVE PREVIOUS CLOSE", "mixed"
        vix_note = "VIX is cooling today but remains above yesterday's close. Confirm direction/range and liquidity."
    elif not vix_below_open and vix_below_previous_close:
        vix_filter_state, vix_css = "CAUTION — ABOVE OPEN, BELOW PREVIOUS CLOSE", "mixed"
        vix_note = "VIX is rising today. Fresh credit-spread candidates are paused."
    else:
        vix_filter_state, vix_css = "AVOID FRESH SELLING — ABOVE BOTH", "red"
        vix_note = "Volatility is above both references. Wait for VIX to fall below today's open."
else:
    vix_css = ""

for label in ["NIFTY", "BANK NIFTY", "SENSEX", "FIN NIFTY", "MIDCAP NIFTY", "INDIA VIX"]:
    item = card_data.get(label, {})
    if label == "INDIA VIX":
        if vix_filter_available:
            card_html.append(
                f'<div class="market-index-card {vix_css}">'
                '<div class="market-index-name">INDIA VIX · SELLING FILTER</div>'
                f'<div class="market-index-price">{vix_value:.2f}</div>'
                f'<div class="market-index-state">{vix_filter_state}</div>'
                f'<div class="market-index-meta">Open {vix_open:.2f} · Prev {vix_previous_close:.2f}<br>{vix_note}</div></div>')
        else:
            vix_error = item.get("error", "VIX data unavailable") if isinstance(item, dict) else "VIX data unavailable"
            card_html.append(
                '<div class="market-index-card"><div class="market-index-name">INDIA VIX · SELLING FILTER</div>'
                '<div class="market-index-neutral">DATA UNAVAILABLE</div>'
                f'<div class="market-index-meta">{vix_error}. New option-selling candidates paused.</div></div>')
        continue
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
if now_ist.weekday() < 5 and market_minutes >= 15 * 60:
    st.warning("SQUARE-OFF REMINDER: review and close intraday positions through your broker. This dashboard cannot place exit orders.")
elif now_ist.weekday() < 5 and market_minutes >= 14 * 60:
    st.warning("NO NEW ENTRIES after 2:00 PM IST. Review and manage any existing positions.")
analysis_due = now_ist.weekday() < 5 and market_minutes >= 570 and market_minutes <= 920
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
if opt and (option_age_seconds is None or option_age_seconds > 240):
    opt = None
    st.warning("Strategy signal hidden: option-chain/market analysis is older than 4 minutes. Press Refresh for fresh data.")
if opt:
    sig = opt.get("signal", "WAIT")
    available_cards = [v for v in st.session_state.get("market_cards_data", {}).values() if not v.get("error") and all(k in v for k in ("price","today_open","previous_close"))]
    index_states = []
    for v in available_cards:
        above_open = v["price"] > v["today_open"]
        above_prev = v["price"] > v["previous_close"]
        below_open = v["price"] < v["today_open"]
        below_prev = v["price"] < v["previous_close"]
        index_states.append("BULLISH" if above_open and above_prev else
                            "BEARISH" if below_open and below_prev else "MIXED")
    all_bullish = len(index_states) == 5 and all(s == "BULLISH" for s in index_states)
    all_bearish = len(index_states) == 5 and all(s == "BEARISH" for s in index_states)
    mixed_indices = len(index_states) == 5 and any(s == "BULLISH" for s in index_states) and any(s == "BEARISH" for s in index_states)
    entry_window_open = now_ist.weekday() < 5 and (9 * 60 + 30) <= market_minutes < (14 * 60)
    # VIX is an additional option-selling gate. Existing NIFTY and five-index
    # direction conditions remain unchanged; fresh credit-spread candidates are
    # considered only when VIX is below today's open.
    bullish = sig.startswith("BUY CE") and all_bullish and entry_window_open and vix_selling_ok
    bearish = sig.startswith("BUY PE") and all_bearish and entry_window_open and vix_selling_ok
    pcr_now = opt.get("pcr")
    spot_now, support_now, resistance_now = opt.get("spot"), opt.get("support"), opt.get("resistance")
    # Mixed five-index direction is required for neutral evaluation. Existing
    # range, PCR and data-quality checks remain additional filters.
    neutral_range = (
        spot_now is not None and support_now is not None and resistance_now is not None
        and min(support_now, resistance_now) <= spot_now <= max(support_now, resistance_now)
    )
    neutral = (
        mixed_indices and sig == "WAIT" and entry_window_open
        and opt.get("data_fresh", False)
        and opt.get("completed_5m_bars", 0) >= 25
        and opt.get("atr") is not None and opt.get("vwap") is not None
        and pcr_now is not None and 0.90 <= pcr_now <= 1.10
        and neutral_range
        and vix_selling_ok
    )
    signal_title = ("BULLISH — BULL PUT SPREAD CANDIDATE" if bullish else
                    "BEARISH — BEAR CALL SPREAD CANDIDATE" if bearish else
                    "NEUTRAL — IRON CONDOR CANDIDATE" if neutral else
                    "NO NEW ENTRIES — ENTRY WINDOW CLOSED" if not entry_window_open else
                    "WAIT — CONDITIONS NOT CONFIRMED")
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
    st.markdown(
        f'<div class="market-index-card" style="margin-top:10px;border:1.5px solid {signal_color};">'
        f'<div class="market-index-name">NIFTY OPTION SELLING SIGNAL · {st.session_state.get("option_analysis_slot","ANALYSIS")}</div>'
        f'<div style="font-size:1.05rem;font-weight:850;color:{signal_color};margin:7px 0;">{signal_title}</div>'
        f'<div class="market-index-meta">{opt.get("why","")}</div></div>',
        unsafe_allow_html=True)
    if bullish or bearish or neutral:
        # Display the complete strategy menu for the active direction. Only strategies
        # with fully validated live legs are eligible for ranking; others are explained.
        strategy_menu = []
        direction = "BULLISH" if bullish else ("BEARISH" if bearish else "NEUTRAL")

        def find_long_leg(side, target_delta=0.50, min_delta=0.35, max_delta=0.70):
            if chain_for_sell is None or chain_for_sell.empty:
                return None
            cols = ["Strike", f"{side} LTP", f"{side} Bid", f"{side} Ask",
                    f"{side} Vol", f"{side} OI", f"{side} Ask Qty", f"{side} Delta"]
            if any(c not in chain_for_sell.columns for c in cols):
                return None
            z = chain_for_sell[cols].copy()
            for c in cols[1:]:
                z[c] = pd.to_numeric(z[c], errors="coerce")
            z = z.dropna(subset=cols)
            z = z[(z[f"{side} LTP"] > 0) & (z[f"{side} Bid"] > 0)
                  & (z[f"{side} Ask"] >= z[f"{side} Bid"])
                  & (z[f"{side} Vol"] > 0) & (z[f"{side} OI"] > 0)
                  & (z[f"{side} Ask Qty"] > 0)
                  & (z[f"{side} Delta"].abs().between(min_delta, max_delta))]
            if side == "CE":
                z = z[z["Strike"] >= float(spot_for_sell)]
            else:
                z = z[z["Strike"] <= float(spot_for_sell)]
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
                    "oi": int(r[f"{side} OI"]), "bid_qty": 0,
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
        elif neutral:
            short_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "short", oi_wall=resistance_now)
            short_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "short", oi_wall=support_now)
            hedge_ce = liquid_option_leg(chain_for_sell, "CE", spot_for_sell, "hedge", beyond_strike=short_ce["strike"]) if short_ce else None
            hedge_pe = liquid_option_leg(chain_for_sell, "PE", spot_for_sell, "hedge", beyond_strike=short_pe["strike"]) if short_pe else None
            condor_legs = [short_ce, hedge_ce, short_pe, hedge_pe] if all([short_ce, hedge_ce, short_pe, hedge_pe]) else []
            condor_metrics = build_credit_strategy(condor_legs) if condor_legs else None
            add_strategy("Iron Condor", condor_legs, condor_metrics,
                         "Defined-risk range strategy; both short strikes sit beyond their OI walls and all four legs pass liquidity checks.", "credit")
            st.caption("Iron Butterfly and Short Strangle are not auto-recommended here: the current selector is designed for OI-wall-separated shorts and does not yet validate a true ATM short straddle or unlimited-risk naked legs.")

        st.markdown("### ALL STRATEGIES FOR THE CONFIRMED MARKET DIRECTION")
        st.caption(f"Direction: {direction}. Existing NIFTY signal and five-index filters are unchanged. Only strategies passing live leg checks are ranked.")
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
                        rows.append({"Action": action, "Option": leg["side"], "Strike": leg["strike"],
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
                    elif item["kind"] == "debit":
                        st.write(f"Net debit: **{m['net_debit']:.2f} points** · Maximum profit: **{m['max_profit']:.2f} points** · Maximum loss: **{m['max_loss']:.2f} points** · Expiry breakeven: **{m['breakeven']:.2f}**")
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
    st.info("NIFTY option-selling analysis starts at 9:30 AM. The 9:30 result is preliminary; the 10:00 result is the main confirmation. Use Refresh to request a fresh analysis when you return late.")


# 3 PM review is for an existing position entered earlier, not a new entry.
if now_ist.weekday() < 5 and market_minutes >= 900:
    with st.expander("3:00 PM POSITION REVIEW — HOLD OR SQUARE OFF", expanded=False):
        st.caption("Enter the actual position you opened around 10 AM. The dashboard compares it with the latest available market signal. It does not see your broker holdings and cannot place exit orders.")
        with st.form("position_review_form"):
            position_type = st.selectbox("Position type", ["Bull Put Spread", "Bear Call Spread", "Iron Condor"])
            if position_type == "Iron Condor":
                st.markdown("**Call side**")
                short_ce_strike = st.number_input("SELL CE strike", min_value=0.0, step=50.0, value=0.0)
                short_ce_entry = st.number_input("SELL CE entry premium", min_value=0.0, step=0.05, value=0.0)
                hedge_ce_strike = st.number_input("BUY CE protective strike", min_value=0.0, step=50.0, value=0.0)
                hedge_ce_entry = st.number_input("BUY CE entry premium", min_value=0.0, step=0.05, value=0.0)
                st.markdown("**Put side**")
                short_pe_strike = st.number_input("SELL PE strike", min_value=0.0, step=50.0, value=0.0)
                short_pe_entry = st.number_input("SELL PE entry premium", min_value=0.0, step=0.05, value=0.0)
                hedge_pe_strike = st.number_input("BUY PE protective strike", min_value=0.0, step=50.0, value=0.0)
                hedge_pe_entry = st.number_input("BUY PE entry premium", min_value=0.0, step=0.05, value=0.0)
            else:
                short_strike = st.number_input("SELL leg strike", min_value=0.0, step=50.0, value=0.0)
                short_entry = st.number_input("SELL leg entry premium", min_value=0.0, step=0.05, value=0.0)
                hedge_strike = st.number_input("BUY protective leg strike", min_value=0.0, step=50.0, value=0.0)
                hedge_entry = st.number_input("BUY leg entry premium", min_value=0.0, step=0.05, value=0.0)
            lots = st.number_input("Number of lots", min_value=1, step=1, value=1)
            review_submitted = st.form_submit_button("Review my position")
        if review_submitted:
            position_input = {"type": position_type, "lots": lots}
            if position_type == "Iron Condor":
                position_input.update({
                    "short_ce_strike": short_ce_strike, "short_ce_entry": short_ce_entry,
                    "hedge_ce_strike": hedge_ce_strike, "hedge_ce_entry": hedge_ce_entry,
                    "short_pe_strike": short_pe_strike, "short_pe_entry": short_pe_entry,
                    "hedge_pe_strike": hedge_pe_strike, "hedge_pe_entry": hedge_pe_entry
                })
            else:
                position_input.update({
                    "short_strike": short_strike, "short_entry": short_entry,
                    "hedge_strike": hedge_strike, "hedge_entry": hedge_entry
                })
            st.session_state["position_review_input"] = position_input
        pos = st.session_state.get("position_review_input")
        if pos:
            chain_now = st.session_state.get("option_chain_master")
            legs = []
            if pos["type"] == "Iron Condor":
                legs = [
                    (pos["short_ce_strike"], "CE", "ask", pos["short_ce_entry"], "short"),
                    (pos["hedge_ce_strike"], "CE", "bid", pos["hedge_ce_entry"], "hedge"),
                    (pos["short_pe_strike"], "PE", "ask", pos["short_pe_entry"], "short"),
                    (pos["hedge_pe_strike"], "PE", "bid", pos["hedge_pe_entry"], "hedge")
                ]
            else:
                side = "PE" if pos["type"] == "Bull Put Spread" else "CE"
                legs = [
                    (pos["short_strike"], side, "ask", pos["short_entry"], "short"),
                    (pos["hedge_strike"], side, "bid", pos["hedge_entry"], "hedge")
                ]
            current_quotes = []
            valid_inputs = all(float(leg[0]) > 0 and float(leg[3]) > 0 for leg in legs)
            if chain_now is not None and not chain_now.empty:
                for strike_value, side, quote_side, entry_premium, leg_kind in legs:
                    match = chain_now[pd.to_numeric(chain_now["Strike"], errors="coerce") == float(strike_value)]
                    col = f"{side} {'Ask' if quote_side == 'ask' else 'Bid'}"
                    if not match.empty and col in match:
                        quote = pd.to_numeric(match.iloc[0][col], errors="coerce")
                        current_quotes.append(float(quote) if pd.notna(quote) and quote > 0 else None)
                    else:
                        current_quotes.append(None)
            else:
                current_quotes = [None] * len(legs)
            if not valid_inputs or any(q is None for q in current_quotes):
                st.warning("Position review incomplete: check all strikes and entry premiums, then refresh the option chain for live exit quotes.")
            else:
                entry_credit = sum(leg[3] if leg[4] == "short" else -leg[3] for leg in legs)
                estimated_exit_debit = sum(q if leg[4] == "short" else -q for leg, q in zip(legs, current_quotes))
                points_pnl = entry_credit - estimated_exit_debit
                st.metric("Estimated position P&L (points, before costs)", f"{points_pnl:+.2f}")
                st.caption("Exit estimate uses ask prices to buy back short legs and bid prices to sell protective legs. Rupee P&L needs the actual lot size, which is not assumed.")
                current_signal = opt.get("signal", "WAIT") if opt else "WAIT / DATA UNAVAILABLE"
                indices_complete = len(available_cards) == 5 if opt else False
                if pos["type"] == "Bull Put Spread":
                    signal_matches = bool(opt and current_signal.startswith("BUY CE") and all_bullish)
                elif pos["type"] == "Bear Call Spread":
                    signal_matches = bool(opt and current_signal.startswith("BUY PE") and all_bearish)
                else:
                    signal_matches = bool(opt and neutral and mixed_indices)
                if opt and indices_complete and signal_matches and points_pnl >= 0:
                    st.success("HOLD FOR REVIEW: current direction filter still supports this position and estimated P&L is not negative. Check expiry, events and overnight gap risk before deciding.")
                elif opt and not signal_matches:
                    st.error("SQUARE-OFF FAVOURED: the current signal and five-index filter no longer support this position.")
                else:
                    st.warning("NO CLEAR HOLD CONFIRMATION: data, direction or P&L checks are not sufficiently supportive. Review with your broker before the close.")
                st.caption("Decision aid only. It excludes brokerage, taxes, slippage, execution quality and overnight gap risk. It does not read broker holdings or execute orders.")
        else:
            st.info("Enter your actual 10 AM position details above. Without entry details, the dashboard cannot responsibly say HOLD or SQUARE OFF.")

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
