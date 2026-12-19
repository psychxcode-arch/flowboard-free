# FlowBoard Free v2 — free alternative to paid intraday boards

Free, no-login F&O intraday scanner: ~187-stock universe scan, bullish/bearish Top-20 boards,
transparent score formula, VWAP gate, sector pulse, auto order-block zones on a candlestick chart,
per-stock backtest, watchlist, **browser + Telegram alerts**, **optional live OI (free Dhan/Angel keys)**,
paper-trade journal, aur installable PWA.

> Educational tool only — financial advice nahi. See footer disclaimer in the app.

## Run karna (local)

```powershell
cd C:\Users\hp\Profilio\01_Websites\liquidity-board-free\src
pip install flask
python app.py
# browser: http://127.0.0.1:8765   (phone pe install karne ke liye "Install app" button — PWA)
```

Dependencies: Python 3.10+, Flask (+ free `yfinance` fallback, `pip install -r requirements.txt` se dono). Aur koi paid API/package nahi. Bina login ke data: NSE official public indices + Yahoo candles (rate-limiter/retry/cache ke saath).
Pehli scan ~12–30 sec leti hai (187 stocks parallel), phir 3 minute cache (`build/scan_cache.json`).

Tests: `python -m unittest discover -s tests -v` (35 tests — indicators/FVG/sweeps, SL-target sim, PCR/max-pain, bhavcopy parsers, state store, masking, FlowScript engine, demo crypto). Full stack mapping: `docs/BLUEPRINT.md`.

## Free me kya-kya jud gaya hai (v2)

| Feature | Status |
|---|---|
| 200+-style F&O scan + Top-20 boards, sector pulse, breadth | ✅ NSE official indices + Yahoo/yfinance free candles (rate-limit + retry + disk cache) |
| Transparent score (+per-stock breakdown) | ✅ Formula UI + code me |
| Order-block zones (open rule) | ✅ Candlestick chart pe |
| Backtest per stock | ✅ 6-month daily sample |
| Paper journal + watchlist | ✅ localStorage |
| Browser VWAP-cross alerts | ✅ Notification API |
| **Telegram alerts** | ✅ Free BotFather bot — UI me setup steps. Keys `.env`/hosting env me, kabhi git me nahi |
| **Live OI + build-up labels** | ✅ Pluggable: **Dhan** (free account) ya **Angel One SmartAPI** (free) — apni keys Settings panel se dalo. Bina keys ke score v1 weights (price/VWAP/sector) pe chalta hai, OI component auto jud jata hai (weights: Momentum30+VWAP20+Range10+Sector15+OI25) |
| **PWA (phone install)** | ✅ manifest + service worker + icons (`static/icons/`) |
| **v3 chart upgrade** | ✅ TradingView Lightweight Charts (vendored) — crosshair OHLC, zoom/pan, volume, RSI pane, FVG zones, liquidity-sweep markers |
| **Trade plan + position sizer** | ✅ ATR plan card (entry zone/SL/T1/T2) + capital/risk sizer widget |
| **Backtest v2** | ✅ SL/Target sim with charges (daily + intraday VWAP-cross modes), profit factor + drawdown |
| **Confluence + PCR/Max-Pain** | ✅ `/api/confluence` (5m/15m/daily), `/api/optionstats` (broker chain se PCR/max-pain, warna honest unavailable) |
| **Official EOD delivery/OI** | ✅ Bhavcopy fetcher+parsers (`/api/delivery`) — archives reachable hon to data, warna honest reason (bot-wall tested) |
| **Web Push (VAPID)** | ✅ Auto-generated keys, subscribe/test endpoints, UI button |
| **Persistent DB (optional)** | ✅ `DATABASE_URL` (Supabase/Neon free Postgres) lagane par alerts/snapshots/history DB me; warna file fallback |
| **Landing page** | ✅ `/landing` static page |
| **Free demo account** | ✅ Register/login (hashed password, cookie session) — ₹1,00,000 virtual balance, paper trades + strategies phone/laptop sync, reset. Guest local mode bhi chalta hai |
| **Strategy Lab (FlowScript)** | ✅ Pine-style DSL (`strategy.entry/close/exit`, conditions, cross()) + no-code builder — backtest result, trades, equity curve, auto-paper signal badge. Safe simulator only, real orders kabhi nahi |
| **Free deploy ready** | ✅ `render.yaml` (Render free), `Dockerfile` (HF Spaces/Oracle), `Procfile` — details `docs/DEPLOY.md` |

## Free keys kahan se (sab free, optional)

- **Telegram:** `@BotFather` → `/newbot` → token; bot ko message karke `getUpdates` se chat id. (UI me steps likhe hain)
- **Dhan:** free demat account → Profile → API → access token (30 din) + client id.
- **Angel One:** SmartAPI free onboarding → API key, client code, PIN, TOTP secret.
- Bina kisi key ke app poora chalta hai — sirf OI component khaali rehta hai aur UI saaf bolta hai.

Details: `docs/DATA_SOURCES.md` (source-by-source free/paid reality), `docs/DEPLOY.md` (Render/HF Spaces/Oracle steps).

## Structure

```
liquidity-board-free/
  src/
    app.py              Flask backend: /api/scan /stock /backtest /settings /alerts /telegram/test /delivery /confluence /optionstats /push/*
    universe.py         ~187 symbol + sector list (edit freely)
    market_data.py      Yahoo raw -> yfinance fallback, NSE public client, official bhavcopy (delivery/OI)
    indicators.py       RSI/ATR/MACD, FVG, sweeps, trade plan, PCR/max-pain, SL-target simulator
    oi_providers.py     Dhan + Angel OI providers, build-up classification, OI snapshots, option snapshots
    telegram_alerts.py  Telegram sender (BotFather bot)
    state_store.py      File/Postgres (DATABASE_URL) persistent state — alerts, snapshots, score history, push subs
    config_store.py     .env se keys (masked status API, secrets kabhi return nahi)
    static/             index.html, landing.html, manifest.webmanifest, sw.js, icons/, vendor/ (Lightweight Charts)
  tests/                unittest (11 tests)
  build/                scan cache, alerts, OI snapshots (gitignored runtime state)
  render.yaml / Dockerfile / Procfile   free deploy configs
  assets/  docs/  _backup/
```

## Limitations (honest list)

- Yahoo free feed unofficial hai: delayed/EOD ho sakta hai, rate-limit possible.
- OI provider code paths Dhan/Angel ke official-style endpoints pe based hain lekin **real keys ke bina live-test nahi hue** — pehli baar apni free keys daal ke Settings → Refresh scan se verify kar lena. Error aaye to UI/API me saaf message aata hai, app crash nahi hota.
- OI% pehle din "pehla snapshot" hoga (base banega), kal se change% dikhega.
- Render free tier sota hai idle pe — alerts usi time miss ho sakte hain; 24×7 ke liye Oracle Always Free VM (`docs/DEPLOY.md` Option 3).
- Order-block ek documented rule-based model hai, "institutional data" nahi. Backtest past sample hai.
