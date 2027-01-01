import pandas as pd
from engine import resample_candles, last_swing, _indicators, previous_day_and_today_open

def run_backtest(symbol, kind, minute_df, start_date, end_date, risk_cap=2000,
                 volume_multiple=1.5, costs_per_trade=0.0, lot_size=1, nifty_df=None):
    """One valid trade maximum per instrument per day; no trade means no SL/target. Stop wins same-bar collisions."""
    five, thirty = resample_candles(minute_df)
    thirty = _indicators(thirty)
    start = pd.Timestamp(start_date)
    end = pd.Timestamp(end_date) + pd.Timedelta(days=1)
    if five.index.tz is not None:
        start = start.tz_localize("Asia/Kolkata") if start.tzinfo is None else start.tz_convert("Asia/Kolkata")
        end = end.tz_localize("Asia/Kolkata") if end.tzinfo is None else end.tz_convert("Asia/Kolkata")
    if five.empty:
        return pd.DataFrame()
    trades = []
    traded_days = set()  # Maximum one valid entry per instrument per trading day.
    nifty_thirty = None
    if nifty_df is not None and not nifty_df.empty:
        _, nifty_thirty = resample_candles(nifty_df)
        nifty_thirty = _indicators(nifty_thirty)
    first_setup_by_day = {}
    for day in sorted(set(five.index.date)):
        pclose, dopen = previous_day_and_today_open(minute_df, day)
        day_refs = thirty[(thirty.index.date == day) & (thirty.index + pd.Timedelta(minutes=30) <= five.index[-1])]
        for ref_time, candidate in day_refs.iterrows():
            if pclose is None or dopen is None:
                continue
            buy_ok = (candidate["open"] > candidate["ema9"] and candidate["close"] > candidate["ema9"] and candidate["open"] > candidate["vwap_open"] and candidate["close"] > candidate["vwap_close"] and candidate["close"] > pclose and candidate["close"] > dopen)
            sell_ok = (candidate["open"] < candidate["ema9"] and candidate["close"] < candidate["ema9"] and candidate["open"] < candidate["vwap_open"] and candidate["close"] < candidate["vwap_close"] and candidate["close"] < pclose and candidate["close"] < dopen)
            if buy_ok or sell_ok:
                first_setup_by_day[day] = (ref_time, candidate, "BUY" if buy_ok else "SELL")
                break
    i = 21
    while i < len(five):
        bar_time = five.index[i]
        trade_day = bar_time.date()
        if trade_day in traded_days:
            i += 1
            continue
        if bar_time < start:
            i += 1
            continue
        if bar_time >= end:
            break
        bar_end = bar_time + pd.Timedelta(minutes=5)
        setup = first_setup_by_day.get(trade_day)
        if setup is None:
            i += 1
            continue
        ref_time, ref, setup_side = setup
        if ref_time + pd.Timedelta(minutes=30) > bar_time:
            i += 1
            continue
        bar = five.iloc[i]
        prev_close = float(five.iloc[i-1]["close"])
        close = float(bar["close"])
        avg_vol = float(five.iloc[i-20:i]["volume"].mean())
        vol_ratio = float(bar["volume"] / avg_vol) if avg_vol > 0 else 0.0
        prev_day_close, today_open = previous_day_and_today_open(minute_df, trade_day)
        # Stock/index entries must agree with the latest completed NIFTY 30-minute direction candle.
        benchmark_ok_buy = benchmark_ok_sell = True
        if str(symbol).upper() != "NIFTY":
            benchmark_ok_buy = benchmark_ok_sell = False
            if nifty_thirty is not None:
                nrefs = nifty_thirty[(nifty_thirty.index.date == trade_day) &
                                     (nifty_thirty.index + pd.Timedelta(minutes=30) <= bar_time)]
                nprev, nopen = previous_day_and_today_open(nifty_df, trade_day)
                if len(nrefs) and nprev is not None and nopen is not None:
                    nref = nrefs.iloc[-1]
                    benchmark_ok_buy = float(nref["close"]) > nprev and float(nref["close"]) > nopen
                    benchmark_ok_sell = float(nref["close"]) < nprev and float(nref["close"]) < nopen
        if prev_day_close is None or today_open is None:
            i += 1
            continue
        long_filter = setup_side == "BUY"
        short_filter = setup_side == "SELL"
        side = None
        if vol_ratio >= volume_multiple and long_filter and benchmark_ok_buy and close > ref["high"] and prev_close <= ref["high"]:
            side = "BUY"
        elif vol_ratio >= volume_multiple and short_filter and benchmark_ok_sell and close < ref["low"] and prev_close >= ref["low"]:
            side = "SELL"
        if side is None:
            i += 1
            continue
        sl = last_swing(five.iloc[max(0, i-39):i+1], side)
        if sl is None:
            i += 1
            continue
        risk_points = close - sl if side == "BUY" else sl - close
        if risk_points <= 0:
            i += 1
            continue
        qty = 1 if str(kind).upper() == "INDEX" else int(risk_cap // risk_points)
        if qty < 1:
            i += 1
            continue
        # A valid entry exists only after breakout, volume, filter, swing SL and sizing all pass.
        # Lock this instrument for the rest of the trading day; no second entry is allowed.
        traded_days.add(trade_day)
        target = close + 2*risk_points if side == "BUY" else close - 2*risk_points
        exit_price, exit_time, exit_reason = None, None, None
        j = i + 1
        while j < len(five) and five.index[j].date() == bar_time.date():
            future = five.iloc[j]
            hit_sl = float(future["low"]) <= sl if side == "BUY" else float(future["high"]) >= sl
            hit_target = float(future["high"]) >= target if side == "BUY" else float(future["low"]) <= target
            if hit_sl:
                exit_price, exit_time, exit_reason = sl, five.index[j] + pd.Timedelta(minutes=5), "SL"
                break
            if hit_target:
                exit_price, exit_time, exit_reason = target, five.index[j] + pd.Timedelta(minutes=5), "TARGET"
                break
            j += 1
        if exit_price is None:
            last_pos = j-1 if j > i+1 else i
            exit_price = float(five.iloc[last_pos]["close"])
            exit_time = five.index[last_pos] + pd.Timedelta(minutes=5)
            exit_reason = "EOD" if j < len(five) else "DATA_END"
        points = (exit_price-close) if side == "BUY" else (close-exit_price)
        gross = points * qty
        is_index = str(kind).upper() == "INDEX"
        applied_costs = 0.0 if is_index else float(costs_per_trade)
        net = points if is_index else gross - applied_costs
        trades.append({"symbol":symbol,"kind":str(kind).upper(),"side":side,
            "entry_time":bar_end,"entry":close,"stop_loss":sl,"target":target,
            "exit_time":exit_time,"exit":exit_price,"exit_reason":exit_reason,
            "quantity":qty,"risk_points":risk_points,"volume_ratio":vol_ratio,
            "pnl_points":points,"gross_pnl":gross,"costs":applied_costs,
            "net_pnl":net,"pnl_unit":"points" if is_index else "INR","r_multiple":points/risk_points})
        i = max(i+1, j+1)
    return pd.DataFrame(trades)
