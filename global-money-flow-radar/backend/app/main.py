from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from app.ai_assistant import fetch_public_news_feed, run_ai_executive_brief, run_ai_extract
from app.auth import verify_mutation_auth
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
from app.radar_engine import build_default_flow_reconciliation, calculate_sbn_bond_math
from app.scheduler import refresh_and_cache, scheduler, start_scheduler, stop_scheduler
from app.schemas import (
    AIBriefRequest,
    AIExtractRequest,
    BondMathRequest,
    FlowOverrideRequest,
    FundFlowEntryRequest,
    HealthResponse,
)
from app.ws_live import live_crypto


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    # Warm-up snapshot di background agar startup TCP probe Cloud Run langsung lolos (<1 detik)
    warmup_task = asyncio.create_task(asyncio.to_thread(refresh_and_cache, settings.default_base_currency))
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


@app.get("/api/v1/snapshot", tags=["Radar"])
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


@app.get("/api/v1/instruments/{ticker}", tags=["Radar"])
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


@app.get("/api/v1/flows/override", tags=["Flows"])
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
    )
    cache.invalidate_prefix("radar:snapshot:")
    return {
        "status": "saved",
        "override": saved,
        "note": "Cache snapshot dibersihkan; skor & Gatekeeper Verdict akan dihitung ulang.",
    }


@app.get("/api/v1/fund-flows", tags=["Flows"])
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
        return run_ai_extract(
            provider=req.provider,
            api_key=x_ai_api_key,
            model=req.model,
            target_type=req.target_type,
            text=req.text,
            query=req.query,
            urls=req.urls,
            enable_web_search=req.enable_web_search,
        )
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
