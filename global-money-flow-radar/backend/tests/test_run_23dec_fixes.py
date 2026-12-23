"""NEW-05 s.d. NEW-10: temuan dari run AI extractor & AI Brief 23 Des 2026."""
from __future__ import annotations

import threading
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from app import firestore_state as fs
from app import main
from app import source_verify as sv
from app.ai_assistant import _drop_unmatched_ihsg_claims
from app.ai_validator import _has_hard_integrity_error, run_validated_auto_pipeline
from app.evidence_claims import is_duplicate_fund_flow, same_period
from app.radar_builders import build_indonesia_deep_dive
from app.radar_fetchers import fetch_intraday_daily_closes, has_weekday_gap

STAMP = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ov_rec(created, status="POSITIVE", url="https://a.id/1", ticker="BBCA.JK"):
    return {"kind": "flow_override", "created_at_utc": created, "data": {"ticker": ticker, "flow_20d_status": status, "source_url": url}}


def ff(**kw):
    return {
        "provider": "LSEG (Lipper)", "asset_class": "Global Bonds", "dimension": "FLOW", "net_flow_usd_b": -2.22,
        "period": "Pekan berakhir 16 Des 2026", "source_url": "https://www.reuters.com/x",
        "evidence_quote": "Global bond funds saw net weekly outflows of $2.22 billion.", **kw,
    }


class TestNew05Hydration(unittest.TestCase):
    def tearDown(self):
        main._hydrated.set()

    def test_requests_wait_until_saved_data_is_loaded(self):
        main._hydrated.clear()
        threading.Timer(0.3, main._hydrated.set).start()
        t0 = time.monotonic()
        with patch.object(main, "get_all_flow_overrides", return_value={}):
            self.assertEqual(TestClient(main.app).get("/api/v1/flows/override").status_code, 200)
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)

    def test_timeout_returns_503_not_neutral_scores(self):
        main._hydrated.clear()
        with patch.object(main, "_HYDRATION_WAIT_SECONDS", 0.05):
            client = TestClient(main.app)
            self.assertEqual(client.get("/api/v1/snapshot").status_code, 503)
            self.assertEqual(client.get("/api/v1/health").status_code, 200)

    def test_failed_hydration_still_opens_the_gate(self):
        main._hydrated.clear()
        with patch.object(main, "load_auto_state", side_effect=RuntimeError("x")):
            main._hydrate_auto_applied_on_startup()
        self.assertTrue(main._hydrated.is_set())


class TestNew06NewerOverrideKept(unittest.TestCase):
    OLD, NEW = "2026-12-22T02:55:34Z", "2026-12-23T12:37:33Z"

    def test_queue_rules(self):
        passed = [ov_rec(self.OLD)]
        self.assertEqual(len(fs._without_passed([ov_rec(self.NEW, url="https://a.id/2")], passed)), 1)
        self.assertEqual(len(fs._without_passed([ov_rec(self.NEW, status="NEGATIVE")], passed)), 1)
        self.assertEqual(fs._without_passed([ov_rec(self.NEW)], passed), [])  # sumber & status sama
        self.assertEqual(fs._without_passed([ov_rec("2026-12-21T00:00:00Z", url="https://a.id/0")], passed), [])

    def test_survives_run_and_reload(self):
        st = {**fs._default_state(), "auto_applied_log": [ov_rec(self.OLD)]}
        run = {k: None for k in ("run_id", "ran_at_utc", "mode", "provider", "model", "base_currency", "stats", "task_summaries", "latest_brief")}
        run["quarantine_items"] = [ov_rec(self.NEW, url="https://a.id/2")]
        with patch.object(fs, "load_auto_state", return_value=st), patch.object(fs, "persist_auto_state", side_effect=lambda s: s):
            saved = fs.record_auto_pipeline_run(run)
        self.assertEqual(len(fs._sanitize_state_queues(saved)["quarantine_queue"]), 1)


class TestNew07QuoteDirectionWins(unittest.TestCase):
    TITLE = "IHSG Loyo Jelang Natal, Asing Net Sell Rp140 M, Saham BBRI dan BRPT Ramai Dijual"

    def test_quote_beats_market_headline(self):
        q = "BBCA menjadi saham yang paling banyak dibeli bersih investor asing dengan nilai Rp 97,69 miliar, lalu Bank Mandiri."
        self.assertEqual(sv.context_direction(q, self.TITLE, q), "IN")
        self.assertEqual(sv.context_direction("BBRI paling banyak dijual bersih asing Rp19,1 miliar", self.TITLE, ""), "OUT")
        self.assertEqual(sv.context_direction("(BBRI) - Rp19,1 miliar", self.TITLE, ""), "OUT")


