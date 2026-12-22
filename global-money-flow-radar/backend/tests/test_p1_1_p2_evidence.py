"""
Wave 2 Batch P1.1 (01-03) & P2 — Residual Guards & Evidence Integrity Regression Suite
=====================================================================================
Covers:
  - P1.1-01: flow_override timestamp kosong / rusak / masa depan
  - P1.1-02: Bond Math vs QuantLib (library independen) + provenance accrued interest manual
  - P1.1-03: urutan baris CFTC COT & TFF
  - AI-02: nominal, mata uang, arah & konteks arus pada evidence_quote
  - AI-03: konfirmasi lintas penerbit pada 6 dimensi klaim
  - AI-04: pengikatan URL & checklist boolean Lapisan C
"""
from __future__ import annotations

import json
import random
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from app.ai_validator import (
    LAYER_C_CHECKLIST,
    _has_hard_integrity_error,
    run_layer_c_crosscheck,
    validate_flow_override_deterministic,
    validate_fund_flow_deterministic,
)
from app.evidence_claims import extract_money_amounts, has_flow_context, source_origin
from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    calculate_sbn_bond_math,
    fetch_cftc_cot_disaggregated,
    fetch_cftc_tff_financial,
    generate_synthetic_ohlcv,
)
from app.schemas import BondMathRequest

try:
    import QuantLib as ql
except ImportError:  # requirements-dev.txt
    ql = None

TODAY = date.today().isoformat()


class _FakeResp:
    def __init__(self, payload):
        self._p = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._p


class TestP11FlowOverrideTimestamp(unittest.TestCase):
    REF = date(2026, 12, 22)

    def _run(self, **ts):
        meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "BBCA.JK")
        df = generate_synthetic_ohlcv(6000.0, 0.20, 0.16, seed=11, end_date=self.REF.isoformat(), days=260)
        ov = {"flow_score": 85.0, "flow_20d_status": "POSITIVE", "note": "Inflow asing Rp822M", **ts}
        return analyze_instrument(meta, df, df, {}, ov, ref_date=self.REF)

    def test_missing_broken_and_future_timestamps_are_never_fresh(self) -> None:
        cases = [
            {},
            {"updated_at_utc": None},
            {"updated_at_utc": ""},
            {"updated_at_utc": "kemarin"},
            {"updated_at_utc": "2026-13-45T00:00:00Z"},
            {"updated_at_utc": "2026-12-20garbage"},
            {"updated_at_utc": "2026-12-23T00:00:00Z"},
            {"updated_at_utc": "2099-01-01T00:00:00Z"},
        ]
        for ts in cases:
            with self.subTest(ts=ts):
                res = self._run(**ts)
                self.assertEqual(res["flow_and_positioning"]["flow_freshness"], "UNKNOWN_TIMESTAMP")
                self.assertEqual(res["scores"]["evidence_confidence"], "MEDIUM")

    def test_valid_timestamps_stay_fresh_and_are_compared_in_utc(self) -> None:
        # 06:00 WIB tanggal 23 masih tanggal 22 di UTC, jadi bukan masa depan
        for ts in ("2026-12-22T23:59:59Z", "2026-12-20", "2026-12-23T06:00:00+07:00"):
            with self.subTest(ts=ts):
                res = self._run(updated_at_utc=ts)
                self.assertEqual(res["flow_and_positioning"]["flow_freshness"], "FRESH")
                self.assertEqual(res["scores"]["evidence_confidence"], "HIGH")


