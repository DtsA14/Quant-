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
        "custom_universe": [],
        "suggested_bei_tickers": [],
        "dismissed_bei_tickers": [],
        "indonesia_macro": {},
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
    raw_q = _without_passed(list(state.get("quarantine_queue") or []), dedup_pass)
    state["auto_applied_log"] = dedup_pass
    state["quarantine_queue"] = _dedup_records(raw_q, limit=40)
    state["rejected_log"] = _dedup_records(list(state.get("rejected_log") or []), limit=30)

    # Custom BEI universe & AI suggestions backward-compat sanitization
    custom_u = list(state.get("custom_universe") or [])
    seen_cu = set()
    clean_cu = []
    for c in custom_u:
        tk = str(c.get("ticker", "")).upper().strip()
        if tk and tk not in seen_cu:
            seen_cu.add(tk)
            clean_cu.append(c)
    state["custom_universe"] = clean_cu[:12]

    dismissed = sorted({str(t).upper().strip() for t in (state.get("dismissed_bei_tickers") or []) if t})
    state["dismissed_bei_tickers"] = dismissed
    dismissed_set = set(dismissed)

    clean_sugg = []
    seen_sg = set()
    for sg in list(state.get("suggested_bei_tickers") or []):
        tk = str(sg.get("ticker", "")).upper().strip()
        if tk and tk not in seen_cu and tk not in dismissed_set and tk not in seen_sg:
            seen_sg.add(tk)
            clean_sugg.append(sg)
    state["suggested_bei_tickers"] = clean_sugg[:10]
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


