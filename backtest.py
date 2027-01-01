from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import pandas as pd

from dhan_client import connect, fetch_minutes


def add_session_vwap(minute: pd.DataFrame) -> pd.Series:
    x = minute.copy()
    typical = (x["high"] + x["low"] + x["close"]) / 3.0
    session = x.index.date
    pv = typical * x["volume"]
    return pv.groupby(session).cumsum() / x["volume"].groupby(session).cumsum().replace(0, pd.NA)


def resample_with_vwap(minute: pd.DataFrame):
    x = minute.copy().sort_index()
    x = x[~x.index.duplicated(keep="last")]
    x["vwap_1m"] = add_session_vwap(x)
    agg = {"open":"first", "high":"max", "low":"min", "close":"last", "volume":"sum", "vwap_1m":"last"}
    five = x.resample("5min", origin="start_day", offset="15min", label="left", closed="left").agg(agg).dropna()
    thirty_agg = {"open":"first", "high":"max", "low":"min", "close":"last", "volume":"sum", "vwap_open":"first", "vwap_close":"last"}
    x["vwap_open"] = x["vwap_1m"]
    x["vwap_close"] = x["vwap_1m"]
    thirty = x.resample("30min", origin="start_day", offset="15min", label="left", closed="left").agg(thirty_agg).dropna()
    thirty["ema9"] = thirty["close"].ewm(span=9, adjust=False, min_periods=9).mean()
    return five, thirty


def pivot_stop(five: pd.DataFrame, side: str, upto: int, lookback: int = 40):
    x = five.iloc[max(0, upto - lookback):upto].reset_index(drop=True)
    vals = []
    for i in range(2, len(x)-2):
        if side == "BUY":
            v = float(x.loc[i, "low"])
            ok = v < x.loc[i-1, "low"] and v < x.loc[i-2, "low"] and v <= x.loc[i+1, "low"] and v <= x.loc[i+2, "low"]
        else:
            v = float(x.loc[i, "high"])
            ok = v > x.loc[i-1, "high"] and v > x.loc[i-2, "high"] and v >= x.loc[i+1, "high"] and v >= x.loc[i+2, "high"]
        if ok:
            vals.append(v)
    return vals[-1] if vals else None


