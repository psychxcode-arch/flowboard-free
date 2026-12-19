"""
FlowScript — a small, safe Pine-style strategy DSL (NOT TradingView Pine,
no proprietary code executed; our own parser/evaluator over indicator series).

Example:
    //@version=1  (optional comment)
    strategy("Mera VWAP+")                       // optional title
    longCondition = close > vwap and rsi < 70
    exitCondition = close < ema20
    if longCondition
        strategy.entry("Long", strategy.long, qty=50, sl=0.01, tp=0.02)
    if exitCondition
        strategy.close("Long")

Also supported: strategy.entry("Buy", strategy.long, close > vwap)  (condition as 3rd arg),
strategy.exit("SLTP", from_entry="Buy", stop=0.01, limit=0.02) (fractions: 0.01 = 1%),
strategy.close("Buy", when=close < ema20), else: blocks, assignments, and/or/not,
comparisons, arithmetic, cross(a,b) / crossunder(a,b), abs/min/max/nz.

Execution model (no lookahead): conditions evaluated at bar close, entries fill at
next bar open, SL/Target checked on later bars (SL first if both touch in one bar),
one open position at a time, close conditions exit at that bar's close.
Educational simulator for paper/backtest only — never places real orders.
"""
import re
from datetime import datetime, timedelta, timezone

import indicators

IST = timezone(timedelta(hours=5, minutes=30))

# ---------------------------------------------------------------- tokenizer
_TOKEN_RE = re.compile(r"""
    (?P<num>\d+(?:\.\d+)?)
  | (?P<str>"[^"]*"|'[^']*')
  | (?P<ident>[A-Za-z_][A-Za-z0-9_.]*)
  | (?P<op>>=|<=|==|!=|>|<|\+|-|\*|/|%|\(|\)|,|\?)
  | (?P<ws>\s+)
  | (?P<bad>.)
""", re.VERBOSE)


def _tokenize(expr):
    toks, pos = [], 0
    for m in _TOKEN_RE.finditer(expr):
        kind = m.lastgroup
        if kind == "ws":
            continue
        if kind == "bad":
            raise ValueError(f"line me galat character '{m.group()}' (pos {m.start()})")
        toks.append((kind, m.group()))
    toks.append(("end", ""))
    return toks


class _Parser:
    def __init__(self, toks):
        self.toks, self.i = toks, 0

    def peek(self):
        return self.toks[self.i]

    def next(self):
        t = self.toks[self.i]
        self.i += 1
        return t

    def expect(self, val):
        kind, v = self.next()
        if v != val:
            raise ValueError(f"'{val}' expected, mila '{v}'")

    def parse(self):
        node = self.parse_or()
        if self.peek()[0] != "end":
            raise ValueError(f"extra token '{self.peek()[1]}' at end")
        return node

    def parse_or(self):
        node = self.parse_and()
        while self.peek()[1].lower() == "or":
            self.next()
            node = ("or", node, self.parse_and())
        return node

    def parse_and(self):
        node = self.parse_not()
        while self.peek()[1].lower() == "and":
            self.next()
            node = ("and", node, self.parse_not())
        return node

    def parse_not(self):
        if self.peek()[1].lower() == "not":
            self.next()
            return ("not", self.parse_not())
        return self.parse_cmp()

    def parse_cmp(self):
        node = self.parse_add()
        if self.peek()[1] in (">", "<", ">=", "<=", "==", "!="):
            op = self.next()[1]
            node = (op, node, self.parse_add())
        return node

    def parse_add(self):
        node = self.parse_mul()
        while self.peek()[1] in ("+", "-"):
            op = self.next()[1]
            node = (op, node, self.parse_mul())
        return node

    def parse_mul(self):
        node = self.parse_unary()
        while self.peek()[1] in ("*", "/", "%"):
            op = self.next()[1]
            node = (op, node, self.parse_unary())
        return node

    def parse_unary(self):
        if self.peek()[1] == "-":
            self.next()
            return ("neg", self.parse_unary())
        if self.peek()[1] == "+":
            self.next()
            return self.parse_unary()
        return self.parse_atom()

    def parse_atom(self):
        kind, v = self.next()
        if kind == "num":
            return ("num", float(v))
        if kind == "str":
            return ("str", v[1:-1])
        if v == "(":
            node = self.parse_or()
            self.expect(")")
            return node
        if kind == "ident":
            low = v.lower()
            if low == "true":
                return ("bool", True)
            if low == "false":
                return ("bool", False)
            if self.peek()[1] == "(":
                self.next()
                args = []
                if self.peek()[1] != ")":
                    args.append(self.parse_or())
                    while self.peek()[1] == ",":
                        self.next()
                        args.append(self.parse_or())
                self.expect(")")
                return ("call", v, args)
            return ("var", v)
        raise ValueError(f"unexpected token '{v}'")


