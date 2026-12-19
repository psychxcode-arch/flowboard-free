"""
Live futures/options OI providers — FREE, bring-your-own-key only.

- Dhan (free API with Dhan demat account): option-chain endpoint sums CE+PE OI.
- Angel One SmartAPI (free with Angel One demat account): option_greeks endpoint.
No credentials in code/repo. If nothing configured, provider is "none" and the
scanner keeps working on the free Yahoo feed (OI shown as unavailable).
Untested-with-real-creds paths are labelled as such; the build-up maths and
snapshot-diff logic are unit-tested with fixtures.
"""
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import struct
import threading
import time
import urllib.request
from datetime import date, timedelta

from config_store import get_config

BASE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(os.path.dirname(BASE), "build")
UA = "Mozilla/5.0 FlowBoard-Free/2.0"
_lock = threading.Lock()
_scrip_cache = {"ts": 0, "map": {}}


class ProviderError(Exception):
    pass


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def classify_buildup(price_pct, oi_pct):
    """Standard F&O build-up classification from price% + OI% (snapshot diff)."""
    if price_pct is None or oi_pct is None:
        return "OI UNAVAILABLE"
    p_up, p_dn = price_pct > 0.3, price_pct < -0.3
    o_up, o_dn = oi_pct > 0.5, oi_pct < -0.5
    if p_up and o_up:
        return "LONG BUILD-UP"
    if p_dn and o_up:
        return "SHORT BUILD-UP"
    if p_up and o_dn:
        return "SHORT COVERING"
    if p_dn and o_dn:
        return "LONG UNWINDING"
    return "NEUTRAL / NO OI SIGNAL"


def oi_score_component(price_oi_signed_pct):
    """OI points for one side: signed OI% (already direction-adjusted) -> -25..+25."""
    return round(clamp(price_oi_signed_pct / 10.0, -1, 1) * 25, 1)


# ---- snapshot diff -------------------------------------------------------
def _load_snaps():
    try:
        import state_store
        return state_store.get_json("oi_snapshots", {}) or {}
    except Exception:
        return {}


def record_oi(symbol, total_oi):
    """Store today's OI; % change is vs previous trading day's stored OI.

    Returns oiPct (float) or None when no previous-day base exists yet.
    """
    today = date.today().isoformat()
    with _lock:
        snaps = _load_snaps()
        cur = snaps.get(symbol) or {}
        pct = None
        if cur.get("prevDayOi") and cur["prevDayOi"] > 0:
            pct = (float(total_oi) / float(cur["prevDayOi"]) - 1) * 100
        if cur.get("date") and cur["date"] != today:
            # roll: yesterday's current becomes the base
            if cur.get("current"):
                cur = {"prevDayOi": cur["current"], "date": today, "current": float(total_oi)}
                if cur["prevDayOi"] > 0:
                    pct = (float(total_oi) / float(cur["prevDayOi"]) - 1) * 100
            else:
                cur = {"date": today, "current": float(total_oi)}
        else:
            cur = {**cur, "date": today, "current": float(total_oi)}
        snaps[symbol] = cur
        try:
            import state_store
            state_store.set_json("oi_snapshots", snaps)
        except Exception:
            pass
        return round(pct, 2) if pct is not None else None


# ---- HTTP helpers ---------------------------------------------------------
def _post_json(url, payload, headers, timeout=15):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"User-Agent": UA, "Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def _get_text(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


# ---- Dhan provider ---------------------------------------------------------
def _dhan_scrip_map():
    now = time.time()
    if _scrip_cache["map"] and now - _scrip_cache["ts"] < 7 * 86400:
        return _scrip_cache["map"]
    path = os.path.join(BUILD, "dhan_scrip_master.csv")
    text = None
    if os.path.exists(path) and now - os.path.getmtime(path) < 7 * 86400:
        with open(path, encoding="utf-8", errors="ignore") as f:
            text = f.read()
    if not text:
        try:
            os.makedirs(BUILD, exist_ok=True)
            text = _get_text("https://images.dhan.co/api-data/api-scrip-master.csv", timeout=60)
            with open(path, "w", encoding="utf-8", errors="ignore") as f:
                f.write(text)
        except Exception as e:
            raise ProviderError(f"Dhan scrip master download failed: {e}")
    reader = csv.DictReader(io.StringIO(text))
    fields = {f: f.strip().upper() for f in (reader.fieldnames or [])}
    def find(*needles):
        for orig, up in fields.items():
            if all(n in up for n in needles):
                return orig
        return None
    c_id = find("SECURITY", "ID") or find("SCRIP")
    c_sym = find("SYMBOL", "NAME") or find("SYMBOL")
    c_seg = find("SEGMENT") or find("EXCHANGE")
    if not c_id or not c_sym:
        raise ProviderError(f"Dhan scrip master columns different than expected: {reader.fieldnames}")
    mapping = {}
    for row in reader:
        seg = (row.get(c_seg) or "").upper() if c_seg else ""
        if seg and "EQ" not in seg and "NSE" not in seg:
            continue
        sym = (row.get(c_sym) or "").strip().upper()
        sid = (row.get(c_id) or "").strip()
        if sym and sid and sym not in mapping:
            mapping[sym] = sid
    _scrip_cache.update(ts=now, map=mapping)
    return mapping


