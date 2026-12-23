"""NEW-03: verifikasi halaman sumber, angka kategori, klaim dobel, & basis pasar mingguan. Kutipan asli run 23 Des 2026."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app import source_verify as sv
from app.ai_validator import (
    _has_hard_integrity_error,
    _parse_age_days,
    run_validated_auto_pipeline,
    validate_flow_override_deterministic,
    validate_fund_flow_deterministic,
)
from app.evidence_claims import is_category_figure, is_duplicate_fund_flow
from app.foreign_flow import market_basis

NOW = datetime.now(timezone.utc)
TODAY = NOW.strftime("%Y-%m-%d")
STAMP = NOW.strftime("%Y%m%d")
URL_BUY = f"https://www.cnbcindonesia.com/market/{STAMP}064842-17-796560/asing-malah-borong-10-saham-ini"
TITLE_BUY = "IHSG Merah Jelang Natal, tapi Asing Malah Borong 10 Saham Ini"
ROW = "PT Bank Central Asia Tbk. (BBCA) - Rp97,69 miliar"


def ov(**kw):
    return {"ticker": "BBCA.JK", "flow_score": 80.0, "flow_20d_status": "POSITIVE", "note": "", "source_url": URL_BUY, "evidence_quote": ROW, **kw}


def ff(**kw):
    return {
        "provider": "LSEG (Lipper)", "asset_class": "US Equities", "dimension": "FLOW", "net_flow_usd_b": -8.1,
        "source_url": f"https://www.reuters.com/markets/{NOW:%Y-%m-%d}/x", "evidence_quote": "US equity funds saw outflows of $8.1 billion", **kw,
    }


def page(title="", published=TODAY, text=""):
    return lambda url: {"title": title, "published": published, "text": text}


class TestPageParsing(unittest.TestCase):
    def test_date_from_url(self):
        cases = {
            "https://www.cnbcindonesia.com/market/20261207064842-17-796560/x": "2026-12-07",
            "https://money.kompas.com/read/2026/12/01/134000226/x": "2026-12-01",
            "https://www.theblock.co/news/markets/2026-12-02-bitcoin-etfs": "2026-12-02",
            "https://x.com/news/4684437-tech": None,
            "https://x.com/2026/13/40/x": None,
            "https://x.com/2099/01/01/x": None,
        }
        future = {u for u, d in cases.items() if d and d > (NOW + timedelta(days=1)).strftime("%Y-%m-%d")}
        for url, want in cases.items():
            if url not in future:
                self.assertEqual(sv.published_from_url(url), want, url)

    def test_date_from_html(self):
        for html in (
            f'<meta property="article:published_time" content="{TODAY}T06:48:42+07:00">',
            f"<meta content='{TODAY.replace('-', '/')} 06:48:42' name='dtk:publishdate'>",
            f'<script type="application/ld+json">{{"datePublished": "{TODAY}T01:00:00Z"}}</script>',
        ):
            self.assertEqual(sv.published_from_html(html), TODAY, html)
        for html in ("", '<meta property="article:modified_time" content="2026-12-01">', '<meta name="date" content="kemarin">'):
            self.assertIsNone(sv.published_from_html(html), html)

    def test_quote_status(self):
        body = "Net buy asing: 1. PT Bank Central Asia Tbk. (BBCA) - Rp97,69 miliar 2. BMRI - Rp29,79 miliar"
        self.assertEqual(sv.quote_status(ROW, body), sv.QUOTE_FOUND)
        self.assertEqual(sv.quote_status("BBCA dibeli asing Rp97,69 miliar", body), sv.QUOTE_NUMBERS_FOUND)
        self.assertEqual(sv.quote_status("BBCA net buy Rp500,12 miliar", body), sv.QUOTE_NOT_FOUND)
        self.assertEqual(sv.quote_status(ROW, ""), sv.QUOTE_UNCHECKED)

    def test_context_direction_conflict_is_unknown(self):
        self.assertEqual(sv.context_direction(ROW, TITLE_BUY, f"Net buy: {ROW}"), "IN")
        self.assertIsNone(sv.context_direction(ROW, TITLE_BUY, f"Net buy: X - Rp1 miliar. Net sell: {ROW}"))
        self.assertEqual(sv.headline_direction("Asing Lepas Saham-Saham Blue Chip"), "OUT")
        self.assertIsNone(sv.headline_direction("Emiten Lepas Saham Treasuri"))

    def test_redirect_to_private_host_is_blocked(self):
        class Resp:
            is_redirect, ok = True, True
            headers = {"Location": "http://169.254.169.254/latest"}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with patch.object(sv, "_is_safe_public_url", side_effect=lambda u: "169.254" not in u), patch.object(sv.requests, "get", return_value=Resp()) as get:
            self.assertEqual(sv.fetch_source_page("https://example.com/a")["text"], "")
            self.assertEqual(get.call_count, 1)


class TestVerifySources(unittest.TestCase):
    def _validate(self, item, fetcher, fn=validate_flow_override_deterministic):
        cits = sv.verify_sources([item], [], _parse_age_days, fetcher=fetcher)
        return fn(item, cits)

    def test_table_row_goes_to_review_not_reject(self):
        res = self._validate(ov(), page(TITLE_BUY, TODAY, f"Net buy asing {ROW}"))
        self.assertEqual(res["status"], "QUARANTINE")
        self.assertEqual(res["published_date_status"], "PUBLISHED_AT")
        self.assertNotIn("konteks arus", " ".join(res["reasons"]))

    def test_wrong_side_of_table_is_rejected(self):
        res = self._validate(ov(), page("Asing Lepas Saham Ini", TODAY, f"Net sell asing {ROW}"))
        self.assertIn("Inkonsistensi arah", " ".join(res["reasons"]))
        self.assertIsNotNone(_has_hard_integrity_error({"kind": "flow_override", "data": ov(), "validation": {"deterministic_reasons": res["reasons"]}}))

    def test_unreadable_page_never_passes(self):
        res = self._validate(ov(source_url="https://www.kontan.co.id/news/x"), page(published=None))
        self.assertEqual(res["status"], "QUARANTINE")
        self.assertEqual(res["published_date_status"], "FETCHED_AT")

    def test_undated_with_real_violation_still_rejected(self):
        res = self._validate(ov(source_url="https://www.kontan.co.id/news/x", flow_score=42.0, flow_20d_status="NEGATIVE", evidence_quote="asing net sell BBCA Rp7,93 miliar"), page(published=None))
        self.assertEqual(res["status"], "REJECT")

    def test_old_article_homepage_and_missing_quote(self):
        old = (NOW - timedelta(days=9)).strftime("%Y-%m-%d")
        self.assertEqual(self._validate(ov(), page(TITLE_BUY, old))["status"], "REJECT")
        res = self._validate(ov(source_url="https://www.coinglass.com/"), page())
        self.assertEqual(res["status"], "REJECT")
        self.assertIn("halaman depan", " ".join(res["reasons"]))
        res = self._validate(ov(evidence_quote="asing net buy BBCA Rp97,69 miliar"), page(TITLE_BUY, TODAY, "tidak ada angka itu"))
        self.assertIn("tidak ditemukan", " ".join(res["reasons"]))

    def test_slow_or_failing_page_does_not_break_run(self):
        def boom(url):
            raise RuntimeError("x")

        item = ov()
        cits = sv.verify_sources([item], [], _parse_age_days, fetcher=boom)
        self.assertEqual(cits[0]["published"], TODAY)
        self.assertEqual(item["source_check"]["quote_status"], sv.QUOTE_UNCHECKED)

    def test_truncated_and_variant_urls_match(self):
        long = "https://news.google.com/rss/articles/" + "a" * 400
        self.assertEqual(sv.find_citation(long[:300], [{"url": long, "published": "x"}])["published"], "x")
        self.assertTrue(sv.find_citation("https://kontan.co.id/a/", [{"url": "https://www.kontan.co.id/a"}]))
        self.assertEqual(sv.find_citation("https://kontan.co.id/a", [{"url": "https://www.kontan.co.id/ab"}]), {})


class TestGuards(unittest.TestCase):
    def test_category_figure(self):
        cases = [
            ("QQQ", "The Nasdaq-100 (QQQ) added $40B over the past week, while the Russell 2000 (IWM) took in $5B.", True),
            ("QQQ", "U.S. stock ETFs lost $9.98B as large funds shed $7.59B in a flat week ... IVV, QQQ and SMH lost the most", True),
            ("QQQ", "Invesco QQQ took in $3.2 billion last week", False),
            ("TLT", "iShares 20+ Year Treasury Bond ETF (TLT) had inflows of $889.2 million", False),
            ("BTC-USD", "Spot bitcoin ETFs lost $902 million", False),
            ("BBCA.JK", ROW, False),
        ]
        for tk, quote, want in cases:
            self.assertEqual(is_category_figure(tk, quote), want, quote)
        res = validate_flow_override_deterministic(ov(ticker="QQQ", evidence_quote=cases[0][1]), [])
        self.assertEqual(res["status"], "REJECT")

    def test_duplicate_flow(self):
        a = ff(provider="SoSoValue", asset_class="Crypto (US Spot Bitcoin ETFs)", net_flow_usd_b=-0.9)
        self.assertTrue(is_duplicate_fund_flow(a, ff(provider="Farside", asset_class="US Spot Bitcoin ETFs", net_flow_usd_b=-0.9)))
        for other in (
            ff(asset_class="US Spot Ethereum ETFs", net_flow_usd_b=-0.9),
            ff(asset_class="US Spot Bitcoin ETFs", net_flow_usd_b=0.9),
            ff(asset_class="US Spot Bitcoin ETFs", net_flow_usd_b=-0.7),
        ):
            self.assertFalse(is_duplicate_fund_flow(a, other))
        self.assertFalse(is_duplicate_fund_flow(ff(asset_class="Energy Sector Funds"), ff(asset_class="Technology Sector Funds")))

    def test_bei_weekly_basis(self):
        base = dict(provider="BEI", asset_class="Indonesia Equities")
        cases = [
            (-0.03, "penjualan bersih asing Rp490,88 miliar. Perinciannya, sebesar Rp140,11 miliar di pasar reguler dan sebesar Rp350,77 miliar di pasar negosiasi", ""),
            (-0.07, "Foreign investors recorded a net sell of IDR1.36 trillion in the overall market, consisting of IDR1.32 trillion in the regular market", ""),
            (-0.07, "asing net sell Rp1,32 triliun di pasar reguler", "hanya pasar reguler"),
            (-0.07, "asing net sell Rp1,32 triliun sepekan", "tidak disebut"),
        ]
        for val, quote, want in cases:
            text = " ".join(validate_fund_flow_deterministic(ff(**base, net_flow_usd_b=val, evidence_quote=quote), [])["reasons"])
            self.assertIn(want, text)
            if not want:
                self.assertNotIn("asis pasar", text)
                self.assertNotIn("nominal (", text)
        self.assertEqual(market_basis(cases[1][1], 1.36e12), "ALL")


class TestPipelineWiring(unittest.TestCase):
    def test_duplicate_against_stored_and_source_check_not_persisted_in_data(self):
        flow = ff(provider="Farside", asset_class="US Spot Bitcoin ETFs", net_flow_usd_b=-0.9, evidence_quote="Bitcoin ETFs saw outflows of $900 million")
        stored = [{"kind": "fund_flow", "created_at_utc": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": ff(provider="SoSoValue", asset_class="Crypto (US Spot Bitcoin ETFs)", net_flow_usd_b=-0.9)}]
        ext = {"citations": [], "flow_overrides": [ov()], "fund_flows": [flow], "summary": ""}
        m = "app.ai_validator."
        with patch(m + "run_ai_extract", side_effect=[ext, {"citations": []}]), patch(m + "select_numeric_rss_for_extractor", return_value=[]), patch(
            m + "run_ai_critic_audit", return_value={"ov_0": {"decision": "PASS", "reason": "ok"}, "ff_0": {"decision": "PASS", "reason": "ok"}}
        ), patch(m + "run_layer_c_crosscheck", side_effect=lambda **k: ([], k["quarantine_items"], [], {})), patch(
            m + "run_ai_executive_brief", return_value={}
        ), patch(m + "select_rss_context_for_brief", return_value=[]), patch.object(sv, "_is_safe_public_url", return_value=False), patch.object(
            sv, "_deepseek_tools_fetch", return_value={"title": TITLE_BUY, "text": f"Net buy asing {ROW}"}
        ):
            res = run_validated_auto_pipeline(
                provider="deepseek", api_key="k" * 12, model="m", base_currency="IDR", snapshot_builder=lambda **k: {},
                apply_override_fn=self.fail, apply_fund_flow_fn=self.fail, mode="daily", applied_records=stored,
            )
        self.assertIn("Duplikat", res["rejected_items"][0]["validation"]["deterministic_reasons"][0])
        rec = res["quarantine_items"][0]
        self.assertNotIn("source_check", rec["data"])
        self.assertEqual(rec["validation"]["source_check"]["quote_status"], sv.QUOTE_FOUND)


if __name__ == "__main__":
    unittest.main()
