"""
No-login market data layer (all free, no API key):

  Primary : Yahoo Finance chart API via urllib (fast, bulk-friendly).
  Fallback: yfinance package (if installed) when the raw endpoint fails/429s.
  Indices : NSE official public API (nseindia.in/api/allIndices) — cookiejar
            session, no login. Falls back to Yahoo ^NSEI / ^INDIAVIX.
  NSE equity/option-chain: best-effort (Akamai often 403/empty) — returns None
            gracefully, never crashes the scan.

Protection for unofficial endpoints (see docs/DATA_SOURCES.md):
  - global rate limiter (thread-safe slot scheduler)
  - exponential-backoff retry on transient errors
  - disk candle cache (intraday 120s, daily 1h) in build/candles_cache/
"""
import gzip
import http.cookiejar
import json
import os
import random
import threading
import time
import urllib.request
from datetime import datetime

BASE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(os.path.dirname(BASE), "build")
CACHE_DIR = os.path.join(BUILD, "candles_cache")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/146 Safari/537.36"
_lock = threading.Lock()


class RateLimiter:
    """Thread-safe minimum-interval limiter using slot scheduling."""

    def __init__(self, min_interval=0.05):
        self.min_interval = min_interval
        self._next = 0.0
        self._lock = threading.Lock()

    def acquire(self):
        with self._lock:
            now = time.time()
            slot = max(now, self._next)
            self._next = slot + self.min_interval
        wait = slot - time.time()
        if wait > 0:
            time.sleep(wait)


LIMITER = RateLimiter(0.05)


def with_retry(fn, attempts=3, base_delay=0.5):
    last = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # transient 429/5xx/timeout expected on free endpoints
            last = e
            if i < attempts - 1:
                time.sleep(base_delay * (2 ** i) + random.uniform(0, 0.25))
    raise last


# ---- candle conversion helpers (pure, unit-tested) --------------------------
def rows_to_candles(rows):
    """rows: iterable of (ts, o, h, l, c, v). Skips rows with missing close."""
    out = []
    for ts, o, h, l, c, v in rows:
        if c is None or ts is None:
            continue
        out.append({"t": int(ts), "o": float(o or c), "h": float(h or c),
                    "l": float(l or c), "c": float(c), "v": float(v or 0)})
    return out


# ---- Yahoo raw ---------------------------------------------------------------
def _fetch_raw(symbol, rng, interval):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.request.quote(symbol)}?range={rng}&interval={interval}")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read().decode("utf-8", "ignore"))
    res = (d.get("chart") or {}).get("result") or []
    if not res:
        raise ValueError("no chart result")
    r0 = res[0]
    q = (r0.get("indicators", {}).get("quote") or [{}])[0]
    ts = r0.get("timestamp") or []
    rows = []
    for i, t in enumerate(ts):
        rows.append((t,
                     (q.get("open") or [None] * len(ts))[i],
                     (q.get("high") or [None] * len(ts))[i],
                     (q.get("low") or [None] * len(ts))[i],
                     (q.get("close") or [None] * len(ts))[i],
                     (q.get("volume") or [0] * len(ts))[i]))
    return r0.get("meta") or {}, rows_to_candles(rows)


def _fetch_yfinance(symbol, rng, interval):
    import logging
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    import yfinance as yf  # optional dependency (pip install yfinance)
    tk = yf.Ticker(symbol)
    df = tk.history(period=rng, interval=interval, auto_adjust=False)
    rows = []
    for ts, row in df.iterrows():
        try:
            rows.append((int(ts.timestamp()), float(row["Open"]), float(row["High"]),
                         float(row["Low"]), float(row["Close"]), float(row.get("Volume") or 0)))
        except Exception:
            continue
    meta = {}
    try:
        fi = tk.fast_info
        meta["previousClose"] = fi.get("previous_close") or fi.get("regular_market_previous_close")
        meta["regularMarketPrice"] = fi.get("last_price") or fi.get("regular_market_price")
    except Exception:
        pass
    return meta, rows_to_candles(rows)


