# Free data sources — research notes

Goal: paid feeds (₹22/day boards, broker APIs with monthly fees) ke bina kaam chalana.
Har source ki reality check (Dec 2026, is machine se test karke):

## Tier 1 — abhi use ho raha hai (no key, no cost)

| Source | Kya milta hai | Caveat |
|---|---|---|
| Yahoo Finance chart API (`query1.finance.yahoo.com/v8/finance/chart/XXX.NS`) | 1m/5m/15m intraday + daily candles, index quotes (NIFTY, India VIX) | Unofficial endpoint: delayed ho sakta hai, rate-limit/block possible, ToS grey area — personal/educational use ke liye practical. 212 tickers parallel (16 threads) ~30s. |
| NSE `api/allIndices` (nseindia.in) | Index levels, advances/declines | Cookie session chahiye; option-chain endpoint bot-protected (empty response mila). |

## Update (19 Dec 2026) — user research verified live on this machine

| Suggestion | Live test result | App me status |
|---|---|---|
| `yfinance` (pip, no key) | ✅ Installed (v1.9.0). `SWIGGY.NS` 15m history ✓. **Options expiries = () empty** for RELIANCE/SWIGGY/^NSEI; raw Yahoo `/v7/finance/options` = 401. | ✅ Fallback candle fetcher (`market_data._fetch_yfinance`), `/api/options` endpoint honest `available:false` deta hai India ke liye |
| Raw Yahoo chart API | ✅ Fastest (187 tickers ~12s parallel) | ✅ Primary, global rate-limiter + retry/backoff + disk cache ke saath |
| NSE public API (nseindia.in, cookiejar) | ✅ `allIndices` ✓ (NIFTY 50 + INDIA VIX). ❌ `quote-equity` 403, `option-chain-equities` `{}` empty, `option-chain-indices` 404 | ✅ Indices **primary source = NSE official**; equity/option-chain best-effort (None/graceful, 10-min negative cache) |
| BSE demo API (`api.bseindia.com/BseIPAdemo`) | ❌ Ab SPA HTML deta hai, JSON nahi (200 + `<!DOCTYPE html>`) | ❌ Use nahi kiya — fragile HTML scraping avoid ki |
| Self-hosted GitHub wrappers (0xramm/Indian-Stock-Market-API, 85599/nse-india-api) | Not vendored | Unverified third-party code copy nahi kiya; unki approach (cookiejar NSE client + cache) apne `market_data.NseClient` me khud implement ki |
| Rate limits / IP block (429) | Known risk on unofficial endpoints | ✅ Global limiter (0.05s slots) + exponential retry + candle disk-cache (intraday 120s / daily 1h) |
| Stooq free data ending / CAPTCHA | User note: 1 Jan 2027 se band | Stooq app me use hi nahi hota — no action |

## Tier 2 — free with your own account (BYOK, v2 roadmap)

| Source | Kya milta hai | Cost |
|---|---|---|
| Angel One SmartAPI | Live candles, option chain, futures OI (apna demat account + API key) | Free |
| Dhan API | Live/historical data, option chain, OI | Free tier available |
| Upstox API | Market data + order APIs | Free with Upstox account |
| Fyers Data API | Candles, quotes | Free with Fyers account |

Design: `OI_PROVIDER` env/config se provider switch hoga; bina key ke app Tier-1 mode me hi chalega
(score UI me "OI: free feed me nahi" label ke saath). Kisi aur ki API key kabhi embed nahi karni.

## Tier 3 — EOD/research ke liye free

| Source | Use |
|---|---|
| NSE bhavcopy archives (daily equity + derivatives CSV/ZIP) | EOD OHLC, volume, delivery%, futures OI — backtest/offline scans ke liye best |
| Stooq | Free EOD CSV (India coverage limited) |
| Alpha Vantage | Free tier ~25 calls/day — sirf testing |

## Paid (avoid by design)

- Zerodha Kite Connect ~₹2,000/month data API — free alternative hote hue zaroorat nahi.
- Polygon.io / Marketstack paid tiers — Indian F&O OI ke liye useful nahi as such.

## Architecture note

`app.py` me `scan_one()` sirf Yahoo chart call karta hai. OI judna ho to:
1. Top-20 (ranked) stocks ke liye hi provider call karo (poore 212 ke liye nahi — rate-limit bachega).
2. Build-up classification: price↑+OI↑ Long Build-up, price↓+OI↑ Short Build-up,
   price↑+OI↓ Short Covering, price↓+OI↓ Long Unwinding — score me OI component (max 15 pts,
   momentum 40→30 adjust karke) add karo, formula UI me update karo.
3. Cache TTL market hours me 60s, off-hours me 1hr.
