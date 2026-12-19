"""
FlowBoard Free v2 — free F&O intraday scanner (educational tool, not advice).

Free features: Yahoo-feed scan (~187 stocks), transparent score, VWAP gate,
order-block zones, sector pulse, per-stock backtest, watchlist/paper journal,
PWA, browser + Telegram alerts, optional live OI (your free Dhan/Angel keys).
Run:  python app.py   ->  http://127.0.0.1:8765
"""
import json
import os
import re
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

from flask import Flask, jsonify, request, send_from_directory

from universe import UNIVERSE
import config_store
import indicators
import market_data
import oi_providers
import state_store
from telegram_alerts import send_telegram, telegram_configured

STATIC = os.path.join(BASE, "static")
BUILD = os.path.join(os.path.dirname(BASE), "build")
CACHE_FILE = os.path.join(BUILD, "scan_cache.json")
ALERTS_FILE = os.path.join(BUILD, "alerts.json")
IST = timezone(timedelta(hours=5, minutes=30))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/146 Safari/537.36"
SCAN_TTL = 180

app = Flask(__name__, static_folder=STATIC)
_cache = {"ts": 0, "data": None}
_lock = threading.Lock()


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def fetch_json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def yahoo_chart(symbol, rng="1d", interval="5m"):
    """Candles via market_data: raw Yahoo chart API -> yfinance fallback,
    with global rate-limiting, retry/backoff and disk cache (no login needed)."""
    return market_data.fetch_candles(symbol, rng, interval)


def vwap_of(candles):
    pv = vol = 0.0
    for c in candles:
        tp = (c["h"] + c["l"] + c["c"]) / 3.0
        pv += tp * c["v"]
        vol += c["v"]
    return (pv / vol) if vol > 0 else None


def scan_one(item):
    sym, sector = item
    try:
        meta, candles = yahoo_chart(f"{sym}.NS", "1d", "5m")
        if not candles:
            return None
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        ltp = candles[-1]["c"]
        if not prev:
            return None
        pct = (ltp / float(prev) - 1) * 100
        vwap = vwap_of(candles)
        hi = max(c["h"] for c in candles)
        lo = min(c["l"] for c in candles)
        return {
            "symbol": sym, "sector": sector, "ltp": round(ltp, 2),
            "pct": round(pct, 2), "prevClose": float(prev),
            "high": round(hi, 2), "low": round(lo, 2),
            "open": round(candles[0]["o"], 2),
            "vwap": round(vwap, 2) if vwap else None,
            "vwapDist": round((ltp / vwap - 1) * 100, 2) if vwap else None,
            "volume": int(sum(c["v"] for c in candles)),
            "oi": None, "oiPct": None, "buildup": None,
            "_rangePos": ((ltp - lo) / (hi - lo)) if hi > lo else 0.5,
        }
    except Exception:
        return None


def index_quotes():
    """NSE official indices first (no login); Yahoo ^NSEI/^INDIAVIX fallback."""
    try:
        nse = market_data.NSE.indices()
    except Exception:
        nse = None
    if nse and nse.get("NIFTY 50"):
        def conv(d):
            return {"ltp": d["ltp"], "pct": d["pct"], "vwap": None} if d else None
        return {"nifty": conv(nse.get("NIFTY 50")), "indiaVix": conv(nse.get("INDIA VIX")),
                "indexSource": "NSE official public API (allIndices, no login)"}
    return {"nifty": index_quote("^NSEI"), "indiaVix": index_quote("^INDIAVIX"),
            "indexSource": "Yahoo fallback (NSE public API unavailable right now)"}


def index_quote(yahoo_sym):
    try:
        meta, candles = yahoo_chart(yahoo_sym, "1d", "15m")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        ltp = candles[-1]["c"] if candles else meta.get("regularMarketPrice")
        if not prev or not ltp:
            return None
        vwap = vwap_of(candles)
        return {"ltp": round(float(ltp), 2), "pct": round((float(ltp) / float(prev) - 1) * 100, 2),
                "vwap": round(vwap, 2) if vwap else None}
    except Exception:
        return None


