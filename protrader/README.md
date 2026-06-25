# ProTrader — Trend Engine

A trend-following / momentum breakout system for NSE equities, with risk-managed
position sizing, a vectorized-ish backtester, a paper trading engine, and optional
live execution via Zerodha Kite Connect. Runs entirely on your local machine.

**Read this before using it with real money**: this is a transparent, rules-based
filter inspired by widely-taught trend-template / breakout concepts (the kind of
thing you'll see referenced by Indian finance educators like Sharan Hegde or
Shashank Udupa, and originally popularized by US traders like Mark Minervini and
William O'Neil) — it is **not** a verified SEBI Research Analyst strategy, and no
one (including me) can promise it will be profitable. Backtest it yourself across
multiple market cycles, paper-trade it for a few months, and only then consider
real capital — and even then, size positions you can afford to lose.

## What's improved vs. a basic "price > 220 EMA" model

- **Stacked moving averages** (50 > 150 > 200, price above all three) — confirms a
  genuine multi-timeframe uptrend, not just a single crossing.
- **Position-in-52-week-range filter** — price must be meaningfully above its 52w
  low and not too extended from its 52w high, avoiding both dead stocks and blow-off
  tops.
- **Relative strength vs Nifty 50** — only trade names actually outperforming the
  index, which historically filters out a lot of "uptrend but lagging" names.
- **Volume-confirmed breakout** — a new high without volume participation is a much
  weaker signal than one with it.
- **ATR-based volatility cap** — rejects names too choppy to size safely.
- **ATR-based + trailing stop, not just a flat %** — stops adapt to each stock's
  actual volatility, and ratchet up once a trade is in meaningful profit.
- **Portfolio-level risk caps** — max open positions, max single-position weight,
  max sector weight, risk-per-trade sizing (not "buy a fixed amount").

## Project layout

```
protrader/
  backend/
    config.py       # all strategy + risk parameters live here — tune freely
    data.py          # historical data via yfinance (swap for Kite historical if you prefer)
    strategy.py       # indicators + filter/signal logic
    risk.py           # position sizing & exposure caps
    backtest.py       # event-driven backtester with realistic costs
    broker.py         # PaperBroker (default) + KiteBroker (live)
    main.py            # FastAPI app — the API the frontend talks to
    universe.csv       # the list of stocks scanned (edit freely)
  frontend/
    index.html         # the dashboard — just open it in a browser
  requirements.txt
```

## Setup

```bash
cd protrader
python3 -m venv venv && source venv/bin/activate   # optional but recommended
pip install -r requirements.txt
```

Run the backend:

```bash
uvicorn backend.main:app --reload --port 8000
```

Then just open `frontend/index.html` in your browser (double-click it, or serve it
with `python3 -m http.server` from the `frontend/` folder). It talks to
`http://localhost:8000` automatically.

## Using it

1. **Run Scan** — pulls live daily data for every symbol in `universe.csv`, runs all
   filters, and shows BUY / WATCH / HOLD / PASS for each, with the entry price and
   ATR-based stop for any BUY signal.
2. **Run Backtest** — walks the same logic forward over ~3 years of history and
   reports CAGR, max drawdown, Sharpe, and win rate, including realistic brokerage/
   STT/slippage costs. **Do this extensively before trusting any signal.**
3. **Paper mode (default)** — clicking a BUY just books a simulated fill against a
   local SQLite-backed paper account (₹5,00,000 starting capital by default, in
   `config.py`). Nothing leaves your machine.
4. **Live mode** — only available after you connect Zerodha:
   - Get an API key + secret from [Kite Connect](https://kite.trade) (₹2000/month,
     Zerodha's developer program).
   - Set environment variables before starting the backend:
     ```bash
     export KITE_API_KEY=your_key
     export KITE_API_SECRET=your_secret
     ```
   - Click **Connect Zerodha** in the dashboard, log in, and the backend exchanges
     the request token for an access token automatically.
   - Click the **LIVE** pill — you'll get a confirmation modal. Even after that,
     every individual order placed against `KiteBroker` requires `confirm: true`
     to be sent explicitly; there's no path from a scan signal straight to a real
     order without that.

## Tuning the strategy

Everything is in `backend/config.py` — `StrategyConfig` for the filters (moving
average lengths, RS thresholds, ATR multiples, volume confirmation) and
`AppConfig` for capital, universe file, and broker settings. Nothing is hardcoded
in the strategy logic itself, so you can experiment freely and re-run the backtest
to see the effect of each change.

## Honest limitations

- Default historical data comes from Yahoo Finance via `yfinance` — free, but not
  always perfectly in sync with NSE's own feed. For exchange-accurate data, swap
  `data.py` to use Kite's own `historical_data()` once your Kite app has historical
  data permissions (a small additional Zerodha add-on).
  - The relative-strength **percentile** in the live scanner is computed against
  the rest of your `universe.csv` only — broaden the universe for a more meaningful
  percentile rank.
- This system does not currently account for corporate actions (splits/bonuses)
  beyond what `yfinance`'s `auto_adjust` handles, intraday risk events, or circuit
  limits — build in extra safeguards before scaling position sizes.
