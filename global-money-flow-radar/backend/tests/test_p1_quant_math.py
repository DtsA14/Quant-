"""
Wave 2 Batch P1 — Quant Mathematical Correctness Regression & Adversarial Suite
===============================================================================
Covers:
  - AQ-02: Short-history momentum (no SMA50=EMA20 / SMA200=SMA50 substitution, weight normalization, confidence cap)
  - AQ-07: Relative Strength benchmark availability & horizon completeness + confidence adjustment
  - QA-10: CFTC COT & TFF minimum history (>=52W, >=156W) + Min-Max COT Index vs Empirical Percentile Rank
  - AQ-04 / AQ-05 / AQ-06: Bond Math Act/Act ICMA dirty-price YTM, Duration, Convexity, Same-Horizon R:R
  - Adversarial Bond Math B01–B08
"""
from __future__ import annotations

import math
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    calculate_sbn_bond_math,
    compute_relative_strength,
    fetch_cftc_cot_disaggregated,
    fetch_cftc_tff_financial,
    generate_synthetic_ohlcv,
)


class _FakeResp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._p


class TestWave2P1QuantMath(unittest.TestCase):
    # ------------------------------------------------------------------
    # AQ-02 & AQ-07: Short-History Momentum & RS Completeness
    # ------------------------------------------------------------------
    def test_aq02_short_history_no_sma_substitution_and_confidence_cap(self) -> None:
        meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
        ref = date(2026, 12, 22)
        full_df = generate_synthetic_ohlcv(100.0, 0.35, 0.12, seed=99, end_date=ref.isoformat(), days=260)
        flow_ov = {
            "flow_score": 82.0,
            "flow_20d_status": "POSITIVE",
            "note": "Inflow ETF",
            "updated_at_utc": f"{ref.isoformat()}T01:00:00Z",
        }

        res_30 = analyze_instrument(meta, full_df.tail(30), full_df.tail(30), {}, flow_ov, ref_date=ref)
        self.assertIsNone(res_30["price_action"]["sma50"])
        self.assertIsNone(res_30["price_action"]["sma200"])
        self.assertEqual(res_30["price_action"]["history_status"], "INSUFFICIENT_HISTORY")
        self.assertEqual(res_30["price_action"]["available_trend_indicators"], ["EMA20"])
        self.assertEqual(res_30["scores"]["evidence_confidence"], "MEDIUM")

        res_100 = analyze_instrument(meta, full_df.tail(100), full_df.tail(100), {}, flow_ov, ref_date=ref)
        self.assertIsNotNone(res_100["price_action"]["sma50"])
        self.assertIsNone(res_100["price_action"]["sma200"])
        self.assertEqual(res_100["price_action"]["history_status"], "INSUFFICIENT_HISTORY")
        self.assertEqual(res_100["scores"]["evidence_confidence"], "MEDIUM")

        res_200 = analyze_instrument(meta, full_df.tail(200), full_df.tail(200), {}, flow_ov, ref_date=ref)
        self.assertIsNotNone(res_200["price_action"]["sma50"])
        self.assertIsNotNone(res_200["price_action"]["sma200"])
        self.assertEqual(res_200["price_action"]["history_status"], "FULL")
        self.assertEqual(res_200["scores"]["evidence_confidence"], "HIGH")

    def test_aq07_relative_strength_missing_benchmark_and_partial_horizons(self) -> None:
        meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "BBCA.JK")
        ref = date(2026, 12, 22)
        df = generate_synthetic_ohlcv(6000.0, 0.15, 0.16, seed=17, end_date=ref.isoformat(), days=260)
        flow_ov = {
            "flow_score": 82.0,
            "flow_20d_status": "POSITIVE",
            "note": "Net buy asing",
            "updated_at_utc": f"{ref.isoformat()}T01:00:00Z",
        }

        rs_none = compute_relative_strength(df["Close"], None)
        self.assertFalse(rs_none["benchmark_available"])
        self.assertEqual(rs_none["available_horizons"], [])
        self.assertEqual(rs_none["rs_completeness"], "UNAVAILABLE")

        # Missing benchmark caps confidence at MEDIUM even on 260 bars + fresh flow override
        res_no_bench = analyze_instrument(meta, df, None, {}, flow_ov, ref_date=ref)
        self.assertFalse(res_no_bench["price_action"]["relative_strength"]["benchmark_available"])
        self.assertEqual(res_no_bench["scores"]["evidence_confidence"], "MEDIUM")

        # 40-bar benchmark -> PARTIAL (only 20D)
        rs_partial = compute_relative_strength(df["Close"].tail(40), df["Close"].tail(40))
        self.assertTrue(rs_partial["benchmark_available"])
        self.assertEqual(rs_partial["available_horizons"], ["20D"])
        self.assertEqual(rs_partial["rs_completeness"], "PARTIAL")

    # ------------------------------------------------------------------
    # QA-10: CFTC Minimum History (52W / 156W) & Min-Max vs Percentile
    # ------------------------------------------------------------------
    def test_qa10_cftc_cot_and_tff_min_history_and_percentile_separation(self) -> None:
        base_d = date(2026, 12, 15)

        def make_cot_rows(n: int) -> list:
            out = []
            for i in range(n):
                d = (base_d - timedelta(days=7 * i)).isoformat()
                mm = 50.0 if i == 0 else (1000.0 if i == 1 else float(i % 40))
                out.append(
                    {
                        "report_date_as_yyyy_mm_dd": d,
                        "m_money_positions_long_all": str(mm + 10000),
                        "m_money_positions_short_all": "10000",
                        "prod_merc_positions_long": "5000",
                        "prod_merc_positions_short": str(5000 + mm),
                    }
                )
            return out

        def make_tff_rows(n: int) -> list:
            out = []
            for i in range(n):
                d = (base_d - timedelta(days=7 * i)).isoformat()
                am = 50.0 if i == 0 else (1000.0 if i == 1 else float(i % 40))
                out.append(
                    {
                        "report_date_as_yyyy_mm_dd": d,
                        "asset_mgr_positions_long": str(am + 10000),
                        "asset_mgr_positions_short": "10000",
                        "lev_money_positions_long": "5000",
                        "lev_money_positions_short": str(5000 + am),
                    }
                )
            return out

        # n=10 -> both 52W and 3Y must be None
        with patch("app.radar_engine.requests.get", return_value=_FakeResp(make_cot_rows(10))):
            cot10 = fetch_cftc_cot_disaggregated()["GOLD"]
        self.assertIsNone(cot10["managed_money_52w_index"])
        self.assertIsNone(cot10["managed_money_3y_index"])
        self.assertIsNone(cot10["divergence_score"])
        self.assertEqual(cot10["history_status_52w"], "INSUFFICIENT_HISTORY")
        self.assertEqual(cot10["history_status_3y"], "INSUFFICIENT_HISTORY")

        # n=52 -> 52W present, 3Y still None
        with patch("app.radar_engine.requests.get", return_value=_FakeResp(make_cot_rows(52))):
            cot52 = fetch_cftc_cot_disaggregated()["GOLD"]
        self.assertIsNotNone(cot52["managed_money_52w_index"])
        self.assertIsNone(cot52["managed_money_3y_index"])
        self.assertEqual(cot52["history_status_52w"], "FULL")
        self.assertEqual(cot52["history_status_3y"], "INSUFFICIENT_HISTORY")

        # n=156 -> both present + explicit separation of Min-Max (5.0) vs Empirical Percentile (99.4%)
        with patch("app.radar_engine.requests.get", return_value=_FakeResp(make_cot_rows(156))):
            cot156 = fetch_cftc_cot_disaggregated()["GOLD"]
        self.assertEqual(cot156["index_methodology"], "MIN_MAX_RANGE_INDEX")
        self.assertAlmostEqual(cot156["managed_money_3y_index"], 5.0, places=1)
        self.assertAlmostEqual(cot156["managed_money_3y_percentile"], 99.4, places=1)

        # TFF n=52 -> 52W present, 3Y None
        with patch("app.radar_engine.requests.get", return_value=_FakeResp(make_tff_rows(52))):
            tff52 = fetch_cftc_tff_financial()["SP500_EMINI"]
        self.assertIsNotNone(tff52["asset_mgr_52w_index"])
        self.assertIsNone(tff52["asset_mgr_3y_index"])
        self.assertEqual(tff52["history_status_3y"], "INSUFFICIENT_HISTORY")

    # ------------------------------------------------------------------
    # AQ-04, AQ-05, AQ-06 + Adversarial B01–B08: Bond Math Act/Act ICMA
    # ------------------------------------------------------------------
    def test_aq04_05_06_bond_math_exact_act_act_and_same_horizon_rr(self) -> None:
        # Near-coupon 2026-12-22: independent exact Act/Act YTM=8.199%, ModDur=6.08y, n=18, AI=2.935%
        res_near = calculate_sbn_bond_math(
            series_code="FR0103",
            clean_price_pct=91.20,
            coupon_rate_pct=6.75,
            maturity_date_str="2035-07-15",
            settlement_date_str="2026-12-22",
            tax_rate=0.10,
            target_yield_bps=-75.0,
            stop_yield_bps=50.0,
        )
        sp_near = res_near["bond_specs"]
        self.assertEqual(sp_near["day_count_convention"], "ACT/ACT_ICMA")
        self.assertEqual(sp_near["coupon_count"], 18)
        self.assertAlmostEqual(sp_near["accrued_interest_pct"], 2.935, places=2)
        self.assertAlmostEqual(sp_near["ytm_gross_pct"], 8.199, delta=0.005)
        self.assertAlmostEqual(sp_near["modified_duration_yrs"], 6.08, delta=0.015)

        # Mid-coupon 2026-10-15: independent exact Act/Act YTM=8.175%, ModDur=6.26y, n=18, w=0.5000
        res_mid = calculate_sbn_bond_math(
            series_code="FR0103",
            clean_price_pct=91.20,
            coupon_rate_pct=6.75,
            maturity_date_str="2035-07-15",
            settlement_date_str="2026-10-15",
            tax_rate=0.10,
            target_yield_bps=-75.0,
            stop_yield_bps=50.0,
        )
        sp_mid = res_mid["bond_specs"]
        self.assertEqual(sp_mid["coupon_count"], 18)
        self.assertAlmostEqual(sp_mid["fractional_period_w"], 0.5, places=3)
        self.assertAlmostEqual(sp_mid["ytm_gross_pct"], 8.175, delta=0.005)
        self.assertAlmostEqual(sp_mid["modified_duration_yrs"], 6.26, delta=0.015)

        # AQ-06: Same-horizon instant price R:R separated from mixed-horizon carry-to-shock ratio
        sc = res_near["scenario_math"]
        self.assertEqual(sc["rr_methodology"], "SAME_HORIZON_INSTANT_SHOCK")
        self.assertGreaterEqual(sc["risk_reward_ratio"], 1.30)
        self.assertLessEqual(sc["risk_reward_ratio"], 1.50)
        self.assertGreater(sc["carry_to_mtm_shock_ratio"], 3.0)
        self.assertGreater(sc["stop_horizon_total_return_net_pct"], 0.0)

    def test_bond_math_adversarial_cases_b01_to_b08(self) -> None:
        # B01: clean_price = 0 -> ValueError (not ZeroDivisionError)
        with self.assertRaises(ValueError):
            calculate_sbn_bond_math("FR0103", 0.0, 6.75, "2035-07-15", "2026-12-22")

        # B02: negative coupon -> ValueError
        with self.assertRaises(ValueError):
            calculate_sbn_bond_math("FR0103", 91.2, -5.0, "2035-07-15", "2026-12-22")

        # B03: settlement after maturity -> ValueError
        with self.assertRaises(ValueError):
            calculate_sbn_bond_math("FR0103", 91.2, 6.75, "2026-12-20", "2026-12-22")

        # B04: unsolvable extreme price -> ValueError (solver non-convergence)
        with self.assertRaises(ValueError):
            calculate_sbn_bond_math("FR0103", 100000.0, 6.75, "2035-07-15", "2026-12-22")

        # B05: absurdly large accrued interest (> 1 coupon period) -> ValueError
        with self.assertRaises(ValueError):
            calculate_sbn_bond_math("FR0103", 91.2, 6.75, "2035-07-15", "2026-12-22", accrued_interest_pct=25.0)

        # B07: horizon exceeding maturity -> clamped safely with flag
        res_b07 = calculate_sbn_bond_math("FR0103", 91.2, 6.75, "2027-07-15", "2026-12-22", horizon_months=36)
        self.assertTrue(res_b07["scenario_math"]["horizon_adjusted_to_maturity"])
        self.assertLess(res_b07["scenario_math"]["horizon_months"], 12.0)

        # B08: extreme yield shift stability (full repricing stays finite & sensible)
        res_b08 = calculate_sbn_bond_math(
            "FR0103", 91.2, 6.75, "2035-07-15", "2026-12-22", target_yield_bps=-500.0, stop_yield_bps=800.0
        )
        self.assertTrue(math.isfinite(res_b08["scenario_math"]["target_total_return_net_pct"]))
        self.assertTrue(math.isfinite(res_b08["scenario_math"]["stop_mtm_drawdown_pct"]))
        self.assertLess(res_b08["scenario_math"]["stop_mtm_drawdown_pct"], 0.0)


if __name__ == "__main__":
    unittest.main()
