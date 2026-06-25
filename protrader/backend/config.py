"""
ProTrader Engine — Configuration
Edit these values, or override via environment variables / .env file.
"""
import os
from dataclasses import dataclass, field
from typing import List

@dataclass
class StrategyConfig:
    # --- Trend template filters (Minervini-style, improved vs basic 220EMA model) ---
    sma_short: int = 50
    sma_mid: int = 150
    sma_long: int = 200
    ema_signal: int = 220

    pct_above_52w_low_min: float = 30.0     # price must be >= 30% above 52w low
    pct_below_52w_high_max: float = 25.0    # price must be within 25% of 52w high

    rs_lookback_days: int = 126             # ~6 months relative strength vs benchmark
    rs_min_percentile: float = 70.0         # stock must rank in top 30% RS vs universe

    volume_avg_window: int = 50
    volume_breakout_multiple: float = 1.5   # breakout day volume >= 1.5x 50d avg

    atr_window: int = 14
    atr_max_pct_of_price: float = 6.0       # reject names with ATR% above this (too volatile)

    consolidation_lookback: int = 20        # days used to define the breakout pivot

    # --- Risk management ---
    risk_per_trade_pct: float = 1.0         # % of capital risked per trade
    atr_stop_multiple: float = 2.5          # initial stop = entry - 2.5*ATR
    hard_stop_pct: float = 8.0              # never risk more than 8% on a single trade
    trailing_atr_multiple: float = 3.0      # trail stop by 3x ATR once in profit
    profit_lock_trigger_pct: float = 15.0   # once +15%, tighten trailing stop
    max_position_weight_pct: float = 10.0   # single position cap (% of equity)
    max_sector_weight_pct: float = 25.0     # sector concentration cap
    max_open_positions: int = 12
    time_stop_days: int = 90                # exit if no progress after N days

    # --- Costs (apply in backtest + paper engine) ---
    brokerage_pct_per_side: float = 0.03    # Zerodha discount brokerage approx (or flat, adjust)
    stt_pct_sell: float = 0.025
    slippage_pct: float = 0.05

    benchmark_symbol: str = "^NSEI"         # Nifty 50 index, used for RS calc


@dataclass
class AppConfig:
    capital: float = 500000.0
    universe_file: str = "universe.csv"     # CSV with column `symbol` (NSE/BSE tickers)
    exchange: str = "NSE"                   # NSE or BSE
    mode: str = "paper"                     # "paper" or "live"
    kite_api_key: str = os.getenv("KITE_API_KEY", "")
    kite_api_secret: str = os.getenv("KITE_API_SECRET", "")
    kite_access_token: str = os.getenv("KITE_ACCESS_TOKEN", "")
    db_path: str = "protrader.db"
    strategy: StrategyConfig = field(default_factory=StrategyConfig)


CONFIG = AppConfig()
