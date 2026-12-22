"""
Wave 2 Batch P3 — Model Refinement Regression Suite
===================================================
Covers:
  - AQ-01: skor R:R kontinu
  - AQ-08: evidence_confidence multidimensi & hard risk gate
  - AQ-09: ATR Wilder (gap / outlier / histori pendek)
"""
from __future__ import annotations

import unittest
from datetime import date

import numpy as np
import pandas as pd

from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    RISK_GATE_THRESHOLD,
    analyze_instrument,
    apply_buy_guards,
    calculate_sbn_bond_math,
    combine_evidence_dimensions,
    compute_atr,
    generate_synthetic_ohlcv,
    reevaluate_carried_forward_instrument,
    rr_to_score,
)

REF = date(2026, 12, 22)
FLOW = {
    "flow_score": 90.0,
    "flow_20d_status": "POSITIVE",
    "fundamental_score": 90.0,
    "note": "Inflow",
    "updated_at_utc": "2026-12-22T01:00:00Z",
}


def _ohlc_from_tr(trs):
    """OHLC dengan Close konstan sehingga True Range tiap bar persis sama dengan `trs`."""
    tr = np.array(trs, dtype=float)
    return pd.DataFrame({"High": 100 + tr / 2, "Low": 100 - tr / 2, "Close": np.full(len(tr), 100.0)})


def _wilder_reference(trs, window=14):
    atr = sum(trs[:window]) / window
    for tr in trs[window:]:
        atr = (atr * (window - 1) + tr) / window
    return atr


class TestAQ01RRScore(unittest.TestCase):
    def test_prd_tier_values_preserved(self):
        for rr, score in [(1.5, 50.0), (2.0, 75.0), (2.5, 85.0), (3.0, 95.0), (9.0, 95.0)]:
            self.assertEqual(rr_to_score(rr, "EARLY_CAPITAL_ROTATION"), score)

    def test_continuous_and_monotonic(self):
        scores = [rr_to_score(i / 100, "EARLY_CAPITAL_ROTATION") for i in range(1, 401)]
        steps = [b - a for a, b in zip(scores, scores[1:])]
        self.assertGreaterEqual(min(steps), 0.0)
        self.assertLessEqual(max(steps), 0.75)

    def test_invalid_rr_and_preservation(self):
        self.assertEqual(rr_to_score(None, "EARLY_CAPITAL_ROTATION"), 0.0)
        self.assertEqual(rr_to_score(-1.0, "EARLY_CAPITAL_ROTATION"), 0.0)
        self.assertEqual(rr_to_score(None, "CAPITAL_PRESERVATION"), 85.0)


class TestAQ09WilderATR(unittest.TestCase):
    def test_matches_recursive_definition(self):
        trs = list(np.random.default_rng(7).uniform(0.5, 6.0, 120))
        self.assertAlmostEqual(compute_atr(_ohlc_from_tr(trs)), _wilder_reference(trs), places=9)

    def test_outlier_decays_instead_of_dropping_out(self):
        base = [2.0] * 60
        at_shock = compute_atr(_ohlc_from_tr(base + [30.0]))
        self.assertAlmostEqual(at_shock, 2.0 + 28.0 / 14, places=9)
        # SMA akan kembali ke 2.0 tepat 14 bar kemudian; Wilder meluruh bertahap
        later = compute_atr(_ohlc_from_tr(base + [30.0] + [2.0] * 14))
        self.assertAlmostEqual(later, 2.0 + (28.0 / 14) * (13 / 14) ** 14, places=9)

    def test_overnight_gap_counts_as_true_range(self):
        df = _ohlc_from_tr([2.0] * 40)
        df.loc[39, ["High", "Low", "Close"]] = [111.0, 109.0, 110.0]  # rentang 2, gap ke 111 dari 100
        self.assertAlmostEqual(compute_atr(df), 2.0 + (11.0 - 2.0) / 14, places=9)

    def test_first_bar_outlier_does_not_dominate_short_history(self):
        trs = [50.0] + [2.0] * 29
        self.assertAlmostEqual(compute_atr(_ohlc_from_tr(trs)), _wilder_reference(trs), places=9)
        self.assertLess(compute_atr(_ohlc_from_tr(trs)), 4.0)