def score_for(row, sector_pct, side, with_oi=False):
    """Transparent score. v1 (no OI): Momentum40+VWAP25+Range15+Sector20.
    v2 (OI available): Momentum30+VWAP20+Range10+Sector15+OI25. Both 0-100."""
    sgn = 1 if side == "bull" else -1
    vd = row["vwapDist"] if row["vwapDist"] is not None else 0.0
    if with_oi:
        mom = clamp(sgn * row["pct"] / 4.0, -1, 1) * 30
        vwap_p = clamp(sgn * vd / 1.5, -1, 1) * 20
        rng = (row["_rangePos"] if side == "bull" else (1 - row["_rangePos"])) * 10
        sec = clamp(sgn * sector_pct / 1.5, -1, 1) * 15
        # OI confirmation is price-sign adjusted: OI rising on a down-move confirms the bear side
        # (short build-up), OI rising on an up-move confirms the bull side (long build-up).
        price_sign = 1 if row["pct"] >= 0 else -1
        oi_p = oi_providers.oi_score_component(sgn * price_sign * (row["oiPct"] or 0.0))
        total = round(mom + vwap_p + rng + sec + oi_p, 1)
        return total, {"momentum": round(mom, 1), "vwap": round(vwap_p, 1),
                       "rangePos": round(rng, 1), "sector": round(sec, 1), "oi": oi_p}, 2
    mom = clamp(sgn * row["pct"] / 4.0, -1, 1) * 40
    vwap_p = clamp(sgn * vd / 1.5, -1, 1) * 25
    rng = (row["_rangePos"] if side == "bull" else (1 - row["_rangePos"])) * 15
    sec = clamp(sgn * sector_pct / 1.5, -1, 1) * 20
    total = round(mom + vwap_p + rng + sec, 1)
    return total, {"momentum": round(mom, 1), "vwap": round(vwap_p, 1),
                   "rangePos": round(rng, 1), "sector": round(sec, 1)}, 1


def attach_oi(rows, bull, bear):
    """Fetch live OI for board candidates only (rate-limit friendly). Mutates rows."""
    provider = oi_providers.chosen_provider()
    info = {"provider": provider, "attached": 0, "errors": 0}
    if provider == "none":
        return info
    cand = {}
    for r in bull + bear:
        cand[r["symbol"]] = r
    if provider == "nse":
        # Public NSE option chain is often bot-blocked; probe only a few symbols per scan.
        cand = dict(list(cand.items())[:12])

    def job(sym):
        total, prov = oi_providers.fetch_oi(sym)
        return sym, total, prov

    try:
        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(lambda s: _safe_oi(s), cand.keys()))
    except Exception:
        results = []
    for sym, total in results:
        if not total:
            info["errors"] += 1
            continue
        row = cand.get(sym)
        if not row:
            continue
        oi_pct = oi_providers.record_oi(sym, total)
        row["oi"] = int(total)
        row["oiPct"] = oi_pct
        row["buildup"] = oi_providers.classify_buildup(row["pct"], oi_pct)
        info["attached"] += 1
        info["provider"] = provider
    # re-score attached rows with OI weights, keep _rangePos for computation
    for r in cand.values():
        if r.get("oi") is not None:
            sp = r.get("sectorPct", 0)
            r["bullScore"], r["bullBreakdown"], ver = score_for(r, sp, "bull", with_oi=True)
            r["bearScore"], r["bearBreakdown"], _ = score_for(r, sp, "bear", with_oi=True)
            r["scoreVersion"] = ver
    return info


def _safe_oi(sym):
    try:
        total, _prov = oi_providers.fetch_oi(sym)
        return sym, total
    except Exception:
        return sym, None


def do_scan():
    with ThreadPoolExecutor(max_workers=16) as ex:
        rows = [r for r in ex.map(scan_one, UNIVERSE) if r]
    sec_sum, sec_cnt = {}, {}
    for r in rows:
        sec_sum[r["sector"]] = sec_sum.get(r["sector"], 0) + r["pct"]
        sec_cnt[r["sector"]] = sec_cnt.get(r["sector"], 0) + 1
    sectors = [{"sector": s, "avgPct": round(sec_sum[s] / sec_cnt[s], 2), "count": sec_cnt[s]}
               for s in sec_sum]
    sectors.sort(key=lambda x: x["avgPct"], reverse=True)
    sec_avg = {s["sector"]: s["avgPct"] for s in sectors}
    for r in rows:
        sp = sec_avg.get(r["sector"], 0)
        r["sectorPct"] = sp
        r["bullScore"], r["bullBreakdown"], v1 = score_for(r, sp, "bull")
        r["bearScore"], r["bearBreakdown"], _ = score_for(r, sp, "bear")
        r["scoreVersion"] = v1
        if r["buildup"] is None:
            if r["pct"] >= 0.5 and (r["vwapDist"] or 0) > 0:
                r["tag"] = "LONG MOMENTUM"
            elif r["pct"] <= -0.5 and (r["vwapDist"] or 0) < 0:
                r["tag"] = "SHORT MOMENTUM"
            else:
                r["tag"] = "NO TRADE ZONE"
    bull = sorted(rows, key=lambda x: x["bullScore"], reverse=True)[:20]
    bear = sorted(rows, key=lambda x: x["bearScore"], reverse=True)[:20]
    oi_info = attach_oi(rows, bull, bear)
    if oi_info["attached"]:
        bull = sorted(rows, key=lambda x: x["bullScore"], reverse=True)[:20]
        bear = sorted(rows, key=lambda x: x["bearScore"], reverse=True)[:20]
        for r in bull + bear:
            if r.get("buildup") and r["buildup"] != "OI UNAVAILABLE":
                r["tag"] = r["buildup"]
    # score history + rank deltas vs previous scan (persistent: file or Postgres via DATABASE_URL)
    try:
        hist = state_store.get_json("score_history", []) or []
        last = hist[-1] if hist else None
        bull_rank_now = {x["symbol"]: i + 1 for i, x in enumerate(bull)}
        if last and last.get("scores"):
            prev_rank = last.get("bullRank") or {}
            for r in rows:
                ps = last["scores"].get(r["symbol"])
                r["prevScore"] = ps
                r["scoreDelta"] = round(r["bullScore"] - ps, 1) if ps is not None else None
                pr = prev_rank.get(r["symbol"])
                cr = bull_rank_now.get(r["symbol"])
                r["rankDelta"] = (pr - cr) if (pr and cr) else None
        hist.append({"ts": int(time.time()),
                     "scores": {r["symbol"]: r["bullScore"] for r in rows},
                     "bullRank": bull_rank_now})
        state_store.set_json("score_history", hist[-24:])
    except Exception:
        pass
    for r in rows:
        r.pop("_rangePos", None)
    # _rangePos deleted AFTER attach_oi (needs it) — but board rows above used it already.
    breadth = {
        "bullish": sum(1 for r in rows if r["pct"] > 0.15),
        "bearish": sum(1 for r in rows if r["pct"] < -0.15),
        "flat": sum(1 for r in rows if -0.15 <= r["pct"] <= 0.15),
    }
    data = {
        "ts": int(time.time()),
        "source": "Yahoo Finance chart API (free, unofficial; may be delayed)",
        "scanned": len(rows),
        "market": index_quotes(),
        "breadth": breadth, "sectors": sectors,
        "bullTop20": bull, "bearTop20": bear,
        "oi": oi_info,
        "all": sorted(rows, key=lambda x: abs(x["pct"]), reverse=True),
    }
    return data


