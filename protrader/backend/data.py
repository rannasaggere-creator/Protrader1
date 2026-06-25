"""
Data layer.

- get_history(): pulls daily OHLCV. Uses yfinance by default (free, no auth) so
  backtesting and scanning work even before you've connected Kite.
- get_quote(): live price via Kite Connect if connected, else last close from yfinance.

Swap `HistoryProvider` for Kite's historical_data() once you have API access with
historical data permissions enabled on your Kite Connect app, if you want exchange-
accurate BSE/NSE data instead of Yahoo's.
"""
from __future__ import annotations
import pandas as pd
import yfinance as yf
from functools import lru_cache
from datetime import datetime, timedelta

YF_SUFFIX = {"NSE": ".NS", "BSE": ".BO"}


def to_yf_symbol(symbol: str, exchange: str = "NSE") -> str:
    if symbol.startswith("^") or "." in symbol:
        return symbol
    return symbol + YF_SUFFIX.get(exchange, ".NS")


def get_history(symbol: str, exchange: str = "NSE", period_days: int = 500) -> pd.DataFrame:
    """Returns a DataFrame indexed by date with columns: Open, High, Low, Close, Volume."""
    yf_symbol = to_yf_symbol(symbol, exchange)
    start = (datetime.now() - timedelta(days=int(period_days * 1.6))).strftime("%Y-%m-%d")
    df = yf.download(yf_symbol, start=start, progress=False, auto_adjust=True)
    if df.empty:
        return df
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.title)
    df = df.dropna(subset=["Close"])
    return df.tail(period_days)


def get_quote_yf(symbol: str, exchange: str = "NSE") -> float | None:
    df = get_history(symbol, exchange, period_days=5)
    if df.empty:
        return None
    return float(df["Close"].iloc[-1])


def load_universe(path: str) -> list[str]:
    try:
        df = pd.read_csv(path)
        return df["symbol"].dropna().astype(str).str.upper().tolist()
    except FileNotFoundError:
        # sensible default starter universe (large/mid-cap NSE names) if no file supplied
        return [
            "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "LT", "BHARTIARTL",
            "ITC", "KOTAKBANK", "AXISBANK", "SBIN", "BAJFINANCE", "MARUTI", "TITAN",
            "SUNPHARMA", "ULTRACEMCO", "ASIANPAINT", "NESTLEIND", "WIPRO", "ADANIENT",
            "HCLTECH", "DIVISLAB", "TATAMOTORS", "TATASTEEL", "POWERGRID", "NTPC",
            "M&M", "BAJAJFINSV", "HINDUNILVR", "GRASIM", "DRREDDY", "EICHERMOT",
            "CIPLA", "TECHM", "BPCL", "ONGC", "JSWSTEEL", "COALINDIA", "HDFCLIFE",
            "SBILIFE", "INDUSINDBK", "APOLLOHOSP", "TRENT", "DMART", "PIDILITIND",
            "HAVELLS", "SIEMENS", "DLF", "GODREJCP", "MUTHOOTFIN",
        ]
