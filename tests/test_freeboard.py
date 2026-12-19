"""Unit tests for FlowBoard Free v2 pure logic. Run: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import app as fb  # noqa: E402
import oi_providers as oi  # noqa: E402
import config_store  # noqa: E402
import market_data as md  # noqa: E402
import time  # noqa: E402


class TestBuildup(unittest.TestCase):
    def test_classification(self):
        self.assertEqual(oi.classify_buildup(2.0, 8.0), "LONG BUILD-UP")
        self.assertEqual(oi.classify_buildup(-2.0, 8.0), "SHORT BUILD-UP")
        self.assertEqual(oi.classify_buildup(2.0, -8.0), "SHORT COVERING")
        self.assertEqual(oi.classify_buildup(-2.0, -8.0), "LONG UNWINDING")
        self.assertEqual(oi.classify_buildup(0.1, 8.0), "NEUTRAL / NO OI SIGNAL")
        self.assertEqual(oi.classify_buildup(2.0, None), "OI UNAVAILABLE")

    def test_oi_score_component_bounds(self):
        self.assertEqual(oi.oi_score_component(50), 25.0)
        self.assertEqual(oi.oi_score_component(-50), -25.0)
        self.assertEqual(oi.oi_score_component(5), 12.5)


class TestScore(unittest.TestCase):
    def row(self, **kw):
        r = {"pct": 4.0, "vwapDist": 1.5, "_rangePos": 0.9, "oiPct": 10.0, "oi": 1000}
        r.update(kw)
        return r

    def test_v1_weights_sum_100(self):
        total, bd, ver = fb.score_for(self.row(), 1.5, "bull")
        self.assertEqual(ver, 1)
        self.assertAlmostEqual(sum(bd.values()), total, places=1)

    def test_v2_weights_sum_100(self):
        total, bd, ver = fb.score_for(self.row(), 1.5, "bull", with_oi=True)
        self.assertEqual(ver, 2)
        self.assertIn("oi", bd)
        self.assertAlmostEqual(sum(bd.values()), total, places=1)

    def test_bear_mirror(self):
        total, bd, _ = fb.score_for(self.row(pct=-4.0, vwapDist=-1.5, _rangePos=0.1, oiPct=10.0), -1.5, "bear", with_oi=True)
        self.assertGreater(total, 80)


class TestAlerts(unittest.TestCase):
    def test_vwap_cross_states(self):
        a = {"symbol": "SWIGGY", "kind": "vwap_above"}
        self.assertTrue(fb.evaluate_alert(a, {"symbol": "SWIGGY", "ltp": 100, "vwapDist": 0.5}, set(), set()))
        self.assertFalse(fb.evaluate_alert(a, {"symbol": "SWIGGY", "ltp": 100, "vwapDist": -0.5}, set(), set()))
        self.assertFalse(fb.evaluate_alert(a, None, set(), set()))

    def test_price_and_top3(self):
        row = {"symbol": "SWIGGY", "ltp": 216.0, "vwapDist": 1.0}
        self.assertTrue(fb.evaluate_alert({"kind": "price_above", "value": 210}, row, set(), set()))
        self.assertFalse(fb.evaluate_alert({"kind": "price_below", "value": 210}, row, set(), set()))
        self.assertTrue(fb.evaluate_alert({"kind": "top_bull_3"}, row, {"SWIGGY"}, set()))


class TestOrderBlockDetection(unittest.TestCase):
    def candle(self, o, h, l, c, t):
        return {"t": t, "o": o, "h": h, "l": l, "c": c, "v": 100}

    def test_bullish_ob_detected(self):
        cs = [self.candle(100, 101, 99, 100.5, i) for i in range(10)]
        cs[5] = self.candle(102, 103, 99, 100, 5)          # bearish origin (range 4)
        cs[6] = self.candle(101, 106, 100, 105.5, 6)       # displacement breaks prior high, body 4.5
        zones = fb.detect_order_blocks(cs)
        bull = [z for z in zones if z["type"] == "bullish"]
        self.assertTrue(any(z["startIdx"] == 5 for z in bull), zones)

    def test_no_ob_on_flat(self):
        cs = [self.candle(100, 100.5, 99.5, 100.2, i) for i in range(20)]
        self.assertEqual(fb.detect_order_blocks(cs), [])


class TestVWAP(unittest.TestCase):
    def test_vwap_math(self):
        cs = [{"h": 110, "l": 100, "c": 105, "v": 10}, {"h": 120, "l": 110, "c": 115, "v": 30}]
        # typical prices 105, 115 -> (105*10 + 115*30)/40 = 112.5
        self.assertAlmostEqual(fb.vwap_of(cs), 112.5)


class TestConfigMasking(unittest.TestCase):
    def test_mask_never_full(self):
        self.assertEqual(config_store.mask("abcdefgh"), "****efgh")
        self.assertIsNone(config_store.mask(""))
        self.assertEqual(config_store.mask("ab"), "****")


class TestMarketDataParsers(unittest.TestCase):
    def test_parse_indices(self):
        payload = {"data": [
            {"index": "NIFTY 50", "last": 25728.55, "percentChange": 0.27, "previousClose": 25660.25},
            {"index": "INDIA VIX", "last": 13.39, "percentChange": -8.14},
            {"index": "BANK NIFTY", "last": 999, "percentChange": 1},
        ]}
        out = md.parse_indices(payload)
        self.assertEqual(out["NIFTY 50"]["ltp"], 25728.55)
        self.assertEqual(out["INDIA VIX"]["pct"], -8.14)
        self.assertNotIn("BANK NIFTY", out)

    def test_parse_equity_quote(self):
        payload = {"priceInfo": {"lastPrice": 303.0, "previousClose": 290.0, "pChange": 4.48}}
        q = md.parse_equity_quote(payload)
        self.assertEqual(q["ltp"], 303.0)
        self.assertAlmostEqual(q["pct"], 4.48)
        self.assertIsNone(md.parse_equity_quote({}))
        self.assertIsNone(md.parse_equity_quote(None))

    def test_sum_oi_option_chain(self):
        payload = {"records": {"data": [
            {"strikePrice": 100, "CE": {"openInterest": 1000}, "PE": {"openInterest": 2000}},
            {"strikePrice": 110, "CE": {"openInterest": 500}, "PE": {"openInterest": 250}},
        ]}}
        self.assertEqual(md.sum_oi_from_option_chain(payload), 3750.0)
        self.assertEqual(md.sum_oi_from_option_chain({}), 0.0)

    def test_rows_to_candles_skips_missing_close(self):
        rows = [(1, 10, 11, 9, 10.5, 100), (2, 10, 11, 9, None, 100), (3, None, None, None, 12, 0)]
        cs = md.rows_to_candles(rows)
        self.assertEqual(len(cs), 2)
        self.assertEqual(cs[1]["o"], 12.0)

    def test_rate_limiter_spacing(self):
        lim = md.RateLimiter(0.15)
        t0 = time.time(); lim.acquire(); lim.acquire(); lim.acquire()
        self.assertGreaterEqual(time.time() - t0, 0.28)  # 2 intervals

    def test_with_retry_eventually_succeeds(self):
        calls = {"n": 0}
        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionError("429")
            return "ok"
        self.assertEqual(md.with_retry(flaky, attempts=3, base_delay=0.01), "ok")
        def always_fail():
            raise ValueError("boom")
        with self.assertRaises(ValueError):
            md.with_retry(always_fail, attempts=2, base_delay=0.01)


if __name__ == "__main__":
    unittest.main(verbosity=2)
