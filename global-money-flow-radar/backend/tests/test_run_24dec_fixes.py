"""NEW-11 s.d. NEW-14: temuan dari run otomatis 24 Des 2026."""
from __future__ import annotations

import base64
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import ai_assistant as ai
from app import auth, main
from app.ai_validator import LAYER_C_CHECKLIST, _verify_promotion
from app.config import settings
from app.evidence_claims import is_duplicate_fund_flow

URL = "https://unusualwhales.com/news/tlt"
WIB = timezone(timedelta(hours=7))


class TestNew11QuotedAmount(unittest.TestCase):
    def verify(self, quote, snippet):
        verdict = {"corroborating_url": URL, "checklist": {k: True for k in LAYER_C_CHECKLIST}}
        return _verify_promotion(verdict, [{"url": URL, "title": "x", "snippet": snippet}], {"evidence_quote": quote, "note": "2 Des +$1,63 miliar"})

    def test_background_figure_cannot_promote(self):
        whales = "TLT drew an estimated $1.63B in a day on Dec 2"
        self.assertIn("tidak bisa dibaca", self.verify("TLT | iShares 20+ Year | 668.58 | 51,730.43 | 1.29%", whales))
        self.assertIn("tidak disebut", self.verify("TLT took in $668.6 million on Dec 18", whales))
        self.assertIsNone(self.verify("TLT took in $668.6 million on Dec 18", "TLT inflow of $668.58 million"))

    def test_currency_and_scale_must_match(self):
        self.assertIsNone(self.verify("BBRI mencapai Rp 82,84 miliar", "BBRI sebesar Rp 82,84 miliar"))
        self.assertIsNotNone(self.verify("BBRI mencapai Rp 175,45 miliar", "BBRI sebesar Rp 82,84 miliar"))
        self.assertIsNotNone(self.verify("inflow $82.84 million", "sebesar Rp 82,84 juta"))


class TestNew12Brief(unittest.TestCase):
    V = {"BBCA.JK": "BUY CANDIDATE (PULLBACK/CONDITIONAL)", "GLD": "BUY CANDIDATE (PULLBACK/CONDITIONAL)", "MEDC.JK": "WATCH",
         "TINS.JK": "WATCH", "QQQ": "WATCH", "XLE": "BUY CANDIDATE (PULLBACK/CONDITIONAL)", "MU": "WATCH"}

    def test_watch_tickers_removed_from_orders_only(self):
        lines = [
            "Gunakan order bertingkat di zona pullback saja: BBCA.JK 5,642.86; GLD 315.65; MEDC.JK 1,106.58; TINS 2,802.34 — dan siapkan staging FR0103.",
            "Jangan sentuh: BBRI (WAIT), QQQ (WATCH, 0.89% dari breakout).",
            "Pasang alert TINS.JK 2,705 (stop).",
            "Pasang order beli QQQ di 611.88.",
        ]
        out = ai._drop_non_buy_orders(lines, self.V)
        self.assertEqual(out[0], "Gunakan order bertingkat di zona pullback saja: BBCA.JK 5,642.86; GLD 315.65")
        self.assertEqual(out[1:], lines[1:3])

    def test_setups_follow_snapshot_verdict(self):
        out = ai._only_buy_setups([{"ticker": "QQQ", "verdict": "BUY"}, {"ticker": "GLD", "verdict": "BUY NOW"}, "x"], self.V)
        self.assertEqual(out, [{"ticker": "GLD", "verdict": self.V["GLD"]}])

    def test_curve_term_follows_data(self):
        macro = {"curve_10y_2y": {"weekly_flow": -0.02}, "ust_10y": {"weekly_flow": 0.13}}
        move = ai._curve_move(macro)
        self.assertEqual(move, "bear-flattening")
        self.assertEqual(ai._fix_curve_term("Kurva AS bear-steepening terbatas", move), "Kurva AS bear-flattening terbatas")
        self.assertEqual(ai._fix_curve_term("bear-steepening", None), "bear-steepening")
        self.assertIsNone(ai._curve_move({}))

    def test_full_brief_uses_all_filters(self):
        snap = {"macro_plumbing": {"curve_10y_2y": {"value": 0.17, "weekly_flow": -0.02}, "ust_10y": {"value": 5.03, "weekly_flow": 0.13}},
                "instruments": [{"ticker": t, "verdict": v, "bucket": "X", "currency": "USD"} for t, v in self.V.items()]}
        reply = {"headline": "Kurva steepening", "macro_pulse": ["bull steepening"], "top_actionable_setups": [{"ticker": "MU"}],
                 "daily_action_checklist": ["Order: GLD 1; MU 2"]}
        with patch.object(ai, "_call_llm_provider", return_value={"content": json.dumps(reply), "provider": "deepseek", "model": "m"}):
            b = ai.run_ai_executive_brief("deepseek", "k", "m", snap, rss_headlines=[])
        self.assertEqual((b["headline"], b["macro_pulse"]), ("Kurva bear-flattening", ["bear-flattening"]))
        self.assertEqual((b["top_actionable_setups"], b["daily_action_checklist"]), ([], ["Order: GLD 1"]))


