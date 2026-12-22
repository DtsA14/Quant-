from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings
from app.radar_freshness import parse_utc_timestamp

_USE_JSON_FALLBACK = False
_STORE_LOCK = threading.Lock()
_STORE_PATH = Path(os.getenv("JSON_STORE_PATH", "/tmp/radar_store.json"))
_MEM_STORE: Dict[str, Any] = {"snapshots": [], "flow_overrides": {}, "fund_flows": [], "next_id": 1}

engine = None
SessionLocal = None
Base = None
SnapshotRecord = None
FlowOverrideRecord = None
FundFlowRecord = None

try:
    from sqlalchemy import Column, DateTime, Float, Integer, String, Text, create_engine, desc
    from sqlalchemy.orm import declarative_base, sessionmaker

    connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
    engine = create_engine(settings.database_url, connect_args=connect_args, pool_pre_ping=True)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base = declarative_base()

    class SnapshotRecord(Base):  # type: ignore[misc,no-redef]
        __tablename__ = "snapshot_history"

        id = Column(Integer, primary_key=True, index=True)
        generated_at_utc = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
        base_currency = Column(String(8), index=True, nullable=False)
        mode = Column(String(32), nullable=False)
        payload_json = Column(Text, nullable=False)

    class FlowOverrideRecord(Base):  # type: ignore[misc,no-redef]
        __tablename__ = "flow_overrides"

        ticker = Column(String(32), primary_key=True, index=True)
        flow_score = Column(Float, nullable=False)
        flow_20d_status = Column(String(16), nullable=False)
        fundamental_score = Column(Float, nullable=True)
        note = Column(Text, nullable=False)
        source_url = Column(String(512), nullable=True)
        # Tanpa default/onupdate: diisi eksplisit oleh upsert_flow_override (NULL = umur tidak diketahui)
        updated_at_utc = Column(DateTime, nullable=True)

    class FundFlowRecord(Base):  # type: ignore[misc,no-redef]
        __tablename__ = "fund_flow_entries"

        id = Column(Integer, primary_key=True, index=True)
        payload_json = Column(Text, nullable=False)
        created_at_utc = Column(DateTime, default=lambda: datetime.now(timezone.utc), index=True)
except Exception:
    _USE_JSON_FALLBACK = True