class TestP11BondMath(unittest.TestCase):
    @staticmethod
    def _quantlib(clean: float, coupon: float, maturity: date, settle: date, freq: int) -> dict:
        def d(x: date):
            return ql.Date(x.day, x.month, x.year)

        ql.Settings.instance().evaluationDate = d(settle)
        frequency = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly}[freq]
        schedule = ql.Schedule(
            d(date(settle.year - 2, 1, 1)), d(maturity), ql.Period(frequency), ql.NullCalendar(),
            ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, False,
        )
        dc = ql.ActualActual(ql.ActualActual.ISMA, schedule)
        bond = ql.FixedRateBond(0, 100.0, schedule, [coupon / 100.0], dc)
        price = ql.BondPrice(clean, ql.BondPrice.Clean)
        y = bond.bondYield(price, dc, ql.Compounded, frequency, d(settle), 1e-12, 500)
        rate = ql.InterestRate(y, dc, ql.Compounded, frequency)
        return {
            "ai": bond.accruedAmount(d(settle)),
            "ytm": y * 100.0,
            "mac": ql.BondFunctions.duration(bond, rate, ql.Duration.Macaulay, d(settle)),
            "mod": ql.BondFunctions.duration(bond, rate, ql.Duration.Modified, d(settle)),
            "cvx": ql.BondFunctions.convexity(bond, rate, d(settle)),
        }

    @unittest.skipIf(ql is None, "QuantLib tidak terpasang (pip install -r requirements-dev.txt)")
    def test_bond_math_matches_quantlib(self) -> None:
        cases = [
            (91.20, 6.75, date(2035, 7, 15), date(2026, 12, 22), 2),  # FR0103
            (91.20, 6.75, date(2035, 7, 15), date(2026, 10, 15), 2),
            (91.20, 6.75, date(2035, 7, 15), date(2026, 7, 15), 2),  # tepat tanggal kupon
            (104.5, 8.25, date(2036, 5, 15), date(2026, 12, 22), 2),
            (99.9, 5.0, date(2027, 1, 15), date(2026, 12, 22), 2),  # periode kupon terakhir
            (97.0, 6.0, date(2031, 8, 31), date(2026, 12, 22), 2),  # akhir bulan
            (88.0, 4.0, date(2040, 3, 10), date(2026, 12, 22), 1),
            (101.0, 7.0, date(2030, 6, 20), date(2026, 12, 22), 4),
        ]
        rng = random.Random(7)
        for _ in range(40):
            cases.append(
                (
                    round(rng.uniform(70, 130), 3),
                    round(rng.uniform(2, 12), 3),
                    date(2027, 6, 1) + timedelta(days=rng.randrange(0, 9000)),
                    date(2026, 1, 1) + timedelta(days=rng.randrange(0, 400)),
                    rng.choice([1, 2, 4]),
                )
            )
        for clean, coupon, mat, settle, freq in cases:
            with self.subTest(clean=clean, coupon=coupon, mat=mat, settle=settle, freq=freq):
                ref = self._quantlib(clean, coupon, mat, settle, freq)
                got = calculate_sbn_bond_math("X", clean, coupon, mat.isoformat(), settle.isoformat(), freq=freq)["bond_specs"]
                # Toleransi = pembulatan output (3 desimal untuk AI/YTM, 2 desimal untuk durasi/konveksitas)
                self.assertAlmostEqual(got["computed_accrued_interest_pct"], ref["ai"], delta=0.00051)
                self.assertAlmostEqual(got["ytm_gross_pct"], ref["ytm"], delta=0.00051)
                self.assertAlmostEqual(got["macaulay_duration_yrs"], ref["mac"], delta=0.0051)
                self.assertAlmostEqual(got["modified_duration_yrs"], ref["mod"], delta=0.0051)
                self.assertAlmostEqual(got["convexity"], ref["cvx"], delta=0.0051)

    def _fr0103(self, ai):
        return calculate_sbn_bond_math("FR0103", 91.2, 6.75, "2035-07-15", "2026-12-22", accrued_interest_pct=ai)

    def test_manual_accrued_interest_provenance_and_warning(self) -> None:
        auto = self._fr0103(None)
        self.assertEqual(auto["bond_specs"]["accrued_interest_source"], "COMPUTED_ACT_ACT_ICMA")
        self.assertIsNone(auto["bond_specs"]["accrued_interest_deviation_pct"])
        self.assertIsNone(auto["bond_specs"]["accrued_interest_warning"])
        self.assertNotIn("PERIKSA INPUT", auto["warning"])

        ok = self._fr0103(2.94)  # hitungan 2.935
        self.assertEqual(ok["bond_specs"]["accrued_interest_source"], "MANUAL_INPUT")
        self.assertIsNone(ok["bond_specs"]["accrued_interest_warning"])

        for bad_ai in (0.0, 1.5, 3.3):
            with self.subTest(ai=bad_ai):
                bad = self._fr0103(bad_ai)
                self.assertEqual(bad["bond_specs"]["accrued_interest_pct"], bad_ai)
                self.assertAlmostEqual(bad["bond_specs"]["accrued_interest_deviation_pct"], bad_ai - 2.935, delta=0.001)
                self.assertIn("menyimpang", bad["bond_specs"]["accrued_interest_warning"])
                self.assertIn("PERIKSA INPUT", bad["warning"])

    def test_api_omitted_accrued_interest_is_computed_not_zero(self) -> None:
        req = BondMathRequest(series_code="FR0103", clean_price_pct=91.2, coupon_rate_pct=6.75, maturity_date="2035-07-15")
        self.assertIsNone(req.accrued_interest_pct)


