"""
Wave 2 Batch P0 — Regression & Adversarial Test Suite
=====================================================
Covers:
  - QA-09 / W1-03: Carry-forward freshness re-evaluation (instruments, CFTC, macro)
  - BONUS-02: Cold Yahoo outage zero-crash guarantee in evaluate_monitoring_checklist
  - W1-01: Fail-closed mutation authentication across ALL 16 mutation endpoints
  - W1-02: Yield curve 10Y-3M fallback separated cleanly from curve_10y_2y
  - AI-01: Unknown / 'fetched' publication dates quarantined (never treated as 0d fresh)
  - BONUS-01: Internal UTC TTL decay (15-21d -> MEDIUM) & expiry (>21d -> STALE/neutral) for flow_override
  - AQ-03: Missing ADTV/volume liquidity fallback conservative (65.0 + UNKNOWN + confidence <= MEDIUM)
"""
from __future__ import annotations

import asyncio
import json
import unittest
from dataclasses import replace as dc_replace
from datetime import date, timedelta
from unittest.mock import patch

from app import auth as auth_mod
from app import main as main_mod
from app import scheduler
from app.ai_validator import (
    _parse_age_days,
    _parse_pub_age,
    validate_flow_override_deterministic,
    validate_fund_flow_deterministic,
)
from app.radar_engine import (
    INSTRUMENT_UNIVERSE,
    analyze_instrument,
    generate_synthetic_ohlcv,
    reevaluate_carried_forward_instrument,
)


