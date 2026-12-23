"""Regression tests for NEW-04: IHSG YTD return uses previous year-end close."""

from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from app.radar_builders import build_indonesia_deep_dive
from app.radar_fetchers import fetch_ohlcv_yfinance


class TestNew04IhsgYtd(unittest.TestCase):
    def test_ihsg_ytd_uses_previous_year_last_close(self) -> None:
        idx = pd.to_datetime(["2025-12-29", "2025-12-30", "2026-01-02", "2026-12-21", "2026-12-22"])
        df = pd.DataFrame({"Close": [8600.00, 8646.94, 8748.13, 5200.00, 5189.00]}, index=idx)
        res = build_indonesia_deep_dive([], {}, jkse_df=df)
        kpis = res["macro_kpis"]
        # (5189.00 / 8646.94 - 1) * 100 = -39.99%, NOT (5189.00 / 8748.13 - 1) * 100 = -40.68%
        self.assertEqual(kpis["ihsg_close"], 5189.0)
        self.assertEqual(kpis["ihsg_obs_date"], "2026-12-22")
        self.assertEqual(kpis["ihsg_ytd_pct"], -39.99)

    def test_ihsg_ytd_fallback_when_no_previous_year_data(self) -> None:
        idx = pd.to_datetime(["2026-01-02", "2026-06-15", "2026-12-22"])
        df = pd.DataFrame({"Close": [8748.13, 6500.00, 5189.00]}, index=idx)
        res = build_indonesia_deep_dive([], {}, jkse_df=df)
        kpis = res["macro_kpis"]
        self.assertEqual(kpis["ihsg_ytd_pct"], -40.68)

    def test_fetch_ohlcv_requests_2y_for_jkse(self) -> None:
        seen = {}

        def fake_http(tk: str, period: str = "1y"):
            seen[tk] = period
            idx = pd.date_range("2025-12-01", periods=40, freq="B")
            return pd.DataFrame({"Open": 1.0, "High": 1.0, "Low": 1.0, "Close": 1.0, "Volume": 1.0}, index=idx)

        with patch("app.radar_fetchers.fetch_ohlcv_http_single", side_effect=fake_http):
            fetch_ohlcv_yfinance(["^JKSE", "BBCA.JK"], period="1y")

        self.assertEqual(seen["^JKSE"], "2y")
        self.assertEqual(seen["BBCA.JK"], "1y")


if __name__ == "__main__":
    unittest.main()