def backtest_symbol(symbol: str, kind: str, minute: pd.DataFrame, volume_multiple=1.5, vol_lookback=20, rr=2.0, stock_risk=1000.0, lot_size=1):
    five, thirty = resample_with_vwap(minute)
    trades = []
    # Only use fully closed 30m bars; each range is eligible after its close and before the next 30m close.
    for j in range(9, len(thirty)):
        ref = thirty.iloc[j]
        ref_start = thirty.index[j]
        ref_end = ref_start + pd.Timedelta(minutes=30)
        ema = float(ref["ema9"])
        vw_open = float(ref["vwap_open"])\n        vw_close = float(ref["vwap_close"])
        if pd.isna(ema) or pd.isna(vw):
            continue
        long_filter = float(ref["open"]) > ema and float(ref["close"]) > ema and float(ref["open"]) > vw_open and float(ref["close"]) > vw_close
        short_filter = float(ref["open"]) < ema and float(ref["close"]) < ema and float(ref["open"]) < vw_open and float(ref["close"]) < vw_close
        if not (long_filter or short_filter):
            continue
        next_end = thirty.index[j+1] + pd.Timedelta(minutes=30) if j+1 < len(thirty) else pd.Timestamp.max.tz_localize("UTC")
        candidates = five[(five.index >= ref_end) & (five.index + pd.Timedelta(minutes=5) <= next_end)]
        for ts, bar in candidates.iterrows():
            pos = five.index.get_loc(ts)
            if pos < vol_lookback:
                continue
            avg_vol = float(five.iloc[pos-vol_lookback:pos]["volume"].mean())
            ratio = float(bar["volume"] / avg_vol) if avg_vol > 0 else 0.0
            if ratio < volume_multiple:
                continue
            side = None
            if long_filter and float(bar["close"]) > float(ref["high"]):
                side = "BUY"
            elif short_filter and float(bar["close"]) < float(ref["low"]):
                side = "SELL"
            if not side:
                continue
            stop = pivot_stop(five, side, pos)
            entry = float(bar["close"])
            if stop is None or (side == "BUY" and stop >= entry) or (side == "SELL" and stop <= entry):
                continue
            risk_points = entry - stop if side == "BUY" else stop - entry
            qty = max(1, int(lot_size)) if kind.upper() == "INDEX" else int(stock_risk // risk_points)
            if kind.upper() == "STOCK" and qty < 1:
                continue
            target = entry + rr*risk_points if side == "BUY" else entry - rr*risk_points
            # Walk forward over subsequent 5m bars. Conservative: if SL and target touch in same bar, assume SL first.
            future = five.iloc[pos+1:]
            future = future[future.index.date == ts.date()]
            exit_price = None
            exit_time = None
            outcome = "OPEN"
            for ft, fb in future.iterrows():
                if side == "BUY":
                    hit_sl = float(fb["low"]) <= stop
                    hit_tp = float(fb["high"]) >= target
                else:
                    hit_sl = float(fb["high"]) >= stop
                    hit_tp = float(fb["low"]) <= target
                if hit_sl:
                    exit_price, exit_time, outcome = stop, ft, "SL"
                    break
                if hit_tp:
                    exit_price, exit_time, outcome = target, ft, "TARGET"
                    break
            if exit_price is None and len(future):
                exit_price, exit_time, outcome = float(future.iloc[-1]["close"]), future.index[-1], "EOD"
            elif exit_price is None:
                exit_price, exit_time, outcome = entry, ts, "NO_FOLLOWUP_DATA"
            pnl_points = (exit_price-entry) if side == "BUY" else (entry-exit_price)
            trades.append({
                "symbol": symbol, "kind": kind.upper(), "side": side,
                "signal_time": ts, "entry": entry, "stop_loss": stop, "target": target,
                "quantity": qty, "risk_rupees_est": risk_points*qty,
                "volume_ratio": ratio, "exit_time": exit_time, "exit_price": exit_price,
                "exit_reason": outcome, "pnl_points": pnl_points,
                "pnl_rupees_est": pnl_points*qty,
                "range_high": float(ref["high"]), "range_low": float(ref["low"]),
            })
            # One trade per 30m reference candle.
            break
    return trades


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--watchlist", default="watchlist.csv")
    ap.add_argument("--out", default="backtest_results.csv")
    ap.add_argument("--volume-multiple", type=float, default=1.5)
    ap.add_argument("--rr", type=float, default=2.0)
    ap.add_argument("--stock-risk", type=float, default=1000.0)
    args = ap.parse_args()
    watch = pd.read_csv(args.watchlist)
    dhan = connect()
    all_trades = []
    errors = []
    for row in watch.to_dict("records"):
        try:
            data = fetch_minutes(dhan, row, lookback_days=40)
            data = data[(data.index >= pd.Timestamp("2026-12-01", tz="Asia/Kolkata")) & (data.index < pd.Timestamp("2027-01-01", tz="Asia/Kolkata"))]
            trades = backtest_symbol(str(row["symbol"]), str(row["kind"]), data,
                volume_multiple=args.volume_multiple, rr=args.rr,
                stock_risk=args.stock_risk, lot_size=int(row.get("lot_size", 1)))
            all_trades.extend(trades)
            print(f"{row['symbol']}: {len(trades)} trades")
        except Exception as exc:
            errors.append(f"{row['symbol']}: {exc}")
            print(errors[-1])
    result = pd.DataFrame(all_trades)
    result.to_csv(args.out, index=False)
    print("\nBACKTEST SUMMARY")
    if result.empty:
        print("No trades returned. Check date availability, watchlist IDs, API permissions and strategy filters.")
    else:
        wins = int((result["pnl_rupees_est"] > 0).sum())
        losses = int((result["pnl_rupees_est"] < 0).sum())
        gross_profit = float(result.loc[result.pnl_rupees_est > 0, "pnl_rupees_est"].sum())
        gross_loss = abs(float(result.loc[result.pnl_rupees_est < 0, "pnl_rupees_est"].sum()))
        print(f"Trades: {len(result)} | Wins: {wins} | Losses: {losses}")
        print(f"Win rate: {wins/len(result)*100:.1f}%")
        print(f"Net estimated P&L: ₹{result.pnl_rupees_est.sum():,.2f}")
        print(f"Profit factor: {gross_profit/gross_loss:.2f}" if gross_loss else "Profit factor: n/a")
        print(f"Max trade risk estimate: ₹{result.risk_rupees_est.max():,.2f}")
        print(f"Results saved to {args.out}")
    if errors:
        Path("backtest_errors.txt").write_text("\n".join(errors), encoding="utf-8")


if __name__ == "__main__":
    main()
