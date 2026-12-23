"""Arus asing BEI 1D & YTD harus sama-sama berbasis seluruh pasar."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.ai_validator import validate_indonesia_macro_update
from app.foreign_flow import market_basis, resolve_foreign_flow, ytd_is_plausible

# Kutipan asli dari run 23 Des 2026
Q_1D = (
    "aksi penjualan bersih tembus sebesar Rp490,88 miliar ... sebesar Rp140,11 miliar di pasar reguler "
    "dan sebesar Rp350,77 miliar di pasar negosiasi dan tunai"
)
Q_YTD_ALL = "Sepanjang 2026 asing net sell Rp106,20 triliun di seluruh pasar"
Q_YTD_REG = "asing mencatatkan net sell sekitar Rp133,11 triliun di pasar reguler sepanjang tahun"
STORED_BAD = {
    "net_foreign_1d_idr_b": -490.88,
    "net_foreign_ytd_idr_t": -133.13,
    "as_of_date": "2026-12-22",
    "evidence_quote": Q_1D,
}


class TestMarketBasis(unittest.TestCase):
    def test_each_amount_gets_its_own_basis(self):
        both = "Di pasar reguler net sell Rp140,11 miliar, sedangkan di seluruh pasar Rp490,88 miliar"
        cases = [
            (Q_1D, 490.88e9, "ALL"),
            (Q_1D, 140.11e9, "REGULAR"),
            (Q_1D, 350.77e9, "UNKNOWN"),
            (both, 140.11e9, "REGULAR"),
            (both, 490.88e9, "ALL"),
            (Q_YTD_ALL, -106.2e12, "ALL"),
            (Q_YTD_REG, -133.11e12, "REGULAR"),
            ("Foreign net sell of Rp490.88 billion across all markets", 490.88e9, "ALL"),
            ("Asing net sell Rp490,88 miliar", 490.88e9, "UNKNOWN"),
            ("Asing net sell Rp490,88 miliar di seluruh pasar", 200e9, "UNKNOWN"),
            ("", 1e9, "UNKNOWN"),
        ]
        for quote, value, expected in cases:
            with self.subTest(quote=quote, value=value):
                self.assertEqual(market_basis(quote, value), expected)

    def test_parts_must_add_up(self):
        q = "jual bersih Rp600 miliar, Rp140 miliar di pasar reguler dan Rp350 miliar di pasar negosiasi"
        self.assertEqual(market_basis(q, 600e9), "UNKNOWN")

    def test_ytd_plausibility_and_new_year_reset(self):
        self.assertTrue(ytd_is_plausible(-106.7, "2026-12-22", -105.97, "2026-12-18"))
        self.assertFalse(ytd_is_plausible(-133.13, "2026-12-22", -105.97, "2026-12-18"))
        self.assertTrue(ytd_is_plausible(-1.2, "2027-01-05", -106.7, "2026-12-30"))
        self.assertFalse(ytd_is_plausible(-106.7, "2027-01-05", -106.7, "2026-12-30"))


class TestResolveStored(unittest.TestCase):
    def test_existing_mixed_record_is_healed(self):
        out = resolve_foreign_flow(STORED_BAD)
        self.assertEqual((out["net_foreign_1d_idr_b"], out["net_foreign_obs_date"]), (-490.88, "2026-12-22"))
        self.assertEqual((out["net_foreign_ytd_idr_t"], out["net_foreign_ytd_obs_date"]), (-105.97, "2026-12-18"))

    def test_empty_uses_baseline(self):
        for stored in (None, {}, {"net_foreign_1d_idr_b": "x", "net_foreign_ytd_idr_t": None}):
            self.assertEqual(resolve_foreign_flow(stored)["net_foreign_1d_idr_b"], -315.22)


class TestValidatorBasis(unittest.TestCase):
    TODAY = datetime.now(timezone.utc).date()

    def _run(self, stored=None, **kw):
        obj = {
            "as_of_date": self.TODAY.isoformat(),
            "source_url": "https://www.cnbcindonesia.com/market/x",
            "evidence_quote": Q_1D,
            **kw,
        }
        prev = {
            "net_foreign_ytd_idr_t": -105.97,
            "net_foreign_ytd_market": "ALL",
            "net_foreign_ytd_as_of": (self.TODAY - timedelta(days=1)).isoformat(),
            **(stored or {}),
        }
        return validate_indonesia_macro_update(obj, [], stored=prev)

    def test_mixed_bases_keep_only_all_market(self):
        res = self._run(net_foreign_1d_idr_b=-490.88, net_foreign_ytd_idr_t=-133.11, net_foreign_ytd_quote=Q_YTD_REG, bi_rate_pct=6.25)
        self.assertTrue(res["valid"])
        self.assertEqual(res["patch"]["net_foreign_1d_market"], "ALL")
        self.assertNotIn("net_foreign_ytd_idr_t", res["patch"])
        self.assertEqual(res["patch"]["bi_rate_pct"], 6.25)
        self.assertIn("YTD", res["reason"])

    def test_regular_daily_is_rejected(self):
        res = self._run(net_foreign_1d_idr_b=-140.11)
        self.assertFalse(res["valid"])

    def test_consistent_pair_passes_and_round_trips(self):
        res = self._run(net_foreign_1d_idr_b=-490.88, net_foreign_ytd_idr_t=-106.2, net_foreign_ytd_quote=Q_YTD_ALL)
        out = resolve_foreign_flow(res["patch"])
        self.assertEqual((out["net_foreign_1d_idr_b"], out["net_foreign_ytd_idr_t"]), (-490.88, -106.2))

    def test_unlabelled_ytd_needs_continuity(self):
        for val, ok in ((-106.4, True), (-133.13, False)):
            q = f"Sepanjang 2026 asing net sell Rp{str(-val).replace('.', ',')} triliun"
            res = self._run(net_foreign_ytd_idr_t=val, net_foreign_ytd_quote=q)
            self.assertEqual("net_foreign_ytd_idr_t" in res["patch"], ok, val)

    def test_older_ytd_does_not_replace_newer(self):
        old = (self.TODAY - timedelta(days=5)).isoformat()
        res = self._run(net_foreign_1d_idr_b=-490.88, net_foreign_ytd_idr_t=-106.2, net_foreign_ytd_quote=Q_YTD_ALL, net_foreign_ytd_as_of=old)
        self.assertNotIn("net_foreign_ytd_idr_t", res["patch"])


if __name__ == "__main__":
    unittest.main()