class TestNew14SmallDuplicate(unittest.TestCase):
    def test_small_flow_needs_same_period(self):
        a = {"asset_class": "Crypto (US Spot Ethereum ETFs)", "net_flow_usd_b": 0.05, "period": "Pekan 14–18 Des 2026"}
        b = {"asset_class": "US Spot Ether ETFs", "net_flow_usd_b": 0.05, "period": "Pekan s.d. 18 Des 2026"}
        self.assertTrue(is_duplicate_fund_flow(a, b))
        self.assertFalse(is_duplicate_fund_flow(a, {**b, "period": "Pekan s.d. 11 Des 2026"}))
        self.assertFalse(is_duplicate_fund_flow(a, {**b, "period": None}))


def google_jwt(sig="c2ln"):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'RS256'})}.{enc({'iss': 'https://accounts.google.com'})}.{sig}"


class TestNew13CloudScheduler(unittest.TestCase):
    PATH = "/api/v1/ai/auto-pipeline"
    CLAIMS = {"email": settings.scheduler_service_account, "email_verified": True}

    def call(self, claims=None, key="sk-server", path=PATH, body=None, token=None, last_run=None, headers=None):
        fake = type("S", (), {**{f: getattr(settings, f) for f in settings.__dataclass_fields__}, "deepseek_api_key": key})()
        state = {"last_run": last_run, "auto_applied_log": []}
        with patch.object(auth.google_id_token, "verify_oauth2_token", return_value=claims or self.CLAIMS) as ver, patch.object(
            main, "settings", fake
        ), patch.object(main, "load_auto_state", return_value=state), patch.object(main, "get_custom_universe", return_value=[]), patch.object(
            main, "get_dismissed_bei_tickers", return_value=[]
        ), patch.object(main, "get_indonesia_macro_override", return_value={}), patch.object(
            main, "run_validated_auto_pipeline", side_effect=ValueError("STOP")
        ) as run:
            r = TestClient(main.app).post(path, json=body or {"mode": "daily"}, headers={"Authorization": f"Bearer {token or google_jwt()}", **(headers or {})})
        self.ver = ver
        return r, run

    def done(self, mode="daily", status="OK", delta=0):
        t = datetime.now(WIB).replace(hour=23, minute=0) - timedelta(days=delta)
        return {"mode": mode, "ran_at_utc": t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "task_summaries": [{"status": status}]}

    def test_scheduler_uses_server_key(self):
        r, run = self.call()
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "STOP"))
        self.assertEqual(run.call_args.kwargs["api_key"], "sk-server")
        self.assertEqual(self.ver.call_args.kwargs["audience"], settings.github_oidc_audience)

    def test_rejections(self):
        self.assertEqual(self.call(claims={**self.CLAIMS, "email": "lain@x.iam.gserviceaccount.com"})[0].status_code, 401)
        self.assertEqual(self.call(claims={**self.CLAIMS, "email_verified": False})[0].status_code, 401)
        self.assertIn("dihapus", self.call(token=google_jwt("SIGNATURE_REMOVED_BY_GOOGLE"))[0].json()["detail"])
        self.assertEqual(self.call(key="")[0].status_code, 503)
        with self.assertRaises(Exception):
            auth.verify_scheduler_oidc_token(google_jwt())  # token palsu, verifikasi asli

    def test_scheduler_token_is_not_accepted_elsewhere(self):
        r, _ = self.call(path="/api/v1/refresh")
        self.assertIn(r.status_code, (401, 403))

    def test_other_callers_never_get_server_key(self):
        with patch.object(auth, "verify_github_oidc_token", return_value={"auth_type": "github_oidc"}), patch.object(
            auth, "_peek_jwt_issuer", return_value=auth._GH_ISSUER
        ):
            r, run = self.call()
        self.assertEqual(r.status_code, 400)
        self.assertIn("wajib diisi", r.json()["detail"])
        run.assert_not_called()

    def test_skip_when_done_today(self):
        body = {"mode": "daily", "skip_if_done_today": True}
        r, run = self.call(body=body, last_run=self.done())
        self.assertEqual((r.status_code, r.json()["status"]), (200, "skipped"))
        run.assert_not_called()
        self.assertEqual(self.call(body=body, last_run=self.done(), key="")[0].status_code, 503)  # kunci dicek lebih dulu
        for last, b in [(self.done(delta=1), body), (self.done(status="ERROR"), body), (None, body),
                        (self.done(), {**body, "mode": "full"}), (self.done(), {"mode": "daily"})]:
            self.assertEqual(self.call(body=b, last_run=last)[0].json().get("detail"), "STOP")


if __name__ == "__main__":
    unittest.main()
