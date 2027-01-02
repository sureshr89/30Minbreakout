# NIFTY Signal Pro

A Streamlit dashboard for NIFTY market monitoring, options-chain analysis and strategy research using Dhan market data.

**Scope:** informational market analysis only. The app does not place, modify or exit broker orders. All option quotes and payoff figures are indicative; verify execution prices, lot sizes, costs and risk independently.

## Dashboard

- Market overview for NIFTY, BANK NIFTY, SENSEX, FIN NIFTY, NIFTY MIDCAP 150 and India VIX.
- Five-index alignment and India VIX market-condition summary.
- NIFTY spot and futures context, VWAP/EMA and volume confirmation.
- NIFTY CE/PE option-chain, OI and volatility context.
- Candidate options strategies with indicative legs, liquidity checks and payoff/risk estimates.
- Standalone live 3-minute NIFTY futures Volume Delta estimate. It is display-only and does not feed market direction, strategy selection, entry confirmation or trading signals.

## Data interpretation and limitations

- Dhan market data is the source for quotes, candles and option-chain snapshots. Availability depends on Dhan service status, instrument master data and account entitlements.
- The Volume Delta card estimates buyer/seller pressure from Dhan WebSocket Full packets. It is not an exchange-confirmed aggressor-side feed. Unmatched cumulative-volume increments remain unclassified.
- Volume Delta is held in process memory only. It is not written to disk or retained across app restarts.
- Strategy prices and payoff figures are indicative per underlying unit before applicable charges and lot multipliers. The dashboard does not guarantee profitability.
- The app suppresses live signals outside the regular market session and applies its configured time and data-freshness gates.
- No broker orders are placed.

## Setup

1. Use Python 3.10 or later.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Add your Dhan credentials to Streamlit Secrets:

   ```toml
   DHAN_CLIENT_ID = "your_client_id"
   DHAN_ACCESS_TOKEN = "your_access_token"
   ```

   For local development, save this as `.streamlit/secrets.toml`. On Streamlit Community Cloud, add the same keys in the app's **Settings → Secrets** page. Never commit real credentials or paste access tokens into chat.

4. Start the app:

   ```bash
   streamlit run app.py
   ```

## Tests

Run the local unit tests with:

```bash
python -m unittest discover -s tests -v
```

## Project structure

- `app.py` — Streamlit page layout, refresh flow and strategy presentation.
- `dhan_client.py` — Dhan client connection and minute-candle retrieval.
- `market_cards.py` — index instrument resolution and market overview data.
- `options_dashboard.py` — NIFTY option-chain analysis and strategy calculations.
- `live_volume_pressure.py` — isolated in-memory live Volume Delta estimator.
- `tests/` — unit tests for the live Volume Delta estimator.

`engine.py` and `backtest.py` are retained as separate research utilities; they are not part of the main Streamlit page's live execution path.
