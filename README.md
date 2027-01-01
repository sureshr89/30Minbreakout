# NIFTY Signal Pro — Dhan intraday dashboard

Streamlit dashboard focused on NIFTY spot, near-month futures and the weekly option chain. It is a market-analysis and reference-level tool only; it does not place orders.

## Current analysis approach
- NIFTY spot completed 5-minute swings are the primary source of BUY ABOVE and SELL BELOW reference levels.
- Spot 15-minute structure is calculated from spot candles and used as directional confirmation.
- Futures 5-minute volume is used as participation context; futures OI is used only when Dhan supplies a genuine intraday OI candle series.
- Spot/futures price alignment is shown separately.
- Option-chain OI concentrations are context only. Dhan previous-session OI is not described as live intraday buildup.
- A trigger requires a fresh crossing on the latest completed 5-minute candle. A stale candle feed suppresses levels. Futures alignment and 15-minute structure are context, not hard vetoes on a valid spot trigger.
- Structural stops wider than 1.0 times the 5-minute ATR are rejected.
- A realistic nearby next 5-minute swing target is shown when available; otherwise a provisional 2R target is used only when it remains within 2 ATR.
- An indicative liquid CE/PE contract shortlist is shown only after a fresh spot trigger. It is filtered by quote validity, spread, volume and OI. It is not an execution instruction, and no fixed premium stop/target is asserted.
- Expiry selection uses the current weekly expiry before expiry day and the next available weekly expiry on expiry day.

## Data and safety notes
- Dhan credentials belong in Streamlit Secrets as `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN`. Never commit secrets or share tokens in chat.
- The app uses Dhan market data; availability and field coverage depend on the account, API entitlement and provider response.
- Candle freshness and completion checks are conservative safeguards, not a guarantee that provider data is correct or real-time.
- The dashboard is not a broker execution system. Verify the live contract quote, liquidity, spread, expiry and risk independently.
- No strategy is guaranteed profitable. Historical backtests and displayed reference levels do not predict future results.

## Run locally
1. Install Python 3.10+.
2. Create and activate a virtual environment.
3. Install dependencies with `pip install -r requirements.txt`.
4. Configure the two Dhan secrets in `.streamlit/secrets.toml` (never commit this file).
5. Run `streamlit run app.py`.