def get_scan(force=False):
    now = time.time()
    with _lock:
        if not force and _cache["data"] and now - _cache["ts"] < SCAN_TTL:
            return _cache["data"]
    data = do_scan()
    with _lock:
        _cache["ts"] = time.time()
        _cache["data"] = data
    try:
        os.makedirs(BUILD, exist_ok=True)
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass
    triggered = check_alerts(data)
    if triggered:
        data["alertsTriggered"] = triggered
    return data


# ---- alerts ---------------------------------------------------------------
ALERT_KINDS = {"vwap_above", "vwap_below", "price_above", "price_below", "top_bull_3", "top_bear_3"}


def load_alerts():
    try:
        return state_store.get_json("alerts", []) or []
    except Exception:
        return []


def save_alerts(alerts):
    state_store.set_json("alerts", alerts)


def evaluate_alert(alert, row, bull3, bear3):
    """Pure trigger evaluation (unit-tested). Returns condition-met bool."""
    if row is None:
        return False
    kind = alert.get("kind")
    if kind == "vwap_above":
        return row.get("vwapDist") is not None and row["vwapDist"] > 0
    if kind == "vwap_below":
        return row.get("vwapDist") is not None and row["vwapDist"] < 0
    if kind == "price_above":
        return row.get("ltp") is not None and float(alert.get("value") or 0) > 0 and row["ltp"] >= float(alert["value"])
    if kind == "price_below":
        return row.get("ltp") is not None and float(alert.get("value") or 0) > 0 and row["ltp"] <= float(alert["value"])
    if kind == "top_bull_3":
        return row["symbol"] in bull3
    if kind == "top_bear_3":
        return row["symbol"] in bear3
    return False


def check_alerts(data):
    alerts = load_alerts()
    if not alerts:
        return []
    rows = {r["symbol"]: r for r in data.get("all", [])}
    bull3 = {r["symbol"] for r in data.get("bullTop20", [])[:3]}
    bear3 = {r["symbol"] for r in data.get("bearTop20", [])[:3]}
    now = time.time()
    fired, changed = [], False
    for a in alerts:
        row = rows.get(a.get("symbol", ""))
        cond = evaluate_alert(a, row, bull3, bear3)
        prev = a.get("_state")
        if cond and prev is not True and now >= a.get("coolUntil", 0):
            msg = (f"FlowBoard alert\n{a['symbol']} · {a['kind']}\n"
                   f"LTP ₹{row.get('ltp')} ({row.get('pct')}%)"
                   + (f" · VWAP dist {row.get('vwapDist')}%" if row.get("vwapDist") is not None else "")
                   + (f"\nOI: {row.get('buildup')} ({row.get('oiPct')}%)" if row.get("buildup") else ""))
            ok, detail = send_telegram(msg)
            try:
                send_push_all(msg)
            except Exception:
                pass
            a["coolUntil"] = now + 3600
            a["lastFired"] = int(now)
            a["lastResult"] = "telegram: " + detail
            fired.append({"symbol": a["symbol"], "kind": a["kind"], "telegram": ok})
            changed = True
        if prev != cond:
            a["_state"] = cond
            changed = True
    if changed:
        try:
            save_alerts(alerts)
        except Exception:
            pass
    return fired


