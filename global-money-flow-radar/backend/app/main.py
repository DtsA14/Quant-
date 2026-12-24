from __future__ import annotations

import asyncio
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.ai_assistant import fetch_public_news_feed, run_ai_executive_brief, run_ai_extract
from app.ai_validator import (
    VALID_UNIVERSE_SET,
    _has_hard_integrity_error,
    normalize_asset_ticker,
    run_layer_c_crosscheck,
    run_validated_auto_pipeline,
    validate_asset_ticker_candidate,
    validate_flow_override_deterministic,
    validate_fund_flow_deterministic,
)
from app.auth import verify_mutation_auth, verify_pipeline_auth
from app.cache import cache
from app.config import settings
from app.database import (
    add_fund_flow_entry,
    get_all_flow_overrides,
    get_db_backend_name,
    get_latest_snapshot_from_db,
    init_db,
    list_fund_flow_entries,
    list_snapshot_history,
    upsert_flow_override,
)
from app.firestore_state import (
    add_custom_bei_ticker,
    apply_layer_c_quarantine_results,
    approve_recommended_quarantine,
    clear_quarantine_queue,
    dismiss_suggested_bei_ticker,
    get_custom_universe,
    get_dismissed_bei_tickers,
    get_indonesia_macro_override,
    get_push_subscriptions,
    load_auto_state,
    prune_push_subscriptions,
    record_auto_pipeline_run,
    remove_custom_bei_ticker,
    remove_push_subscription,
    resolve_quarantine_entry,
    update_indonesia_macro_override,
    upsert_push_subscription,
)
from app.push_service import (
    build_daily_push_payload,
    is_push_configured,
    send_web_push_broadcast,
)
from app.radar_engine import build_default_flow_reconciliation, calculate_sbn_bond_math
from app.scheduler import refresh_and_cache, scheduler, start_scheduler, stop_scheduler
from app.schemas import (
    AIAutoPipelineRequest,
    AIBriefRequest,
    AIExtractRequest,
    BondMathRequest,
    CustomBeiTickerRequest,
    FlowOverrideRequest,
    FundFlowEntryRequest,
    HealthResponse,
    PushSubscriptionRequest,
    PushUnsubscribeRequest,
    QuarantineCrossCheckRequest,
    QuarantineResolveRequest,
)
from app.ws_live import live_crypto


# NEW-05: tertutup selama data tersimpan dimuat saat server baru menyala, supaya skor tidak sempat dihitung tanpa override
_hydrated = threading.Event()
_hydrated.set()
_HYDRATION_WAIT_SECONDS = 20.0


def _require_hydrated() -> None:
    if not _hydrated.wait(_HYDRATION_WAIT_SECONDS):
        raise HTTPException(status_code=503, detail="Server baru menyala, data tersimpan masih dimuat. Coba lagi sebentar.")