class TestP11CftcOrdering(unittest.TestCase):
    FIELDS = {
        "cot": ("m_money_positions_long_all", "m_money_positions_short_all", "prod_merc_positions_long", "prod_merc_positions_short"),
        "tff": ("asset_mgr_positions_long", "asset_mgr_positions_short", "lev_money_positions_long", "lev_money_positions_short"),
    }

    def _rows(self, kind):
        long_a, short_a, long_b, short_b = self.FIELDS[kind]
        latest = date.today() - timedelta(days=4)
        return [
            {
                "report_date_as_yyyy_mm_dd": f"{(latest - timedelta(days=7 * i)).isoformat()}T00:00:00.000",
                long_a: str(1000 - i), short_a: "0", long_b: "0", short_b: str(1000 - i),
            }
            for i in range(160)
        ]

    def test_shuffled_or_ascending_rows_give_identical_output(self) -> None:
        for kind, fetch, code in (
            ("cot", fetch_cftc_cot_disaggregated, "GOLD"),
            ("tff", fetch_cftc_tff_financial, "SP500_EMINI"),
        ):
            rows = self._rows(kind)
            shuffled = rows[:]
            random.Random(3).shuffle(shuffled)
            results = []
            for payload in (rows, rows[::-1], shuffled):
                with patch("app.radar_engine.requests.get", return_value=_FakeResp(payload)):
                    res = fetch()[code]
                res.pop("fetched_at")
                results.append(res)
            with self.subTest(kind=kind):
                self.assertEqual(results[0]["observation_date"], rows[0]["report_date_as_yyyy_mm_dd"][:10])
                self.assertFalse(results[1]["is_stale"])
                self.assertEqual(results[0], results[1])
                self.assertEqual(results[0], results[2])

    def test_undated_rows_are_excluded_from_history(self) -> None:
        rows = self._rows("cot")[:52]
        rows[0] = {**rows[0], "report_date_as_yyyy_mm_dd": None}
        with patch("app.radar_engine.requests.get", return_value=_FakeResp(rows)):
            res = fetch_cftc_cot_disaggregated()["GOLD"]
        self.assertEqual(res["history_weeks"], 51)
        self.assertIsNone(res["managed_money_52w_index"])


