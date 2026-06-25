"""
Broker layer.

PaperBroker: simulates fills at current market price, tracks an in-memory (SQLite-
backed) book. This is the default — nothing touches your real account.

KiteBroker: thin wrapper around kiteconnect's KiteConnect client for live order
placement. Only used when mode == "live" AND the user has completed the Kite login
flow (see /auth/kite endpoints in main.py) and explicitly flips the live toggle.

SAFETY: KiteBroker.place_order always requires `confirm=True` to be passed explicitly
from the frontend's confirmation modal — there is no silent path from a generated
BUY/SELL signal to a real order.
"""
from __future__ import annotations
import sqlite3
import time
from dataclasses import dataclass, asdict
from typing import Optional

try:
    from kiteconnect import KiteConnect
except ImportError:
    KiteConnect = None  # library optional until pip install kiteconnect


@dataclass
class OrderResult:
    success: bool
    order_id: Optional[str]
    message: str
    mode: str


class PaperBroker:
    def __init__(self, db_path: str, starting_capital: float):
        self.db_path = db_path
        self._init_db(starting_capital)

    def _conn(self):
        return sqlite3.connect(self.db_path)

    def _init_db(self, starting_capital: float):
        conn = self._conn()
        conn.execute("""CREATE TABLE IF NOT EXISTS positions (
            symbol TEXT PRIMARY KEY, qty INTEGER, entry_price REAL, stop REAL, entry_date TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, side TEXT, qty INTEGER,
            price REAL, ts TEXT
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS account (
            key TEXT PRIMARY KEY, value REAL
        )""")
        cur = conn.execute("SELECT value FROM account WHERE key='cash'")
        if cur.fetchone() is None:
            conn.execute("INSERT INTO account (key, value) VALUES ('cash', ?)", (starting_capital,))
        conn.commit()
        conn.close()

    def get_cash(self) -> float:
        conn = self._conn()
        row = conn.execute("SELECT value FROM account WHERE key='cash'").fetchone()
        conn.close()
        return row[0] if row else 0.0

    def place_order(self, symbol: str, side: str, qty: int, price: float, stop: float = 0.0) -> OrderResult:
        conn = self._conn()
        cash = self.get_cash()
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        if side.upper() == "BUY":
            cost = qty * price
            if cost > cash:
                conn.close()
                return OrderResult(False, None, "Insufficient paper cash", "paper")
            conn.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?,?,?)",
                         (symbol, qty, price, stop, ts))
            conn.execute("UPDATE account SET value = value - ? WHERE key='cash'", (cost,))
        else:
            conn.execute("DELETE FROM positions WHERE symbol=?", (symbol,))
            conn.execute("UPDATE account SET value = value + ? WHERE key='cash'", (qty * price,))
        conn.execute("INSERT INTO trades (symbol, side, qty, price, ts) VALUES (?,?,?,?,?)",
                     (symbol, side.upper(), qty, price, ts))
        conn.commit()
        conn.close()
        return OrderResult(True, f"PAPER-{int(time.time())}", f"Paper {side} filled @ {price}", "paper")

    def get_positions(self) -> list[dict]:
        conn = self._conn()
        rows = conn.execute("SELECT symbol, qty, entry_price, stop, entry_date FROM positions").fetchall()
        conn.close()
        return [dict(symbol=r[0], qty=r[1], entry_price=r[2], stop=r[3], entry_date=r[4]) for r in rows]


class KiteBroker:
    """Live broker via Zerodha Kite Connect. Requires `pip install kiteconnect`."""

    def __init__(self, api_key: str, access_token: str):
        if KiteConnect is None:
            raise RuntimeError("kiteconnect not installed. Run: pip install kiteconnect")
        self.kite = KiteConnect(api_key=api_key)
        self.kite.set_access_token(access_token)

    @staticmethod
    def login_url(api_key: str) -> str:
        if KiteConnect is None:
            raise RuntimeError("kiteconnect not installed. Run: pip install kiteconnect")
        return KiteConnect(api_key=api_key).login_url()

    @staticmethod
    def generate_session(api_key: str, api_secret: str, request_token: str) -> dict:
        kite = KiteConnect(api_key=api_key)
        return kite.generate_session(request_token, api_secret=api_secret)

    def place_order(self, symbol: str, side: str, qty: int, exchange: str = "NSE",
                     order_type: str = "MARKET", confirm: bool = False) -> OrderResult:
        if not confirm:
            return OrderResult(False, None, "Live order blocked: confirmation flag not set", "live")
        try:
            order_id = self.kite.place_order(
                variety=self.kite.VARIETY_REGULAR,
                exchange=exchange,
                tradingsymbol=symbol,
                transaction_type=side.upper(),
                quantity=qty,
                order_type=order_type,
                product=self.kite.PRODUCT_CNC,
            )
            return OrderResult(True, str(order_id), "Live order placed", "live")
        except Exception as e:
            return OrderResult(False, None, f"Kite error: {e}", "live")

    def get_positions(self) -> list[dict]:
        try:
            return self.kite.positions().get("net", [])
        except Exception:
            return []

    def get_holdings(self) -> list[dict]:
        try:
            return self.kite.holdings()
        except Exception:
            return []

    def margins(self) -> dict:
        try:
            return self.kite.margins()
        except Exception:
            return {}
