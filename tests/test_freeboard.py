"""Unit tests for FlowBoard Free v2 pure logic. Run: python -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import app as fb  # noqa: E402
import oi_providers as oi  # noqa: E402
import config_store  # noqa: E402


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
