import unittest
from datetime import date

from app.ai_assistant import _is_safe_public_url
from app.radar_engine import (
    IDX_HSC_BLACKLIST,
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    calculate_sbn_bond_math,
    generate_synthetic_ohlcv,
    run_demo_mode,
)


class TestRadarEnginePRDv11(unittest.TestCase):
    def test_universe_contains_rdpu_algo_and_deep_research_tickers(self) -> None:
        tickers = {m["ticker"] for m in INSTRUMENT_UNIVERSE}
        self.assertEqual(len(INSTRUMENT_UNIVERSE), 31)
        for tk in ("RDPU_IDR", "ALGO-USD", "NEAR-USD", "SGOV", "EWT", "ADRO.JK", "TINS.JK", "MDKA.JK", "MEDC.JK", "BBRI.JK"):
            self.assertIn(tk, tickers)
        self.assertEqual(len(IDX_HSC_BLACKLIST), 14)

    def test_sbn_bond_math_accrued_interest_and_validation(self) -> None:
        res = calculate_sbn_bond_math(
            series_code="FR0103",
            clean_price_pct=91.20,
            coupon_rate_pct=6.75,
            maturity_date_str="2035-07-15",
            settlement_date_str="2026-12-18",
            tax_rate=0.10,
            target_yield_bps=-75.0,
            stop_yield_bps=50.0,
            accrued_interest_pct=2.87,
        )
        specs = res["bond_specs"]
        self.assertAlmostEqual(specs["dirty_price_pct"], 94.07, places=2)
        self.assertGreater(specs["ytm_gross_pct"], 7.5)
        self.assertGreater(specs["modified_duration_yrs"], 5.5)
        self.assertEqual(res["scenario_math"]["rr_methodology"], "SAME_HORIZON_INSTANT_SHOCK")
        self.assertGreater(res["scenario_math"]["risk_reward_ratio"], 1.2)
        self.assertGreater(res["scenario_math"]["carry_to_mtm_shock_ratio"], 2.5)

        with self.assertRaises(ValueError):
            calculate_sbn_bond_math(
                series_code="FR0103",
                clean_price_pct=91.20,
                coupon_rate_pct=6.75,
                maturity_date_str="2035-07-15",
                settlement_date_str="2026-12-18",
                stop_yield_bps=0.0,
            )

    def test_stale_guard_forces_wait_verdict(self) -> None:
        df = generate_synthetic_ohlcv(100.0, 0.10, 0.20, seed=7, end_date="2026-12-10")
        meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
        res = analyze_instrument(meta, df, None, {}, None, base_currency="IDR", ref_date=date(2026, 12, 20))
        self.assertTrue(res["price_action"]["is_stale"])
        self.assertEqual(res["scores"]["evidence_confidence"], "LOW")
        self.assertEqual(res["verdict"], "WAIT — STALE DATA")

    def test_fx_carry_simulation_for_usd_asset_in_idr_base(self) -> None:
        snap = run_demo_mode(base_currency="IDR")
        sgov = next(i for i in snap["instruments"] if i["ticker"] == "SGOV")
        rdpu = next(i for i in snap["instruments"] if i["ticker"] == "RDPU_IDR")
        self.assertIsNotNone(sgov["fx_carry_simulation"])
        self.assertEqual(sgov["fx_carry_simulation"]["pair"], "USD/IDR")
        self.assertEqual(len(sgov["fx_carry_simulation"]["scenarios"]), 3)
        self.assertIsNone(rdpu["fx_carry_simulation"])

    def test_demo_mode_recalculates_verdict_on_override(self) -> None:
        base_snap = run_demo_mode(base_currency="IDR")
        adro_before = next(i for i in base_snap["instruments"] if i["ticker"] == "ADRO.JK")
        self.assertEqual(adro_before["flow_and_positioning"]["flow_20d_status"], "NEGATIVE")
        self.assertTrue(adro_before["verdict"].startswith("WAIT"))

        ov_snap = run_demo_mode(
            base_currency="IDR",
            db_overrides={
                "ADRO.JK": {
                    "flow_score": 90.0,
                    "flow_20d_status": "POSITIVE",
                    "fundamental_score": 85.0,
                    "note": "Asing net buy 5 sesi berturut-turut",
                }
            },
        )
        adro_after = next(i for i in ov_snap["instruments"] if i["ticker"] == "ADRO.JK")
        self.assertEqual(adro_after["flow_and_positioning"]["flow_20d_status"], "POSITIVE")
        self.assertGreater(adro_after["scores"]["opportunity_score"], adro_before["scores"]["opportunity_score"])
        self.assertNotEqual(adro_after["verdict"], "WAIT — NO VALID ENTRY")

    def test_snapshot_contains_all_prd_v11_and_official_macro_sections(self) -> None:
        snap = run_demo_mode(base_currency="IDR")
        for key in (
            "macro_plumbing",
            "cftc_cot",
            "cftc_tff",
            "flow_reconciliation",
            "matrix_4d",
            "indonesia_deep_dive",
            "alert_triggers",
            "fixed_income_sbn",
            "instruments",
        ):
            self.assertIn(key, snap)
        self.assertIn("sofr_effr_spread_bps", snap["macro_plumbing"])
        self.assertIn("ofr_fsi", snap["macro_plumbing"])
        self.assertIn("on_rrp", snap["macro_plumbing"])
        self.assertIn("managed_money_3y_index", snap["cftc_cot"]["GOLD"])
        self.assertIn("SP500_EMINI", snap["cftc_tff"])
        self.assertEqual(len(snap["indonesia_deep_dive"]["hsc_blacklist"]), 14)
        self.assertEqual(len(snap["instruments"]), 31)

    def test_ai_url_ssrf_guard(self) -> None:
        self.assertFalse(_is_safe_public_url("http://127.0.0.1:8000/api/v1/health"))
        self.assertFalse(_is_safe_public_url("http://169.254.169.254/computeMetadata/v1/"))
        self.assertFalse(_is_safe_public_url("http://localhost/admin"))
        self.assertFalse(_is_safe_public_url("file:///etc/passwd"))

    def test_multi_layer_ai_validator_rules(self) -> None:
        from app.ai_validator import (
            _combine_decisions,
            classify_source_tier,
            validate_flow_override_deterministic,
            validate_fund_flow_deterministic,
        )

        self.assertEqual(classify_source_tier("https://www.ici.org/research/stats/mmf"), "TIER_1")
        self.assertEqual(classify_source_tier("https://www.ojk.go.id/id/"), "TIER_1")
        self.assertEqual(classify_source_tier("https://www.reuters.com/markets/"), "TIER_2")
        self.assertEqual(classify_source_tier("https://www.morningstar.com/funds"), "TIER_2")
        self.assertEqual(classify_source_tier("https://www.tradingview.com/news/"), "TIER_2")
        self.assertEqual(classify_source_tier("https://farside.co.uk/btc/"), "TIER_2")
        self.assertEqual(classify_source_tier("https://unknown-mirror.example/news", "", authority=3), "TIER_2")
        self.assertEqual(classify_source_tier("https://random-blog-xyz.example/post"), "TIER_3")

        today_iso = date.today().isoformat()

        # HSC Blacklist must always be REJECTED
        hsc_res = validate_flow_override_deterministic(
            {"ticker": "BRIS.JK", "flow_score": 80, "flow_20d_status": "POSITIVE", "evidence_quote": "Asing beli Rp50M"},
            [{"title": "BRIS net buy", "url": "https://kontan.co.id/x", "published": today_iso}],
        )
        self.assertEqual(hsc_res["status"], "REJECT")

        # Tier-1 official source with consistent score, numeric quote & valid published_at passes deterministic guard
        t1_res = validate_flow_override_deterministic(
            {
                "ticker": "ADRO.JK",
                "flow_score": 78,
                "flow_20d_status": "POSITIVE",
                "source_url": "https://www.idx.co.id/summary",
                "evidence_quote": "ADRO mencatat net buy asing Rp125 miliar hari ini",
            },
            [{"title": "ADRO net buy", "url": "https://www.idx.co.id/summary", "published": today_iso}],
        )
        self.assertEqual(t1_res["status"], "PASS")

        # Wildly implausible weekly fund flow ($900B) is rejected by magnitude guard
        bad_ff = validate_fund_flow_deterministic(
            {"provider": "BofA", "net_flow_usd_b": 900.0, "evidence_quote": "$900B inflow"},
            [],
        )
        self.assertEqual(bad_ff["status"], "REJECT")

        # Score/Status mismatch: NEUTRAL with score 32 or 70 must not PASS
        mismatch_neutral = validate_flow_override_deterministic(
            {
                "ticker": "BTC-USD",
                "flow_score": 32,
                "flow_20d_status": "NEUTRAL",
                "source_url": "https://www.reuters.com/crypto",
                "evidence_quote": "crypto funds lost $700 million",
            },
            [
                {"title": "BTC crypto flow 1", "url": "https://www.reuters.com/crypto", "published": today_iso},
                {"title": "BTC crypto flow 2", "url": "https://www.coindesk.com/btc", "published": today_iso},
            ],
        )
        self.assertNotEqual(mismatch_neutral["status"], "PASS")
        self.assertTrue(any("NEUTRAL" in r for r in mismatch_neutral["reasons"]))

        # Global Fund Flow sign-vs-quote mismatch (outflow quote but positive net_flow_usd_b)
        sign_mismatch_ff = validate_fund_flow_deterministic(
            {
                "provider": "LSEG (Lipper)",
                "dimension": "FLOW",
                "net_flow_usd_b": 8.1,
                "source_url": "https://www.reuters.com/markets/",
                "evidence_quote": "Investors withdrew a net $8.1 billion in outflows",
            },
            [
                {"title": "Reuters fund flows 1", "url": "https://www.reuters.com/markets/", "published": today_iso},
                {"title": "Bloomberg fund flows 2", "url": "https://www.bloomberg.com/markets/", "published": today_iso},
            ],
        )
        self.assertNotEqual(sign_mismatch_ff["status"], "PASS")
        self.assertTrue(any("tanda" in r.lower() for r in sign_mismatch_ff["reasons"]))

        # Valid outflow quote with negative net_flow_usd_b and valid published_at must PASS
        valid_outflow_ff = validate_fund_flow_deterministic(
            {
                "provider": "LSEG (Lipper)",
                "dimension": "FLOW",
                "net_flow_usd_b": -8.1,
                "source_url": "https://www.reuters.com/markets/",
                "evidence_quote": "Investors withdrew a net $8.1 billion from US equity funds",
            },
            [
                {"title": "Reuters fund flows 1", "url": "https://www.reuters.com/markets/", "published": today_iso, "excerpt": "Investors withdrew a net $8.1 billion from US equity funds"},
                {"title": "Bloomberg fund flows 2", "url": "https://www.bloomberg.com/markets/", "published": today_iso, "excerpt": "Outflows from US stock funds totalled $8.1 billion, separate data showed"},
            ],
        )
        self.assertEqual(valid_outflow_ff["status"], "PASS")

        # Inverted inflow quote with negative net_flow_usd_b must not PASS
        inverted_inflow_ff = validate_fund_flow_deterministic(
            {
                "provider": "LSEG (Lipper)",
                "dimension": "FLOW",
                "net_flow_usd_b": -12.54,
                "source_url": "https://www.reuters.com/markets/",
                "evidence_quote": "Technology funds drew $12.54 billion in weekly net purchases",
            },
            [
                {"title": "Reuters fund flows 1", "url": "https://www.reuters.com/markets/", "published": today_iso},
                {"title": "Bloomberg fund flows 2", "url": "https://www.bloomberg.com/markets/", "published": today_iso},
            ],
        )
        self.assertNotEqual(inverted_inflow_ff["status"], "PASS")
        self.assertTrue(any("tanda" in r.lower() for r in inverted_inflow_ff["reasons"]))

        # Conservative 3-layer gate: both must PASS to auto-apply; double-doubt (QUARANTINE+QUARANTINE) auto-REJECTs
        self.assertEqual(classify_source_tier("https://live.euronext.com/fr/node/12931710"), "TIER_2")
        self.assertEqual(_combine_decisions("PASS", "PASS"), "PASS")
        self.assertEqual(_combine_decisions("PASS", "QUARANTINE"), "QUARANTINE")
        self.assertEqual(_combine_decisions("QUARANTINE", "PASS"), "QUARANTINE")
        self.assertEqual(_combine_decisions("QUARANTINE", "QUARANTINE"), "REJECT")
        self.assertEqual(_combine_decisions("PASS", "REJECT"), "REJECT")

        # Layer C deterministic pre-triage auto-rejects double-doubt & score-mismatch items with zero API calls
        from app.ai_validator import run_layer_c_crosscheck

        lc_promoted, lc_remaining, lc_rejected, lc_stats = run_layer_c_crosscheck(
            provider="deepseek",
            api_key="",
            model="deepseek-flash",
            quarantine_items=[
                {
                    "id": "q1",
                    "kind": "flow_override",
                    "data": {"ticker": "BBRI.JK", "flow_score": 24, "flow_20d_status": "NEGATIVE"},
                    "validation": {
                        "deterministic_status": "QUARANTINE",
                        "critic_decision": "QUARANTINE",
                        "deterministic_reasons": ["Sumber TIER_2 tunggal"],
                    },
                },
                {
                    "id": "q2",
                    "kind": "flow_override",
                    "data": {"ticker": "INCO.JK", "flow_score": 70, "flow_20d_status": "NEUTRAL"},
                    "validation": {
                        "deterministic_status": "QUARANTINE",
                        "critic_decision": "PASS",
                        "deterministic_reasons": [],
                    },
                },
            ],
        )
        self.assertEqual(len(lc_promoted), 0)
        self.assertEqual(len(lc_remaining), 0)
        self.assertEqual(len(lc_rejected), 2)
        self.assertEqual(lc_stats["auto_rejected"], 2)

        # Layer C automatic month/year stamp & BEI-only Ticker Discovery guardrails
        from app.ai_validator import (
            VALID_UNIVERSE_SET,
            _build_crosscheck_query,
            _current_month_stamps,
            normalize_bei_ticker,
            validate_bei_ticker_candidate,
        )

        month_id, month_en = _current_month_stamps()
        q_bei = _build_crosscheck_query({"kind": "flow_override", "data": {"ticker": "BBCA.JK"}})
        q_gl = _build_crosscheck_query({"kind": "fund_flow", "data": {"provider": "LSEG (Lipper)"}})
        self.assertIn(month_id, q_bei)
        self.assertIn(month_en, q_gl)

        self.assertEqual(normalize_bei_ticker("tlkm"), "TLKM.JK")
        # Malformed ticker rejected; valid multi-asset US ETF accepted
        self.assertFalse(validate_bei_ticker_candidate({"ticker": "BAD!TICKER"}, verify_live_price=False)["valid"])
        self.assertTrue(validate_bei_ticker_candidate({"ticker": "XLK", "name": "Tech Select SPDR"}, verify_live_price=False)["valid"])
        # HSC Blacklist rejected
        self.assertFalse(validate_bei_ticker_candidate({"ticker": "BRIS.JK"}, verify_live_price=False)["valid"])
        # Core universe duplicate rejected
        self.assertFalse(
            validate_bei_ticker_candidate({"ticker": "BBCA.JK"}, existing_tickers=VALID_UNIVERSE_SET, verify_live_price=False)["valid"]
        )
        # Dismissed rejected
        self.assertFalse(
            validate_bei_ticker_candidate({"ticker": "TLKM.JK"}, dismissed_tickers={"TLKM.JK"}, verify_live_price=False)["valid"]
        )
        # Valid BEI candidate accepted
        ok_bei = validate_bei_ticker_candidate(
            {"ticker": "TLKM.JK", "name": "Telkom Indonesia Tbk", "reason": "Inflow asing Rp150M"},
            existing_tickers=VALID_UNIVERSE_SET,
            verify_live_price=False,
        )
        self.assertTrue(ok_bei["valid"])
        self.assertEqual(ok_bei["ticker"], "TLKM.JK")


if __name__ == "__main__":
    unittest.main()