# ---- chart helpers ----------------------------------------------------------
def ema_series(closes, period):
    out, k, prev = [], 2 / (period + 1), None
    for i, c in enumerate(closes):
        if i < period - 1:
            out.append(None)
            continue
        if prev is None:
            prev = sum(closes[i - period + 1:i + 1]) / period
        else:
            prev = c * k + prev * (1 - k)
        out.append(round(prev, 2))
    return out


def detect_order_blocks(candles):
    zones = []
    n = len(candles)
    for i in range(2, n - 2):
        c = candles[i]
        rng = max(c["h"] - c["l"], 1e-9)
        prior_hi = max(x["h"] for x in candles[max(0, i - 2):i + 1])
        prior_lo = min(x["l"] for x in candles[max(0, i - 2):i + 1])
        if c["c"] < c["o"]:
            for j in range(i + 1, min(i + 4, n)):
                d = candles[j]
                if d["c"] > prior_hi and d["c"] > d["o"] and (d["c"] - d["o"]) >= 0.8 * rng:
                    zones.append({"type": "bullish", "startIdx": i, "top": round(c["h"], 2),
                                  "bottom": round(c["l"], 2), "strength": round((d["c"] - d["o"]) / rng, 2),
                                  "t": c["t"]})
                    break
        if c["c"] > c["o"]:
            for j in range(i + 1, min(i + 4, n)):
                d = candles[j]
                if d["c"] < prior_lo and d["c"] < d["o"] and (d["o"] - d["c"]) >= 0.8 * rng:
                    zones.append({"type": "bearish", "startIdx": i, "top": round(c["h"], 2),
                                  "bottom": round(c["l"], 2), "strength": round((d["o"] - d["c"]) / rng, 2),
                                  "t": c["t"]})
                    break
    return [z for z in zones if z["type"] == "bullish"][-4:] + [z for z in zones if z["type"] == "bearish"][-4:]


def sr_levels(candles, ltp):
    highs, lows, w = [], [], 5
    for i in range(w, len(candles) - w):
        window = candles[i - w:i + w + 1]
        if candles[i]["h"] == max(x["h"] for x in window):
            highs.append(round(candles[i]["h"], 2))
        if candles[i]["l"] == min(x["l"] for x in window):
            lows.append(round(candles[i]["l"], 2))
    return (sorted(set(l for l in lows if l < ltp), reverse=True)[:3],
            sorted(set(h for h in highs if h > ltp))[:3])


# ---- routes -----------------------------------------------------------------
@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(STATIC, "manifest.webmanifest")


@app.get("/sw.js")
def service_worker():
    return send_from_directory(STATIC, "sw.js")


@app.get("/icons/<path:name>")
def icons(name):
    return send_from_directory(os.path.join(STATIC, "icons"), name)


@app.get("/api/health")
def health():
    st = config_store.status()
    return jsonify({"ok": True, "version": 2, "universe": len(UNIVERSE),
                    "cachedAt": _cache["ts"] or None, "source": "Yahoo Finance chart API (free)",
                    "oiProvider": oi_providers.chosen_provider(),
                    "telegram": st["telegram"]["configured"],
                    "push": st.get("push", {}).get("configured", False),
                    "databaseBackend": state_store.backend_name(),
                    "dataProviders": {"yahooRaw": True, "yfinance": market_data.yfinance_available(),
                                      "nsePublic": True, "rateLimit": "global limiter + retry/backoff + disk candle cache"}})


@app.get("/api/settings")
def api_settings_get():
    return jsonify({**config_store.status(), "databaseBackend": state_store.backend_name()})


@app.post("/api/settings")
def api_settings_post():
    body = request.get_json(silent=True) or {}
    updates = {k: v for k, v in body.items() if k in config_store.KEYS and v not in (None, "")}
    if not updates:
        return jsonify({"error": "koi valid key field nahi mili"}), 400
    config_store.save_settings(updates)
    return jsonify({**config_store.status(), "databaseBackend": state_store.backend_name()})


@app.post("/api/telegram/test")
def api_telegram_test():
    if not telegram_configured():
        return jsonify({"ok": False, "configured": False,
                        "error": "Pehle Settings me Telegram bot token + chat id dalo (free: @BotFather)."}), 400
    ok, detail = send_telegram("FlowBoard Free test alert — sab sahi hai ✅\nBot connected hai.")
    return jsonify({"ok": ok, "detail": detail})


@app.get("/api/alerts")
def api_alerts_get():
    out = []
    for a in load_alerts():
        out.append({k: a.get(k) for k in ("id", "symbol", "kind", "value", "lastFired", "lastResult")})
    return jsonify({"alerts": out, "telegramConfigured": telegram_configured()})


