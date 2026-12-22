"""
NEW-01 — Umur flow_override harus mengikuti tanggal data aslinya
================================================================
Login (sinkronisasi Firestore), cold-start, dan persetujuan karantina tidak boleh membuat data lama
tampak baru, dan data lama tidak boleh menimpa yang lebih baru. Diuji pada backend SQL dan JSON store.
"""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import database as db_mod
from app import main as main_mod
from app.auth import verify_mutation_auth
from app.radar_engine import INSTRUMENT_UNIVERSE, analyze_instrument, generate_synthetic_ohlcv, utc_today

URL = "/api/v1/flows/override"


def _iso(days_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _payload(score=80.0, **extra):
    return {"ticker": "GLD", "flow_score": score, "flow_20d_status": "POSITIVE", "note": "Inflow ETF", **extra}


def _record(days_ago, score=70.0, **extra):
    rec = {"kind": "flow_override", "data": _payload(score), **extra}
    if days_ago is not None:
        rec["created_at_utc"] = _iso(days_ago)
    return rec


class _OverrideTTLCases:
    def setUp(self):
        main_mod.app.dependency_overrides[verify_mutation_auth] = lambda: {}
        self.addCleanup(main_mod.app.dependency_overrides.pop, verify_mutation_auth, None)
        self.client = TestClient(main_mod.app)  # tanpa context manager: lifespan/scheduler tidak jalan

    def _post(self, **kw):
        res = self.client.post(URL, json=_payload(**kw))
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def _stored(self):
        return db_mod.get_all_flow_overrides()["GLD"]

    def _hydrate(self, *records):
        with patch.object(main_mod, "load_auto_state", return_value={"auto_applied_log": list(records)}):
            main_mod._hydrate_auto_applied_on_startup()

    def _freshness(self):
        ref = utc_today()
        df = generate_synthetic_ohlcv(100.0, 0.35, 0.12, seed=9, end_date=ref.isoformat())
        meta = next(m for m in INSTRUMENT_UNIVERSE if m["ticker"] == "GLD")
        res = analyze_instrument(meta, df, df, {}, self._stored(), ref_date=ref)
        return res["flow_and_positioning"]["flow_freshness"]

    def test_new_manual_input_is_fresh_and_replaces(self):
        self._post(score=60.0)
        self.assertEqual(self._post(score=90.0)["status"], "saved")
        self.assertEqual(self._stored()["flow_score"], 90.0)
        self.assertEqual(self._freshness(), "FRESH")

    def test_login_resync_keeps_original_age(self):
        ts = _iso(30)
        for _ in range(3):
            self._post(observed_at_utc=ts)
        self.assertEqual(self._stored()["updated_at_utc"], ts)
        self.assertEqual(self._freshness(), "STALE")

    def test_firestore_millisecond_format(self):
        self._post(observed_at_utc="2026-11-01T03:04:05.678Z")
        self.assertEqual(self._stored()["updated_at_utc"], "2026-11-01T03:04:05Z")

    def test_older_resync_does_not_replace_newer(self):
        self._hydrate(_record(2, score=70.0))
        self.assertEqual(self._post(score=10.0, observed_at_utc=_iso(10))["status"], "skipped")
        self.assertEqual(self._stored()["flow_score"], 70.0)
        self.assertEqual(self._post(score=20.0, observed_at_utc=_iso(1))["status"], "saved")
        self.assertEqual(self._stored()["flow_score"], 20.0)

    def test_restart_keeps_original_age_and_newest_wins(self):
        self._hydrate(_record(30))
        self.assertEqual(self._freshness(), "STALE")
        self._post(score=88.0)
        self._hydrate(_record(30))
        self.assertEqual(self._stored()["flow_score"], 88.0)

    def test_unknown_or_future_timestamp_is_never_fresh(self):
        for raw in ("", "bukan-tanggal", _iso(-3)):
            with self.subTest(raw=raw):
                self._reset()
                self._post(observed_at_utc=raw)
                self.assertIsNone(self._stored()["updated_at_utc"])
                self.assertEqual(self._freshness(), "UNKNOWN_TIMESTAMP")
        self._reset()
        self._hydrate(_record(None))
        self.assertEqual(self._freshness(), "UNKNOWN_TIMESTAMP")
        # Tanggal yang diketahui menggantikan yang tidak diketahui, bukan sebaliknya
        self.assertEqual(self._post(score=55.0, observed_at_utc=_iso(5))["status"], "saved")
        self.assertEqual(self._post(score=11.0, observed_at_utc="")["status"], "skipped")

    def test_small_clock_skew_is_tolerated(self):
        self._post(observed_at_utc=_iso(-1 / 1440))
        self.assertEqual(self._freshness(), "FRESH")

    def test_quarantine_approval_uses_evidence_age_but_still_applies(self):
        self._post(score=60.0)
        main_mod._apply_validated_record(_record(25, score=33.0))
        self.assertEqual(self._stored()["flow_score"], 33.0)
        self.assertEqual(self._freshness(), "STALE")


class TestOverrideTTLSql(_OverrideTTLCases, unittest.TestCase):
    def setUp(self):
        self.assertFalse(db_mod._USE_JSON_FALLBACK)
        engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        self.addCleanup(engine.dispose)
        db_mod.Base.metadata.create_all(engine)
        p = patch.object(db_mod, "SessionLocal", sessionmaker(bind=engine))
        p.start()
        self.addCleanup(p.stop)
        super().setUp()

    def _reset(self):
        with db_mod.SessionLocal() as s:
            s.query(db_mod.FlowOverrideRecord).delete()
            s.commit()


class TestOverrideTTLJson(_OverrideTTLCases, unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, val in (("_USE_JSON_FALLBACK", True), ("_MEM_STORE", {}), ("_STORE_PATH", Path(tmp.name) / "s.json")):
            p = patch.object(db_mod, name, val)
            p.start()
            self.addCleanup(p.stop)
        super().setUp()

    def _reset(self):
        db_mod._MEM_STORE.clear()


if __name__ == "__main__":
    unittest.main()