def parse_expression(expr):
    return _Parser(_tokenize(expr)).parse()


# ---------------------------------------------------------------- evaluator
def _broadcast(val, n):
    if isinstance(val, list):
        return val
    return [val] * n


def _binop_series(op, a, b, n):
    a, b = _broadcast(a, n), _broadcast(b, n)
    out = []
    for x, y in zip(a, b):
        if x is None or y is None:
            out.append(None)
            continue
        try:
            if op == "+":
                out.append(x + y)
            elif op == "-":
                out.append(x - y)
            elif op == "*":
                out.append(x * y)
            elif op == "/":
                out.append(x / y if y != 0 else None)
            elif op == "%":
                out.append(x % y if y != 0 else None)
            elif op == ">":
                out.append(x > y)
            elif op == "<":
                out.append(x < y)
            elif op == ">=":
                out.append(x >= y)
            elif op == "<=":
                out.append(x <= y)
            elif op == "==":
                out.append(x == y)
            elif op == "!=":
                out.append(x != y)
            elif op == "and":
                out.append(bool(x) and bool(y))
            elif op == "or":
                out.append(bool(x) or bool(y))
        except Exception:
            out.append(None)
    return out


def _call_series(name, args, ctx, n):
    low = name.lower()
    def arg(i):
        return _broadcast(args[i], n) if i < len(args) else [None] * n
    if low in ("cross", "crossover"):
        a, b = arg(0), arg(1)
        return [bool(a[i - 1] is not None and b[i - 1] is not None and a[i] is not None and b[i] is not None
                     and a[i - 1] <= b[i - 1] and a[i] > b[i]) if i > 0 else False for i in range(n)]
    if low in ("crossunder",):
        a, b = arg(0), arg(1)
        return [bool(a[i - 1] is not None and b[i - 1] is not None and a[i] is not None and b[i] is not None
                     and a[i - 1] >= b[i - 1] and a[i] < b[i]) if i > 0 else False for i in range(n)]
    if low == "abs":
        return [abs(x) if x is not None else None for x in arg(0)]
    if low == "nz":
        a = arg(0)
        repl = args[1] if len(args) > 1 else 0
        repl = _broadcast(repl, n)
        return [x if x is not None else repl[i] for i, x in enumerate(a)]
    if low in ("max", "min"):
        a, b = arg(0), arg(1)
        f = max if low == "max" else min
        return [f(x, y) if (x is not None and y is not None) else None for x, y in zip(a, b)]
    raise ValueError(f"unknown function '{name}' — allowed: cross, crossunder, abs, nz, max, min")


def eval_ast(node, ctx, n):
    kind = node[0]
    if kind == "num":
        return node[1]  # scalar
    if kind == "bool":
        return node[1]
    if kind == "str":
        return node[1]
    if kind == "var":
        name = node[1]
        if name in ctx:
            return ctx[name]
        lowmap = {k.lower(): k for k in ctx}
        if name.lower() in lowmap:
            return ctx[lowmap[name.lower()]]
        raise ValueError(f"unknown variable '{name}' — available: {', '.join(sorted(ctx))}")
    if kind == "neg":
        v = _broadcast(eval_ast(node[1], ctx, n), n)
        return [(-x if x is not None else None) for x in v]
    if kind == "not":
        v = _broadcast(eval_ast(node[1], ctx, n), n)
        return [(not bool(x)) if x is not None else None for x in v]
    if kind == "call":
        return _call_series(node[1], [eval_ast(a, ctx, n) for a in node[2]], ctx, n)
    # binary
    return _binop_series(kind, eval_ast(node[1], ctx, n), eval_ast(node[2], ctx, n), n)


def eval_expression(expr, ctx, n):
    return _broadcast(eval_ast(parse_expression(expr), ctx, n), n)