@app.post("/api/alerts")
def api_alerts_post():
    body = request.get_json(silent=True) or {}
    sym = (body.get("symbol") or "").upper().strip()
    kind = body.get("kind") or ""
    if not re.fullmatch(r"[A-Z0-9&.\-]{1,20}", sym or "") or kind not in ALERT_KINDS:
        return jsonify({"error": "symbol/kind sahi nahi"}), 400
    try:
        val = float(body.get("value")) if body.get("value") not in (None, "") else None
    except Exception:
        return jsonify({"error": "value number hona chahiye"}), 400
    if kind.startswith("price_") and not val:
        return jsonify({"error": "price alert ke liye value zaroori hai"}), 400
    alerts = load_alerts()
    alerts.append({"id": uuid.uuid4().hex[:8], "symbol": sym, "kind": kind, "value": val,
                   "_state": None, "coolUntil": 0})
    save_alerts(alerts)
    return jsonify({"ok": True, "alerts": len(alerts)})


@app.delete("/api/alerts/<aid>")
def api_alerts_delete(aid):
    alerts = [a for a in load_alerts() if a.get("id") != aid]
    save_alerts(alerts)
    return jsonify({"ok": True, "alerts": len(alerts)})


@app.get("/api/scan")
def api_scan():
    force = request.args.get("refresh") == "1"
    try:
        return jsonify(get_scan(force=force))
    except Exception as e:
        return jsonify({"error": str(e)}), 502


def valid_symbol():
    sym = (request.args.get("symbol") or "").upper().strip()
    return sym if re.fullmatch(r"[A-Z0-9&.\-]{1,20}", sym or "") else None


@app.get("/api/stock")
def api_stock():
    sym = valid_symbol()
    if not sym:
        return jsonify({"error": "invalid symbol"}), 400
    interval = request.args.get("interval", "15m")
    if interval not in ("1m", "5m", "15m", "1d"):
        interval = "15m"
    rng = "6mo" if interval == "1d" else "5d"
    try:
        meta, candles = yahoo_chart(f"{sym}.NS", rng, interval)
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    if not candles:
        return jsonify({"error": "no candles"}), 404
    closes = [c["c"] for c in candles]
    vwap_series, pv, vol, cur_day = [], 0.0, 0.0, None
    for c in candles:
        day = datetime.fromtimestamp(c["t"], IST).date()
        if day != cur_day:
            cur_day, pv, vol = day, 0.0, 0.0
        tp = (c["h"] + c["l"] + c["c"]) / 3
        pv += tp * c["v"]
        vol += c["v"]
        vwap_series.append(round(pv / vol, 2) if vol > 0 else None)
    ltp = closes[-1]
    supports, resistances = sr_levels(candles, ltp)
    rsi_s = indicators.rsi_series(closes, 14)
    atr_s = indicators.atr_series(candles, 14)
    atr_last = next((x for x in reversed(atr_s) if x is not None), None)
    macd_s, signal_s, hist_s = indicators.macd_series(closes)
    plan = indicators.build_trade_plan(ltp, vwap_series[-1] if vwap_series else None, atr_last)
    return jsonify({
        "symbol": sym, "ltp": round(ltp, 2),
        "candles": candles, "vwap": vwap_series,
        "ema9": ema_series(closes, 9), "ema20": ema_series(closes, 20),
        "rsi": rsi_s, "atr": atr_s, "atrLast": atr_last,
        "macd": macd_s, "macdSignal": signal_s, "macdHist": hist_s,
        "fvg": indicators.detect_fvg(candles),
        "sweeps": indicators.detect_liquidity_sweeps(candles),
        "tradePlan": plan,
        "zones": detect_order_blocks(candles),
        "supports": supports, "resistances": resistances,
        "aboveVwap": bool(vwap_series[-1] and ltp > vwap_series[-1]),
        "note": "Order-block rule: opposite-colour origin candle followed within 3 candles by displacement breaking its prior swing, body >= 0.8x origin range. FVG = 3-candle imbalance (low[i]>high[i-2] bullish). Sweep = wick beyond prior-10 swing, close back inside. Educational models, not institutional data.",
    })


