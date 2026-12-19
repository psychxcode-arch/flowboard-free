"""
Pure-python indicator + pattern analytics (no TA-Lib / pandas-ta dependency —
same math, zero heavy packages, unit-tested):
RSI (Wilder), ATR (Wilder), MACD, Fair Value Gaps, liquidity sweeps,
trade-plan builder, PCR / Max-Pain, and the SL/Target backtest simulator
(Backtesting.py-style outputs: winrate, expectancy, profit factor, drawdown).
All functions operate on candle dicts: {t,o,h,l,c,v}.
"""


def ema_series(values, period):
    out, k, prev = [], 2 / (period + 1), None
    for i, c in enumerate(values):
        if i < period - 1:
            out.append(None)
            continue
        if prev is None:
            prev = sum(values[i - period + 1:i + 1]) / period
        else:
            prev = c * k + prev * (1 - k)
        out.append(round(prev, 4))
    return out


def rsi_series(closes, period=14):
    out = [None] * len(closes)
    if len(closes) <= period:
        return out
    gains, losses = [], []
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_g, avg_l = sum(gains) / period, sum(losses) / period
    for i in range(period, len(closes)):
        if i > period:
            d = closes[i] - closes[i - 1]
            avg_g = (avg_g * (period - 1) + max(d, 0.0)) / period
            avg_l = (avg_l * (period - 1) + max(-d, 0.0)) / period
        if avg_l == 0:
            out[i] = 100.0 if avg_g > 0 else 50.0
        else:
            rs = avg_g / avg_l
            out[i] = round(100 - 100 / (1 + rs), 2)
    return out


def atr_series(candles, period=14):
    out = [None] * len(candles)
    if len(candles) <= period:
        return out
    trs = []
    for i in range(1, period + 1):
        c, p = candles[i], candles[i - 1]
        trs.append(max(c["h"] - c["l"], abs(c["h"] - p["c"]), abs(c["l"] - p["c"])))
    atr = sum(trs) / period
    out[period] = round(atr, 4)
    for i in range(period + 1, len(candles)):
        c, p = candles[i], candles[i - 1]
        tr = max(c["h"] - c["l"], abs(c["h"] - p["c"]), abs(c["l"] - p["c"]))
        atr = (atr * (period - 1) + tr) / period
        out[i] = round(atr, 4)
    return out


def macd_series(closes, fast=12, slow=26, signal=9):
    ef, es = ema_series(closes, fast), ema_series(closes, slow)
    line = [round(a - b, 4) if (a is not None and b is not None) else None for a, b in zip(ef, es)]
    # signal = EMA of macd line over available (non-None) values, realigned
    idx = [i for i, v in enumerate(line) if v is not None]
    sig = [None] * len(line)
    if len(idx) >= signal:
        vals = [line[i] for i in idx]
        ema_sig = ema_series(vals, signal)
        for j, i in enumerate(idx):
            sig[i] = ema_sig[j]
    hist = [round(a - b, 4) if (a is not None and b is not None) else None for a, b in zip(line, sig)]
    return line, sig, hist


def detect_fvg(candles, keep=6):
    """3-candle Fair Value Gap. Bullish: low[i] > high[i-2]. Bearish: high[i] < low[i-2].
    Zones fully traded-through afterwards are treated as filled and dropped."""
    zones = []
    n = len(candles)
    for i in range(2, n):
        a, c = candles[i - 2], candles[i]
        if c["l"] > a["h"]:
            zones.append({"type": "bullish", "startIdx": i - 1, "t": candles[i - 1]["t"],
                          "top": round(c["l"], 2), "bottom": round(a["h"], 2)})
        elif c["h"] < a["l"]:
            zones.append({"type": "bearish", "startIdx": i - 1, "t": candles[i - 1]["t"],
                          "top": round(a["l"], 2), "bottom": round(c["h"], 2)})
    live = []
    for z in zones:
        filled = False
        for c in candles[z["startIdx"] + 2:]:
            if z["type"] == "bullish" and c["l"] <= z["bottom"]:
                filled = True
                break
            if z["type"] == "bearish" and c["h"] >= z["top"]:
                filled = True
                break
        if not filled:
            live.append(z)
    return live[-keep:]


def detect_liquidity_sweeps(candles, window=10):
    """Sweep = wick beyond prior-window swing, close back inside (possible trap/raid)."""
    out = []
    for i in range(window, len(candles)):
        prior = candles[i - window:i]
        prior_hi = max(x["h"] for x in prior)
        prior_lo = min(x["l"] for x in prior)
        c = candles[i]
        if c["h"] > prior_hi and c["c"] < prior_hi:
            out.append({"t": c["t"], "side": "bearish_sweep", "price": round(c["h"], 2), "idx": i})
        elif c["l"] < prior_lo and c["c"] > prior_lo:
            out.append({"t": c["t"], "side": "bullish_sweep", "price": round(c["l"], 2), "idx": i})
    return out[-8:]