def _without_passed(queue: List[Dict[str, Any]], passed: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Buang item karantina yang sudah tercakup data PASS. Kunci override hanya ticker, jadi bukti yang lebih baru dari
    entri PASS-nya harus tetap ditinjau (NEW-06), kecuali isinya cuma mengulang sumber & status yang sama.
    """
    by_key: Dict[str, Dict[str, Any]] = {}
    for rec in passed:
        by_key.setdefault(_record_dedup_key(rec), rec)
    out = []
    for rec in queue:
        old = by_key.get(_record_dedup_key(rec))
        if old is not None:
            if str(rec.get("kind", "")).lower() != "flow_override":
                continue
            if str(rec.get("created_at_utc") or "") <= str(old.get("created_at_utc") or ""):
                continue
            new_d, old_d = rec.get("data") or {}, old.get("data") or {}
            if new_d.get("source_url") and all(new_d.get(k) == old_d.get(k) for k in ("source_url", "flow_20d_status")):
                continue
        out.append(rec)
    return out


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

    # Bersihkan item di Quarantine yang ternyata sudah PASS di auto_applied_log!
    existing_q: List[Dict[str, Any]] = list(state.get("quarantine_queue") or [])
    new_q: List[Dict[str, Any]] = list(run_result.get("quarantine_items") or [])
    filtered_q = _without_passed(new_q + existing_q, dedup_pass)
    state["quarantine_queue"] = _dedup_records(filtered_q, limit=40)

    existing_rej: List[Dict[str, Any]] = list(state.get("rejected_log") or [])
    state["rejected_log"] = _dedup_records(list(run_result.get("rejected_items") or []) + existing_rej, limit=30)

    # Gabungkan Saran Ticker BEI Baru (hindari duplikat, custom aktif, & dismissed)
    new_sugg = list(run_result.get("suggested_bei_tickers") or [])
    if new_sugg:
        existing_sugg = list(state.get("suggested_bei_tickers") or [])
        active_custom_set = {str(c.get("ticker", "")).upper() for c in (state.get("custom_universe") or [])}
        dismissed_set = {str(t).upper() for t in (state.get("dismissed_bei_tickers") or [])}
        merged_sugg = []
        seen_sg = set()
        for sg in new_sugg + existing_sugg:
            tk = str(sg.get("ticker", "")).upper().strip()
            if tk and tk not in active_custom_set and tk not in dismissed_set and tk not in seen_sg:
                seen_sg.add(tk)
                merged_sugg.append(sg)
            if len(merged_sugg) >= 10:
                break
        state["suggested_bei_tickers"] = merged_sugg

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
    filtered_rem = _without_passed(remaining, dedup_pass)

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
    state["auto_applied_log"] = dedup_pass
    state["quarantine_queue"] = _dedup_records(
        _without_passed(remaining, dedup_pass),
        limit=40,
    )
    saved = persist_auto_state(state)
    return approved, state["quarantine_queue"], saved


def get_custom_universe() -> List[Dict[str, Any]]:
    """Mengembalikan daftar ticker custom lintas kategori yang aktif (maks 12)."""
    state = load_auto_state(force_remote=False)
    return list(state.get("custom_universe") or [])


def get_dismissed_bei_tickers() -> List[str]:
    state = load_auto_state(force_remote=False)
    return list(state.get("dismissed_bei_tickers") or [])


def add_custom_bei_ticker(
    entry: Dict[str, Any],
    max_custom: int = 12,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Menambahkan aset tervalidasi (BEI, Global, Komoditas, atau Kripto) ke custom_universe persisten (Firestore)."""
    state = load_auto_state(force_remote=True)
    custom_u: List[Dict[str, Any]] = list(state.get("custom_universe") or [])
    ticker = str(entry.get("ticker", "")).upper().strip()

    if any(str(c.get("ticker", "")).upper() == ticker for c in custom_u):
        raise ValueError(f"{ticker} sudah ada di watchlist custom Radar.")
    if len(custom_u) >= max_custom:
        raise ValueError(f"Batas maksimal {max_custom} aset custom tercapai — hapus salah satu terlebih dahulu.")

    category = str(entry.get("category") or ("INDONESIA" if ticker.endswith(".JK") else ("CRYPTO" if ticker.endswith("-USD") else "GLOBAL"))).upper()
    if category == "INDONESIA":
        currency, bucket, benchmark, asset_class, pol_risk = "IDR", "EARLY_CAPITAL_ROTATION", "^JKSE", "IDX_EQUITY", 35
    elif category == "CRYPTO":
        currency, bucket, benchmark, asset_class, pol_risk = "USD", "SPECULATIVE_ASYMMETRIC", "BTC-USD", "CRYPTO", 55
    elif category == "COMMODITIES":
        currency, bucket, benchmark, asset_class, pol_risk = "USD", "EARLY_CAPITAL_ROTATION", "DBC", "COMMODITY_CUSTOM", 28
    else:
        currency, bucket, benchmark, asset_class, pol_risk = "USD", "EARLY_CAPITAL_ROTATION", "SPY", "GLOBAL_EQUITY", 25

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {
        "ticker": ticker,
        "name": str(entry.get("name") or (f"Emiten BEI {ticker.replace('.JK', '')}" if category == "INDONESIA" else ticker))[:80],
        "category": category,
        "bucket": bucket,
        "currency": currency,
        "benchmark": benchmark,
        "asset_class": asset_class,
        "policy_risk_base": pol_risk,
        "is_custom": True,
        "reason": str(entry.get("reason") or "Ditambahkan ke Radar oleh pengguna")[:220],
        "source_url": entry.get("source_url"),
        "added_at_utc": now_iso,
    }
    custom_u.append(meta)
    state["custom_universe"] = custom_u
    state["suggested_bei_tickers"] = [
        sg for sg in (state.get("suggested_bei_tickers") or []) if str(sg.get("ticker", "")).upper() != ticker
    ]
    state["dismissed_bei_tickers"] = [
        t for t in (state.get("dismissed_bei_tickers") or []) if str(t).upper() != ticker
    ]
    saved = persist_auto_state(state)
    return meta, saved


def remove_custom_bei_ticker(ticker: str) -> Tuple[bool, Dict[str, Any]]:
    """Menghapus aset custom dari Radar (31 universe inti tetap utuh)."""
    state = load_auto_state(force_remote=True)
    tk = str(ticker or "").upper().strip()
    custom_u: List[Dict[str, Any]] = list(state.get("custom_universe") or [])
    new_u = [c for c in custom_u if str(c.get("ticker", "")).upper() not in (tk, f"{tk}.JK")]
    if len(new_u) == len(custom_u):
        return False, state
    state["custom_universe"] = new_u
    saved = persist_auto_state(state)
    return True, saved


def dismiss_suggested_bei_ticker(ticker: str) -> Tuple[bool, Dict[str, Any]]:
    """Menolak saran aset baru agar tidak muncul lagi di antrean saran."""
    state = load_auto_state(force_remote=True)
    tk = str(ticker or "").upper().strip()
    sugg: List[Dict[str, Any]] = list(state.get("suggested_bei_tickers") or [])
    new_sugg = [sg for sg in sugg if str(sg.get("ticker", "")).upper() not in (tk, f"{tk}.JK")]
    dismissed = sorted(set(list(state.get("dismissed_bei_tickers") or []) + [tk]))
    state["suggested_bei_tickers"] = new_sugg
    state["dismissed_bei_tickers"] = dismissed
    saved = persist_auto_state(state)
    return len(new_sugg) < len(sugg), saved


# ==============================================================================
# PRIVATE WEB PUSH SUBSCRIPTIONS STORE (Terpisah dari public auto-status!)
# ==============================================================================

_LOCAL_PUSH_PATH = Path(os.getenv("PUSH_SUBS_PATH", "/tmp/radar_push_subs.json"))
_PUSH_LOCK = threading.Lock()


def _firestore_push_doc_url() -> str:
    proj = settings.firebase_project_id
    db = settings.firestore_database_id
    return f"https://firestore.googleapis.com/v1/projects/{proj}/databases/{db}/documents/system_auto_state/push_subscriptions"


def _read_push_subs_unlocked() -> List[Dict[str, Any]]:
    tok = _get_gcp_metadata_token()
    if tok and requests is not None:
        try:
            resp = requests.get(_firestore_push_doc_url(), headers={"Authorization": f"Bearer {tok}"}, timeout=6)
            if resp.status_code == 404:
                return []
            if resp.ok:
                raw = ((resp.json().get("fields") or {}).get("subscriptions_json") or {}).get("stringValue")
                if raw:
                    parsed = json.loads(raw)
                    if isinstance(parsed, list):
                        return parsed
        except Exception as exc:
            logger.warning("Firestore push subs read error: %s", exc)
    if _LOCAL_PUSH_PATH.exists():
        try:
            parsed = json.loads(_LOCAL_PUSH_PATH.read_text(encoding="utf-8"))
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return []


def _write_push_subs_unlocked(subs: List[Dict[str, Any]]) -> None:
    subs = subs[:25]
    try:
        _LOCAL_PUSH_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LOCAL_PUSH_PATH.write_text(json.dumps(subs, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    tok = _get_gcp_metadata_token()
    if tok and requests is not None:
        try:
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            body = {
                "fields": {
                    "subscriptions_json": {"stringValue": json.dumps(subs, ensure_ascii=False)},
                    "updated_at_utc": {"stringValue": now_iso},
                }
            }
            requests.patch(
                _firestore_push_doc_url(),
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json=body,
                timeout=8,
            )
        except Exception as exc:
            logger.warning("Firestore push subs write error: %s", exc)


def get_push_subscriptions() -> List[Dict[str, Any]]:
    with _PUSH_LOCK:
        return _read_push_subs_unlocked()


def upsert_push_subscription(subscription: Dict[str, Any], user_email: Optional[str] = None) -> int:
    ep = str(subscription.get("endpoint") or "").strip()
    keys = subscription.get("keys") or {}
    if not ep or not keys.get("p256dh") or not keys.get("auth"):
        raise ValueError("Data langganan Web Push tidak lengkap.")
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _PUSH_LOCK:
        subs = [s for s in _read_push_subs_unlocked() if str(s.get("endpoint") or "").strip() != ep]
        subs.insert(
            0,
            {
                "endpoint": ep,
                "keys": {"p256dh": str(keys["p256dh"]), "auth": str(keys["auth"])},
                "user_email": user_email or "",
                "user_agent": str(subscription.get("user_agent") or "")[:180],
                "subscribed_at_utc": now_iso,
            },
        )
        _write_push_subs_unlocked(subs[:25])
        return len(subs[:25])


def remove_push_subscription(endpoint: str) -> int:
    ep = str(endpoint or "").strip()
    with _PUSH_LOCK:
        subs = [s for s in _read_push_subs_unlocked() if str(s.get("endpoint") or "").strip() != ep]
        _write_push_subs_unlocked(subs)
        return len(subs)


def prune_push_subscriptions(expired_endpoints: List[str]) -> int:
    if not expired_endpoints:
        return 0
    exp_set = {str(e).strip() for e in expired_endpoints if e}
    with _PUSH_LOCK:
        subs = _read_push_subs_unlocked()
        kept = [s for s in subs if str(s.get("endpoint") or "").strip() not in exp_set]
        if len(kept) != len(subs):
            _write_push_subs_unlocked(kept)
        return len(subs) - len(kept)


def get_indonesia_macro_override() -> Dict[str, Any]:
    """Mengambil override tervalidasi untuk agregat Makro Indonesia (BEI Net Foreign 1D/YTD, BI-Rate, SBN 10Y, Cadeva)."""
    st = load_auto_state(force_remote=False)
    raw = st.get("indonesia_macro")
    return dict(raw) if isinstance(raw, dict) else {}


def update_indonesia_macro_override(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Menggabungkan update Makro Indonesia tervalidasi ke Firestore tanpa menimpa field bulanan yang sedang null."""
    if not isinstance(patch, dict) or not patch:
        return get_indonesia_macro_override()
    state = load_auto_state(force_remote=True)
    cur = dict(state.get("indonesia_macro") or {}) if isinstance(state.get("indonesia_macro"), dict) else {}
    for k in (
        "net_foreign_1d_idr_b",
        "net_foreign_ytd_idr_t",
        "bi_rate_pct",
        "sbn_10y_yield_pct",
        "fx_reserves_usd_b",
        "as_of_date",
        "source_url",
        "evidence_quote",
        "source_tier",
        "net_foreign_1d_market",
        "net_foreign_1d_as_of",
        "net_foreign_ytd_market",
        "net_foreign_ytd_as_of",
        "net_foreign_ytd_quote",
    ):
        val = patch.get(k)
        if val is not None and val != "":
            cur[k] = val
    cur["updated_at_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state["indonesia_macro"] = cur
    persist_auto_state(state)
    return cur