def _dhan_oc(symbol):
    cfg = get_config()
    cid, tok = cfg.get("DHAN_CLIENT_ID"), cfg.get("DHAN_ACCESS_TOKEN")
    if not cid or not tok:
        raise ProviderError("Dhan keys not configured")
    mapping = _dhan_scrip_map()
    sid = mapping.get(symbol.upper())
    if not sid:
        raise ProviderError(f"Dhan scrip id not found for {symbol}")
    d = _post_json(
        "https://api.dhan.co/v2/optionchain",
        {"UnderlyingScrip": int(sid), "UnderlyingSegm": "NSE_EQ"},
        {"access-token": tok, "client-id": cid, "Accept": "application/json"})
    return ((d.get("data") or {}).get("oc")) or {}


def rows_from_dhan_oc(oc):
    """Pure: Dhan oc dict -> [{strike, ce_oi, pe_oi, ce_chg_oi, pe_chg_oi}]."""
    rows = []
    for k, node in (oc or {}).items():
        if not isinstance(node, dict):
            continue
        try:
            strike = float(k)
        except Exception:
            continue
        def side(name):
            for key in (name.lower(), name.upper()):
                v = node.get(key)
                if isinstance(v, dict):
                    return v
            return {}
        ce, pe = side("ce"), side("pe")
        rows.append({"strike": strike,
                     "ce_oi": float(ce.get("oi") or ce.get("openInterest") or 0),
                     "pe_oi": float(pe.get("oi") or pe.get("openInterest") or 0),
                     "ce_chg_oi": float(ce.get("oiChange") or ce.get("changeinOpenInterest") or 0),
                     "pe_chg_oi": float(pe.get("oiChange") or pe.get("changeinOpenInterest") or 0)})
    return rows


def dhan_option_snapshot(symbol):
    rows = rows_from_dhan_oc(_dhan_oc(symbol))
    if not rows:
        raise ProviderError("Dhan option chain returned no strikes")
    return rows


def dhan_total_oi(symbol):
    rows = dhan_option_snapshot(symbol)
    total = sum(r["ce_oi"] + r["pe_oi"] for r in rows)
    if total <= 0:
        raise ProviderError("Dhan option chain returned no OI (market closed ya symbol F&O nahi?)")
    return total


# ---- Angel One SmartAPI provider -------------------------------------------
def _totp(secret):
    s = "".join((secret or "").split()).upper()
    s += "=" * (-len(s) % 8)
    key = base64.b32decode(s)
    counter = int(time.time()) // 30
    msg = struct.pack(">Q", counter)
    h = hmac.new(key, msg, hashlib.sha1).digest()
    o = h[-1] & 0x0F
    code = (struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"


def _angel_token(cfg):
    path = os.path.join(BUILD, "angel_session.json")
    try:
        with open(path, encoding="utf-8") as f:
            s = json.load(f)
            if s.get("jwt") and time.time() - s.get("ts", 0) < 6 * 3600:
                return s["jwt"]
    except Exception:
        pass
    d = _post_json(
        "https://apiconnect.angelbroking.com/rest/auth/angelone/user/v1/loginByPassword",
        {"clientcode": cfg["ANGEL_CLIENT_CODE"], "password": str(cfg["ANGEL_PIN"]),
         "totp": _totp(cfg["ANGEL_TOTP_SECRET"])},
        {"X-UserType": "USER", "X-SourceID": "web", "X-ClientLocalIP": "127.0.0.1",
         "X-ClientPublicIP": "127.0.0.1", "X-MACAddress": "00:00:00:00:00:00",
         "X-PrivateKey": cfg["ANGEL_API_KEY"]})
    jwt = ((d.get("data") or {}).get("jwtToken"))
    if not jwt:
        raise ProviderError(f"Angel login failed: {str(d)[:160]}")
    try:
        os.makedirs(BUILD, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"jwt": jwt, "ts": time.time()}, f)
    except Exception:
        pass
    return jwt


