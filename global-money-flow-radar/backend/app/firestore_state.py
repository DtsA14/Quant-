from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings

try:
    import requests
except ImportError:
    requests = None

logger = logging.getLogger("radar.firestore_state")

_LOCK = threading.Lock()
_LOCAL_PATH = Path(os.getenv("AUTO_STATE_PATH", "/tmp/radar_auto_state.json"))
_TOKEN_CACHE: Tuple[str, float] = ("", 0.0)
_STATE_CACHE: Optional[Dict[str, Any]] = None


def _default_state() -> Dict[str, Any]:
    return {
        "storage_backend": "local",
        "last_run": None,
        "latest_brief": None,
        "quarantine_queue": [],
        "auto_applied_log": [],
        "rejected_log": [],
        "updated_at_utc": None,
    }


def _get_gcp_metadata_token() -> Optional[str]:
    """Mengambil access token service account Cloud Run dari GCP Metadata Server (nol secret manual)."""
    global _TOKEN_CACHE
    if requests is None or not settings.firebase_project_id:
        return None
    now = time.time()
    if _TOKEN_CACHE[0] and now < _TOKEN_CACHE[1]:
        return _TOKEN_CACHE[0]
    try:
        resp = requests.get(
            "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token",
            headers={"Metadata-Flavor": "Google"},
            timeout=2.0,
        )
        if not resp.ok:
            return None
        data = resp.json()
        tok = data.get("access_token")
        exp = int(data.get("expires_in", 300))
        if tok:
            _TOKEN_CACHE = (tok, now + max(30, exp - 60))
            return tok
    except Exception:
        return None
    return None


def _firestore_doc_url() -> str:
    proj = settings.firebase_project_id
    db = settings.firestore_database_id
    return f"https://firestore.googleapis.com/v1/projects/{proj}/databases/{db}/documents/system_auto_state/latest"


def _read_firestore_state() -> Optional[Dict[str, Any]]:
    tok = _get_gcp_metadata_token()
    if not tok or requests is None:
        return None
    try:
        resp = requests.get(
            _firestore_doc_url(),
            headers={"Authorization": f"Bearer {tok}"},
            timeout=6,
        )
        if resp.status_code == 404:
            st = _default_state()
            st["storage_backend"] = f"Firestore ({settings.firestore_database_id})"
            return st
        if not resp.ok:
            logger.warning("Firestore read status %s: %s", resp.status_code, resp.text[:200])
            return None
        fields = resp.json().get("fields") or {}
        raw = (fields.get("payload_json") or {}).get("stringValue")
        if not raw:
            return None
        parsed = json.loads(raw)
        parsed["storage_backend"] = f"Firestore ({settings.firestore_database_id})"
        return parsed
    except Exception as exc:
        logger.warning("Firestore read error: %s", exc)
        return None


def _write_firestore_state(state: Dict[str, Any]) -> bool:
    tok = _get_gcp_metadata_token()
    if not tok or requests is None:
        return False
    try:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        body = {
            "fields": {
                "payload_json": {"stringValue": json.dumps(state, ensure_ascii=False)},
                "updated_at_utc": {"stringValue": now_iso},
            }
        }
        resp = requests.patch(
            _firestore_doc_url(),
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            json=body,
            timeout=8,
        )
        if not resp.ok:
            logger.warning("Firestore write status %s: %s", resp.status_code, resp.text[:200])
            return False
        return True
    except Exception as exc:
        logger.warning("Firestore write error: %s", exc)
        return False


def _save_local(state: Dict[str, Any]) -> None:
    try:
        _LOCAL_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOCAL_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _sanitize_state_queues(state: Dict[str, Any]) -> Dict[str, Any]:
    """Pastikan antrean selalu bersih dari duplikat per-ticker/fund-flow dan tidak bentrok dengan item yang sudah PASS."""
    dedup_pass = _dedup_records(list(state.get("auto_applied_log") or []), limit=30)
    passed_keys = {_record_dedup_key(r) for r in dedup_pass}
    raw_q = [r for r in (state.get("quarantine_queue") or []) if _record_dedup_key(r) not in passed_keys]
    state["auto_applied_log"] = dedup_pass
    state["quarantine_queue"] = _dedup_records(raw_q, limit=40)
    state["rejected_log"] = _dedup_records(list(state.get("rejected_log") or []), limit=30)
    return state