def _hydrate_auto_applied_on_startup() -> None:
    """Pulihkan entri auto-applied (PASS) dari Firestore ke store lokal saat cold-start Cloud Run."""
    try:
        state = load_auto_state(force_remote=True)
        for rec in reversed(state.get("auto_applied_log") or []):
            data = rec.get("data") or {}
            if rec.get("kind") == "flow_override" and data.get("ticker"):
                upsert_flow_override(
                    ticker=str(data["ticker"]).upper(),
                    flow_score=float(data.get("flow_score", 50.0)),
                    flow_20d_status=str(data.get("flow_20d_status", "NEUTRAL")),
                    fundamental_score=data.get("fundamental_score"),
                    note=f"[Auto-Validated] {data.get('note', '')}",
                    source_url=data.get("source_url"),
                    observed_at=str(rec.get("created_at_utc") or ""),
                    only_if_newer=True,
                )
            elif rec.get("kind") == "fund_flow" and data.get("provider"):
                add_fund_flow_entry(data)
    except Exception:
        pass
    finally:
        _hydrated.set()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    _hydrated.clear()

    def _startup_warmup() -> None:
        _hydrate_auto_applied_on_startup()
        refresh_and_cache(settings.default_base_currency)

    # Warm-up snapshot di background agar startup TCP probe Cloud Run langsung lolos (<1 detik)
    warmup_task = asyncio.create_task(asyncio.to_thread(_startup_warmup))
    start_scheduler()
    await live_crypto.start()
    yield
    if not warmup_task.done():
        warmup_task.cancel()
    await live_crypto.stop()
    stop_scheduler()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Backend FastAPI deterministik (PRD v1.1) untuk Global Money Flow & Capital Rotation Radar.",
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
allow_all = not origins or origins == ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if allow_all else origins,
    allow_credentials=not allow_all,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _inject_live_crypto(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    if not live_crypto.latest_ticks:
        return snapshot
    for inst in snapshot.get("instruments", []):
        tick = live_crypto.latest_ticks.get(inst["ticker"])
        if tick:
            inst["live_tick"] = tick
    return snapshot


@app.get("/api/v1/health", response_model=HealthResponse, tags=["System"])
def health_check() -> HealthResponse:
    cached = cache.get_json(f"radar:snapshot:{settings.default_base_currency}")
    last_ts = cached.get("meta", {}).get("generated_at_utc") if cached else None
    return HealthResponse(
        status="ok",
        version=settings.app_version,
        mode="DEMO" if settings.demo_mode else "LIVE",
        database_backend=get_db_backend_name(),
        cache_backend=cache.backend_name,
        scheduler_running=scheduler.running,
        binance_ws_connected=live_crypto.binance_connected,
        live_crypto_symbols=list(live_crypto.latest_ticks.keys()),
        last_snapshot_utc=last_ts,
    )


@app.get("/api/v1/snapshot", tags=["Radar"], dependencies=[Depends(_require_hydrated)])
def get_snapshot(
    base_currency: Literal["IDR", "USD"] = Query(default="IDR"),
    force_refresh: bool = Query(default=False),
) -> Dict[str, Any]:
    cache_key = f"radar:snapshot:{base_currency}"
    if not force_refresh:
        cached = cache.get_json(cache_key)
        if cached:
            return _inject_live_crypto(cached)
        db_snap = get_latest_snapshot_from_db(base_currency)
        if db_snap:
            cache.set_json(cache_key, db_snap)
            return _inject_live_crypto(db_snap)

    snap = refresh_and_cache(base_currency=base_currency)
    return _inject_live_crypto(snap)


@app.get("/api/v1/instruments/{ticker}", tags=["Radar"], dependencies=[Depends(_require_hydrated)])
def get_instrument_detail(
    ticker: str,
    base_currency: Literal["IDR", "USD"] = Query(default="IDR"),
) -> Dict[str, Any]:
    snap = get_snapshot(base_currency=base_currency, force_refresh=False)
    target = ticker.upper()
    for inst in snap.get("instruments", []):
        if inst["ticker"].upper() == target:
            return inst
    raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' tidak ditemukan di universe.")


@app.post("/api/v1/bond-math", tags=["Fixed Income"])
def compute_sbn_bond_math(req: BondMathRequest) -> Dict[str, Any]:
    settle = req.settlement_date or date.today().strftime("%Y-%m-%d")
    try:
        return calculate_sbn_bond_math(
            series_code=req.series_code.upper(),
            clean_price_pct=req.clean_price_pct,
            coupon_rate_pct=req.coupon_rate_pct,
            maturity_date_str=req.maturity_date,
            settlement_date_str=settle,
            tax_rate=req.tax_rate,
            target_yield_bps=req.target_yield_bps,
            stop_yield_bps=req.stop_yield_bps,
            horizon_months=req.horizon_months,
            accrued_interest_pct=req.accrued_interest_pct,
            foreign_holding_idr_t=req.foreign_holding_idr_t,
            foreign_mom_change_idr_t=req.foreign_mom_change_idr_t,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/v1/flows/override", tags=["Flows"], dependencies=[Depends(_require_hydrated)])
def list_flow_overrides() -> Dict[str, Dict[str, Any]]:
    return get_all_flow_overrides()


@app.post("/api/v1/flows/override", tags=["Flows"])
def save_flow_override(
    req: FlowOverrideRequest,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    saved = upsert_flow_override(
        ticker=req.ticker.upper(),
        flow_score=req.flow_score,
        flow_20d_status=req.flow_20d_status,
        fundamental_score=req.fundamental_score,
        note=req.note,
        source_url=req.source_url,
        observed_at=req.observed_at_utc,
        only_if_newer=req.observed_at_utc is not None,
    )
    if saved is None:
        return {
            "status": "skipped",
            "override": None,
            "note": "Override tersimpan sama baru atau lebih baru; data sinkronisasi diabaikan.",
        }
    cache.invalidate_prefix("radar:snapshot:")
    return {
        "status": "saved",
        "override": saved,
        "note": "Cache snapshot dibersihkan; skor & Gatekeeper Verdict akan dihitung ulang.",
    }


@app.get("/api/v1/fund-flows", tags=["Flows"], dependencies=[Depends(_require_hydrated)])
def get_fund_flows() -> List[Dict[str, Any]]:
    stored = list_fund_flow_entries()
    return stored if stored else build_default_flow_reconciliation()


@app.post("/api/v1/fund-flows", tags=["Flows"])
def create_fund_flow(
    req: FundFlowEntryRequest,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    saved = add_fund_flow_entry(req.model_dump())
    cache.invalidate_prefix("radar:snapshot:")
    return {"status": "saved", "entry": saved}


@app.post("/api/v1/refresh", tags=["System"])
def trigger_refresh(
    base_currency: Literal["IDR", "USD"] = Query(default="IDR"),
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    _require_hydrated()
    snap = refresh_and_cache(base_currency=base_currency)
    return {
        "status": "refreshed",
        "base_currency": base_currency,
        "generated_at_utc": snap["meta"]["generated_at_utc"],
        "total_instruments": len(snap["instruments"]),
    }


@app.get("/api/v1/history", tags=["System"])
def get_history(limit: int = Query(default=15, ge=1, le=100)) -> List[Dict[str, Any]]:
    return list_snapshot_history(limit=limit)


@app.get("/api/v1/news/feed", tags=["AI & News"])
def get_news_feed(
    topic: Literal["all", "global", "indonesia", "commodities", "crypto"] = Query(default="all"),
    q: Optional[str] = Query(default=None, max_length=200),
) -> Dict[str, Any]:
    cache_key = f"radar:news:{topic}:{(q or '').strip().lower()[:60]}"
    cached = cache.get_json(cache_key)
    if cached:
        return cached
    items = fetch_public_news_feed(topic=topic, query=q)
    payload = {"topic": topic, "query": q, "count": len(items), "items": items}
    cache.set_json(cache_key, payload, ttl=600)
    return payload


@app.post("/api/v1/ai/extract", tags=["AI & News"])
def ai_extract_news(
    req: AIExtractRequest,
    x_ai_api_key: Optional[str] = Header(default=None, alias="X-AI-Api-Key"),
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    if not x_ai_api_key:
        raise HTTPException(
            status_code=400,
            detail="Header X-AI-Api-Key wajib diisi (BYOK — kunci hanya dipakai per-request dan tidak disimpan di server).",
        )
    try:
        custom_tickers = [str(c.get("ticker", "")).upper() for c in get_custom_universe() if c.get("ticker")]
        dismissed_set = set(get_dismissed_bei_tickers())
        existing_set = set(VALID_UNIVERSE_SET) | set(custom_tickers)
        res = run_ai_extract(
            provider=req.provider,
            api_key=x_ai_api_key,
            model=req.model,
            target_type=req.target_type,
            text=req.text,
            query=req.query,
            urls=req.urls,
            enable_web_search=req.enable_web_search,
            extra_universe_tickers=custom_tickers,
        )
        cits = res.get("citations") or []
        for ov in res.get("flow_overrides") or []:
            ov["validation"] = validate_flow_override_deterministic(ov, cits, extra_valid_tickers=custom_tickers)
        for ff in res.get("fund_flows") or []:
            ff["validation"] = validate_fund_flow_deterministic(ff, cits)
        verified_sugg: List[Dict[str, Any]] = []
        for sg in res.get("suggested_bei_tickers") or []:
            chk = validate_asset_ticker_candidate(
                sg,
                existing_tickers=existing_set,
                dismissed_tickers=dismissed_set,
                verify_live_price=True,
            )
            if chk.get("valid"):
                verified_sugg.append(chk)
        res["suggested_bei_tickers"] = verified_sugg
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/v1/ai/brief", tags=["AI & News"])
def ai_executive_brief(
    req: AIBriefRequest,
    x_ai_api_key: Optional[str] = Header(default=None, alias="X-AI-Api-Key"),
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    if not x_ai_api_key:
        raise HTTPException(
            status_code=400,
            detail="Header X-AI-Api-Key wajib diisi (BYOK — kunci hanya dipakai per-request dan tidak disimpan di server).",
        )
    snap = get_snapshot(base_currency=req.base_currency, force_refresh=False)
    try:
        return run_ai_executive_brief(
            provider=req.provider,
            api_key=x_ai_api_key,
            model=req.model,
            snapshot=snap,
            focus_note=req.focus_note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/v1/ai/auto-status", tags=["AI & News"])
def get_ai_auto_status() -> Dict[str, Any]:
    """Mengembalikan Auto Executive Brief terbaru, Quarantine Queue, Custom Universe, & Saran Aset dari Firestore."""
    return load_auto_state(force_remote=False)


def _pipeline_done_today(last_run: Optional[Dict[str, Any]], mode: str) -> bool:
    """NEW-13: sudah ada run sejak 06:00 WIB hari ini yang mencakup mode ini dan minimal satu tugasnya berhasil."""
    run = last_run or {}
    try:
        ran_at = datetime.strptime(str(run.get("ran_at_utc")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    wib = timezone(timedelta(hours=7))
    start = datetime.now(wib).replace(hour=6, minute=0, second=0, microsecond=0)
    ok = any(isinstance(t, dict) and t.get("status") == "OK" for t in run.get("task_summaries") or [])
    return ok and ran_at >= start and run.get("mode") in ("full", mode)


@app.post("/api/v1/ai/auto-pipeline", tags=["AI & News"])
def trigger_ai_auto_pipeline(
    req: AIAutoPipelineRequest,
    x_ai_api_key: Optional[str] = Header(default=None, alias="X-AI-Api-Key"),
    _caller: Optional[Dict[str, Any]] = Depends(verify_pipeline_auth),
) -> Dict[str, Any]:
    """
    Endpoint pipeline otomatis (dipicu Cloud Scheduler 07:53 WIB, GitHub Actions sebagai cadangan, atau tombol manual pemilik):
    1. Collector + AI Extractor -> 2. Multi-Layer Validator (Deterministic + AI Critic)
    -> 3. Lapisan C Cross-Check Verifier -> 4. Auto Executive Brief -> 5. Web Push Pagi PWA.
    """
    # Kunci server hanya untuk Cloud Scheduler; pemicu lain tetap wajib mengirim kuncinya sendiri
    if not x_ai_api_key and (_caller or {}).get("auth_type") == "cloud_scheduler":
        x_ai_api_key = settings.deepseek_api_key
        if not x_ai_api_key:
            raise HTTPException(status_code=503, detail="DEEPSEEK_API_KEY belum terpasang di Cloud Run.")
    if not x_ai_api_key:
        raise HTTPException(
            status_code=400,
            detail="Header X-AI-Api-Key wajib diisi (kunci hanya dikirim per-request dari GitHub Secret / browser).",
        )

    if req.skip_if_done_today:
        last_run = load_auto_state(force_remote=True).get("last_run")
        if _pipeline_done_today(last_run, req.mode):
            return {"status": "skipped", "reason": "Run hari ini sudah selesai.", "run": last_run}

    def _apply_ov(ov: Dict[str, Any]) -> None:
        upsert_flow_override(
            ticker=str(ov["ticker"]).upper(),
            flow_score=float(ov["flow_score"]),
            flow_20d_status=str(ov["flow_20d_status"]),
            fundamental_score=ov.get("fundamental_score"),
            note=f"[Auto-Validated] {ov.get('note', '')}",
            source_url=ov.get("source_url"),
        )
        cache.invalidate_prefix("radar:snapshot:")

    def _apply_ff(ff: Dict[str, Any]) -> None:
        add_fund_flow_entry(ff)
        cache.invalidate_prefix("radar:snapshot:")

    def _apply_id_macro(patch: Dict[str, Any]) -> None:
        update_indonesia_macro_override(patch)
        cache.invalidate_prefix("radar:snapshot:")

    try:
        custom_tickers = [str(c.get("ticker", "")).upper() for c in get_custom_universe() if c.get("ticker")]
        dismissed_tickers = get_dismissed_bei_tickers()
        run_res = run_validated_auto_pipeline(
            provider=req.provider,
            api_key=x_ai_api_key,
            model=req.model,
            base_currency=req.base_currency,
            snapshot_builder=refresh_and_cache,
            apply_override_fn=_apply_ov,
            apply_fund_flow_fn=_apply_ff,
            apply_indonesia_macro_fn=_apply_id_macro,
            mode=req.mode,
            enable_web_search=req.enable_web_search,
            extra_universe_tickers=custom_tickers,
            dismissed_tickers=dismissed_tickers,
            stored_indonesia_macro=get_indonesia_macro_override(),
            applied_records=list(load_auto_state(force_remote=True).get("auto_applied_log") or []),
        )
        fresh_snapshot = run_res.pop("fresh_snapshot", None) or {}
        persisted = record_auto_pipeline_run(run_res)

        push_delivery: Dict[str, Any] = {"configured": is_push_configured(), "sent": 0, "failed": 0}
        if is_push_configured():
            subs = get_push_subscriptions()
            if subs:
                push_msg = build_daily_push_payload(
                    brief=persisted.get("latest_brief") or {},
                    snapshot=fresh_snapshot,
                    stats=run_res.get("stats") or {},
                )
                push_delivery = send_web_push_broadcast(
                    subscriptions=subs,
                    title=push_msg["title"],
                    body=push_msg["body"],
                    url=push_msg["url"],
                    tag=push_msg["tag"],
                )
                if push_delivery.get("expired_endpoints"):
                    prune_push_subscriptions(push_delivery["expired_endpoints"])

        return {
            "status": "completed",
            "storage_backend": persisted.get("storage_backend"),
            "run": persisted.get("last_run"),
            "latest_brief": persisted.get("latest_brief"),
            "quarantine_count": len(persisted.get("quarantine_queue") or []),
            "auto_applied_count": len(run_res.get("auto_applied") or []),
            "rejected_count": len(run_res.get("rejected_items") or []),
            "suggested_bei_count": len(persisted.get("suggested_bei_tickers") or []),
            "indonesia_macro_updated": run_res.get("indonesia_macro_updated"),
            "push_delivery": {
                "configured": push_delivery.get("configured", False),
                "sent": push_delivery.get("sent", 0),
                "failed": push_delivery.get("failed", 0),
            },
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


def _apply_validated_record(rec: Dict[str, Any], tag: str = "[Approved Quarantine]") -> None:
    data = rec.get("data") or {}
    if rec.get("kind") == "flow_override" and data.get("ticker"):
        upsert_flow_override(
            ticker=str(data["ticker"]).upper(),
            flow_score=float(data.get("flow_score", 50.0)),
            flow_20d_status=str(data.get("flow_20d_status", "NEUTRAL")),
            fundamental_score=data.get("fundamental_score"),
            note=f"{tag} {data.get('note', '')}",
            source_url=data.get("source_url"),
            # Umur mengikuti saat bukti diambil, bukan saat disetujui
            observed_at=str(rec.get("created_at_utc") or ""),
        )
        cache.invalidate_prefix("radar:snapshot:")
    elif rec.get("kind") == "fund_flow" and data.get("provider"):
        add_fund_flow_entry(data)
        cache.invalidate_prefix("radar:snapshot:")


@app.post("/api/v1/ai/quarantine/clear", tags=["AI & News"])
def clear_all_quarantine_items(
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Menolak (dismiss) seluruh item pending di Quarantine Queue dalam 1 klik."""
    cleared, _updated = clear_quarantine_queue()
    return {"status": "cleared", "cleared_count": cleared}


@app.post("/api/v1/ai/quarantine/approve-recommended", tags=["AI & News"])
def approve_all_recommended_quarantine(
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """1-klik menyetujui seluruh item Quarantine yang Critic-nya PASS & bebas pelanggaran integritas."""
    approved, remaining, _updated = approve_recommended_quarantine(_has_hard_integrity_error)
    for rec in approved:
        _apply_validated_record(rec, tag="[Approved Critic-PASS]")
    return {
        "status": "approved_recommended",
        "approved_count": len(approved),
        "quarantine_remaining": len(remaining),
    }


@app.post("/api/v1/ai/quarantine/crosscheck", tags=["AI & News"])
def run_quarantine_layer_c_crosscheck(
    req: QuarantineCrossCheckRequest,
    x_ai_api_key: Optional[str] = Header(default=None, alias="X-AI-Api-Key"),
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """
    Menjalankan Lapisan C (Auto-Triage + Cross-Check Verifier ke domain TIER_1/TIER_2 independen)
    terhadap seluruh item pending di Quarantine Queue sekarang juga.
    """
    if not x_ai_api_key:
        raise HTTPException(
            status_code=400,
            detail="Header X-AI-Api-Key wajib diisi untuk menjalankan Lapisan C Cross-Check Verifier.",
        )
    state = load_auto_state(force_remote=True)
    queue = list(state.get("quarantine_queue") or [])
    if not queue:
        return {
            "status": "empty",
            "checked": 0,
            "promoted": 0,
            "auto_rejected": 0,
            "quarantine_remaining": 0,
        }
    try:
        promoted, remaining, rejected, stats = run_layer_c_crosscheck(
            provider=req.provider,
            api_key=x_ai_api_key,
            model=req.model,
            quarantine_items=queue,
            max_items=20,
        )
        for rec in promoted:
            _apply_validated_record(rec, tag="[Layer C Verified]")
        saved = apply_layer_c_quarantine_results(promoted, remaining, rejected)
        return {
            "status": "completed",
            "checked": stats.get("checked", 0),
            "promoted": len(promoted),
            "auto_rejected": len(rejected),
            "quarantine_remaining": len(saved.get("quarantine_queue") or []),
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/v1/ai/quarantine/{item_id}/resolve", tags=["AI & News"])
def resolve_quarantine_item(
    item_id: str,
    req: QuarantineResolveRequest,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Menyetujui (approve -> apply ke radar) atau menolak (dismiss) item dari Quarantine Queue."""
    found, updated_state = resolve_quarantine_entry(item_id=item_id, action=req.action)
    if found is None:
        raise HTTPException(status_code=404, detail=f"Item karantina '{item_id}' tidak ditemukan.")

    if req.action == "approve":
        _apply_validated_record(found, tag="[Approved Quarantine]")

    return {
        "status": req.action,
        "item": found,
        "quarantine_remaining": len(updated_state.get("quarantine_queue") or []),
    }


@app.post("/api/v1/universe/custom", tags=["Universe & AI"])
def add_custom_bei_instrument(
    req: CustomBeiTickerRequest,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """
    Menambahkan aset baru lintas kategori (BEI .JK, Global/Komoditas US ETF/Saham, Kripto -USD) ke Radar:
    - Blokir otomatis 14 HSC Blacklist BEI
    - Validasi harga aktif >=60 hari & batas likuiditas per kelas aset di Yahoo Finance
    - Maksimal +12 aset custom agar radar tetap fokus & cepat.
    """
    custom_tickers = {str(c.get("ticker", "")).upper() for c in get_custom_universe() if c.get("ticker")}
    existing_set = set(VALID_UNIVERSE_SET) | custom_tickers
    check = validate_asset_ticker_candidate(
        {
            "ticker": req.ticker,
            "category": req.category,
            "name": req.name,
            "reason": req.reason,
            "source_url": req.source_url,
        },
        existing_tickers=existing_set,
        dismissed_tickers=None,
        verify_live_price=True,
    )
    if not check.get("valid"):
        raise HTTPException(status_code=400, detail=check.get("reason") or "Aset tidak lolos validasi.")

    try:
        meta, updated = add_custom_bei_ticker(check, max_custom=12)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    cache.invalidate_prefix("radar:snapshot:")
    return {
        "status": "added",
        "instrument": meta,
        "market_check": {
            "category": check.get("category"),
            "currency": check.get("currency"),
            "last_price": check.get("last_price"),
            "last_price_idr": check.get("last_price_idr"),
            "ret_20d_pct": check.get("ret_20d_pct"),
            "median_turnover_idr_b": check.get("median_turnover_idr_b"),
            "median_turnover_usd_m": check.get("median_turnover_usd_m"),
        },
        "custom_universe_count": len(updated.get("custom_universe") or []),
    }


@app.delete("/api/v1/universe/custom/{ticker}", tags=["Universe & AI"])
def delete_custom_bei_instrument(
    ticker: str,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Menghapus aset custom dari Radar (31 universe inti tetap utuh)."""
    tk = normalize_asset_ticker(ticker, "AUTO")
    removed, updated = remove_custom_bei_ticker(tk)
    if not removed:
        raise HTTPException(status_code=404, detail=f"Custom ticker '{tk}' tidak ditemukan.")
    cache.invalidate_prefix("radar:snapshot:")
    return {
        "status": "removed",
        "ticker": tk,
        "custom_universe_count": len(updated.get("custom_universe") or []),
    }


@app.post("/api/v1/ai/suggestions/{ticker}/dismiss", tags=["AI & News"])
def dismiss_bei_suggestion(
    ticker: str,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Menolak (dismiss) saran aset baru agar tidak disarankan ulang."""
    tk = normalize_asset_ticker(ticker, "AUTO")
    _removed, updated = dismiss_suggested_bei_ticker(tk)
    return {
        "status": "dismissed",
        "ticker": tk,
        "suggestions_remaining": len(updated.get("suggested_bei_tickers") or []),
    }


@app.get("/api/v1/push/vapid-key", tags=["Notifications"])
def get_push_vapid_public_key() -> Dict[str, Any]:
    """Mengembalikan VAPID public key untuk pendaftaran Web Push PWA (tidak mengandung secret)."""
    return {
        "configured": is_push_configured(),
        "public_key": settings.vapid_public_key.strip() if is_push_configured() else "",
    }


@app.post("/api/v1/push/subscribe", tags=["Notifications"])
def register_push_subscription(
    req: PushSubscriptionRequest,
    caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Menyimpan langganan Web Push perangkat PWA pengguna secara aman di Firestore."""
    if not is_push_configured():
        raise HTTPException(status_code=503, detail="Web Push VAPID belum dikonfigurasi di server.")
    try:
        count = upsert_push_subscription(
            {
                "endpoint": req.endpoint,
                "keys": {"p256dh": req.keys.p256dh, "auth": req.keys.auth},
                "user_agent": req.user_agent,
            },
            user_email=(caller or {}).get("email"),
        )
        return {"status": "subscribed", "active_devices": count}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/v1/push/subscribe", tags=["Notifications"])
def unregister_push_subscription(
    req: PushUnsubscribeRequest,
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Menghapus langganan Web Push perangkat PWA pengguna."""
    count = remove_push_subscription(req.endpoint)
    return {"status": "unsubscribed", "active_devices": count}


@app.post("/api/v1/push/test", tags=["Notifications"])
def send_test_push_notification(
    _caller: Optional[Dict[str, Any]] = Depends(verify_mutation_auth),
) -> Dict[str, Any]:
    """Mengirim notifikasi Web Push uji coba berisi skor Auto-Checklist saat ini ke seluruh perangkat terdaftar."""
    if not is_push_configured():
        raise HTTPException(status_code=503, detail="Web Push VAPID belum dikonfigurasi di server.")
    subs = get_push_subscriptions()
    if not subs:
        raise HTTPException(status_code=400, detail="Belum ada perangkat yang mengaktifkan Push Notif. Klik Aktifkan dulu.")
    snap = get_snapshot(base_currency=settings.default_base_currency, force_refresh=False)
    checklist = snap.get("checklist_auto") or []
    ok_cnt = sum(1 for c in checklist if c.get("status") == "OK")
    warn_cnt = sum(1 for c in checklist if c.get("status") in ("WATCH", "ACTION"))
    alerts_cnt = len(snap.get("alert_triggers") or [])
    res = send_web_push_broadcast(
        subscriptions=subs,
        title="Global Money Flow Radar · Tes Notifikasi",
        body=f"Push aktif! Checklist saat ini: {ok_cnt}/{len(checklist)} aman ({warn_cnt} waspada) • {alerts_cnt} alert harga aktif. Jadwal rutin: 08:00 WIB.",
        url="/",
        tag="radar-test",
    )
    if res.get("expired_endpoints"):
        prune_push_subscriptions(res["expired_endpoints"])
    return {
        "status": "sent" if res.get("sent", 0) > 0 else "failed",
        "sent": res.get("sent", 0),
        "failed": res.get("failed", 0),
        "active_devices": len(get_push_subscriptions()),
    }


@app.websocket("/ws/live")
async def websocket_live_crypto(ws: WebSocket) -> None:
    await live_crypto.connect_client(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        live_crypto.disconnect_client(ws)
    except Exception:
        live_crypto.disconnect_client(ws)
