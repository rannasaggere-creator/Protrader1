"""
Strategy engine: an improved trend-following / breakout model.

This generalises the "1% Club" 220-EMA model from the original HTML prototype into
a fuller trend-template + breakout system (in the spirit of Minervini / O'Neil-style
trend templates that most credible Indian momentum educators teach), adding:

  - Stacked moving-average trend filter (50 > 150 > 200, price above all three)
  - Position-in-range filter (>=30% above 52w low, within 25% of 52w high)
  - Relative strength filter vs Nifty50 (only trade names outperforming the index)
  - Volume-confirmed breakout (not just "new 52w high" — needs participation)
  - ATR-based volatility cap (filters out dangerously choppy names)
  - ATR-based stops + trailing stop (instead of a flat % stop only)

None of this is a guarantee of profit. It is a transparent, rules-based filter — you
should backtest (see backtest.py) over multiple market regimes (incl. 2018, 2020,
2022 drawdowns) before risking real capital, and treat the results as one input
among several, not a certainty.
"""
from __future__ import annotations
import pandas as pd
import numpy as np
from dataclasses import dataclass
from .config import StrategyConfig


def add_indicators(df: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
    out = df.copy()
    out["SMA50"] = out["Close"].rolling(cfg.sma_short).mean()
    out["SMA150"] = out["Close"].rolling(cfg.sma_mid).mean()
    out["SMA200"] = out["Close"].rolling(cfg.sma_long).mean()
    out["EMA220"] = out["Close"].ewm(span=cfg.ema_signal, adjust=False).mean()

    out["52W_High"] = out["Close"].rolling(252, min_periods=60).max()
    out["52W_Low"] = out["Close"].rolling(252, min_periods=60).min()

    out["VolAvg"] = out["Volume"].rolling(cfg.volume_avg_window).mean()

    high_low = out["High"] - out["Low"]
    high_close = (out["High"] - out["Close"].shift()).abs()
    low_close = (out["Low"] - out["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    out["ATR"] = tr.rolling(cfg.atr_window).mean()
    out["ATR_Pct"] = (out["ATR"] / out["Close"]) * 100

    out["Pivot20"] = out["Close"].rolling(cfg.consolidation_lookback).max().shift(1)
    return out


def relative_strength(stock_close: pd.Series, bench_close: pd.Series, lookback: int) -> float:
    """Simple RS score: stock return over lookback minus benchmark return over same window."""
    if len(stock_close) < lookback + 1 or len(bench_close) < lookback + 1:
        return np.nan
    s_ret = stock_close.iloc[-1] / stock_close.iloc[-lookback] - 1
    b_ret = bench_close.iloc[-1] / bench_close.iloc[-lookback] - 1
    return float((s_ret - b_ret) * 100)


@dataclass
class FilterResult:
    f_trend: bool
    f_stacked_ma: bool
    f_range_position: bool
    f_volume_breakout: bool
    f_volatility_ok: bool
    f_relative_strength: bool
    rs_score: float
    all_pass: bool
    signal: str          # BUY / WATCH / HOLD / PASS
    entry: float | None
    stop: float | None
    reason: str


def evaluate(df: pd.DataFrame, cfg: StrategyConfig, rs_score: float, rs_percentile: float) -> FilterResult:
    if len(df) < cfg.sma_long + 5:
        return FilterResult(False, False, False, False, False, False, np.nan, False, "PASS", None, None, "Insufficient history")

    last = df.iloc[-1]
    price = last["Close"]

    f_trend = bool(price > last["SMA150"] and price > last["SMA200"] and price > last["EMA220"])
    f_stacked = bool(last["SMA50"] > last["SMA150"] > last["SMA200"])

    pct_above_low = (price / last["52W_Low"] - 1) * 100 if pd.notna(last["52W_Low"]) else np.nan
    pct_below_high = (1 - price / last["52W_High"]) * 100 if pd.notna(last["52W_High"]) else np.nan
    f_range = bool(pct_above_low >= cfg.pct_above_52w_low_min and pct_below_high <= cfg.pct_below_52w_high_max)

    breakout_today = bool(price > last["Pivot20"]) if pd.notna(last["Pivot20"]) else False
    vol_confirm = bool(last["Volume"] >= cfg.volume_breakout_multiple * last["VolAvg"]) if pd.notna(last["VolAvg"]) else False
    f_volume_breakout = breakout_today and vol_confirm

    f_volatility_ok = bool(last["ATR_Pct"] <= cfg.atr_max_pct_of_price) if pd.notna(last["ATR_Pct"]) else False

    f_rs = bool(rs_percentile >= cfg.rs_min_percentile) if pd.notna(rs_percentile) else False

    all_pass = f_trend and f_stacked and f_range and f_volatility_ok and f_rs

    entry = stop = None
    signal = "PASS"
    reason = ""
    if all_pass and f_volume_breakout:
        signal = "BUY"
        entry = float(price)
        atr_stop = price - cfg.atr_stop_multiple * last["ATR"]
        hard_stop = price * (1 - cfg.hard_stop_pct / 100)
        stop = float(max(atr_stop, hard_stop))  # tighter of the two
        reason = "All trend/RS/volatility filters passed with volume-confirmed breakout."
    elif all_pass:
        signal = "WATCH"
        reason = "Trend & RS filters passed; waiting for volume-confirmed breakout above pivot."
    elif f_trend and f_stacked:
        signal = "HOLD"
        reason = "In uptrend but fails range-position, RS, or volatility filter."
    else:
        signal = "PASS"
        reason = "Fails core trend template."

    return FilterResult(f_trend, f_stacked, f_range, f_volume_breakout, f_volatility_ok,
                         f_rs, rs_score, all_pass, signal, entry, stop, reason)


def update_trailing_stop(entry_price: float, current_price: float, current_atr: float,
                          current_stop: float, cfg: StrategyConfig) -> float:
    """Ratchets the stop up as price moves favourably; never lowers it."""
    gain_pct = (current_price / entry_price - 1) * 100
    candidate = current_stop
    if gain_pct >= cfg.profit_lock_trigger_pct:
        candidate = max(candidate, current_price - cfg.trailing_atr_multiple * current_atr,
                         entry_price * 1.02)  # lock at least a small profit
    elif gain_pct > 0:
        candidate = max(candidate, current_price - cfg.atr_stop_multiple * current_atr)
    return float(candidate)
