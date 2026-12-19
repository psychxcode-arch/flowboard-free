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


class TestIndicatorsV3(unittest.TestCase):
    def test_rsi_extremes(self):
        up = [100 + i for i in range(30)]
        r = fb.indicators.rsi_series(up)
        self.assertEqual(r[-1], 100.0)
        flat = [100.0] * 30
        self.assertEqual(fb.indicators.rsi_series(flat)[-1], 50.0)
        self.assertIsNone(r[5])

    def test_atr_and_macd_lengths(self):
        cs = [{"t": i, "o": 100.0, "h": 102.0, "l": 99.0, "c": 101.0, "v": 1} for i in range(60)]
        atr = fb.indicators.atr_series(cs)
        self.assertTrue(all(x is not None for x in atr[14:]))
        line, sig, hist = fb.indicators.macd_series([c["c"] for c in cs])
        self.assertEqual(len(line), 60)
        self.assertTrue(any(x is not None for x in hist))

    def test_fvg_detect_and_fill(self):
        def C(o, h, l, c):
            return {"t": 0, "o": o, "h": h, "l": l, "c": c, "v": 1}
        cs = [C(100, 101, 99, 100), C(100, 101, 99, 100),          # i=2 gap: low 102 > high[0] 101
              C(101, 103, 102, 102.5), C(102, 103, 102, 102.5)]
        fvg = fb.indicators.detect_fvg(cs)
        self.assertTrue(any(z["type"] == "bullish" and z["bottom"] == 101 and z["top"] == 102 for z in fvg), fvg)
        cs.append(C(100, 101, 100.5, 100.8))  # trades through zone bottom -> filled
        fvg2 = fb.indicators.detect_fvg(cs)
        self.assertFalse(any(z["type"] == "bullish" for z in fvg2), fvg2)

    def test_sweep_detect(self):
        def C(o, h, l, c):
            return {"t": 0, "o": o, "h": h, "l": l, "c": c, "v": 1}
        cs = [C(100, 101, 99, 100) for _ in range(12)]
        cs[11] = C(100, 103, 99.5, 100.5)  # wick above prior high 101, closes inside
        sweeps = fb.indicators.detect_liquidity_sweeps(cs)
        self.assertTrue(any(s["side"] == "bearish_sweep" for s in sweeps), sweeps)

    def test_trade_plan_math(self):
        p = fb.indicators.build_trade_plan(110.0, 105.0, 4.0)
        self.assertEqual(p["direction"], "LONG")
        self.assertEqual(p["entry"], 105.0)
        self.assertAlmostEqual(p["target1"] - p["entry"], p["riskPerShare"])
        self.assertAlmostEqual(p["target2"] - p["entry"], 2 * p["riskPerShare"])
        s = fb.indicators.build_trade_plan(100.0, 105.0, 4.0)
        self.assertEqual(s["direction"], "SHORT")
        self.assertAlmostEqual(s["entry"] - s["target1"], s["riskPerShare"])

    def test_pcr_maxpain(self):
        rows = [{"strike": 100, "ce_oi": 1000, "pe_oi": 2000},
                {"strike": 110, "ce_oi": 500, "pe_oi": 250}]
        out = fb.indicators.pcr_maxpain(rows)
        self.assertEqual(out["pcr"], 1.5)
        self.assertEqual(out["maxPain"], 100.0)

    def test_sim_target_and_sl_first(self):
        def C(o, h, l, c):
            return {"t": 0, "o": o, "h": h, "l": l, "c": c, "v": 1}
        cs = [C(100, 100, 100, 100)] * 3 + [C(100, 103, 99.5, 102.5), C(102, 103, 101, 102)]
        sig = lambda i, _cs: "long" if i == 2 else None
        lng, sht, trades = fb.indicators.simulate_sl_target(cs, sig, sl_pct=1.0, rr=2.0, cost_pct=0.0, slip_pct=0.0)
        self.assertEqual(trades[0]["reason"], "TARGET")
        self.assertAlmostEqual(trades[0]["pnlPct"], 2.0, places=2)
        cs2 = [C(100, 100, 100, 100)] * 3 + [C(100, 103, 98, 100)]
        _, _, tr2 = fb.indicators.simulate_sl_target(cs2, sig, sl_pct=1.0, rr=2.0, cost_pct=0.0, slip_pct=0.0)
        self.assertEqual(tr2[0]["reason"], "SL")  # both touched -> SL first (pessimistic)

    def test_state_store_file_roundtrip(self):
        import state_store
        if (os.environ.get("DATABASE_URL") or ""):
            self.skipTest("DATABASE_URL set — file backend test skipped")
        state_store.set_json("_test_v3", {"a": 1})
        self.assertEqual(state_store.get_json("_test_v3"), {"a": 1})
        # Windows-safe filenames: keys with ':' (demo_paper:user) must not crash os.replace
        self.assertNotIn(":", state_store._safe_name("demo_paper:user"))
        state_store.set_json("demo_paper:testuser", {"trades": []})
        self.assertEqual(state_store.get_json("demo_paper:testuser"), {"trades": []})
        try:
            os.remove(os.path.join(state_store.STATE_DIR, state_store._safe_name("demo_paper:testuser") + ".json"))
        except Exception:
            pass
        try:
            os.remove(os.path.join(state_store.STATE_DIR, "_test_v3.json"))
        except Exception:
            pass