@app.get("/api/backtest")
def api_backtest():
    sym = valid_symbol()
    if not sym:
        return jsonify({"error": "invalid symbol"}), 400
    mode = (request.args.get("mode") or "daily").lower()

    def _f(name, default):
        try:
            return float(request.args.get(name, default))
        except Exception:
            return default

    sl_pct, rr, cost_pct = _f("sl", 1.0), _f("rr", 2.0), _f("cost", 0.10)
    if mode == "intraday":
        try:
            _, candles = yahoo_chart(f"{sym}.NS", "5d", "5m")
        except Exception as e:
            return jsonify({"error": str(e)}), 502
        vwaps, pv, vol, cur, day_last = [], 0.0, 0.0, None, {}
        for idx, c in enumerate(candles):
            d = datetime.fromtimestamp(c["t"], IST).date()
            if d != cur:
                cur, pv, vol = d, 0.0, 0.0
            tp = (c["h"] + c["l"] + c["c"]) / 3
            pv += tp * c["v"]
            vol += c["v"]
            vwaps.append(pv / vol if vol else None)
            day_last[d] = idx

        def sig(i, cs):
            if i < 1 or vwaps[i] is None or vwaps[i - 1] is None:
                return None
            if datetime.fromtimestamp(cs[i]["t"], IST).date() != datetime.fromtimestamp(cs[i - 1]["t"], IST).date():
                return None
            if cs[i - 1]["c"] <= vwaps[i - 1] and cs[i]["c"] > vwaps[i] and cs[i]["c"] > cs[i]["o"]:
                return "long"
            if cs[i - 1]["c"] >= vwaps[i - 1] and cs[i]["c"] < vwaps[i] and cs[i]["c"] < cs[i]["o"]:
                return "short"
            return None

        def same_day(idx):
            return day_last.get(datetime.fromtimestamp(candles[idx]["t"], IST).date(), idx)

        sl_agg, ss_agg, trades_sim = indicators.simulate_sl_target(
            candles, sig, sl_pct=sl_pct, rr=rr, cost_pct=cost_pct, max_hold_bars=75, same_day_exit=same_day)
        recent = [{**t, "date": datetime.fromtimestamp(t["t"], IST).strftime("%m-%d %H:%M")} for t in trades_sim[-10:][::-1]]
        return jsonify({"symbol": sym, "mode": "intraday", "bars": len(candles),
                        "params": {"slPct": sl_pct, "rr": rr, "costPct": cost_pct},
                        "rule": "Intraday 5m VWAP-cross entry, SL/Target simulation, same-day exit, SL-first if both touch in a candle, charges subtracted.",
                        "sim": {"long": sl_agg, "short": ss_agg}, "recentTrades": recent})
    try:
        _, candles = yahoo_chart(f"{sym}.NS", "6mo", "1d")
    except Exception as e:
        return jsonify({"error": str(e)}), 502
    closes = [c["c"] for c in candles]
    ema20 = ema_series(closes, 20)
    stats = {"long": [], "short": []}
    trades = []
    for i in range(20, len(candles) - 1):
        c, prev = candles[i], candles[i - 1]
        if ema20[i] is None or prev["c"] == 0:
            continue
        pct = (c["c"] / prev["c"] - 1) * 100
        nxt = (candles[i + 1]["c"] / c["c"] - 1) * 100
        side = None
        if c["c"] > ema20[i] and pct >= 0.8 and c["c"] > c["o"]:
            side, pnl = "long", nxt
        elif c["c"] < ema20[i] and pct <= -0.8 and c["c"] < c["o"]:
            side, pnl = "short", -nxt
        if side:
            stats[side].append(pnl)
            trades.append({"date": datetime.fromtimestamp(c["t"], IST).strftime("%Y-%m-%d"),
                           "side": side, "entry": round(c["c"], 2), "nextDayPct": round(pnl, 2)})

    def agg(v):
        if not v:
            return {"signals": 0}
        wins = [x for x in v if x > 0]
        return {"signals": len(v), "winPct": round(len(wins) / len(v) * 100, 1),
                "avgNextDayPct": round(sum(v) / len(v), 2),
                "avgWinPct": round(sum(wins) / len(wins), 2) if wins else 0,
                "avgLossPct": round(sum(x for x in v if x <= 0) / max(1, len(v) - len(wins)), 2)}

    def _daily_sig(i, cs):
        if i < 20 or ema20[i] is None or cs[i - 1]["c"] == 0:
            return None
        pct_d = (cs[i]["c"] / cs[i - 1]["c"] - 1) * 100
        if cs[i]["c"] > ema20[i] and pct_d >= 0.8 and cs[i]["c"] > cs[i]["o"]:
            return "long"
        if cs[i]["c"] < ema20[i] and pct_d <= -0.8 and cs[i]["c"] < cs[i]["o"]:
            return "short"
        return None

    sim_long, sim_short, sim_trades = indicators.simulate_sl_target(
        candles, _daily_sig, sl_pct=sl_pct, rr=rr, cost_pct=cost_pct, max_hold_bars=5)
    sim_recent = [{"date": datetime.fromtimestamp(t["t"], IST).strftime("%Y-%m-%d"),
                   "side": t["side"], "entry": t["entry"], "exit": t["exit"],
                   "reason": t["reason"], "pnlPct": t["pnlPct"]} for t in sim_trades[-10:][::-1]]
    return jsonify({"symbol": sym, "mode": "daily", "bars": len(candles),
                    "params": {"slPct": sl_pct, "rr": rr, "costPct": cost_pct},
                    "rule": "Long: close>EMA20, day>=+0.8%, green candle -> measure next-day close. Short mirrored. Past sample, not a promise. sim = SL/Target model with charges.",
                    "long": agg(stats["long"]), "short": agg(stats["short"]),
                    "sim": {"long": sim_long, "short": sim_short},
                    "simTrades": sim_recent,
                    "recentTrades": trades[-10:][::-1]})