def _cache_paths(symbol, rng, interval):
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in f"{symbol}_{rng}_{interval}")
    return os.path.join(CACHE_DIR, safe + ".json")


def fetch_candles(symbol, rng="1d", interval="5m", use_cache=True):
    """Returns (meta, candles) using raw Yahoo first, yfinance as fallback."""
    ttl = 3600 if interval == "1d" else 120
    path = _cache_paths(symbol, rng, interval)
    if use_cache and os.path.exists(path) and time.time() - os.path.getmtime(path) < ttl:
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            return d.get("meta") or {}, d.get("candles") or []
        except Exception:
            pass

    def attempt_raw():
        LIMITER.acquire()
        return _fetch_raw(symbol, rng, interval)

    try:
        meta, candles = with_retry(attempt_raw, attempts=3)
        source = "yahoo-raw"
    except Exception:
        meta, candles = _fetch_yfinance(symbol, rng, interval)
        source = "yfinance"
    meta = dict(meta or {})
    meta["_source"] = source
    if use_cache and candles:
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"meta": meta, "candles": candles, "ts": int(time.time())}, f)
        except Exception:
            pass
    return meta, candles


def yfinance_available():
    try:
        import yfinance  # noqa: F401
        return True
    except Exception:
        return False


# ---- NSE public client (best-effort, no login) -------------------------------
def parse_indices(payload):
    """Pure parser: NSE allIndices payload -> {'NIFTY 50': {...}, 'INDIA VIX': {...}}"""
    out = {}
    for x in (payload or {}).get("data", []) if isinstance(payload, dict) else []:
        name = x.get("index")
        if name in ("NIFTY 50", "INDIA VIX") and x.get("last") is not None:
            out[name] = {"ltp": float(x["last"]), "pct": float(x.get("percentChange") or 0),
                         "open": x.get("open"), "high": x.get("high"), "low": x.get("low"),
                         "prevClose": x.get("previousClose")}
    return out


def parse_equity_quote(payload):
    """Pure parser: NSE quote-equity payload -> {ltp, pct, ...} or None."""
    if not isinstance(payload, dict):
        return None
    pi = payload.get("priceInfo") or {}
    last = pi.get("lastPrice") or (payload.get("meta") or {}).get("lastPrice")
    if last is None:
        return None
    prev = pi.get("previousClose")
    pct = pi.get("pChange")
    if pct is None and prev:
        pct = (float(last) / float(prev) - 1) * 100
    return {"ltp": float(last), "pct": float(pct or 0), "prevClose": prev,
            "open": pi.get("open"), "dayHigh": pi.get("dayHigh"), "dayLow": pi.get("dayLow")}


def sum_oi_from_option_chain(payload):
    """Pure parser: NSE option-chain payload -> total CE+PE open interest, or 0."""
    total = 0.0
    data = ((payload or {}).get("records") or {}).get("data") or []
    for row in data:
        for side in ("CE", "PE"):
            node = row.get(side) or {}
            try:
                total += float(node.get("openInterest") or 0)
            except Exception:
                pass
    return total