class TestAQ08ConfidenceAndRiskGate(unittest.TestCase):
    def _gld(self, bars=260, flow=None, bench=True, volume=True, **meta_over):
        meta = {**next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD"), **meta_over}
        df = generate_synthetic_ohlcv(100.0, 0.35, 0.12, seed=99, end_date=REF.isoformat()).tail(bars).copy()
        bench_df = df.copy() if bench else None
        if not volume:
            df = df.drop(columns=["Volume"])
        return analyze_instrument(meta, df, bench_df, {}, flow, ref_date=REF)

    def test_combine_rules(self):
        dims = {"price": "HIGH", "technical": "HIGH", "flow": "HIGH", "liquidity": "HIGH"}
        self.assertEqual(combine_evidence_dimensions(dims), "HIGH")
        self.assertEqual(combine_evidence_dimensions({**dims, "flow": "MEDIUM"}), "MEDIUM")
        self.assertEqual(combine_evidence_dimensions({**dims, "flow": "MEDIUM", "technical": "MEDIUM"}), "MEDIUM")
        self.assertEqual(
            combine_evidence_dimensions({**dims, "flow": "MEDIUM", "technical": "MEDIUM", "liquidity": "MEDIUM"}), "LOW"
        )
        self.assertEqual(combine_evidence_dimensions({**dims, "price": "LOW"}), "LOW")

    def test_accumulated_gaps_reach_low(self):
        self.assertEqual(self._gld(flow=FLOW)["scores"]["evidence_confidence"], "HIGH")
        # Histori pendek + tanpa benchmark = satu dimensi teknikal, tidak dihitung dua kali
        one = self._gld(bars=60, flow=FLOW, bench=False)["scores"]
        self.assertEqual(one["evidence_confidence"], "MEDIUM")
        self.assertEqual([k for k, v in one["evidence_dimensions"].items() if v != "HIGH"], ["technical"])
        three = self._gld(bars=60, flow=None, volume=False)["scores"]
        self.assertEqual(three["evidence_confidence"], "LOW")

    def test_guard_boundaries(self):
        buy = "BUY CANDIDATE (PULLBACK/CONDITIONAL)"
        self.assertEqual(apply_buy_guards(buy, RISK_GATE_THRESHOLD - 0.1, "HIGH"), buy)
        self.assertEqual(apply_buy_guards(buy, RISK_GATE_THRESHOLD, "HIGH"), "WATCH")
        self.assertEqual(apply_buy_guards(buy, None, "HIGH"), "WATCH")
        self.assertEqual(apply_buy_guards(buy, 10.0, "LOW"), "WATCH")
        self.assertEqual(apply_buy_guards("WAIT — STALE DATA", 95.0, "LOW"), "WAIT — STALE DATA")

    def test_extreme_risk_caps_buy_end_to_end(self):
        def run(policy):
            meta = {
                **next(m for m in INSTRUMENT_UNIVERSE if m.get("asset_class") == "CRYPTO"),
                "policy_risk_base": policy,
            }
            df = generate_synthetic_ohlcv(100.0, 0.2, 0.8, seed=3, end_date=REF.isoformat())
            df["Volume"] = 1.0  # likuiditas terburuk
            return analyze_instrument(meta, df, df, {}, FLOW, ref_date=REF)

        low, high = run(20), run(95)
        self.assertTrue(low["verdict"].startswith("BUY"))
        self.assertFalse(low["scores"]["risk_gate_triggered"])
        self.assertGreaterEqual(high["scores"]["risk_score"], RISK_GATE_THRESHOLD)
        self.assertTrue(high["scores"]["risk_gate_triggered"])
        self.assertEqual(high["verdict"], "WATCH")

    def test_long_duration_sbn_is_gated(self):
        short = calculate_sbn_bond_math("FR0103", 91.2, 6.75, "2035-07-15", "2026-12-22")
        long = calculate_sbn_bond_math("FR-30Y", 91.2, 6.75, "2055-07-15", "2026-12-22")
        self.assertTrue(short["verdict"].startswith("BUY"))
        self.assertEqual(long["verdict"], "WATCH")
        self.assertIn("ditahan", long["warning"])
        self.assertNotIn("ditahan", short["warning"])

    def test_carry_forward_updates_price_dimension_and_guards(self):
        inst = self._gld(flow=FLOW)
        carried = reevaluate_carried_forward_instrument(inst, ref_date=REF)
        self.assertEqual(carried["scores"]["evidence_dimensions"]["price"], "MEDIUM")
        self.assertEqual(carried["scores"]["evidence_confidence"], "MEDIUM")
        # Snapshot lama (sebelum risk gate) yang dibawa ulang tetap terkena pengaman
        inst["verdict"], inst["scores"]["risk_score"] = "BUY CANDIDATE (PULLBACK/CONDITIONAL)", 85.0
        self.assertEqual(reevaluate_carried_forward_instrument(inst, ref_date=REF)["verdict"], "WATCH")


if __name__ == "__main__":
    unittest.main()