@app.get("/api/delivery")
def api_delivery():
    """Official EOD delivery% + futures OI from NSE/BSE bhavcopy archives (no login)."""
    sym = valid_symbol()
    if not sym:
        return jsonify({"error": "invalid symbol"}), 400
    return jsonify(market_data.fetch_official_eod(sym))


@app.get("/api/confluence")
def api_confluence():
    """Multi-timeframe alignment: 5m + 15m + daily close vs EMA20 (& VWAP intraday)."""
    sym = valid_symbol()
    if not sym:
        return jsonify({"error": "invalid symbol"}), 400
    tfs = []
    total = 0
    for label, rng, interval in (("5m", "5d", "5m"), ("15m", "5d", "15m"), ("Daily", "6mo", "1d")):
        try:
            _, candles = yahoo_chart(f"{sym}.NS", rng, interval)
            closes = [c["c"] for c in candles]
            ema = indicators.ema_series(closes, 20)
            last, e20 = closes[-1], ema[-1]
            above_ema = bool(e20 is not None and last > e20)
            score = 1 if above_ema else (-1 if e20 is not None else 0)
            detail = f"close {last:.2f} vs EMA20 {e20}"
            if interval != "1d":
                last_day = datetime.fromtimestamp(candles[-1]["t"], IST).date()
                today_cs = [c for c in candles if datetime.fromtimestamp(c["t"], IST).date() == last_day]
                vw = vwap_of(today_cs)
                if vw:
                    above_vw = last > vw
                    detail += f" · VWAP {vw:.2f} ({'above' if above_vw else 'below'})"
                    score = (1 if (above_ema and above_vw) else (-1 if (not above_ema and not above_vw) else 0))
            total += score
            tfs.append({"tf": label, "score": score, "detail": detail})
        except Exception as e:
            tfs.append({"tf": label, "score": 0, "detail": f"error: {str(e)[:100]}"})
    label = ("STRONG BULLISH" if total == 3 else "BULLISH" if total > 0 else
             "STRONG BEARISH" if total == -3 else "BEARISH" if total < 0 else "MIXED / NO CONFLUENCE")
    return jsonify({"symbol": sym, "confluenceScore": total, "label": label, "timeframes": tfs})


@app.get("/api/optionstats")
def api_optionstats():
    """PCR + Max-Pain from option chain: broker provider (Dhan/Angel free keys) or NSE public."""
    sym = valid_symbol()
    if not sym:
        return jsonify({"error": "invalid symbol"}), 400
    rows, provider = None, None
    try:
        rows, provider = oi_providers.option_snapshot(sym)
    except Exception:
        try:
            rows = market_data.NSE.option_rows(sym)
            provider = "nse-public" if rows else None
        except Exception:
            rows = None
    if not rows:
        return jsonify({"symbol": sym, "available": False,
                        "reason": "Option chain nahi mila — free Dhan/Angel keys Settings me dalo (reliable), "
                                  "ya NSE public endpoint is IP se bot-blocked hai."})
    stats = indicators.pcr_maxpain(rows)
    spot = None
    try:
        _, cs = yahoo_chart(f"{sym}.NS", "1d", "5m")
        spot = cs[-1]["c"] if cs else None
    except Exception:
        pass
    atm = rows
    if spot:
        atm = sorted(rows, key=lambda r: abs(r["strike"] - spot))[:11]
        atm = sorted(atm, key=lambda r: r["strike"])
    return jsonify({"symbol": sym, "available": True, "provider": provider, "spot": spot,
                    "pcr": stats["pcr"] if stats else None, "maxPain": stats["maxPain"] if stats else None,
                    "totalCeOI": stats["totalCeOI"] if stats else None, "totalPeOI": stats["totalPeOI"] if stats else None,
                    "atmStrikes": atm})


def _vapid_keys():
    """(public_b64url, private_der_b64url, subject) — auto-generated once and persisted."""
    import base64 as _b64
    cfg = config_store.get_config()
    if cfg.get("VAPID_PUBLIC_KEY") and cfg.get("VAPID_PRIVATE_KEY"):
        return cfg["VAPID_PUBLIC_KEY"], cfg["VAPID_PRIVATE_KEY"], cfg.get("VAPID_SUBJECT") or "mailto:flowboard@localhost"
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        key = ec.generate_private_key(ec.SECP256R1())
        priv_der = key.private_bytes(serialization.Encoding.DER,
                                     serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        pub_bytes = key.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint)
        enc = lambda b: _b64.urlsafe_b64encode(b).decode().rstrip("=")
        pub, priv = enc(pub_bytes), enc(priv_der)
        subject = cfg.get("VAPID_SUBJECT") or "mailto:flowboard@localhost"
        config_store.save_settings({"VAPID_PUBLIC_KEY": pub, "VAPID_PRIVATE_KEY": priv, "VAPID_SUBJECT": subject})
        return pub, priv, subject
    except Exception:
        return None