class TestAI02NumericEvidence(unittest.TestCase):
    def test_money_parser_scales_and_currencies(self) -> None:
        cases = [
            ("$12.54 billion", 12.54e9, "USD"),
            ("US$700M", 700e6, "USD"),
            ("$1,234.5 million", 1234.5e6, "USD"),
            ("USD 8.1bn", 8.1e9, "USD"),
            ("12,54 miliar dolar AS", 12.54e9, "USD"),
            ("Rp1.250 miliar", 1250e9, "IDR"),
            ("Rp2,3 triliun", 2.3e12, "IDR"),
            ("Rp125M", 125e9, "IDR"),
            ("125.4亿美元", 12.54e9, "USD"),
            ("€3.2 billion", 3.2e9, "EUR"),
            ("A$3.2 billion", 3.2e9, "OTHER_DOLLAR"),
            ("12.54 billion", 12.54e9, "UNKNOWN"),
        ]
        for text, value, cur in cases:
            with self.subTest(text=text):
                amts = extract_money_amounts(text)
                self.assertEqual(len(amts), 1)
                self.assertAlmostEqual(amts[0].value, value, delta=value * 1e-9)
                self.assertEqual(amts[0].currency, cur)
        self.assertEqual(extract_money_amounts("BBCA naik 2% ke 5950 pada 2026"), [])
        self.assertTrue(extract_money_amounts("net flow of -$3.2B")[0].negative)
        self.assertFalse(any(a.negative for a in extract_money_amounts("$3-5 billion")))

    @staticmethod
    def _ff(net, quote, **extra):
        item = {
            "provider": "ICI", "dimension": "FLOW", "net_flow_usd_b": net,
            "source_url": "https://www.ici.org/flows", "evidence_quote": quote, **extra,
        }
        return validate_fund_flow_deterministic(
            item, [{"title": "Weekly flows", "url": "https://www.ici.org/flows", "published": TODAY}]
        )

    def test_fund_flow_amount_must_appear_in_quote(self) -> None:
        self.assertEqual(self._ff(12.54, "Equity funds drew $12.54 billion")["status"], "PASS")
        self.assertEqual(self._ff(12.54, "Equity funds drew $12.5 billion")["status"], "PASS")
        self.assertEqual(self._ff(0.7, "Equity funds drew $700 million")["status"], "PASS")

        for net, quote in ((95.0, "Equity funds drew $12.54 billion"), (700.0 / 2, "Equity funds drew $350 million")):
            with self.subTest(net=net):
                res = self._ff(net, quote)
                self.assertNotEqual(res["status"], "PASS")
                self.assertTrue(any("Inkonsistensi nominal" in r for r in res["reasons"]))
                rec = {"kind": "fund_flow", "data": {"net_flow_usd_b": net, "evidence_quote": quote}}
                self.assertIn("nominal", _has_hard_integrity_error(rec))

    def test_unverifiable_amount_is_quarantined_not_rejected(self) -> None:
        for quote in ("Equity funds drew 12.54 billion", "Equity funds drew €12.54 billion", "Equity inflow was 12.54"):
            with self.subTest(quote=quote):
                self.assertEqual(self._ff(12.54, quote)["status"], "QUARANTINE")

    def test_direction_is_read_from_the_clause_holding_the_amount(self) -> None:
        quote = "Equity funds drew $12.54 billion, while bond funds saw outflows of $3.2 billion"
        self.assertEqual(self._ff(12.54, quote)["status"], "PASS")
        self.assertEqual(self._ff(-3.2, quote)["status"], "PASS")
        res = self._ff(3.2, quote)
        self.assertNotEqual(res["status"], "PASS")
        self.assertTrue(any("tanda" in r for r in res["reasons"]))

    def test_stock_dimension_checks_stock_value(self) -> None:
        quote = "Money market fund assets stood at $7.85 trillion"
        self.assertEqual(self._ff(0.0, quote, dimension="STOCK", stock_usd_t=7.85)["status"], "PASS")
        self.assertNotEqual(self._ff(0.0, quote, dimension="STOCK", stock_usd_t=6.5)["status"], "PASS")

    def test_override_requires_flow_context_not_price(self) -> None:
        self.assertFalse(has_flow_context("BBCA naik 2% kemarin di harga 5950"))
        self.assertFalse(has_flow_context("BBCA lost 2% to 5950"))
        self.assertTrue(has_flow_context("BBCA net buy asing Rp630 miliar"))

        def run(quote, status="POSITIVE", score=82):
            return validate_flow_override_deterministic(
                {"ticker": "BBCA.JK", "flow_score": score, "flow_20d_status": status,
                 "source_url": "https://www.idx.co.id/bbca", "evidence_quote": quote},
                [{"title": "BBCA", "url": "https://www.idx.co.id/bbca", "published": TODAY}],
            )["status"]

        self.assertEqual(run("BBCA net buy asing Rp630 miliar"), "PASS")
        self.assertEqual(run("BBCA naik 2% kemarin di harga 5950"), "QUARANTINE")
        self.assertNotEqual(run("BBCA net sell asing Rp630 miliar"), "PASS")