class NseClient:
    """Cookiejar-primed client for nseindia.in public APIs. All methods fail-soft to None."""

    def __init__(self):
        self._cj = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._cj))
        self._primed = False
        self._lock = threading.Lock()
        self._indices_cache = {"ts": 0, "data": None}
        self._neg_cache = {}  # symbol -> ts (option-chain negative cache, 10 min)

    def _get(self, url, referer=None, accept="application/json", timeout=15):
        headers = {"User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9",
                   "Accept-Encoding": "gzip"}
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        with self._opener.open(req, timeout=timeout) as r:
            data = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                data = gzip.decompress(data)
            return data

    def _prime(self):
        if self._primed:
            return
        with self._lock:
            if self._primed:
                return
            try:
                self._get("https://www.nseindia.in/", accept="text/html", timeout=20)
                self._primed = True
            except Exception:
                pass  # allIndices often works even without prime cookies

    def indices(self):
        now = time.time()
        if self._indices_cache["data"] and now - self._indices_cache["ts"] < 60:
            return self._indices_cache["data"]
        try:
            self._prime()
            raw = self._get("https://www.nseindia.in/api/allIndices",
                            referer="https://www.nseindia.in/")
            parsed = parse_indices(json.loads(raw.decode("utf-8", "ignore")))
            if parsed:
                self._indices_cache = {"ts": now, "data": parsed}
                return parsed
        except Exception:
            pass
        return None

    def equity_quote(self, symbol):
        try:
            self._prime()
            raw = self._get(f"https://www.nseindia.in/api/quote-equity?symbol={urllib.request.quote(symbol)}",
                            referer=f"https://www.nseindia.in/get-quotes/equity?symbol={symbol}")
            return parse_equity_quote(json.loads(raw.decode("utf-8", "ignore")))
        except Exception:
            return None

    def total_option_oi(self, symbol):
        """Best-effort total CE+PE OI from NSE public option chain. None when blocked/empty."""
        now = time.time()
        if now - self._neg_cache.get(symbol, 0) < 600:
            return None
        try:
            self._prime()
            raw = self._get(
                f"https://www.nseindia.in/api/option-chain-equities?symbol={urllib.request.quote(symbol)}",
                referer=f"https://www.nseindia.in/get-quotes/derivatives?symbol={symbol}", timeout=8)
            payload = json.loads(raw.decode("utf-8", "ignore"))
            total = sum_oi_from_option_chain(payload)
            if total > 0:
                return total
        except Exception:
            pass
        self._neg_cache[symbol] = now
        return None


NSE = NseClient()


def parse_option_chain_rows(payload):
    """Pure parser: NSE option-chain payload -> [{strike, ce_oi, pe_oi, ce_chg_oi, pe_chg_oi}]."""
    rows = []
    for row in ((payload or {}).get("records") or {}).get("data") or []:
        ce, pe = row.get("CE") or {}, row.get("PE") or {}
        try:
            strike = float(row.get("strikePrice"))
        except Exception:
            continue
        rows.append({"strike": strike,
                     "ce_oi": float(ce.get("openInterest") or 0), "pe_oi": float(pe.get("openInterest") or 0),
                     "ce_chg_oi": float(ce.get("changeinOpenInterest") or 0),
                     "pe_chg_oi": float(pe.get("changeinOpenInterest") or 0)})
    return rows


def NseClient_option_rows(self, symbol):
    try:
        self._prime()
        raw = self._get(
            f"https://www.nseindia.in/api/option-chain-equities?symbol={urllib.request.quote(symbol)}",
            referer=f"https://www.nseindia.in/get-quotes/derivatives?symbol={symbol}", timeout=8)
        rows = parse_option_chain_rows(json.loads(raw.decode("utf-8", "ignore")))
        return rows or None
    except Exception:
        return None


NseClient.option_rows = NseClient_option_rows


# ---- Official EOD bhavcopy (NSE archives / BSE) — delivery% + futures OI -----
# Best-effort by design: in some networks these archives are bot-walled (404/HTML
# SPA shell — live-tested 2026-12-19 from the dev machine). Parsers are pure and
# unit-tested; when the archives are reachable (e.g. other IPs) data flows.
def _bhavcopy_urls(kind, day):
    """kind: 'eq' | 'fo'; day: datetime.date. Returns candidate URLs in try-order."""
    mon = day.strftime("%b").upper()
    mon_file = day.strftime("%d%b%Y").upper()
    ddmmyyyy = day.strftime("%d%m%Y")
    ddmmmyy = day.strftime("%d%m%y")
    if kind == "eq":
        return [
            f"https://archives.nseindia.com/content/historical/EQUITIES/{day.year}/{mon}/cm{mon_file}bhav.csv.zip",
            f"https://archives.nseindia.com/products/content/sec_bhavcopy_BHAVCOPY_{ddmmyyyy}.csv",
            f"https://www.bseindia.com/download/BhavCopy/Equity/EQ{ddmmmyy}_CSV.ZIP",
        ]
    return [
        f"https://archives.nseindia.com/content/historical/DERIVATIVES/{day.year}/{mon}/fo{mon_file}bhav.csv.zip",
    ]