# ---------------------------------------------------------------- context
def build_context(candles):
    n = len(candles)
    closes = [c["c"] for c in candles]
    ema20 = indicators.ema_series(closes, 20)
    # session VWAP + day-change % (IST dates)
    vwap, daypct = [None] * n, [None] * n
    pv = vol = 0.0
    cur_day, prev_day_close = None, None
    last_close_prev_day = None
    for i, c in enumerate(candles):
        d = datetime.fromtimestamp(c["t"], IST).date()
        if d != cur_day:
            if cur_day is not None:
                last_close_prev_day = candles[i - 1]["c"]
            cur_day, pv, vol = d, 0.0, 0.0
        tp = (c["h"] + c["l"] + c["c"]) / 3
        pv += tp * c["v"]
        vol += c["v"]
        vwap[i] = round(pv / vol, 4) if vol > 0 else None
        base = last_close_prev_day
        daypct[i] = round((c["c"] / base - 1) * 100, 4) if base else None
    macd_line, macd_sig, macd_hist = indicators.macd_series(closes)
    ctx = {
        "open": [c["o"] for c in candles], "high": [c["h"] for c in candles],
        "low": [c["l"] for c in candles], "close": closes, "volume": [c["v"] for c in candles],
        "vwap": vwap, "ema9": indicators.ema_series(closes, 9), "ema20": ema20,
        "ema50": indicators.ema_series(closes, 50),
        "rsi": indicators.rsi_series(closes, 14),
        "atr": indicators.atr_series(candles, 14),
        "macd": macd_line, "macd_signal": macd_sig, "macd_hist": macd_hist,
        "daypct": daypct, "day_change_pct": daypct,
        "change": [None] + [closes[i] - closes[i - 1] for i in range(1, n)],
    }
    return ctx


# ---------------------------------------------------------------- script parse
def _split_args(argstr):
    args, depth, cur, quote = [], 0, "", None
    for ch in argstr:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            cur += ch
        elif ch == "(":
            depth += 1
            cur += ch
        elif ch == ")":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        args.append(cur.strip())
    return args


def _strip_comment(line):
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
            return line[:i]
    return line


def _pct_from_kwarg(val):
    """stop/limit convention: value <=1 means fraction (0.01 -> 1%), else already percent."""
    try:
        v = float(val)
    except Exception:
        return None
    return v * 100 if v <= 1 else v


def parse_script(script):
    """Returns {title, assignments:[(name,expr,conds)], entries:[...], closes:[...], exits:{id:(sl,tp)}, errors:[...]}"""
    title, assignments, entries, closes, exits, errors = None, [], [], [], {}, []
    stack = []  # (indent, cond_expr, negated)
    lines = script.splitlines()
    call_re = re.compile(r"^strategy\.(entry|close|exit)\s*\((.*)\)\s*$")
    for lineno, raw in enumerate(lines, 1):
        line_nc = _strip_comment(raw).rstrip()
        stripped = line_nc.strip()
        if not stripped or stripped.startswith("//@") or stripped.startswith("//"):
            continue
        indent = len(line_nc) - len(line_nc.lstrip(" "))
        # else handling before popping
        if stripped == "else" or stripped.startswith("else:") or stripped.startswith("else "):
            if stack:
                ind, cond, neg = stack[-1]
                stack[-1] = (ind, cond, not neg)
            else:
                errors.append({"line": lineno, "error": "else bina if ke"})
            continue
        while stack and indent <= stack[-1][0]:
            stack.pop()
        conds = [(c, neg) for (_i, c, neg) in stack]
        m_title = re.match(r'^strategy\s*\(\s*"([^"]+)"', stripped)
        if m_title:
            title = m_title.group(1)
            continue
        if stripped.startswith("if ") or stripped == "if":
            cond_expr = stripped[2:].strip().rstrip(":").strip()
            if not cond_expr:
                errors.append({"line": lineno, "error": "if ke baad condition missing hai"})
            else:
                stack.append((indent, cond_expr, False))
            continue
        m_call = call_re.match(stripped)
        if m_call:
            fn, argstr = m_call.group(1), m_call.group(2)
            args = _split_args(argstr)
            kwargs, positional = {}, []
            for a in args:
                km = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$", a)
                if km and not a.strip().startswith((">", "<")):
                    kwargs[km.group(1)] = km.group(2).strip()
                else:
                    positional.append(a)
            def _unq(s):
                s = s.strip()
                return s[1:-1] if len(s) >= 2 and s[0] in "\"'" and s[-1] == s[0] else s
            if fn == "entry":
                eid = _unq(positional[0]) if positional else f"E{lineno}"
                side = "long"
                if len(positional) > 1:
                    tok = positional[1].strip().lower()
                    side = "short" if ("short" in tok) else "long"
                cond_args = []
                qty = None
                if len(positional) > 2:
                    third = positional[2].strip()
                    try:
                        qty = float(third)
                    except Exception:
                        cond_args.append(third)
                if "qty" in kwargs:
                    try:
                        qty = float(kwargs["qty"])
                    except Exception:
                        pass
                sl = _pct_from_kwarg(kwargs["stop"]) if "stop" in kwargs else (_pct_from_kwarg(kwargs["sl"]) if "sl" in kwargs else None)
                tp = _pct_from_kwarg(kwargs["limit"]) if "limit" in kwargs else (_pct_from_kwarg(kwargs["tp"]) if "tp" in kwargs else None)
                entries.append({"id": eid, "side": side, "qty": qty, "slPct": sl, "tpPct": tp,
                                "conds": conds, "condArgs": cond_args, "line": lineno})
            elif fn == "close":
                cid = _unq(positional[0]) if positional else ""
                when = kwargs.get("when")
                closes.append({"id": cid, "when": when, "conds": conds, "line": lineno})
            else:  # exit
                from_entry = _unq(kwargs.get("from_entry", ""))
                sl = _pct_from_kwarg(kwargs["stop"]) if "stop" in kwargs else None
                tp = _pct_from_kwarg(kwargs["limit"]) if "limit" in kwargs else None
                if from_entry:
                    exits[from_entry] = (sl, tp)
            continue
        m_assign = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*(.+)$", stripped)
        if m_assign:
            assignments.append((m_assign.group(1), m_assign.group(2).strip(), conds, lineno))
            continue
        errors.append({"line": lineno, "error": f"samajh nahi aaya: {stripped[:60]}"})
    return {"title": title, "assignments": assignments, "entries": entries,
            "closes": closes, "exits": exits, "errors": errors}