class TestAI03Corroboration(unittest.TestCase):
    PRIMARY = {"title": "Global equity funds see inflows", "url": "https://www.reuters.com/a", "published": TODAY,
               "excerpt": "Global equity funds drew $12.54 billion in the week, LSEG data showed."}
    ITEM = {"provider": "LSEG (Lipper)", "asset_class": "Global Equities", "dimension": "FLOW", "net_flow_usd_b": 12.54,
            "source_url": "https://www.reuters.com/a", "evidence_quote": "Global equity funds drew $12.54 billion in the week"}
    GOOD = {"title": "Investors pile into stocks", "url": "https://www.bloomberg.com/b", "published": TODAY,
            "excerpt": "Weekly inflows to global equity funds reached $12.5 billion."}

    def _run(self, other):
        return validate_fund_flow_deterministic(self.ITEM, [self.PRIMARY, other])

    def test_independent_matching_source_passes(self) -> None:
        res = self._run(self.GOOD)
        self.assertEqual(res["status"], "PASS", res["reasons"])
        self.assertEqual(res["corroborating_sources"], 2)
        self.assertEqual(res["unique_root_domains"], 2)

    def test_each_dimension_can_block(self) -> None:
        old = (date.today() - timedelta(days=9)).isoformat()
        cases = {
            "independent_origin": [
                {**self.GOOD, "url": "https://www.reuters.com/b"},
                {**self.GOOD, "url": "https://news.google.com/rss/x", "title": "Investors pile into stocks - Reuters"},
                {**self.GOOD, "excerpt": self.GOOD["excerpt"] + " (Reuters)"},
                {**self.GOOD, "title": self.PRIMARY["title"], "excerpt": self.PRIMARY["excerpt"]},
            ],
            "amount_currency": [
                {**self.GOOD, "excerpt": "Weekly inflows to global equity funds reached $4.1 billion."},
                {**self.GOOD, "excerpt": "Weekly inflows to global equity funds reached €12.5 billion."},
                {**self.GOOD, "excerpt": ""},
            ],
            "direction": [{**self.GOOD, "excerpt": "Weekly outflows from global equity funds reached $12.5 billion."}],
            "instrument": [{**self.GOOD, "title": "Fund news", "excerpt": "Weekly inflows to global bond funds reached $12.5 billion."}],
            "period": [
                {**self.GOOD, "published": "fetched"},
                {**self.GOOD, "published": old},
                {**self.GOOD, "excerpt": "Year-to-date inflows to global equity funds reached $12.5 billion."},
            ],
            "metric": [{**self.GOOD, "title": "Fund news", "excerpt": "Global equity fund assets were $12.5 billion this week."}],
        }
        for dim, others in cases.items():
            for other in others:
                with self.subTest(dim=dim, other=other):
                    res = self._run(other)
                    self.assertEqual(res["status"], "QUARANTINE")
                    self.assertNotEqual(res["best_corroboration"]["checks"][dim], "MATCH")

    def test_two_unrelated_domains_are_not_enough(self) -> None:
        res = self._run({"title": "Fund flows roundup", "url": "https://www.cnbc.com/x", "published": TODAY})
        self.assertEqual(res["status"], "QUARANTINE")
        self.assertEqual(res["corroborating_sources"], 1)

    def test_flow_override_corroboration(self) -> None:
        item = {"ticker": "BBCA.JK", "flow_score": 80, "flow_20d_status": "POSITIVE", "source_url": "https://www.kontan.co.id/a",
                "evidence_quote": "Asing net buy BBCA Rp630 miliar"}
        first = {"title": "BBCA diborong", "url": "https://www.kontan.co.id/a", "published": TODAY}
        good = {"title": "Saham pilihan", "url": "https://www.bisnis.com/b", "published": TODAY,
                "excerpt": "Investor asing mencatat net buy BBCA senilai Rp630,2 miliar."}
        self.assertEqual(validate_flow_override_deterministic(item, [first, good])["status"], "PASS")
        other_ticker = {**good, "excerpt": good["excerpt"].replace("BBCA", "BMRI")}
        self.assertEqual(validate_flow_override_deterministic(item, [first, other_ticker])["status"], "QUARANTINE")

    def test_source_origin(self) -> None:
        self.assertEqual(source_origin("https://www.reuters.com/x"), "reuters")
        self.assertEqual(source_origin("https://news.google.com/x", "Judul - Reuters"), "reuters")
        self.assertEqual(source_origin("https://news.google.com/x", "Judul - Kontan.co.id"), "kontan")
        self.assertEqual(source_origin("https://news.google.com/x", "Judul tanpa penerbit"), "")
        self.assertEqual(source_origin("https://market.bisnis.com/x"), "bisnis")


