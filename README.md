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
- The app does not maintain historical intraday option OI snapshots; previous-OI differences are not live OI buildup.
- No strategy is guaranteed profitable. Verify live quotes and risk independently.

## Run locally
1. Install Python 3.10+.
2. Create and activate a virtual environment.
3. Install dependencies with `pip install -r requirements.txt`.
4. Configure Dhan secrets in `.streamlit/secrets.toml` (never commit it).
5. Run `streamlit run app.py`.