def load_auto_state(force_remote: bool = False) -> Dict[str, Any]:
    global _STATE_CACHE
    with _LOCK:
        if _STATE_CACHE is not None and not force_remote:
            return _STATE_CACHE
        remote = _read_firestore_state()
        if remote is not None:
            _STATE_CACHE = _sanitize_state_queues(remote)
            _save_local(_STATE_CACHE)
            return _STATE_CACHE
        if _LOCAL_PATH.exists():
            try:
                _STATE_CACHE = _sanitize_state_queues(json.loads(_LOCAL_PATH.read_text(encoding="utf-8")))
                return _STATE_CACHE
            except Exception:
                pass
        _STATE_CACHE = _default_state()
        return _STATE_CACHE


def persist_auto_state(state: Dict[str, Any]) -> Dict[str, Any]:
    global _STATE_CACHE
    with _LOCK:
        state["updated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ok = _write_firestore_state(state)
        state["storage_backend"] = (
            f"Firestore ({settings.firestore_database_id})" if ok else "Local JSON Fallback"
        )
        _STATE_CACHE = state
        _save_local(state)
        return state


def _canonical_token(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in (text or "").lower())
    stop = {"funds", "fund", "sector", "global", "flow", "show", "data", "weekly", "pekan"}
    tokens = [w for w in cleaned.split() if w and w not in stop]
    return "-".join(sorted(set(tokens))) if tokens else cleaned.strip()


def _record_dedup_key(rec: Dict[str, Any]) -> str:
    kind = str(rec.get("kind", "")).lower()
    d = rec.get("data") or {}
    if kind == "flow_override":
        # 1 ticker = 1 entri terbaru saja (mencegah duplikat XLE NEUTRAL vs XLE NEGATIVE)
        return f"ov|{str(d.get('ticker', '')).upper().strip()}"
    prov = str(d.get("provider", "")).lower()
    prov_norm = "bofa" if ("bofa" in prov or "epfr" in prov) else ("lseg" if ("lseg" in prov or "lipper" in prov) else ("ici" if "ici" in prov else prov.strip()))
    asset_norm = _canonical_token(str(d.get("asset_class", "")))
    net_val = round(float(d.get("net_flow_usd_b", 0.0)), 1)
    return f"ff|{prov_norm}|{asset_norm}|{net_val}"


def _dedup_records(records: List[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for rec in records:
        key = _record_dedup_key(rec)
        if key not in seen:
            seen.add(key)
            out.append(rec)
        if len(out) >= limit:
            break
    return out


def record_auto_pipeline_run(run_result: Dict[str, Any]) -> Dict[str, Any]:
    """Menggabungkan hasil auto-pipeline terbaru ke state persisten (Firestore + local fallback) dengan anti-duplikat lintas antrean."""
    state = load_auto_state(force_remote=True)
    state["last_run"] = {
        "run_id": run_result["run_id"],
        "ran_at_utc": run_result["ran_at_utc"],
        "mode": run_result["mode"],
        "provider": run_result["provider"],
        "model": run_result["model"],
        "base_currency": run_result["base_currency"],
        "stats": run_result["stats"],
        "task_summaries": run_result["task_summaries"],
    }
    state["latest_brief"] = run_result["latest_brief"]

    existing_pass: List[Dict[str, Any]] = list(state.get("auto_applied_log") or [])
    dedup_pass = _dedup_records(list(run_result.get("auto_applied") or []) + existing_pass, limit=30)
    state["auto_applied_log"] = dedup_pass
    passed_keys = {_record_dedup_key(r) for r in dedup_pass}

    # Bersihkan item di Quarantine yang ternyata sudah PASS di auto_applied_log!
    existing_q: List[Dict[str, Any]] = list(state.get("quarantine_queue") or [])
    new_q: List[Dict[str, Any]] = list(run_result.get("quarantine_items") or [])
    filtered_q = [r for r in (new_q + existing_q) if _record_dedup_key(r) not in passed_keys]
    state["quarantine_queue"] = _dedup_records(filtered_q, limit=40)

    existing_rej: List[Dict[str, Any]] = list(state.get("rejected_log") or [])
    state["rejected_log"] = _dedup_records(list(run_result.get("rejected_items") or []) + existing_rej, limit=30)

    return persist_auto_state(state)


def clear_quarantine_queue() -> Tuple[int, Dict[str, Any]]:
    """Menolak (dismiss) seluruh item pending di quarantine_queue sekaligus dalam 1 klik."""
    state = load_auto_state(force_remote=True)
    queue: List[Dict[str, Any]] = list(state.get("quarantine_queue") or [])
    if not queue:
        return 0, state
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for it in queue:
        it["resolved_at_utc"] = now_iso
        it["resolved_action"] = "dismiss_all"
    state["quarantine_queue"] = []
    state["rejected_log"] = _dedup_records(queue + list(state.get("rejected_log") or []), limit=30)
    saved = persist_auto_state(state)
    return len(queue), saved


def resolve_quarantine_entry(item_id: str, action: str) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
    """Memindahkan item dari quarantine_queue (approve -> auto_applied_log, dismiss -> rejected_log)."""
    state = load_auto_state(force_remote=True)
    queue: List[Dict[str, Any]] = list(state.get("quarantine_queue") or [])
    found: Optional[Dict[str, Any]] = None
    remaining: List[Dict[str, Any]] = []
    for it in queue:
        if it.get("id") == item_id and found is None:
            found = it
        else:
            remaining.append(it)
    if found is None:
        return None, state

    found["resolved_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    found["resolved_action"] = action
    state["quarantine_queue"] = remaining
    if action == "approve":
        state["auto_applied_log"] = ([found] + list(state.get("auto_applied_log") or []))[:30]
    else:
        state["rejected_log"] = ([found] + list(state.get("rejected_log") or []))[:30]

    saved = persist_auto_state(state)
    return found, saved


def apply_layer_c_quarantine_results(
    promoted: List[Dict[str, Any]],
    remaining: List[Dict[str, Any]],
    rejected: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Menyimpan hasil Lapisan C Cross-Check atas antrean Quarantine ke Firestore."""
    state = load_auto_state(force_remote=True)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for it in promoted:
        it["resolved_at_utc"] = now_iso
        it["resolved_action"] = "layer_c_promote_pass"
    for it in rejected:
        it["resolved_at_utc"] = now_iso
        it["resolved_action"] = "layer_c_auto_reject"

    dedup_pass = _dedup_records(promoted + list(state.get("auto_applied_log") or []), limit=40)
    passed_keys = {_record_dedup_key(r) for r in dedup_pass}
    filtered_rem = [r for r in remaining if _record_dedup_key(r) not in passed_keys]

    state["auto_applied_log"] = dedup_pass
    state["quarantine_queue"] = _dedup_records(filtered_rem, limit=40)
    state["rejected_log"] = _dedup_records(rejected + list(state.get("rejected_log") or []), limit=40)
    return persist_auto_state(state)


def approve_recommended_quarantine(
    integrity_check_fn,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """
    1-klik Approve semua item Quarantine yang Critic-nya PASS dan bebas error integritas.
    Sekaligus membuang item dengan error integritas/double-doubt? Tidak — sisanya tetap di queue atau diproses aman.
    """
    state = load_auto_state(force_remote=True)
    queue: List[Dict[str, Any]] = list(state.get("quarantine_queue") or [])
    if not queue:
        return [], [], state

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    approved: List[Dict[str, Any]] = []
    remaining: List[Dict[str, Any]] = []
    for it in queue:
        val = it.get("validation") or {}
        crit_dec = str(val.get("critic_decision", "")).upper()
        if crit_dec == "PASS" and integrity_check_fn(it) is None:
            it["resolved_at_utc"] = now_iso
            it["resolved_action"] = "approve_recommended"
            val["final_decision"] = "PASS"
            approved.append(it)
        else:
            remaining.append(it)

    if not approved:
        return [], remaining, state

    dedup_pass = _dedup_records(approved + list(state.get("auto_applied_log") or []), limit=40)
    passed_keys = {_record_dedup_key(r) for r in dedup_pass}
    state["auto_applied_log"] = dedup_pass
    state["quarantine_queue"] = _dedup_records(
        [r for r in remaining if _record_dedup_key(r) not in passed_keys],
        limit=40,
    )
    saved = persist_auto_state(state)
    return approved, state["quarantine_queue"], saved