class TestAI04LayerCBinding(unittest.TestCase):
    HIT_URL = "https://www.bloomberg.com/confirm"

    def _run(self, verdict, source_url="https://www.reuters.com/a", hits=None):
        rec = {
            "id": "q1",
            "kind": "fund_flow",
            "data": {"provider": "LSEG (Lipper)", "asset_class": "Global Equities", "dimension": "FLOW", "net_flow_usd_b": 12.54,
                     "source_url": source_url, "evidence_quote": "Global equity funds drew $12.54 billion"},
            "validation": {"deterministic_status": "QUARANTINE", "critic_decision": "PASS", "corroborating_sources": 1},
        }
        if hits is None:
            hits = [{"title": "Equity inflows", "url": self.HIT_URL, "content": "Equity funds took in $12.5 billion", "date": TODAY}]
        reply = {"content": json.dumps({"verdicts": [{"id": "q1", "decision": "PROMOTE_PASS", "reason": "ok", **verdict}]})}
        with patch("app.ai_validator._deepseek_tools_search", return_value=hits), patch(
            "app.ai_validator._call_llm_provider", return_value=reply
        ):
            promoted, remaining, rejected, _ = run_layer_c_crosscheck("deepseek", "k", "m", [rec])
        self.assertEqual(rejected, [])
        return promoted, remaining

    def test_promote_requires_exact_url_and_full_boolean_checklist(self) -> None:
        full = {k: True for k in LAYER_C_CHECKLIST}
        promoted, _ = self._run({"corroborating_url": self.HIT_URL, "checklist": full})
        self.assertEqual(len(promoted), 1)
        self.assertEqual(promoted[0]["validation"]["layer_c_corroborating_url"], self.HIT_URL)
        self.assertEqual(promoted[0]["validation"]["corroborating_sources"], 2)

        blocked = [
            {"corroborating_url": None, "checklist": full},
            {"corroborating_url": "https://www.bloomberg.com/invented", "checklist": full},
            {"corroborating_url": self.HIT_URL + "/", "checklist": full},
            {"corroborating_url": [self.HIT_URL], "checklist": full},
            {"corroborating_url": self.HIT_URL},
            {"corroborating_url": self.HIT_URL, "checklist": "semua cocok"},
            {"corroborating_url": self.HIT_URL, "checklist": {k: "true" for k in LAYER_C_CHECKLIST}},
        ] + [{"corroborating_url": self.HIT_URL, "checklist": {**full, k: False}} for k in LAYER_C_CHECKLIST]
        for verdict in blocked:
            with self.subTest(verdict=verdict):
                promoted, remaining = self._run(verdict)
                self.assertEqual(promoted, [])
                self.assertEqual(remaining[0]["validation"]["final_decision"], "QUARANTINE")
                self.assertIn("ditahan", remaining[0]["validation"]["layer_c_reason"])

    def test_exchange_wire_and_syndicated_hits_cannot_self_confirm(self) -> None:
        full = {k: True for k in LAYER_C_CHECKLIST}
        wire = "https://live.euronext.com/news/1"
        self.assertEqual(self._run({"corroborating_url": wire, "checklist": full}, source_url=wire, hits=[])[0], [])
        syndicated = [{"title": "Equity inflows", "url": self.HIT_URL, "content": "(Reuters) Equity funds took in $12.5 billion"}]
        self.assertEqual(self._run({"corroborating_url": self.HIT_URL, "checklist": full}, hits=syndicated)[0], [])


if __name__ == "__main__":
    unittest.main()
