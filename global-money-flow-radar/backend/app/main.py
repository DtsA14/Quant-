from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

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
from app.schemas import BondMathRequest, FlowOverrideRequest, FundFlowEntryRequest, HealthResponse
from app.ws_live import live_crypto


def _verify_admin_key(x_api_key: Optional[str]) -> None:
    """Jika ADMIN_API_KEY diset di environment, wajibkan header X-API-Key pada endpoint mutasi."""
    if settings.admin_api_key and x_api_key != settings.admin_api_key:
        raise HTTPException(status_code=401, detail="Unauthorized: X-API-Key tidak valid.")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    try:
        refresh_and_cache(settings.default_base_currency)
    except Exception:
        pass
    start_scheduler()
    await live_crypto.start()
    yield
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
    x_api_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    _verify_admin_key(x_api_key)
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
    x_api_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    _verify_admin_key(x_api_key)
    saved = add_fund_flow_entry(req.model_dump())
    cache.invalidate_prefix("radar:snapshot:")
    return {"status": "saved", "entry": saved}


@app.post("/api/v1/refresh", tags=["System"])
def trigger_refresh(
    base_currency: Literal["IDR", "USD"] = Query(default="IDR"),
    x_api_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    _verify_admin_key(x_api_key)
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
