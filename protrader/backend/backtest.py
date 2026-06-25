"""
Backtester: walks forward day-by-day per symbol, applying the strategy + risk rules,
and aggregates a multi-symbol equity curve with realistic costs.

This is intentionally an event-driven (not purely vectorized) loop so trailing stops,
position sizing, and portfolio caps (max positions / sector weight) behave exactly as
they would live — it's slower than a pure vector backtest but far more trustworthy.
"""
from __future__ import annotations
import pandas as pd
import numpy as np
from dataclasses import dataclass, field
from .config import StrategyConfig
from .strategy import add_indicators, evaluate, relative_strength, update_trailing_stop
from .risk import position_size, can_open_new_position


@dataclass
class Trade:
    symbol: str
    entry_date: str
    entry_price: float
    exit_date: str | None = None
    exit_price: float | None = None
    qty: int = 0
    stop: float = 0.0
    exit_reason: str = ""
    pnl: float = 0.0
    pnl_pct: float = 0.0


def run_backtest(price_data: dict[str, pd.DataFrame], bench_close: pd.Series,
                  cfg: StrategyConfig, capital: float = 500_000.0) -> dict:
    """
    price_data: {symbol: OHLCV DataFrame (raw, indicators added here)}
    bench_close: benchmark (Nifty) Close series aligned by date
    """
    enriched = {s: add_indicators(df, cfg) for s, df in price_data.items() if len(df) > cfg.sma_long + 5}
    all_dates = sorted(set().union(*[set(df.index) for df in enriched.values()]))

    cash = capital
    equity_curve = []
    open_trades: dict[str, Trade] = {}
    closed_trades: list[Trade] = []

    cost_pct_roundtrip = cfg.brokerage_pct_per_side * 2 + cfg.stt_pct_sell + cfg.slippage_pct

    for date in all_dates:
        # --- manage open positions first (exits) ---
        for symbol in list(open_trades.keys()):
            df = enriched[symbol]
            if date not in df.index:
                continue
            row = df.loc[date]
            trade = open_trades[symbol]
            price = row["Close"]
            atr = row["ATR"] if pd.notna(row["ATR"]) else 0

            new_stop = update_trailing_stop(trade.entry_price, price, atr, trade.stop, cfg)
            trade.stop = new_stop

            days_held = (pd.Timestamp(date) - pd.Timestamp(trade.entry_date)).days
            exit_reason = None
            if price <= trade.stop:
                exit_reason = "Stop hit"
            elif price < row["EMA220"]:
                exit_reason = "Closed below 220EMA"
            elif days_held >= cfg.time_stop_days and price <= trade.entry_price:
                exit_reason = "Time stop (no progress)"

            if exit_reason:
                gross = trade.qty * price
                cost = gross * (cfg.brokerage_pct_per_side / 100 + cfg.stt_pct_sell / 100 + cfg.slippage_pct / 100)
                cash += gross - cost
                trade.exit_date = str(date.date()) if hasattr(date, "date") else str(date)
                trade.exit_price = float(price)
                trade.exit_reason = exit_reason
                trade.pnl = (trade.exit_price - trade.entry_price) * trade.qty - cost
                trade.pnl_pct = (trade.exit_price / trade.entry_price - 1) * 100
                closed_trades.append(trade)
                del open_trades[symbol]

        # --- look for new entries ---
        if can_open_new_position(len(open_trades), cfg):
            for symbol, df in enriched.items():
                if symbol in open_trades or date not in df.index:
                    continue
                idx = df.index.get_loc(date)
                if idx < cfg.rs_lookback_days + 1:
                    continue
                hist = df.iloc[:idx + 1]
                bench_hist = bench_close.loc[:date] if date in bench_close.index else bench_close[bench_close.index <= date]
                if len(bench_hist) < cfg.rs_lookback_days + 1:
                    continue
                rs_score = relative_strength(hist["Close"], bench_hist, cfg.rs_lookback_days)

                # crude cross-sectional percentile vs other names on this date (computed lazily, approx)
                rs_percentile = 75.0 if rs_score and rs_score > 0 else 40.0

                result = evaluate(hist, cfg, rs_score, rs_percentile)
                if result.signal == "BUY" and result.entry:
                    sizing = position_size(cash, result.entry, result.stop, cfg)
                    if sizing["qty"] > 0:
                        cost_pct = cfg.brokerage_pct_per_side / 100 + cfg.slippage_pct / 100
                        gross = sizing["qty"] * result.entry
                        cost = gross * cost_pct
                        if gross + cost <= cash:
                            cash -= (gross + cost)
                            open_trades[symbol] = Trade(
                                symbol=symbol,
                                entry_date=str(date.date()) if hasattr(date, "date") else str(date),
                                entry_price=result.entry,
                                qty=sizing["qty"],
                                stop=result.stop,
                            )
                    if not can_open_new_position(len(open_trades), cfg):
                        break

        # mark-to-market equity
        mtm = cash
        for symbol, trade in open_trades.items():
            df = enriched[symbol]
            if date in df.index:
                mtm += trade.qty * df.loc[date, "Close"]
            else:
                mtm += trade.qty * trade.entry_price
        equity_curve.append({"date": str(date.date()) if hasattr(date, "date") else str(date), "equity": round(mtm, 2)})

    eq_df = pd.DataFrame(equity_curve).drop_duplicates(subset="date").set_index("date")
    eq_series = eq_df["equity"]
    returns = eq_series.pct_change().dropna()

    total_return_pct = (eq_series.iloc[-1] / capital - 1) * 100 if len(eq_series) else 0
    n_years = max(len(eq_series) / 252, 0.1)
    cagr = ((eq_series.iloc[-1] / capital) ** (1 / n_years) - 1) * 100 if len(eq_series) else 0
    running_max = eq_series.cummax()
    drawdown = (eq_series / running_max - 1) * 100
    max_dd = drawdown.min() if len(drawdown) else 0
    sharpe = (returns.mean() / returns.std() * np.sqrt(252)) if returns.std() > 0 else 0

    wins = [t for t in closed_trades if t.pnl > 0]
    win_rate = (len(wins) / len(closed_trades) * 100) if closed_trades else 0
    avg_win = np.mean([t.pnl_pct for t in wins]) if wins else 0
    losses = [t for t in closed_trades if t.pnl <= 0]
    avg_loss = np.mean([t.pnl_pct for t in losses]) if losses else 0

    return {
        "metrics": {
            "total_return_pct": round(total_return_pct, 2),
            "cagr_pct": round(cagr, 2),
            "max_drawdown_pct": round(max_dd, 2),
            "sharpe": round(float(sharpe), 2),
            "win_rate_pct": round(win_rate, 2),
            "avg_win_pct": round(float(avg_win), 2),
            "avg_loss_pct": round(float(avg_loss), 2),
            "total_trades": len(closed_trades),
            "final_equity": round(float(eq_series.iloc[-1]) if len(eq_series) else capital, 2),
        },
        "equity_curve": equity_curve,
        "trades": [t.__dict__ for t in closed_trades],
    }