def _load_json_store() -> None:
    global _MEM_STORE
    if _STORE_PATH.exists():
        try:
            _MEM_STORE = json.loads(_STORE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass


def _persist_json_store() -> None:
    try:
        _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _STORE_PATH.write_text(json.dumps(_MEM_STORE), encoding="utf-8")
    except Exception:
        pass


def init_db() -> None:
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            _load_json_store()
        return
    Base.metadata.create_all(bind=engine)


def get_db_backend_name() -> str:
    if _USE_JSON_FALLBACK:
        return "JSON Store (Cloud Run)"
    return "SQLite (Local)" if settings.database_url.startswith("sqlite") else "PostgreSQL"


def save_snapshot(snapshot: Dict[str, Any], base_currency: str) -> int:
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            rec_id = int(_MEM_STORE.get("next_id", 1))
            _MEM_STORE["next_id"] = rec_id + 1
            _MEM_STORE.setdefault("snapshots", []).append(
                {
                    "id": rec_id,
                    "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "base_currency": base_currency,
                    "mode": snapshot.get("meta", {}).get("mode", "UNKNOWN"),
                    "payload": snapshot,
                }
            )
            # Keep latest 50 snapshots in memory/tmp
            _MEM_STORE["snapshots"] = _MEM_STORE["snapshots"][-50:]
            _persist_json_store()
            return rec_id

    db = SessionLocal()
    try:
        rec = SnapshotRecord(
            base_currency=base_currency,
            mode=snapshot.get("meta", {}).get("mode", "UNKNOWN"),
            payload_json=json.dumps(snapshot),
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        return rec.id
    finally:
        db.close()


def get_latest_snapshot_from_db(base_currency: str) -> Optional[Dict[str, Any]]:
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            for item in reversed(_MEM_STORE.get("snapshots", [])):
                if item.get("base_currency") == base_currency:
                    return item.get("payload")
            return None

    db = SessionLocal()
    try:
        rec = (
            db.query(SnapshotRecord)
            .filter(SnapshotRecord.base_currency == base_currency)
            .order_by(desc(SnapshotRecord.generated_at_utc))
            .first()
        )
        return json.loads(rec.payload_json) if rec else None
    finally:
        db.close()


def list_snapshot_history(limit: int = 15) -> List[Dict[str, Any]]:
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            rows = list(reversed(_MEM_STORE.get("snapshots", [])))[:limit]
            return [
                {
                    "id": r["id"],
                    "generated_at_utc": r["generated_at_utc"],
                    "base_currency": r["base_currency"],
                    "mode": r["mode"],
                }
                for r in rows
            ]

    db = SessionLocal()
    try:
        rows = db.query(SnapshotRecord).order_by(desc(SnapshotRecord.generated_at_utc)).limit(limit).all()
        return [
            {
                "id": r.id,
                "generated_at_utc": r.generated_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "base_currency": r.base_currency,
                "mode": r.mode,
            }
            for r in rows
        ]
    finally:
        db.close()


_CLOCK_SKEW_TOLERANCE = timedelta(minutes=5)


def _resolve_observed_at(observed_at: Optional[str]) -> Optional[datetime]:
    """
    NEW-01: None = input baru (sekarang). Selain itu pakai tanggal asli datanya; bila kosong, rusak, atau
    di masa depan hasilnya None (umur tidak diketahui), yang oleh engine tidak pernah dianggap FRESH.
    """
    now = datetime.now(timezone.utc)
    if observed_at is None:
        return now
    dt = parse_utc_timestamp(observed_at)
    if dt is None or dt > now + _CLOCK_SKEW_TOLERANCE:
        return None
    return min(dt, now)


def _format_utc(dt: Optional[datetime]) -> Optional[str]:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _is_newer(candidate: Optional[datetime], existing: Optional[datetime]) -> bool:
    """Bandingkan pada resolusi detik (format simpan JSON store); tanggal tidak diketahui selalu kalah."""
    if candidate is None:
        return False
    return existing is None or candidate.replace(microsecond=0) > existing.replace(microsecond=0)


def upsert_flow_override(
    ticker: str,
    flow_score: float,
    flow_20d_status: str,
    fundamental_score: Optional[float],
    note: str,
    source_url: Optional[str],
    observed_at: Optional[str] = None,
    only_if_newer: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Simpan override. `observed_at` = tanggal asli data (None = input baru saat ini).
    Dengan `only_if_newer`, override tersimpan yang sama baru atau lebih baru dipertahankan dan hasilnya None.
    """
    ts = _resolve_observed_at(observed_at)
    values: Dict[str, Any] = {
        "flow_score": flow_score,
        "flow_20d_status": flow_20d_status,
        "fundamental_score": fundamental_score,
        "note": note,
        "source_url": source_url,
    }
    result = {"ticker": ticker, **values, "updated_at_utc": _format_utc(ts)}

    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            overrides = _MEM_STORE.setdefault("flow_overrides", {})
            existing = overrides.get(ticker)
            if only_if_newer and existing and not _is_newer(ts, parse_utc_timestamp(existing.get("updated_at_utc"))):
                return None
            overrides[ticker] = result
            _persist_json_store()
            return dict(result)

    db = SessionLocal()
    try:
        rec = db.query(FlowOverrideRecord).filter(FlowOverrideRecord.ticker == ticker).first()
        if rec:
            if only_if_newer:
                stored = rec.updated_at_utc.replace(tzinfo=timezone.utc) if rec.updated_at_utc else None
                if not _is_newer(ts, stored):
                    return None
        else:
            rec = FlowOverrideRecord(ticker=ticker)
            db.add(rec)
        for key, val in values.items():
            setattr(rec, key, val)
        # Kolom DateTime tanpa zona waktu: simpan sebagai UTC naif
        rec.updated_at_utc = ts.replace(tzinfo=None) if ts else None
        db.commit()
        return result
    finally:
        db.close()


def get_all_flow_overrides() -> Dict[str, Dict[str, Any]]:
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            out: Dict[str, Dict[str, Any]] = {}
            for ticker, r in _MEM_STORE.get("flow_overrides", {}).items():
                item: Dict[str, Any] = {
                    "flow_score": r["flow_score"],
                    "flow_20d_status": r["flow_20d_status"],
                    "note": r["note"],
                    "source_url": r.get("source_url"),
                    "updated_at_utc": r.get("updated_at_utc"),
                }
                if r.get("fundamental_score") is not None:
                    item["fundamental_score"] = r["fundamental_score"]
                out[ticker] = item
            return out

    db = SessionLocal()
    try:
        rows = db.query(FlowOverrideRecord).all()
        out: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            item: Dict[str, Any] = {
                "flow_score": r.flow_score,
                "flow_20d_status": r.flow_20d_status,
                "note": r.note,
                "source_url": r.source_url,
                "updated_at_utc": r.updated_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ") if r.updated_at_utc else None,
            }
            if r.fundamental_score is not None:
                item["fundamental_score"] = r.fundamental_score
            out[r.ticker] = item
        return out
    finally:
        db.close()


def _fund_flow_dedup_key(entry: Dict[str, Any]) -> str:
    prov = str(entry.get("provider", "")).lower()
    if "bofa" in prov or "epfr" in prov or "bank of america" in prov:
        prov_norm = "bofa"
    elif "lseg" in prov or "lipper" in prov:
        prov_norm = "lseg"
    elif "ici" in prov:
        prov_norm = "ici"
    elif "bei" in prov or "idx" in prov:
        prov_norm = "bei"
    else:
        prov_norm = prov.strip()
    cleaned = "".join(ch if ch.isalnum() else " " for ch in str(entry.get("asset_class", "")).lower())
    stop = {"funds", "fund", "sector", "global", "flow", "show", "data", "weekly", "pekan"}
    tokens = sorted({w for w in cleaned.split() if w and w not in stop})
    asset_norm = "-".join(tokens) if tokens else cleaned.strip()
    return f"{prov_norm}|{asset_norm}"


def add_fund_flow_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    record = {
        **entry,
        "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    target_key = _fund_flow_dedup_key(record)
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            rows = _MEM_STORE.setdefault("fund_flows", [])
            rows = [r for r in rows if _fund_flow_dedup_key(r) != target_key]
            rows.append(record)
            _MEM_STORE["fund_flows"] = rows[-30:]
            _persist_json_store()
            return record

    db = SessionLocal()
    try:
        existing_rows = db.query(FundFlowRecord).all()
        for existing in existing_rows:
            try:
                if _fund_flow_dedup_key(json.loads(existing.payload_json)) == target_key:
                    existing.payload_json = json.dumps(record)
                    db.commit()
                    return record
            except Exception:
                continue
        rec = FundFlowRecord(payload_json=json.dumps(record))
        db.add(rec)
        db.commit()
        return record
    finally:
        db.close()


def list_fund_flow_entries(limit: int = 30) -> List[Dict[str, Any]]:
    if _USE_JSON_FALLBACK:
        with _STORE_LOCK:
            return list(_MEM_STORE.get("fund_flows", []))[-limit:]

    db = SessionLocal()
    try:
        rows = db.query(FundFlowRecord).order_by(FundFlowRecord.id.asc()).limit(limit).all()
        return [json.loads(r.payload_json) for r in rows]
    finally:
        db.close()
