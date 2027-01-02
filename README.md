# NIFTY Signal Pro — Dhan intraday dashboard

Streamlit dashboard focused on NIFTY spot, near-month futures and the weekly option chain. It is a market-analysis and reference-level tool only; it does not place orders.

## Current analysis approach
- Fixed BUY ABOVE / SELL BELOW levels are prepared from confirmed 15m, 30m and 1h NIFTY spot swings in the previous 10 available trading sessions.
- The current session is excluded from swing-level construction. Today's completed 5-minute candles only update WAITING / APPROACHING / TRIGGERED / WAIT RETEST status; they never move the prepared prices.
- Structural stop-loss and target are taken from the next relevant historical swing zones. If a clear opposing swing is unavailable, that side is withheld rather than inventing a 2R target.
- Futures 5-minute volume and genuine intraday futures OI are confirmation context only.
- Option-chain OI concentrations are context only. Dhan previous-session OI is not live intraday buildup.
- Market direction, current open, VWAP, volume, futures price/OI and option-chain positioning are context; they do not manufacture swing levels.
- An indicative liquid CE/PE contract shortlist is shown only after a fresh spot trigger. No orders are placed.
- Expiry selection uses the current weekly expiry before expiry day and the next available weekly expiry on expiry day.

## Data and safety notes
- Dhan credentials belong in Streamlit Secrets as `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`. Never commit secrets or share tokens in chat.
- The app requests 14 calendar days of Dhan intraday minute candles to build the previous-session swing map. Provider history limits and account entitlements may affect availability.
- The app compares consecutive successful same-session, same-expiry option-chain snapshots to calculate strike-wise CE/PE intraday OI changes. Deltas are labelled since the prior successful snapshot; Dhan `previous_oi` remains a previous-session reference and is never used as an intraday delta.
- ATM IV and ATM straddle are tracked snapshot-to-snapshot as volatility context. These are not standalone directional signals, and the first snapshot establishes a baseline only.
- No strategy is guaranteed profitable. Verify live quotes and risk independently.

## Run locally
1. Install Python 3.10+.
2. Create and activate a virtual environment.
3. Install dependencies with `pip install -r requirements.txt`.
4. Configure Dhan secrets in `.streamlit/secrets.toml` (never commit it).
5. Run `streamlit run app.py`.


## Time-aware NIFTY options strategy gating
- The dashboard refreshes the five indices, India VIX and NIFTY option-chain snapshots on one 180-second cycle; manual Refresh forces a fresh cycle.
- Option-chain refresh uses the same 180-second minimum interval (apart from manual refresh and the first eligible 09:30/10:00 analysis pass). Strategy freshness is allowed through 210 seconds to avoid hiding valid data midway through the normal cycle.
- Strategy eligibility is time-gated to 09:30–14:00 IST. After 14:00 the app displays no-new-entry status; after market close/pre-open, live signals are suppressed.
- Bullish and bearish recommendations require NIFTY direction, India VIX context, NIFTY futures completed-5m confirmation and the strict NIFTY option-chain signal. India VIX selects the preferred strategy type but does not make directional setups unreachable.
- Range strategies are gated by fresh data, mixed NIFTY conditions, falling VIX, mixed futures, a NIFTY WAIT signal and spot strictly between option-chain OI support/resistance. Iron Condor and Iron Butterfly candidates are generated only in that regime.
- Rising VIX with mixed indices is labelled volatile/event watch, not an automatic long-straddle/strangle recommendation. An event calendar, IV history/percentile and realised-versus-implied movement model are not currently available, so the app fails closed rather than treating a VIX uptick as sufficient evidence.
- Strategy prices and payoff figures remain indicative per underlying unit before costs and lot multiplier. No broker orders are placed.


## Expanded strategy coverage and layout consistency
- Added a 1:2 call ratio backspread and 1:2 put ratio backspread to the directional strategy candidates. Both require valid same-expiry legs, positive debit, liquid quotes and defined payoff calculations; the call backspread retains theoretically unlimited upside, while the put backspread accounts for the underlying's zero-price floor.
- Added a long call butterfly (1:2:1) with ordered strikes, near-symmetric wings, positive debit and defined maximum loss. All strategy legs show their quantity ratio.
- Covered calls are not auto-recommended because the app does not know the user's existing share/portfolio holdings. Unhedged short straddles and strangles remain excluded because their risk/margin cannot be validated safely by the current model.
- Option-analysis data older than 210 seconds is now suppressed for all strategy recommendations, not merely the neutral strategy branch.
- Standardized the page font family and base text size across desktop and mobile, aligned heading sizing, tightened vertical spacing, and reduced excess margins around text and tables.


## NIFTY-only scope
- Individual-stock data and the stock scanner have been removed. The dashboard focuses on NIFTY spot, NIFTY futures, India VIX and the NIFTY option chain.
- Cash-market status includes the 15:30 IST close boundary. Strategy entry eligibility remains 09:30–14:00 IST.