class TestBhavcopyParsers(unittest.TestCase):
    def test_delivery_nse_format(self):
        text = ("SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,DELIV_QTY,%DELIV_QTY\n"
                "RELIANCE,EQ,2500,2550,2480,2540,2540,2500,1000000,234000,23.40\n"
                "TCS,EQ,3000,3050,2980,3040,3040,3020,500000,100000,20.00\n")
        row = md.parse_delivery_row(text, "RELIANCE")
        self.assertEqual(row["deliveryPct"], 23.4)
        self.assertEqual(row["deliveryQty"], 234000)
        self.assertAlmostEqual(row["pctChange"], 1.6)

    def test_futures_oi_nearest_expiry(self):
        from datetime import date
        text = ("INSTRUMENT_TYPE,SYMBOL,EXPIRY_DT,OPEN,HIGH,LOW,CLOSE,OPEN_INT\n"
                "FUTSTK,RELIANCE,30-Dec-2026,2500,2550,2480,2540,5000000\n"
                "FUTSTK,RELIANCE,27-Jan-2027,2520,2560,2500,2550,3000000\n"
                "OPTSTK,RELIANCE,30-Dec-2026,10,12,9,11,999999\n")
        row = md.parse_futures_oi_row(text, "RELIANCE", on_date=date(2026, 12, 19))
        self.assertEqual(row["openInterest"], 5000000)
        self.assertEqual(row["expiry"], "30-Dec-2026")

    def test_option_rows_and_broker_normalizers(self):
        payload = {"records": {"data": [{"strikePrice": 100,
                                          "CE": {"openInterest": 10, "changeinOpenInterest": 2},
                                          "PE": {"openInterest": 20, "changeinOpenInterest": -1}}]}}
        rows = md.parse_option_chain_rows(payload)
        self.assertEqual(rows[0]["ce_oi"], 10.0)
        dhan_rows = oi.rows_from_dhan_oc({"100": {"ce": {"oi": 5}, "pe": {"oi": 7}}})
        self.assertEqual(dhan_rows[0]["pe_oi"], 7.0)
        angel_rows = oi.rows_from_angel_greeks([
            {"strikePrice": "100", "strikeType": "CE", "openInterest": "11"},
            {"strikePrice": "100", "strikeType": "PE", "openInterest": "22"}])
        self.assertEqual(angel_rows[0]["ce_oi"], 11.0)
        self.assertEqual(angel_rows[0]["pe_oi"], 22.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
