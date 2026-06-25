"""
ProTrader backend — FastAPI app.

Run:
    pip install -r requirements.txt
    uvicorn backend.main:app --reload --port 8000

Frontend (frontend/index.html) talks to this on http://localhost:8000
"""
from __future__ import annotations
from fastapi import FastAPI, HTTPException, Depends, Response, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel
from typing import Optional
import pandas as pd
import os

from .config import CONFIG
from .data import get_history, load_universe
from .strategy import add_indicators, evaluate, relative_strength
from .risk import position_size
from .backtest import run_backtest
from .broker import PaperBroker, KiteBroker, OrderResult
from .auth import check_credentials, create_session_token, require_login, COOKIE_NAME, SESSION_MAX_AGE

app = FastAPI(title="ProTrader Engine")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

paper_broker = PaperBroker(CONFIG.db_path, CONFIG.capital)
kite_broker: Optional[KiteBroker] = None
if CONFIG.kite_api_key and CONFIG.kite_access_token:
    try:
        kite_broker = KiteBroker(CONFIG.kite_api_key, CONFIG.kite_access_token)
    except Exception:
        kite_broker = None


@app.get("/health")
def health():
    return {"status": "ok", "mode": CONFIG.mode, "live_connected": kite_broker is not None}


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/auth/login")
def login(req: LoginRequest, response: Response):
    if not check_credentials(req.username, req.password):
        raise HTTPException(401, "Invalid username or password")
    token = create_session_token(req.username)
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_MAX_AGE, httponly=True, samesite="lax")
    return {"logged_in": True}


@app.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"logged_in": False}


