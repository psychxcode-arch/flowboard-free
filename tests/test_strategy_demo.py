"""FlowScript engine + demo-account crypto tests. Run: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import strategy_engine as se  # noqa: E402
import app as fb  # noqa: E402


def candles_up_then_down(n=60):
    """Synthetic series: flat 100 for 10 bars, rises 100->130 over 30, then falls to 110."""
    out = []
    t = 1767225600  # 2026-01-01 IST-ish epoch base, hourly steps fine for logic tests
    for i in range(n):
        if i < 10:
            c = 100.0
        elif i < 40:
            c = 100.0 + (i - 9) * 1.0
        else:
            c = 130.0 - (i - 39) * 1.0
        out.append({"t": t + i * 900, "o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "v": 1000})
    return out


class TestFlowScript(unittest.TestCase):
    def test_entry_next_bar_and_target(self):
        cs = candles_up_then_down()
        script = ('strategy("test")\n'
                  'longCondition = close > 110\n'
                  'if longCondition\n'
                  '    strategy.entry("Long", strategy.long, qty=10, sl=0.05, tp=0.05)\n')
        r = se.run_strategy(cs, script, default_qty=1, cost_pct=0.0, slip_pct=0.0)
        self.assertTrue(r["ok"], r.get("errors"))
        self.assertGreaterEqual(len([t for t in r["trades"] if not t["open"]]), 1)
        tr = [t for t in r["trades"] if not t["open"]][0]
        # signal at first close>110 (bar index 20, close 111) -> fill NEXT bar open (112)
        self.assertEqual(tr["entryIdx"], 21)
        self.assertAlmostEqual(tr["entry"], 112.0, places=2)

    def test_close_condition_exit(self):
        cs = candles_up_then_down()
        script = ('longCondition = close > 110\n'
                  'exitCondition = close < 120\n'
                  'if longCondition\n'
                  '    strategy.entry("Long", strategy.long, qty=5)\n'
                  'if exitCondition\n'
                  '    strategy.close("Long")\n')
        # exitCondition is true almost everywhere early on; entry happens at first close>110 bar+1=21 (close 112 >120? no, 112<120 True) -> immediate signal exit next bar close
        r = se.run_strategy(cs, script, default_qty=1, cost_pct=0.0, slip_pct=0.0)
        self.assertTrue(r["ok"], r.get("errors"))
        reasons = [t["reason"] for t in r["trades"] if not t["open"]]
        self.assertTrue(reasons)
        self.assertIn("SIGNAL_EXIT", reasons)

    def test_cross_function_and_unknown_var_error(self):
        cs = candles_up_then_down()
        script = ('if cross(close, ema20)\n'
                  '    strategy.entry("L", strategy.long, qty=1)\n')
        r = se.run_strategy(cs, script, default_qty=1, cost_pct=0.0, slip_pct=0.0)
        self.assertTrue(r["ok"], r.get("errors"))
        bad = se.run_strategy(cs, 'x = close > nosuchvar\nif x\n    strategy.entry("L", strategy.long)\n',
                              default_qty=1, cost_pct=0.0, slip_pct=0.0)
        self.assertFalse(bad["ok"])
        self.assertIn("nosuchvar", str(bad["errors"]))

    def test_entry_with_condition_arg_and_exit_call(self):
        cs = candles_up_then_down()
        script = ('strategy.entry("Buy", strategy.long, close > 115, qty=3)\n'
                  'strategy.exit("SLTP", from_entry="Buy", stop=0.02, limit=0.04)\n')
        r = se.run_strategy(cs, script, default_qty=1, cost_pct=0.0, slip_pct=0.0)
        self.assertTrue(r["ok"], r.get("errors"))
        self.assertEqual(r["entries"][0]["slPct"], 2.0)
        self.assertEqual(r["entries"][0]["tpPct"], 4.0)
        self.assertEqual(r["entries"][0]["qty"], 3.0)

    def test_no_entry_is_error(self):
        r = se.run_strategy(candles_up_then_down(), 'x = close > 100\n', default_qty=1)
        self.assertFalse(r["ok"])

    def test_expression_precedence(self):
        ctx = {"close": [10.0, 20.0], "vwap": [15.0, 15.0], "rsi": [80.0, 40.0]}
        out = se.eval_expression("close > vwap and rsi < 70", ctx, 2)
        self.assertEqual(out, [False, True])
        out2 = se.eval_expression("close + 5 * 2", ctx, 2)
        self.assertEqual(out2, [20.0, 30.0])


class TestDemoCrypto(unittest.TestCase):
    def test_password_roundtrip(self):
        salt, digest = fb._hash_pw("testpass123")
        self.assertTrue(fb._verify_pw("testpass123", salt, digest))
        self.assertFalse(fb._verify_pw("wrongpass", salt, digest))
        self.assertNotIn("testpass123", digest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