def build_trade_plan(ltp, vwap, atr):
    """Rule-based plan card (educational): side from VWAP position, SL at 1.5*ATR, targets 1R/2R."""
    if not ltp or not atr or atr <= 0:
        return None
    above = bool(vwap and ltp >= vwap)
    if above:
        entry = vwap if vwap and vwap < ltp else ltp * 0.999
        sl = entry - 1.5 * atr
        return {"direction": "LONG", "entry": round(entry, 2),
                "zoneLow": round(entry - 0.25 * atr, 2), "zoneHigh": round(entry + 0.25 * atr, 2),
                "stopLoss": round(sl, 2), "target1": round(entry + 1.5 * atr, 2),
                "target2": round(entry + 3.0 * atr, 2), "atr": round(atr, 2),
                "riskPerShare": round(entry - sl, 2), "rrToTarget1": 1.0, "rrToTarget2": 2.0}
    entry = vwap if vwap and vwap > ltp else ltp * 1.001
    sl = entry + 1.5 * atr
    return {"direction": "SHORT", "entry": round(entry, 2),
            "zoneLow": round(entry - 0.25 * atr, 2), "zoneHigh": round(entry + 0.25 * atr, 2),
            "stopLoss": round(sl, 2), "target1": round(entry - 1.5 * atr, 2),
            "target2": round(entry - 3.0 * atr, 2), "atr": round(atr, 2),
            "riskPerShare": round(sl - entry, 2), "rrToTarget1": 1.0, "rrToTarget2": 2.0}


def pcr_maxpain(rows):
    """rows: [{strike, ce_oi, pe_oi}]. Returns {pcr, maxPain, totalCeOI, totalPeOI} or None."""
    rows = [r for r in (rows or []) if r.get("strike") is not None]
    if not rows:
        return None
    ce = sum(float(r.get("ce_oi") or 0) for r in rows)
    pe = sum(float(r.get("pe_oi") or 0) for r in rows)
    if ce <= 0:
        return None
    strikes = sorted({float(r["strike"]) for r in rows})
    best, best_pain = None, None
    for s in strikes:
        pain = 0.0
        for r in rows:
            k = float(r["strike"])
            pain += max(s - k, 0) * float(r.get("ce_oi") or 0) + max(k - s, 0) * float(r.get("pe_oi") or 0)
        if best_pain is None or pain < best_pain:
            best, best_pain = s, pain
    return {"pcr": round(pe / ce, 3), "maxPain": best, "totalCeOI": int(ce), "totalPeOI": int(pe)}


def _agg_sim(pnls):
    if not pnls:
        return {"trades": 0}
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x <= 0]
    gross_w, gross_l = sum(wins), abs(sum(losses))
    # drawdown on cumulative % curve
    cum, peak, max_dd = 0.0, 0.0, 0.0
    for x in pnls:
        cum += x
        peak = max(peak, cum)
        max_dd = min(max_dd, cum - peak)
    return {"trades": len(pnls), "winPct": round(len(wins) / len(pnls) * 100, 1),
            "expectancyPct": round(sum(pnls) / len(pnls), 3),
            "avgWinPct": round(gross_w / len(wins), 3) if wins else 0,
            "avgLossPct": round(-gross_l / len(losses), 3) if losses else 0,
            "profitFactor": round(gross_w / gross_l, 2) if gross_l > 0 else None,
            "totalPct": round(sum(pnls), 2), "maxDrawdownPct": round(max_dd, 2)}


def simulate_sl_target(candles, signal_fn, sl_pct=1.0, rr=2.0, cost_pct=0.10, slip_pct=0.03,
                       max_hold_bars=75, same_day_exit=None):
    """SL/Target simulator.

    signal_fn(i, candles) -> "long"|"short"|None evaluated at close of bar i;
    entry at next bar open (slippage-adjusted adversely). Within a candle if both
    SL and target touched, SL counts first (pessimistic). cost_pct = round-trip
    charges estimate subtracted from every trade.
    same_day_exit: optional callable(idx)->last_idx_of_session for intraday mode.
    Returns (long_agg, short_agg, trades_list).
    """
    pnls = {"long": [], "short": []}
    trades = []
    i = 0
    n = len(candles)
    while i < n - 1:
        side = signal_fn(i, candles)
        if side not in ("long", "short"):
            i += 1
            continue
        entry_idx = i + 1
        raw_open = candles[entry_idx]["o"]
        entry = raw_open * (1 + slip_pct / 100) if side == "long" else raw_open * (1 - slip_pct / 100)
        if side == "long":
            sl, target = entry * (1 - sl_pct / 100), entry * (1 + sl_pct * rr / 100)
        else:
            sl, target = entry * (1 + sl_pct / 100), entry * (1 - sl_pct * rr / 100)
        end = min(n - 1, entry_idx + max_hold_bars)
        if same_day_exit is not None:
            end = min(end, same_day_exit(entry_idx))
        exit_price, reason, exit_idx = candles[end]["c"], "TIME", end
        for j in range(entry_idx, end + 1):
            c = candles[j]
            if side == "long":
                if c["l"] <= sl:
                    exit_price, reason, exit_idx = sl, "SL", j
                    break
                if c["h"] >= target:
                    exit_price, reason, exit_idx = target, "TARGET", j
                    break
            else:
                if c["h"] >= sl:
                    exit_price, reason, exit_idx = sl, "SL", j
                    break
                if c["l"] <= target:
                    exit_price, reason, exit_idx = target, "TARGET", j
                    break
        gross = (exit_price / entry - 1) * 100 * (1 if side == "long" else -1)
        net = round(gross - cost_pct, 3)
        pnls[side].append(net)
        trades.append({"side": side, "entryIdx": entry_idx, "exitIdx": exit_idx,
                       "entry": round(entry, 2), "exit": round(exit_price, 2),
                       "reason": reason, "pnlPct": net, "t": candles[entry_idx]["t"]})
        i = exit_idx + 1  # no overlapping trades (single-position model)
    return _agg_sim(pnls["long"]), _agg_sim(pnls["short"]), trades