def _download_bytes(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    if data[:2] == b"PK":  # zip
        import io as _io, zipfile as _zip
        z = _zip.ZipFile(_io.BytesIO(data))
        name = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
        return z.read(name).decode("utf-8", "ignore")
    text = data.decode("utf-8", "ignore")
    if text.lstrip().lower().startswith("<!doctype") or "<html" in text[:200].lower():
        raise ValueError("html (bot wall / SPA shell, not data)")
    return text


def _norm_header(h):
    # keep % distinct (%DELIV_QTY must not collide with DELIV_QTY)
    return "".join(ch for ch in (h or "").upper().replace("%", "PCT") if ch.isalnum())


def parse_delivery_row(csv_text, symbol):
    """Pure parser: equity bhavcopy CSV text -> delivery row for symbol or None."""
    import csv as _csv, io as _io
    reader = _csv.DictReader(_io.StringIO(csv_text))
    if not reader.fieldnames:
        return None
    fmap = {_norm_header(f): f for f in reader.fieldnames}
    def col(*names):
        for n in names:
            if n in fmap:
                return fmap[n]
        return None
    c_sym = col("SYMBOL", "SCNAME", "SCRIPNAME", "STOCKNAME")
    c_code = col("SCCODE", "SCRIPCD", "ISIN")
    c_close = col("CLOSE", "CLOSEPRICE", "LTP")
    c_prev = col("PREVCLOSE", "PREVIOUSCLOSE")
    c_vol = col("TOTTRDQTY", "QUANTITY", "VOLUME", "NOOFTRADES")  # last resort flavour, corrected below
    c_vol = col("TOTTRDQTY", "TQTY", "QUANTITY", "VOLUME") or c_vol
    c_dqty = col("DELIVQTY", "DELIVERYQUANTITY", "DELQ")
    c_dpct = col("PCTDELIVQTY", "DELIVPERC", "DELIVERYPERCENTAGE", "PERCENTAGEDELIVERED", "DELPER", "DELIVPCT")
    if not (c_sym or c_code):
        return None
    for row in reader:
        sym = str(row.get(c_sym) or "").strip().upper() if c_sym else ""
        code = str(row.get(c_code) or "").strip().upper() if c_code else ""
        if sym == symbol.upper() or code == symbol.upper():
            def f(c):
                try:
                    return float(str(row.get(c)).replace(",", "")) if c else None
                except Exception:
                    return None
            close, prev = f(c_close), f(c_prev)
            dqty, dpct = f(c_dqty), f(c_dpct)
            vol = f(c_vol)
            if dpct is None and dqty is not None and vol:
                dpct = round(dqty / vol * 100, 2) if vol else None
            return {"symbol": symbol.upper(), "close": close,
                    "pctChange": round((close / prev - 1) * 100, 2) if (close and prev) else None,
                    "volume": int(vol) if vol else None,
                    "deliveryQty": int(dqty) if dqty else None,
                    "deliveryPct": dpct}
    return None


def parse_futures_oi_row(csv_text, symbol, on_date=None):
    """Pure parser: derivatives bhavcopy -> nearest-expiry FUTSTK OI for symbol."""
    import csv as _csv, io as _io
    from datetime import datetime as _dt
    reader = _csv.DictReader(_io.StringIO(csv_text))
    if not reader.fieldnames:
        return None
    fmap = {_norm_header(f): f for f in reader.fieldnames}
    def col(*names):
        for n in names:
            if n in fmap:
                return fmap[n]
        return None
    c_sym = col("SYMBOL")
    c_inst = col("INSTRUMENTTYPE", "INSTRUMENT")
    c_exp = col("EXPIRYDT", "EXPIRYDATE", "EXPDT")
    c_oi = col("OPENINT", "OPENINTEREST", "OI")
    c_close = col("CLOSE", "CLOSEPRICE")
    if not (c_sym and c_oi):
        return None
    best = None
    for row in reader:
        if str(row.get(c_sym) or "").strip().upper() != symbol.upper():
            continue
        inst = str(row.get(c_inst) or "").upper() if c_inst else ""
        if inst and "FUT" not in inst:
            continue
        exp_raw = str(row.get(c_exp) or "").strip()
        exp_dt = None
        for fmt in ("%d-%b-%Y", "%d%b%Y", "%Y-%m-%d", "%d-%m-%Y"):
            try:
                exp_dt = _dt.strptime(exp_raw, fmt).date()
                break
            except Exception:
                pass
        try:
            oi_val = float(str(row.get(c_oi)).replace(",", ""))
        except Exception:
            continue
        cand = {"symbol": symbol.upper(), "expiry": exp_raw, "expiryDate": exp_dt.isoformat() if exp_dt else None,
                "openInterest": int(oi_val)}
        try:
            cand["close"] = float(str(row.get(c_close)).replace(",", "")) if c_close else None
        except Exception:
            cand["close"] = None
        if exp_dt is None:
            if best is None:
                best = cand
        elif on_date is None or exp_dt >= on_date:
            if best is None or (best.get("expiryDate") and exp_dt.isoformat() < best["expiryDate"]) or not best.get("expiryDate"):
                best = cand
    return best


def _bhavcopy_day(kind, day, symbol):
    """Download+parse one day's bhavcopy (cached per date+kind), returns row or None."""
    cache_path = os.path.join(BUILD, "bhavcopy", f"{kind}_{day.isoformat()}.json")
    data = None
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = None
    if data is None:
        text, last_err = None, None
        for url in _bhavcopy_urls(kind, day):
            try:
                text = _download_bytes(url)
                break
            except Exception as e:
                last_err = e
        if text is None:
            raise RuntimeError(f"bhavcopy download failed ({last_err})")
        # store only the extracted single-symbol-free full parse is heavy; cache raw text
        data = {"text_head": text[:0], "_raw_len": len(text)}
        try:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            raw_path = cache_path + ".csv"
            with open(raw_path, "w", encoding="utf-8", errors="ignore") as f:
                f.write(text)
            data = {"raw": raw_path}
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception:
            pass
    raw_path = data.get("raw") if isinstance(data, dict) else None
    if raw_path and os.path.exists(raw_path):
        with open(raw_path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
        if kind == "eq":
            return parse_delivery_row(text, symbol)
        return parse_futures_oi_row(text, symbol, on_date=day)
    return None


def fetch_official_eod(symbol, max_days_back=7):
    """Latest available official EOD delivery% + futures OI for symbol (walk back trading days)."""
    from datetime import datetime as _dt, timedelta as _td
    today = _dt.now().date()
    result = {"symbol": symbol.upper(), "delivery": None, "futuresOi": None, "triedDays": []}
    day = today
    checked = 0
    while checked < max_days_back:
        if day.weekday() >= 5:  # weekend
            day -= _td(days=1)
            continue
        result["triedDays"].append(day.isoformat())
        checked += 1
        if result["delivery"] is None:
            try:
                row = _bhavcopy_day("eq", day, symbol)
                if row:
                    row["date"] = day.isoformat()
                    result["delivery"] = row
            except Exception:
                pass
        if result["futuresOi"] is None:
            try:
                row = _bhavcopy_day("fo", day, symbol)
                if row:
                    row["date"] = day.isoformat()
                    result["futuresOi"] = row
            except Exception:
                pass
        if result["delivery"] and result["futuresOi"]:
            break
        day -= _td(days=1)
    result["available"] = bool(result["delivery"] or result["futuresOi"])
    if not result["available"]:
        result["reason"] = ("Official bhavcopy archives reachable nahi hue is network/IP se "
                            "(404/HTML bot-wall — live-tested). Code patterns ready hain; "
                            "jis network se archives khulte hain wahan automatic chalega.")
    return result