@app.get("/auth/check")
def auth_check(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    from .auth import verify_session_token
    return {"logged_in": bool(token and verify_session_token(token))}


@app.get("/scan")
def scan(exchange: str = "NSE", _=Depends(require_login)):
    cfg = CONFIG.strategy
    universe = load_universe(CONFIG.universe_file)
    bench = get_history(cfg.benchmark_symbol, exchange, period_days=400)
    if bench.empty:
        raise HTTPException(500, "Could not fetch benchmark data")
    bench_close = bench["Close"]

    rs_scores = {}
    histories = {}
    for symbol in universe:
        df = get_history(symbol, exchange, period_days=400)
        if df.empty or len(df) < cfg.sma_long + 5:
            continue
        df = add_indicators(df, cfg)
        histories[symbol] = df
        rs_scores[symbol] = relative_strength(df["Close"], bench_close, cfg.rs_lookback_days)

    valid_scores = {s: v for s, v in rs_scores.items() if pd.notna(v)}
    sorted_syms = sorted(valid_scores, key=lambda s: valid_scores[s])
    n = len(sorted_syms)
    percentile = {s: (i / max(n - 1, 1)) * 100 for i, s in enumerate(sorted_syms)}

    results = []
    for symbol, df in histories.items():
        rs_score = rs_scores.get(symbol, float("nan"))
        rs_pct = percentile.get(symbol, 0.0)
        res = evaluate(df, cfg, rs_score, rs_pct)
        last = df.iloc[-1]
        results.append({
            "symbol": symbol,
            "price": round(float(last["Close"]), 2),
            "change_pct": round(float((last["Close"] / df["Close"].iloc[-2] - 1) * 100), 2) if len(df) > 1 else 0,
            "signal": res.signal,
            "entry": res.entry,
            "stop": res.stop,
            "rs_score": round(rs_score, 2) if pd.notna(rs_score) else None,
            "rs_percentile": round(rs_pct, 1),
            "filters": {
                "trend": res.f_trend, "stacked_ma": res.f_stacked_ma,
                "range_position": res.f_range_position, "volume_breakout": res.f_volume_breakout,
                "volatility_ok": res.f_volatility_ok, "relative_strength": res.f_relative_strength,
            },
            "reason": res.reason,
        })
    results.sort(key=lambda r: {"BUY": 0, "WATCH": 1, "HOLD": 2, "PASS": 3}[r["signal"]])
    return {"count": len(results), "results": results}


class BacktestRequest(BaseModel):
    symbols: Optional[list[str]] = None
    exchange: str = "NSE"
    period_days: int = 750
    capital: float = 500000.0


@app.post("/backtest")
def backtest(req: BacktestRequest, _=Depends(require_login)):
    cfg = CONFIG.strategy
    universe = req.symbols or load_universe(CONFIG.universe_file)
    bench = get_history(cfg.benchmark_symbol, req.exchange, period_days=req.period_days)
    if bench.empty:
        raise HTTPException(500, "Could not fetch benchmark data")

    price_data = {}
    for symbol in universe:
        df = get_history(symbol, req.exchange, period_days=req.period_days)
        if not df.empty:
            price_data[symbol] = df
    if not price_data:
        raise HTTPException(400, "No valid symbols with data")

    result = run_backtest(price_data, bench["Close"], cfg, capital=req.capital)
    return result


@app.get("/positions")
def positions(_=Depends(require_login)):
    if CONFIG.mode == "live" and kite_broker:
        return {"mode": "live", "positions": kite_broker.get_positions()}
    return {"mode": "paper", "positions": paper_broker.get_positions(), "cash": paper_broker.get_cash()}


class OrderRequest(BaseModel):
    symbol: str
    side: str          # BUY or SELL
    qty: int
    price: float
    stop: float = 0.0
    confirm: bool = False   # must be explicitly true for LIVE orders


@app.post("/order")
def order(req: OrderRequest, _=Depends(require_login)):
    if CONFIG.mode == "live":
        if not kite_broker:
            raise HTTPException(400, "Kite not connected. Complete /auth/kite/login flow first.")
        result = kite_broker.place_order(req.symbol, req.side, req.qty, confirm=req.confirm)
    else:
        result = paper_broker.place_order(req.symbol, req.side, req.qty, req.price, req.stop)
    return result.__dict__


class SizeRequest(BaseModel):
    capital: float
    entry: float
    stop: float


@app.post("/position-size")
def size(req: SizeRequest, _=Depends(require_login)):
    return position_size(req.capital, req.entry, req.stop, CONFIG.strategy)


@app.get("/auth/kite/login-url")
def kite_login_url(_=Depends(require_login)):
    if not CONFIG.kite_api_key:
        raise HTTPException(400, "Set KITE_API_KEY env var first")
    return {"login_url": KiteBroker.login_url(CONFIG.kite_api_key)}


class KiteCallback(BaseModel):
    request_token: str


@app.post("/auth/kite/callback")
def kite_callback(body: KiteCallback, _=Depends(require_login)):
    global kite_broker
    if not (CONFIG.kite_api_key and CONFIG.kite_api_secret):
        raise HTTPException(400, "Set KITE_API_KEY and KITE_API_SECRET env vars first")
    session = KiteBroker.generate_session(CONFIG.kite_api_key, CONFIG.kite_api_secret, body.request_token)
    CONFIG.kite_access_token = session["access_token"]
    kite_broker = KiteBroker(CONFIG.kite_api_key, CONFIG.kite_access_token)
    return {"connected": True, "user_id": session.get("user_id")}


class ModeRequest(BaseModel):
    mode: str  # "paper" or "live"


@app.post("/mode")
def set_mode(req: ModeRequest, _=Depends(require_login)):
    if req.mode not in ("paper", "live"):
        raise HTTPException(400, "mode must be 'paper' or 'live'")
    if req.mode == "live" and not kite_broker:
        raise HTTPException(400, "Cannot switch to live: Kite not connected")
    CONFIG.mode = req.mode
    return {"mode": CONFIG.mode}


# --- Serve the frontend (login page + dashboard) from this same app/URL ---
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")


@app.get("/")
def root():
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"))


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")