# ---------------------------------------------------------------- runner
def _series_and(conds_series, n):
    out = [True] * n
    for s in conds_series:
        s = _broadcast(s, n)
        out = [bool(a and (b is True)) for a, b in zip(out, s)]
    return out


def run_strategy(candles, script, default_qty=1, cost_pct=0.10, slip_pct=0.03):
    """Run parsed FlowScript over candles. Returns dict with trades/metrics/errors."""
    n = len(candles)
    parsed = parse_script(script)
    errors = list(parsed["errors"])
    if errors or n < 5:
        return {"ok": False, "errors": errors or [{"line": 0, "error": "candles bahut kam hain"}], "trades": []}
    ctx = build_context(candles)
    try:
        for name, expr, conds, lineno in parsed["assignments"]:
            vals = eval_expression(expr, ctx, n)
            if conds:
                mask = _series_and([eval_expression(c if not neg else f"(not ({c}))", ctx, n) for c, neg in conds], n)
                prev = ctx.get(name, [None] * n)
                vals = [vals[i] if mask[i] else prev[i] for i in range(n)]
            ctx[name] = vals
        # entry conditions
        for e in parsed["entries"]:
            series_list = []
            for c, neg in e["conds"]:
                series_list.append(eval_expression(c if not neg else f"(not ({c}))", ctx, n))
            for ca in e["condArgs"]:
                series_list.append(eval_expression(ca, ctx, n))
            e["_cond"] = _series_and(series_list, n) if series_list else [True] * n
            e["_qty"] = int(e["qty"]) if e["qty"] else int(default_qty or 1)
            if e["id"] in parsed["exits"]:
                sl_ex, tp_ex = parsed["exits"][e["id"]]
                if sl_ex is not None:
                    e["slPct"] = sl_ex
                if tp_ex is not None:
                    e["tpPct"] = tp_ex
        for cl in parsed["closes"]:
            series_list = []
            for c, neg in cl["conds"]:
                series_list.append(eval_expression(c if not neg else f"(not ({c}))", ctx, n))
            if cl.get("when"):
                series_list.append(eval_expression(cl["when"], ctx, n))
            cl["_cond"] = _series_and(series_list, n) if series_list else [False] * n
    except Exception as ex:
        return {"ok": False, "errors": [{"line": 0, "error": str(ex)[:300]}], "trades": []}

    if not parsed["entries"]:
        return {"ok": False, "errors": [{"line": 0, "error": "script me strategy.entry kahin nahi mila — pehle entry define karo."}], "trades": []}

    trades, equity = [], []
    open_pos = None  # {id,side,entry,entryIdx,qty,sl,tp}
    pending = None   # entry def to fill at next bar open
    cum = 0.0
    for i in range(n):
        c = candles[i]
        if pending is not None and open_pos is None:
            e = pending
            raw = c["o"]
            entry = raw * (1 + slip_pct / 100) if e["side"] == "long" else raw * (1 - slip_pct / 100)
            sl = tp = None
            if e.get("slPct"):
                sl = entry * (1 - e["slPct"] / 100) if e["side"] == "long" else entry * (1 + e["slPct"] / 100)
            if e.get("tpPct"):
                tp = entry * (1 + e["tpPct"] / 100) if e["side"] == "long" else entry * (1 - e["tpPct"] / 100)
            open_pos = {"id": e["id"], "side": e["side"], "entry": round(entry, 4), "entryIdx": i,
                        "qty": e["_qty"], "sl": sl, "tp": tp}
            pending = None
        if open_pos is not None:
            exited = None
            if open_pos["sl"] is not None:
                if open_pos["side"] == "long" and c["l"] <= open_pos["sl"]:
                    exited = (open_pos["sl"], "SL")
                elif open_pos["side"] == "short" and c["h"] >= open_pos["sl"]:
                    exited = (open_pos["sl"], "SL")
            if exited is None and open_pos["tp"] is not None:
                if open_pos["side"] == "long" and c["h"] >= open_pos["tp"]:
                    exited = (open_pos["tp"], "TARGET")
                elif open_pos["side"] == "short" and c["l"] <= open_pos["tp"]:
                    exited = (open_pos["tp"], "TARGET")
            if exited is None:
                for cl in parsed["closes"]:
                    if (cl["id"] == "" or cl["id"] == open_pos["id"]) and cl["_cond"][i]:
                        exited = (c["c"], "SIGNAL_EXIT")
                        break
            if exited is not None:
                exit_price, reason = exited
                sgn = 1 if open_pos["side"] == "long" else -1
                gross_pct = (exit_price / open_pos["entry"] - 1) * 100 * sgn
                pnl_pct = round(gross_pct - cost_pct, 3)
                pnl_money = round((exit_price - open_pos["entry"]) * open_pos["qty"] * sgn - cost_pct / 100 * open_pos["entry"] * open_pos["qty"], 2)
                cum += pnl_pct
                equity.append(round(cum, 3))
                trades.append({**open_pos, "exitIdx": i, "exit": round(exit_price, 4), "reason": reason,
                               "pnlPct": pnl_pct, "pnlMoney": pnl_money, "open": False,
                               "entryT": candles[open_pos["entryIdx"]]["t"], "exitT": c["t"]})
                open_pos = None
        if open_pos is None and pending is None:
            for e in parsed["entries"]:
                if e["_cond"][i]:
                    pending = e
                    break
    open_info = None
    if open_pos is not None:
        sgn = 1 if open_pos["side"] == "long" else -1
        last = candles[-1]["c"]
        gross_pct = (last / open_pos["entry"] - 1) * 100 * sgn
        open_info = {**open_pos, "exitIdx": n - 1, "exit": last, "reason": "OPEN (mark-to-market)",
                     "pnlPct": round(gross_pct - cost_pct, 3),
                     "pnlMoney": round((last - open_pos["entry"]) * open_pos["qty"] * sgn - cost_pct / 100 * open_pos["entry"] * open_pos["qty"], 2),
                     "open": True, "entryT": candles[open_pos["entryIdx"]]["t"], "exitT": candles[-1]["t"]}
        trades.append(open_info)

    closed = [t for t in trades if not t["open"]]
    def agg(side):
        return indicators._agg_sim([t["pnlPct"] for t in closed if t["side"] == side])
    total_money = round(sum(t["pnlMoney"] for t in closed), 2)
    return {"ok": True, "title": parsed["title"], "trades": trades,
            "metrics": {"long": agg("long"), "short": agg("short"), "totalMoneyPnlApprox": total_money},
            "equityCurve": equity, "openPosition": open_info, "errors": [],
            "entries": [{k: e[k] for k in ("id", "side", "qty", "slPct", "tpPct")} for e in parsed["entries"]]}
