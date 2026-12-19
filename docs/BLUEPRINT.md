# FlowBoard Free v3 — implementation blueprint

User-suggested stack (phases 1–5) mapped to what was actually built, with honest
deviations where a suggested tool was heavier/less reliable than a small owned
implementation. Everything below is free; no paid API, hosting or scraping dependency.

| Suggested component | Implemented as | Notes / deviation |
|---|---|---|
| TradingView Lightweight Charts | ✅ Vendored v4.2.3 standalone (`src/static/vendor/`, Apache-2.0, license header kept) | Candlesticks + volume + VWAP/EMA lines, crosshair OHLC legend, zoom/pan native, OB/FVG/S-R as price lines, sweep markers, synced RSI pane |
| RSI / MACD / ATR (pandas-ta / TA-Lib) | ✅ Own pure-python `indicators.py` (Wilder RSI/ATR, MACD) | Deviation: pandas-ta/TA-Lib are heavy native deps; owned math is ~120 lines, unit-tested, identical definitions. No pip/Render build risk |
| FVG / Order Block custom logic | ✅ `detect_fvg` (3-candle imbalance, filled-filter), existing OB detector, liquidity sweeps (prior-10 swing raid + close back inside) | Rule-dependent by nature; rules documented in UI/API notes |
| Backtesting.py (SL/target, costs) | ✅ Own SL/Target simulator (`indicators.simulate_sl_target`) | Deviation: Backtesting.py pulls bokeh/pandas stack (heavy for Render free build). Own engine gives same outputs (win%, expectancy, profit factor, max drawdown, SL-first pessimism, cost subtraction) with 0 deps. Modes: daily momentum + intraday VWAP-cross |
| Position sizing | ✅ Frontend sizer (capital/risk%/entry/SL/lot → qty, lots, value) + server ATR trade plan | Lot size is a manual input (exchange lots change; no fabricated constants) |
| Rank arrows + score history | ✅ `score_history` snapshots per scan (state_store), `scoreDelta`/`rankDelta` on cards | First scan has no delta by design |
| Telegram Bot API | ✅ Already in v2 (`telegram_alerts.py`) + alert engine | Needs user's free BotFather token/chat-id in Settings |
| Web Push + VAPID | ✅ `pywebpush` + auto-generated VAPID keys (persisted in `.env`/env), `/api/push/*`, UI enable button | On Render's ephemeral FS keys regenerate on redeploy unless env vars are set in dashboard — then subscriptions persist in DB/file state |
| Supabase / Neon Postgres | ✅ Optional `DATABASE_URL` via `state_store.py` (kv table `flowboard_kv`), file fallback automatic | Same code path for Supabase/Neon/another Postgres. State keys: alerts, oi_snapshots, score_history, push_subs |
| Official NSE F&O list | ⚠️ Curated universe (187 symbols) kept | Official `fo_mktlots.csv` returned a PDF/binary from archives host in live tests (2026-12-19) — not vendored as CSV. `universe.py` is editable; failed symbols are skipped |
| Delivery % + EOD futures OI (bhavcopy) | ✅ Official-pattern fetcher + parsers (`market_data.fetch_official_eod`) | Live-tested: archives returned 404 and BSE returned SPA HTML from the dev network (bot wall). Parsers are unit-tested with synthetic real-format files; endpoint returns honest `available:false` until archives are reachable (may work from other IPs, e.g. Render) |
| Live OI (DhanHQ / Angel) | ✅ v2 providers + PCR/Max-Pain (`/api/optionstats`) | PCR/max-pain computed from normalized chains (Dhan oc / Angel greeks / NSE-public best-effort) |
| Multi-timeframe confluence | ✅ `/api/confluence` (5m/15m/daily vs EMA20+VWAP) | Shown under chart |
| Auto trade plan | ✅ `build_trade_plan` in `/api/stock` + UI card | VWAP-side direction, 1.5×ATR SL, 1R/2R targets |
| Paper journal analytics | ✅ Close-out flow + realized P&L/win% (localStorage) | Server-side journal sync possible via DATABASE_URL later |
| Landing page (Next.js + Cloudflare Pages suggested) | ✅ Static `landing.html` at `/landing` | Deviation: no Next.js build chain needed; same content, zero deps. Cloudflare Pages can host the landing file alone if wanted; the app itself needs the Python backend (Render) |

## Free-tier limits that remain (by design, stated in UI)

- Unofficial Yahoo/NSE-web data: delayed/EOD possible, IP blocks possible → rate-limiter + retry + cache + fallbacks.
- Render free sleeps when idle → alerts/cold-start lag; DATABASE_URL + env-set VAPID keys make state/features survive redeploys.
- Exchange data terms apply: personal/educational use; no commercial redistribution guarantee.

## Addendum v4 — demo account + FlowScript (user request 2026-12-19)

- **Free demo account:** register/login with PBKDF2-hashed passwords, HttpOnly cookie sessions
  (30 days), login lockout (5 fails → 15 min), virtual ₹1,00,000 portfolio persisted via
  `state_store` (file or `DATABASE_URL` Postgres — same keys sync across devices).
  Guest mode (localStorage journal/strategies) still works without an account.
  Endpoints: `/api/demo/register|login|logout|me|portfolio|trades|close|reset|strategies`.
- **FlowScript strategy lab:** own safe Pine-style DSL parser/evaluator (`strategy_engine.py`) —
  assignments, `if/else`, `strategy.entry/close/exit`, `cross/crossunder`, indicator series
  (close/vwap/ema/rsi/atr/macd/daypct...). No-lookahead execution (signal at bar close, fill next
  open), SL/TP + signal exits, cost/slippage model, open-position mark-to-market for the
  autonomous paper signal. Visual condition builder generates the same script text.
  This is deliberately **not** TradingView Pine (proprietary) — syntax/help lives in `docs/STRATEGY.md`.
- Render note: demo users/sessions live in state_store — on Render's ephemeral FS they reset on
  redeploy unless `DATABASE_URL` (Supabase/Neon free) is set in the dashboard env vars.

## Verification (2026-12-19)

- 28 unit tests pass (indicators, FVG/sweep synthetic patterns, SL-first sim, PCR/max-pain,
  bhavcopy parsers with real-format fixtures, broker-chain normalizers, state store, masking).
- Live endpoints exercised: stock (RSI/ATR/FVG/plan), backtest daily+intraday sim,
  confluence, delivery (honest unavailable locally), optionstats, push key/test, scan score-deltas.
- Browser: Lightweight Charts canvas + RSI pane render, zero console errors.