class TestNew08Duplicates(unittest.TestCase):
    def test_names_and_periods(self):
        self.assertTrue(is_duplicate_fund_flow(ff(), ff(asset_class="Global Bond Funds")))
        gold = ff(asset_class="Gold ETFs (physically-backed)", net_flow_usd_b=0.71)
        self.assertTrue(is_duplicate_fund_flow(gold, ff(asset_class="Physically-backed Gold ETFs (Global)", net_flow_usd_b=0.71)))
        self.assertFalse(is_duplicate_fund_flow(ff(), ff(asset_class="US Bond Funds")))
        self.assertTrue(same_period("Pekan 14–18 Des 2026", "Week ending 18 Dec 2026"))
        self.assertFalse(same_period("Pekan berakhir 11 Des 2026", "Pekan berakhir ~18 Des 2026"))
        self.assertFalse(same_period("", ""))

    def _run(self, flow, stored):
        ext = {"citations": [], "flow_overrides": [], "fund_flows": [flow], "summary": ""}
        m = "app.ai_validator."
        with patch(m + "run_ai_extract", side_effect=[ext, {"citations": []}]), patch(m + "select_numeric_rss_for_extractor", return_value=[]), patch(
            m + "run_ai_critic_audit", return_value={"ff_0": {"decision": "PASS", "reason": "ok"}}
        ), patch(m + "verify_sources", side_effect=lambda items, c, *a, **k: c), patch(
            m + "run_layer_c_crosscheck", side_effect=lambda **k: ([], k["quarantine_items"], [], {})
        ), patch(m + "run_ai_executive_brief", return_value={}), patch(m + "select_rss_context_for_brief", return_value=[]):
            return run_validated_auto_pipeline(
                provider="deepseek", api_key="k" * 12, model="m", base_currency="IDR", snapshot_builder=lambda **k: {},
                apply_override_fn=self.fail, apply_fund_flow_fn=self.fail, mode="daily",
                applied_records=[{"kind": "fund_flow", "created_at_utc": STAMP, "data": stored}],
            )

    def test_repeat_is_skipped_but_other_period_needs_review(self):
        res = self._run(ff(), ff(asset_class="Global Bond Funds"))
        self.assertEqual((res["stats"]["skipped_duplicates"], res["quarantine_items"], res["rejected_items"]), (1, [], []))
        res = self._run(ff(), ff(asset_class="Global Bond Funds", period="Pekan berakhir 9 Des 2026"))
        rec = res["quarantine_items"][0]
        self.assertIn("periode lain", rec["validation"]["deterministic_reasons"][0])
        self.assertIsNotNone(_has_hard_integrity_error(rec))  # tidak ikut "setujui semua"


class TestNew09BriefClaims(unittest.TestCase):
    KPI = {"ihsg_1d_pct": 0.05, "ihsg_ytd_pct": -39.99}

    def test_unmatched_ihsg_percentages_removed(self):
        lines = [
            "[CNBC Indonesia] Anomali saham HSC: IHSG +22% vs MSCI Indonesia -4%.",
            "IHSG -39,99% YTD; 14 saham HSC tetap waspada (anomali IHSG +22% vs MSCI -4%).",
            "IHSG 5.189 (-39.99% YTD) dengan net foreign YTD -Rp105.96T.",
            "[Kontan] IHSG naik tipis 0,05% ke 5.189.",
        ]
        out = _drop_unmatched_ihsg_claims(lines, self.KPI)
        self.assertEqual(out, ["IHSG -39,99% YTD; 14 saham HSC tetap waspada.", lines[2], lines[3]])
        self.assertEqual(_drop_unmatched_ihsg_claims(None, self.KPI), [])


class TestNew10IhsgDaily(unittest.TestCase):
    def kpis(self, dates, closes, attrs=None, idx_dates=()):
        df = pd.DataFrame({"Close": closes}, index=pd.to_datetime(dates))
        df.attrs.update(attrs or {})
        return build_indonesia_deep_dive([], {}, jkse_df=df, idx_trading_dates=idx_dates)["macro_kpis"]

    GAP = (["2025-12-30", "2026-12-21", "2026-12-23"], [8646.94, 5191.83, 5189.20])

    HOURLY = {"2026-12-21": 5191.83, "2026-12-22": 5186.45, "2026-12-23": 5189.20}

    def test_missing_bar_filled_from_hourly_candles(self):
        k = self.kpis(*self.GAP, {"intraday_closes": self.HOURLY})
        self.assertEqual((k["ihsg_1d_pct"], k["ihsg_prev_obs_date"]), (0.05, "2026-12-22"))

    def test_blank_when_hourly_data_is_unproven(self):
        for attrs, idx in [
            ({}, ()),  # candle 1 jam gagal diambil
            ({"previous_close": 5191.49}, ()),  # field Yahoo yang basi (live 23 Des) tidak boleh dipakai lagi
            ({"intraday_closes": {**self.HOURLY, "2026-12-23": 5150.0}}, ()),  # tidak cocok dengan bar harian
            ({"intraday_closes": {k: v for k, v in self.HOURLY.items() if k != "2026-12-22"}}, {"2026-12-22"}),
            ({"intraday_closes": {"2026-12-23": 5189.2}, "null_dates": ["2026-12-22"]}, ()),
        ]:
            self.assertIsNone(self.kpis(*self.GAP, attrs, idx)["ihsg_1d_pct"], attrs)

    def test_hourly_parser_keeps_last_price_per_local_day(self):
        base = int(datetime(2026, 12, 22, 2, tzinfo=timezone.utc).timestamp())
        payload = {"chart": {"result": [{"meta": {"gmtoffset": 25200}, "timestamp": [base, base + 21600, base + 25200],
                                         "indicators": {"quote": [{"close": [5193.0, 5186.45, None]}]}}]}}
        with patch("app.radar_fetchers.requests") as req:
            req.get.return_value.json.return_value = payload
            self.assertEqual(fetch_intraday_daily_closes("^JKSE"), {"2026-12-22": 5186.45})

    def test_holiday_and_weekend_use_last_bar(self):
        k = self.kpis(["2026-12-21", "2026-12-23"], [100.0, 101.0], {"intraday_closes": {"2026-12-21": 100.0, "2026-12-23": 101.0}})
        self.assertEqual((k["ihsg_1d_pct"], k["ihsg_prev_obs_date"]), (1.0, "2026-12-21"))
        self.assertEqual(self.kpis(["2026-12-18", "2026-12-21"], [100.0, 99.0])["ihsg_1d_pct"], -1.0)
        self.assertFalse(has_weekday_gap(pd.Timestamp("2026-12-18"), pd.Timestamp("2026-12-21")))
        self.assertTrue(has_weekday_gap(pd.Timestamp("2026-12-21"), pd.Timestamp("2026-12-23")))


if __name__ == "__main__":
    unittest.main()