def _next_expiry():
    """Last Tuesday of this month (or next month if within 2 days / past)."""
    def last_tuesday(y, m):
        import calendar
        last = date(y, m, calendar.monthrange(y, m)[1])
        while last.weekday() != 1:  # Tuesday=1
            last -= timedelta(days=1)
        return last
    t = date.today()
    exp = last_tuesday(t.year, t.month)
    if (exp - t).days < 2:
        y, m = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
        exp = last_tuesday(y, m)
    return exp.strftime("%d%b%Y").upper()


def _angel_greeks(symbol):
    cfg = get_config()
    if not (cfg.get("ANGEL_API_KEY") and cfg.get("ANGEL_CLIENT_CODE")
            and cfg.get("ANGEL_PIN") and cfg.get("ANGEL_TOTP_SECRET")):
        raise ProviderError("Angel SmartAPI keys not configured")
    jwt = _angel_token(cfg)
    d = _post_json(
        "https://apiconnect.angelbroking.com/rest/secure/angelone/marketdata/v1/option_greeks",
        {"name": symbol.upper(), "expirydate": _next_expiry()},
        {"Authorization": f"Bearer {jwt}", "X-UserType": "USER", "X-SourceID": "web",
         "X-PrivateKey": cfg["ANGEL_API_KEY"]})
    return [r for r in (d.get("data") or []) if isinstance(r, dict)]


def rows_from_angel_greeks(rows):
    """Pure: Angel option_greeks rows -> [{strike, ce_oi, pe_oi, ...}]."""
    by_strike = {}
    for r in rows or []:
        try:
            k = float(r.get("strikePrice"))
        except Exception:
            continue
        cur = by_strike.setdefault(k, {"strike": k, "ce_oi": 0.0, "pe_oi": 0.0,
                                       "ce_chg_oi": 0.0, "pe_chg_oi": 0.0})
        oi = float(r.get("openInterest") or 0)
        if str(r.get("strikeType") or "").upper() == "CE":
            cur["ce_oi"] += oi
        elif str(r.get("strikeType") or "").upper() == "PE":
            cur["pe_oi"] += oi
    return [by_strike[k] for k in sorted(by_strike)]


def angel_option_snapshot(symbol):
    rows = rows_from_angel_greeks(_angel_greeks(symbol))
    if not rows:
        raise ProviderError("Angel option greeks returned no strikes")
    return rows


def angel_total_oi(symbol):
    rows = angel_option_snapshot(symbol)
    total = sum(r["ce_oi"] + r["pe_oi"] for r in rows)
    if total <= 0:
        raise ProviderError("Angel option greeks returned no OI")
    return total


def option_snapshot(symbol):
    """Normalized option-chain rows from the chosen broker provider (Dhan/Angel only)."""
    p = chosen_provider()
    if p == "dhan":
        return dhan_option_snapshot(symbol), "dhan"
    if p == "angel":
        return angel_option_snapshot(symbol), "angel"
    raise ProviderError("Broker keys (Dhan/Angel free) configured nahi hain — Settings me dalo, ya NSE-public try karega endpoint.")


def chosen_provider():
    cfg = get_config()
    pref = (cfg.get("OI_PROVIDER") or "auto").lower()
    if pref == "dhan" and cfg.get("DHAN_CLIENT_ID"):
        return "dhan"
    if pref == "angel" and cfg.get("ANGEL_CLIENT_CODE"):
        return "angel"
    if cfg.get("DHAN_CLIENT_ID") and cfg.get("DHAN_ACCESS_TOKEN"):
        return "dhan"
    if cfg.get("ANGEL_API_KEY") and cfg.get("ANGEL_CLIENT_CODE") and cfg.get("ANGEL_PIN") and cfg.get("ANGEL_TOTP_SECRET"):
        return "angel"
    if pref == "none":
        return "none"
    # No broker keys: best-effort public NSE option chain (often bot-blocked -> gracefully no OI).
    return "nse"


def nse_total_oi(symbol):
    """Total CE+PE OI from NSE public option-chain endpoint (no login, best-effort)."""
    import market_data
    total = market_data.NSE.total_option_oi(symbol)
    if not total:
        raise ProviderError("NSE public option chain blocked/empty for this IP (Akamai) — broker key se OI milega.")
    return total


def fetch_oi(symbol):
    """Returns (total_oi, provider_name). Raises ProviderError."""
    p = chosen_provider()
    if p == "dhan":
        return dhan_total_oi(symbol), "dhan"
    if p == "angel":
        return angel_total_oi(symbol), "angel"
    if p == "nse":
        return nse_total_oi(symbol), "nse"
    raise ProviderError("No OI provider configured — Dhan/Angel free API keys settings me dalo.")