class TestWave2P0Hardening(unittest.TestCase):
    # ------------------------------------------------------------------
    # QA-09 + BONUS-02: Carry-Forward Stale Re-evaluation & Cold Outage
    # ------------------------------------------------------------------
    def test_qa09_and_bonus02_carry_forward_and_cold_outage(self) -> None:
        day1 = date(2026, 12, 10)
        today = date(2026, 12, 22)
        gld_meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
        df_day1 = generate_synthetic_ohlcv(300.0, 0.25, 0.14, seed=42, end_date=day1.isoformat(), days=260)
        inst_day1 = analyze_instrument(
            meta=gld_meta,
            df=df_day1,
            bench_df=df_day1,
            cot_data={},
            flow_override={
                "flow_score": 85.0,
                "flow_20d_status": "POSITIVE",
                "fundamental_score": 80.0,
                "note": "Inflow ETF emas",
                "updated_at_utc": f"{day1.isoformat()}T01:00:00Z",
            },
            base_currency="IDR",
            usdidr_rate=18400.0,
            ref_date=day1,
        )
        self.assertFalse(inst_day1["price_action"]["is_stale"])
        self.assertEqual(inst_day1["scores"]["evidence_confidence"], "HIGH")
        self.assertEqual(inst_day1["verdict"], "BUY CANDIDATE (PULLBACK/CONDITIONAL)")

        prev_snap = {
            "macro_plumbing": {
                "ust_10y": {"value": 4.95, "observation_date": "2026-12-10", "is_stale": False},
                "ofr_fsi": {"value": -1.2, "observation_date": "2026-12-10", "is_stale": False},
                "usdidr": {"value": 18400.0, "observation_date": "2026-12-10", "is_stale": False},
            },
            "cftc_cot": {
                "GOLD": {
                    "observation_date": "2026-11-15",
                    "is_stale": False,
                    "managed_money_52w_index": 15.0,
                    "producers_52w_index": 88.0,
                    "divergence_score": 73.0,
                }
            },
            "cftc_tff": {},
            "instruments": [inst_day1],  # SLV intentionally absent -> tests BONUS-02 cold outage!
        }

        live_settings = dc_replace(scheduler.settings, demo_mode=False, fred_api_key="")
        current_snap = prev_snap
        for _ in range(5):
            with (
                patch.object(scheduler, "settings", live_settings),
                patch.object(scheduler, "utc_today", return_value=today),
                patch.object(scheduler.cache, "get_json", return_value=current_snap),
                patch.object(scheduler, "get_all_flow_overrides", return_value={}),
                patch.object(scheduler, "list_fund_flow_entries", return_value=[]),
                patch.object(scheduler, "get_custom_universe", return_value=[]),
                patch.object(scheduler, "get_indonesia_macro_override", return_value=None),
                patch.object(scheduler, "fetch_us_treasury_yield_curve", return_value={}),
                patch.object(scheduler, "fetch_nyfed_rates_and_rrp", return_value={}),
                patch.object(scheduler, "fetch_ofr_fsi", return_value={}),
                patch.object(scheduler, "fetch_defillama_stablecoins", return_value={"error": "timeout"}),
                patch.object(
                    scheduler, "fetch_cftc_cot_disaggregated", return_value={"GOLD": {"error": "timeout", "is_stale": True}}
                ),
                patch.object(scheduler, "fetch_cftc_tff_financial", return_value={}),
                patch.object(scheduler, "fetch_ohlcv_yfinance", return_value={}),
            ):
                current_snap = scheduler.build_radar_snapshot("IDR")

        # BONUS-02: No crash & m11 safely formatted SLV with N/A
        m11 = next(x for x in current_snap["checklist_auto"] if x["id"] == "m11")
        self.assertIn("SLV", m11["summary"])
        self.assertIn("N/A", m11["summary"])

        # QA-09: Stale carried-forward GLD MUST downgrade to WAIT — STALE DATA & LOW confidence
        gld_after = next(i for i in current_snap["instruments"] if i["ticker"] == "GLD")
        self.assertTrue(gld_after["price_action"]["is_stale"])
        self.assertEqual(gld_after["data_freshness"], "STALE")
        self.assertEqual(gld_after["scores"]["evidence_confidence"], "LOW")
        self.assertEqual(gld_after["verdict"], "WAIT — STALE DATA")

        # QA-09: Stale carried-forward CFTC GOLD (>21d) MUST flip to is_stale=True & STALE
        cot_gold = current_snap["cftc_cot"]["GOLD"]
        self.assertTrue(cot_gold["is_stale"])
        self.assertEqual(cot_gold["data_freshness"], "STALE")

        # QA-09: Stale carried-forward macro MUST flip to is_stale=True & STALE
        ust10 = current_snap["macro_plumbing"]["ust_10y"]
        self.assertTrue(ust10["is_stale"])
        self.assertEqual(ust10["data_freshness"], "STALE")
        usdidr = current_snap["macro_plumbing"]["usdidr"]
        self.assertTrue(usdidr["is_stale"])
        self.assertEqual(usdidr["observed_at"], "2026-12-10")

    def test_qa09_transient_1d_carry_forward_caps_confidence_at_medium(self) -> None:
        day1 = date(2026, 12, 21)
        day2 = date(2026, 12, 22)
        gld_meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
        df_day1 = generate_synthetic_ohlcv(300.0, 0.25, 0.14, seed=42, end_date=day1.isoformat(), days=260)
        inst_day1 = analyze_instrument(
            gld_meta,
            df_day1,
            df_day1,
            {},
            {"flow_score": 85.0, "flow_20d_status": "POSITIVE", "fundamental_score": 80.0, "note": "Inflow ETF", "updated_at_utc": f"{day1.isoformat()}T01:00:00Z"},
            ref_date=day1,
        )
        self.assertEqual(inst_day1["scores"]["evidence_confidence"], "HIGH")
        carried = reevaluate_carried_forward_instrument(inst_day1, ref_date=day2)
        self.assertFalse(carried["price_action"]["is_stale"])
        self.assertEqual(carried["data_freshness"], "CARRIED_FORWARD")
        self.assertEqual(carried["scores"]["evidence_confidence"], "MEDIUM")

    # ------------------------------------------------------------------
    # W1-01: Fail-Closed Authentication Across ALL 16 Mutation Endpoints
    # ------------------------------------------------------------------
    def test_w1_01_all_16_mutation_endpoints_fail_closed_when_unconfigured(self) -> None:
        fail_closed_settings = dc_replace(
            auth_mod.settings,
            firebase_project_id="",
            admin_api_key="",
            allow_unauthenticated_local_dev=False,
        )
        mutation_routes = [
            ("POST", "/api/v1/flows/override", {"ticker": "BBCA.JK", "flow_score": 70, "flow_20d_status": "POSITIVE"}),
            ("POST", "/api/v1/fund-flows", {"provider": "LSEG", "asset_class": "US Equities", "period": "W1", "dimension": "FLOW", "net_flow_usd_b": 1.0, "universe_note": "n", "interpretation": "i", "confidence": "HIGH"}),
            ("POST", "/api/v1/refresh", None),
            ("POST", "/api/v1/ai/extract", {"provider": "deepseek", "model": "deepseek-chat", "auto_apply": False}),
            ("POST", "/api/v1/ai/brief", {"provider": "deepseek", "model": "deepseek-chat", "base_currency": "IDR"}),
            ("POST", "/api/v1/ai/auto-pipeline", {"provider": "deepseek", "model": "deepseek-chat"}),
            ("POST", "/api/v1/ai/quarantine/clear", None),
            ("POST", "/api/v1/ai/quarantine/approve-recommended", None),
            ("POST", "/api/v1/ai/quarantine/crosscheck", {"provider": "deepseek", "model": "deepseek-chat"}),
            ("POST", "/api/v1/ai/quarantine/test-id/resolve", {"action": "dismiss"}),
            ("POST", "/api/v1/universe/custom", {"ticker": "TLKM.JK", "name": "Telkom Indonesia"}),
            ("DELETE", "/api/v1/universe/custom/TLKM.JK", None),
            ("POST", "/api/v1/ai/suggestions/TLKM.JK/dismiss", None),
            ("POST", "/api/v1/push/subscribe", {"endpoint": "https://example.com/push", "keys": {"p256dh": "k1", "auth": "k2"}}),
            ("DELETE", "/api/v1/push/subscribe", {"endpoint": "https://example.com/push"}),
            ("POST", "/api/v1/push/test", None),
        ]
        self.assertEqual(len(mutation_routes), 16)

        async def _call_asgi(method: str, path: str, payload: object) -> tuple[int, str]:
            body = json.dumps(payload).encode("utf-8") if payload is not None else b""
            headers = [(b"host", b"testserver")]
            if payload is not None:
                headers.append((b"content-type", b"application/json"))
                headers.append((b"content-length", str(len(body)).encode("ascii")))
            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "headers": headers,
                "client": ("127.0.0.1", 50000),
                "server": ("testserver", 80),
            }
            sent_body = False
            status_code = 0
            chunks: list[bytes] = []

            async def receive() -> dict:
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            async def send(message: dict) -> None:
                nonlocal status_code
                if message["type"] == "http.response.start":
                    status_code = int(message["status"])
                elif message["type"] == "http.response.body":
                    chunks.append(message.get("body", b""))

            await main_mod.app(scope, receive, send)
            return status_code, b"".join(chunks).decode("utf-8", errors="replace")

        with patch.object(auth_mod, "settings", fail_closed_settings):
            for method, path, payload in mutation_routes:
                code, text = asyncio.run(_call_asgi(method, path, payload))
                self.assertEqual(
                    code,
                    401,
                    f"Expected 401 fail-closed for {method} {path}, got {code}: {text}",
                )

    def test_w1_01_api_key_and_explicit_local_dev_opt_in(self) -> None:
        key_settings = dc_replace(
            auth_mod.settings,
            firebase_project_id="",
            admin_api_key="super-secret-test-key",
            allow_unauthenticated_local_dev=False,
        )
        with patch.object(auth_mod, "settings", key_settings):
            self.assertEqual(
                auth_mod.verify_mutation_auth(authorization=None, x_api_key="super-secret-test-key"),
                {"auth_type": "api_key"},
            )
            with self.assertRaises(Exception) as ctx:
                auth_mod.verify_mutation_auth(authorization=None, x_api_key="wrong-key")
            self.assertEqual(getattr(ctx.exception, "status_code", None), 401)

        local_settings = dc_replace(
            auth_mod.settings,
            firebase_project_id="",
            admin_api_key="",
            allow_unauthenticated_local_dev=True,
        )
        with patch.object(auth_mod, "settings", local_settings):
            self.assertEqual(
                auth_mod.verify_mutation_auth(authorization=None, x_api_key=None),
                {"auth_type": "local_dev_unauthenticated"},
            )

    # ------------------------------------------------------------------
    # W1-02: Yield Curve Fallback Must Never Label 10Y-3M as curve_10y_2y
    # ------------------------------------------------------------------
    def test_w1_02_yahoo_yield_fallback_writes_curve_10y_3m_not_curve_10y_2y(self) -> None:
        today = date(2026, 12, 22)
        tnx_df = generate_synthetic_ohlcv(4.95, 0.01, 0.05, seed=1, end_date=today.isoformat(), days=35)
        irx_df = generate_synthetic_ohlcv(4.40, 0.01, 0.03, seed=2, end_date=today.isoformat(), days=35)
        live_settings = dc_replace(scheduler.settings, demo_mode=False, fred_api_key="")

        with (
            patch.object(scheduler, "settings", live_settings),
            patch.object(scheduler, "utc_today", return_value=today),
            patch.object(scheduler.cache, "get_json", return_value={}),
            patch.object(scheduler, "get_latest_snapshot_from_db", return_value=None),
            patch.object(scheduler, "get_all_flow_overrides", return_value={}),
            patch.object(scheduler, "list_fund_flow_entries", return_value=[]),
            patch.object(scheduler, "get_custom_universe", return_value=[]),
            patch.object(scheduler, "get_indonesia_macro_override", return_value=None),
            patch.object(scheduler, "fetch_us_treasury_yield_curve", return_value={}),
            patch.object(scheduler, "fetch_nyfed_rates_and_rrp", return_value={}),
            patch.object(scheduler, "fetch_ofr_fsi", return_value={}),
            patch.object(scheduler, "fetch_defillama_stablecoins", return_value={"error": "timeout"}),
            patch.object(scheduler, "fetch_cftc_cot_disaggregated", return_value={}),
            patch.object(scheduler, "fetch_cftc_tff_financial", return_value={}),
            patch.object(scheduler, "fetch_ohlcv_yfinance", return_value={"^TNX": tnx_df, "^IRX": irx_df}),
        ):
            snap = scheduler.build_radar_snapshot("IDR")

        mp = snap["macro_plumbing"]
        self.assertNotIn("curve_10y_2y", mp)
        self.assertIn("curve_10y_3m", mp)
        self.assertEqual(mp["curve_10y_3m"]["metric_id"], "curve_10y_3m")
        self.assertAlmostEqual(mp["curve_10y_3m"]["value"], round(4.95 - 4.40, 2), places=2)

    # ------------------------------------------------------------------
    # AI-01: Unknown / 'fetched' Publication Date Quarantined
    # ------------------------------------------------------------------
    def test_ai01_unknown_and_fetched_dates_quarantined(self) -> None:
        self.assertEqual(_parse_pub_age("fetched"), (None, "FETCHED_AT"))
        self.assertEqual(_parse_pub_age(""), (None, "FETCHED_AT"))
        self.assertEqual(_parse_pub_age("not-a-valid-date"), (None, "UNKNOWN_DATE"))
        self.assertIsNone(_parse_age_days("fetched"))

        today_iso = date.today().isoformat()
        age_ok, st_ok = _parse_pub_age(today_iso)
        self.assertEqual(age_ok, 0)
        self.assertEqual(st_ok, "PUBLISHED_AT")

        res_fetched = validate_flow_override_deterministic(
            {
                "ticker": "BBCA.JK",
                "flow_score": 82,
                "flow_20d_status": "POSITIVE",
                "source_url": "https://www.idx.co.id/bbca",
                "evidence_quote": "BBCA net buy asing Rp630 miliar",
            },
            [{"title": "BBCA net buy", "url": "https://www.idx.co.id/bbca", "published": "fetched"}],
        )
        self.assertEqual(res_fetched["status"], "QUARANTINE")
        self.assertEqual(res_fetched["published_date_status"], "FETCHED_AT")

        res_broken = validate_flow_override_deterministic(
            {
                "ticker": "BBCA.JK",
                "flow_score": 82,
                "flow_20d_status": "POSITIVE",
                "source_url": "https://www.idx.co.id/bbca",
                "evidence_quote": "BBCA net buy asing Rp630 miliar",
            },
            [{"title": "BBCA net buy", "url": "https://www.idx.co.id/bbca", "published": "not-a-valid-date"}],
        )
        self.assertEqual(res_broken["status"], "QUARANTINE")
        self.assertEqual(res_broken["published_date_status"], "UNKNOWN_DATE")

        res_ff_fetched = validate_fund_flow_deterministic(
            {
                "provider": "LSEG (Lipper)",
                "dimension": "FLOW",
                "net_flow_usd_b": -8.1,
                "source_url": "https://www.ici.org/flows",
                "evidence_quote": "Investors withdrew a net $8.1 billion",
            },
            [{"title": "Weekly fund flows", "url": "https://www.ici.org/flows", "published": "fetched"}],
        )
        self.assertEqual(res_ff_fetched["status"], "QUARANTINE")

    # ------------------------------------------------------------------
    # BONUS-01: Internal UTC TTL Decay & Expiry for flow_override
    # ------------------------------------------------------------------
    def test_bonus01_flow_override_ttl_decay_and_expiry(self) -> None:
        ref = date(2026, 12, 22)
        bbca_meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "BBCA.JK")
        df = generate_synthetic_ohlcv(6000.0, 0.20, 0.16, seed=11, end_date=ref.isoformat(), days=260)

        # Fresh (2 days old) -> active & HIGH confidence
        res_fresh = analyze_instrument(
            bbca_meta,
            df,
            df,
            {},
            {
                "flow_score": 85.0,
                "flow_20d_status": "POSITIVE",
                "note": "Inflow asing Rp822M",
                "updated_at_utc": f"{(ref - timedelta(days=2)).isoformat()}T01:00:00Z",
            },
            ref_date=ref,
        )
        self.assertEqual(res_fresh["flow_and_positioning"]["flow_score"], 85.0)
        self.assertEqual(res_fresh["flow_and_positioning"]["flow_freshness"], "FRESH")
        self.assertEqual(res_fresh["scores"]["evidence_confidence"], "HIGH")

        # Aging (18 days old) -> active but capped at MEDIUM confidence
        res_aging = analyze_instrument(
            bbca_meta,
            df,
            df,
            {},
            {
                "flow_score": 85.0,
                "flow_20d_status": "POSITIVE",
                "note": "Inflow asing Rp822M",
                "updated_at_utc": f"{(ref - timedelta(days=18)).isoformat()}T01:00:00Z",
            },
            ref_date=ref,
        )
        self.assertEqual(res_aging["flow_and_positioning"]["flow_score"], 85.0)
        self.assertEqual(res_aging["flow_and_positioning"]["flow_freshness"], "AGING")
        self.assertEqual(res_aging["scores"]["evidence_confidence"], "MEDIUM")

        # Expired (30 days old > 21d) -> reverts to neutral 50.0 / NEUTRAL & STALE
        res_expired = analyze_instrument(
            bbca_meta,
            df,
            df,
            {},
            {
                "flow_score": 85.0,
                "flow_20d_status": "POSITIVE",
                "note": "Inflow asing bulan lalu",
                "updated_at_utc": f"{(ref - timedelta(days=30)).isoformat()}T01:00:00Z",
            },
            ref_date=ref,
        )
        self.assertEqual(res_expired["flow_and_positioning"]["flow_score"], 50.0)
        self.assertEqual(res_expired["flow_and_positioning"]["flow_20d_status"], "NEUTRAL")
        self.assertEqual(res_expired["flow_and_positioning"]["flow_freshness"], "STALE")
        self.assertEqual(res_expired["scores"]["evidence_confidence"], "MEDIUM")

    # ------------------------------------------------------------------
    # AQ-03: Missing ADTV/Volume Must Not Get Optimistic 30.0 Liquidity Risk
    # ------------------------------------------------------------------
    def test_aq03_missing_volume_liquidity_fallback_is_conservative(self) -> None:
        ref = date(2026, 12, 22)
        bbca_meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "BBCA.JK")
        df_zero_vol = generate_synthetic_ohlcv(6000.0, 0.20, 0.16, seed=11, end_date=ref.isoformat(), days=260)
        df_zero_vol["Volume"] = 0

        res = analyze_instrument(
            bbca_meta,
            df_zero_vol,
            df_zero_vol,
            {},
            {
                "flow_score": 85.0,
                "flow_20d_status": "POSITIVE",
                "note": "Inflow asing Rp822M",
                "updated_at_utc": f"{ref.isoformat()}T01:00:00Z",
            },
            ref_date=ref,
        )
        self.assertEqual(res["price_action"]["liquidity_status"], "UNKNOWN")
        self.assertIn("LiqCrowd(65.0)", res["formula_breakdown"]["risk"])
        self.assertEqual(res["scores"]["evidence_confidence"], "MEDIUM")


if __name__ == "__main__":
    unittest.main()
