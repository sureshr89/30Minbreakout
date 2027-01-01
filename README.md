# Breakout Pro — DhanHQ Signal Dashboard

A Streamlit signal-only NSE scanner. See the dashboard for configuration and CSV upload format.

## Strategy
- Completed 30-minute candle high/low is the reference range.
- A later completed 5-minute candle must close outside that range.
- Current 5-minute volume must be at least 1.5x the average of the prior 20 completed 5-minute candles.
- Stop loss: latest confirmed 5-minute swing low/high.
- Target: 2R default.
- Signals expire after 5 minutes.
- Stocks: planned risk capped at ₹1,000.
- Index derivatives: one lot maximum; ATM contract selection requires a valid Dhan option-chain response.

## Run on Windows
1. Install Python 3.10+.
2. Download this repository as ZIP and extract it.
3. Open Command Prompt in that folder.
4. Run:
   ```bash
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
5. Create `.streamlit/secrets.toml` locally with DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN. Never upload credentials to GitHub or chat.
6. Run `streamlit run app.py`.

## Watchlist CSV
Upload a CSV with columns: `symbol,security_id,exchange_segment,instrument_type,kind,lot_size`.
Use Dhan's current instrument master for IDs and lot sizes; do not guess them.

## Notes
The app requests 1-minute Dhan historical candles and resamples to 5- and 30-minute candles locally. Refresh is REST polling, not a guaranteed tick-by-tick feed. The initial version is signal-only and contains no order-placement logic. Verify all signals and paper trade before live use.