def send_push_all(text):
    subs = state_store.get_json("push_subs", []) or []
    if not subs:
        return 0
    keys = _vapid_keys()
    if not keys:
        return 0
    _pub, priv_b64, subject = keys
    try:
        import base64 as _b64
        from cryptography.hazmat.primitives import serialization
        from pywebpush import webpush
        der = _b64.urlsafe_b64decode(priv_b64 + "=" * (-len(priv_b64) % 4))
        priv_obj = serialization.load_der_private_key(der, password=None)
    except Exception:
        return 0
    payload = json.dumps({"title": "FlowBoard Free alert", "body": str(text)[:300]})
    sent, kept = 0, []
    for sub in subs:
        try:
            webpush(subscription_info=sub, data=payload, vapid_private_key=priv_obj,
                    vapid_claims={"sub": subject}, timeout=10)
            sent += 1
            kept.append(sub)
        except Exception as e:
            if "410" not in str(e):
                kept.append(sub)
    if len(kept) != len(subs):
        state_store.set_json("push_subs", kept)
    return sent


@app.get("/api/push/key")
def api_push_key():
    keys = _vapid_keys()
    if not keys:
        return jsonify({"configured": False, "publicKey": None,
                        "reason": "VAPID keys generate nahi ho payin (cryptography chahiye)."})
    return jsonify({"configured": True, "publicKey": keys[0]})


@app.post("/api/push/subscribe")
def api_push_subscribe():
    body = request.get_json(silent=True) or {}
    sub = body.get("subscription") or body
    if not isinstance(sub, dict) or not sub.get("endpoint"):
        return jsonify({"error": "invalid subscription"}), 400
    subs = state_store.get_json("push_subs", []) or []
    subs = [s for s in subs if s.get("endpoint") != sub["endpoint"]]
    subs.append(sub)
    state_store.set_json("push_subs", subs[-20:])
    return jsonify({"ok": True, "subscriptions": min(len(subs), 20)})


@app.post("/api/push/test")
def api_push_test():
    sent = send_push_all("FlowBoard push test — notifications sahi kaam kar rahi hain ✅")
    return jsonify({"ok": sent > 0, "sent": sent,
                    "detail": "koi subscription nahi mili — pehle UI se Enable push dabao" if sent == 0 else "sent"})


@app.get("/landing")
def landing():
    return send_from_directory(STATIC, "landing.html")


@app.get("/api/options")
def api_options():
    """Options chain via yfinance (no login). Honest result: Yahoo serves no
    expiries for India .NS equities (tested 2026-12-19: RELIANCE/SWIGGY expiries=()).
    For India OI use the NSE-public/broker-key OI path in scans instead."""
    sym = valid_symbol()
    if not sym:
        return jsonify({"error": "invalid symbol"}), 400
    if not market_data.yfinance_available():
        return jsonify({"symbol": sym, "available": False,
                        "reason": "yfinance installed nahi hai — pip install yfinance karo (free, no key)."})
    try:
        import yfinance as yf
        tk = yf.Ticker(f"{sym}.NS")
        expiries = list(tk.options or [])
        if not expiries:
            return jsonify({"symbol": sym, "available": False, "expiries": [],
                            "reason": "Yahoo/yfinance India (.NS) equities ke liye options expiries nahi deta (live-tested). "
                                      "NSE public option-chain aksar bot-blocked hota hai; reliable OI ke liye free Dhan/Angel key Settings me dalo."})
        chain = tk.option_chain(expiries[0])
        def slim(df):
            cols = [c for c in ("strike", "lastPrice", "openInterest", "impliedVolatility", "inTheMoney") if c in df.columns]
            return df[cols].to_dict("records") if cols else []
        return jsonify({"symbol": sym, "available": True, "expiries": expiries[:6], "expiry": expiries[0],
                        "calls": slim(chain.calls), "puts": slim(chain.puts)})
    except Exception as e:
        return jsonify({"symbol": sym, "available": False, "reason": f"yfinance options error: {str(e)[:200]}"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    # Local default binds loopback only; hosted envs (Render etc.) set PORT/HOST.
    host = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    print(f"FlowBoard Free v2 on http://{host}:{port}  (universe={len(UNIVERSE)}, OI={oi_providers.chosen_provider()}, telegram={telegram_configured()})")
    app.run(host=host, port=port, debug=False, threaded=True)
