# Breakout Pro — DhanHQ Stock & Index Backtest / Signal Dashboard

Streamlit dashboard for NSE stocks and cash indices. It is signal-only: it does not place orders and does not use options.

## Strategy rules
- Each completed 30-minute candle supplies the reference high and low.
- BUY filter: that 30-minute candle's open and close are both above its 9-period EMA and session VWAP.
- SELL filter: that 30-minute candle's open and close are both below its 9-period EMA and session VWAP.
- Additional BUY filter: the 30-minute candle close must also be above both the previous trading day close and the current day open.
- Additional SELL filter: the 30-minute candle close must also be below both the previous trading day close and the current day open.
- Entry: a later completed 5-minute candle must close beyond the reference 30-minute high (BUY) or low (SELL).
- Volume: breakout 5-minute candle volume must be at least 1.5x the average of the previous 20 completed 5-minute candles.
- Stop: latest confirmed 5-minute swing low for BUY or swing high for SELL. Swing pivots require two later completed 5-minute candles for confirmation.
- Target: 2R.
- Stocks: quantity is sized so planned price risk is at most ₹2,000 (before fees/slippage).
- Indices: results are shown in index points using one index unit; no option contracts are involved.

## Backtest
- The Backtest tab defaults to 1–31 December 2026 and can be adjusted.
- It downloads minute candles from Dhan, with 20 calendar days of warm-up history for indicators and swing/volume calculations.
- Entry is at the 5-minute close. If stop and target are both touched in the same 5-minute candle, the simulator assumes stop-loss first.
- Open trades are closed at that session's last available 5-minute close.
- Stock results are estimated in rupees using risk-sized quantity; index results are in points, not rupees.
- The user-entered per-trade cost is deducted from stock results. Index results remain points and do not deduct rupee costs.
- Historical results are simulations, not a guarantee of future performance. Confirm fills, costs, slippage and data quality before relying on them.

## Run on Windows
1. Install Python 3.10+.
2. Download this repository as ZIP and extract it.
3. Open Command Prompt in that folder.
4. Run:
   ```bash
   py -m venv .venv
   .venv\\Scripts\\activate
   pip install -r requirements.txt
   ```
5. Create `.streamlit/secrets.toml` locally with `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`. Never upload credentials to GitHub or chat.
6. Run `streamlit run app.py`.

## Watchlist CSV
Upload a CSV with columns: `symbol,security_id,exchange_segment,instrument_type,kind,lot_size`.
- Set `kind` to `STOCK` or `INDEX`.
- Use exact security IDs and exchange/instrument fields from Dhan's current instrument master. Do not guess them.
- Options are not included.

## Data notes
The app requests 1-minute Dhan intraday candles and resamples locally. Dhan documentation describes historical intraday access for active instruments and limits a single request to 90 days; availability can vary by endpoint/version/account, so the app reports per-symbol API errors rather than assuming data was returned. The app has not yet been run with your Dhan credentials or validated against your actual watchlist.
