from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class BondMathRequest(BaseModel):
    series_code: str = Field(..., examples=["FR0103"], description="Kode seri SBN FR spesifik")
    clean_price_pct: float = Field(..., gt=20.0, lt=200.0, examples=[91.20], description="Harga bersih obligasi (% dari par)")
    coupon_rate_pct: float = Field(..., gt=0.0, lt=25.0, examples=[6.75], description="Kupon tahunan bruto (%)")
    maturity_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", examples=["2035-07-15"])
    settlement_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$", examples=["2026-12-18"])
    tax_rate: float = Field(0.10, ge=0.0, le=0.30, description="PPh final obligasi (default 10% = 0.10)")
    accrued_interest_pct: Optional[float] = Field(None, ge=0.0, le=15.0, description="Bunga berjalan manual (% dari par); kosongkan agar dihitung Act/Act ICMA")
    target_yield_bps: float = Field(-75.0, lt=0.0, description="Asumsi perubahan yield skenario target (bps, negatif = yield turun)")
    stop_yield_bps: float = Field(50.0, gt=0.0, description="Asumsi perubahan yield skenario stop (bps, positif = yield naik)")
    horizon_months: int = Field(12, ge=1, le=60)
    foreign_holding_idr_t: Optional[float] = Field(None, examples=[943.16])
    foreign_mom_change_idr_t: Optional[float] = Field(None, examples=[27.06])


class FlowOverrideRequest(BaseModel):
    ticker: str = Field(..., examples=["ADRO.JK"], description="Ticker instrumen persis sesuai universe")
    flow_score: float = Field(..., ge=0.0, le=100.0, examples=[78.0])
    flow_20d_status: Literal["POSITIVE", "NEUTRAL", "NEGATIVE"] = Field(..., examples=["POSITIVE"])
    fundamental_score: Optional[float] = Field(None, ge=0.0, le=100.0, examples=[75.0])
    note: str = Field(..., min_length=3, examples=["Asing net buy 5 sesi beruntun di BEI"])
    source_url: Optional[str] = Field(None, examples=["https://www.idx.co.id/"])
    observed_at_utc: Optional[str] = Field(
        None,
        max_length=40,
        description="Isi hanya saat menyinkronkan ulang data lama: tanggal asli penyimpanannya. Kosongkan untuk input baru",
    )


class FundFlowEntryRequest(BaseModel):
    provider: str = Field(..., min_length=2, examples=["BofA (EPFR)"])
    asset_class: str = Field(..., min_length=2, examples=["Global Equities (Net)"])
    period: str = Field(..., min_length=3, examples=["Pekan 16 Des 2026"])
    dimension: Literal["FLOW", "STOCK"] = Field(default="FLOW")
    net_flow_usd_b: float = Field(..., examples=[72.5], description="Arus bersih dalam USD miliar")
    stock_usd_t: Optional[float] = Field(None, examples=[8.068], description="Total aset tersimpan dalam USD triliun (jika ada)")
    universe_note: str = Field(..., min_length=3, examples=["ETF + Mutual Funds global EPFR"])
    interpretation: str = Field(..., min_length=3, examples=["Didominasi kreasi ETF pasif"])
    confidence: Literal["HIGH", "MEDIUM", "LOW"] = Field(default="HIGH")
    source_url: Optional[str] = Field(None, examples=["https://www.ici.org/research/stats/mmf"])


class AIExtractRequest(BaseModel):
    provider: Literal["deepseek", "openrouter"] = Field(default="deepseek")
    model: str = Field(default="deepseek-flash", min_length=2, max_length=120)
    target_type: Literal["both", "flow_override", "fund_flow"] = Field(default="both")
    text: Optional[str] = Field(None, max_length=20000)
    query: Optional[str] = Field(None, max_length=300)
    urls: Optional[List[str]] = Field(None, max_length=3)
    enable_web_search: bool = Field(default=True)


class AIBriefRequest(BaseModel):
    provider: Literal["deepseek", "openrouter"] = Field(default="deepseek")
    model: str = Field(default="deepseek-flash", min_length=2, max_length=120)
    base_currency: Literal["IDR", "USD"] = Field(default="IDR")
    focus_note: Optional[str] = Field(None, max_length=500)


class AIAutoPipelineRequest(BaseModel):
    provider: Literal["deepseek", "openrouter"] = Field(default="deepseek")
    model: str = Field(default="deepseek-flash", min_length=2, max_length=120)
    base_currency: Literal["IDR", "USD"] = Field(default="IDR")
    mode: Literal["daily", "weekly", "full"] = Field(default="full")
    enable_web_search: bool = Field(default=True)
    skip_if_done_today: bool = Field(default=False)


class QuarantineResolveRequest(BaseModel):
    action: Literal["approve", "dismiss"] = Field(...)


class QuarantineCrossCheckRequest(BaseModel):
    provider: Literal["deepseek", "openrouter"] = Field(default="deepseek")
    model: str = Field(default="deepseek-flash", min_length=2, max_length=120)


class CustomBeiTickerRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16, description="Kode aset Yahoo Finance (mis. TLKM.JK, NVDA, GDX, AVAX-USD)")
    category: Literal["AUTO", "INDONESIA", "GLOBAL", "COMMODITIES", "CRYPTO"] = Field(default="AUTO")
    name: Optional[str] = Field(None, max_length=80)
    reason: Optional[str] = Field(None, max_length=240)
    source_url: Optional[str] = Field(None, max_length=300)


class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(..., min_length=10, max_length=256)
    auth: str = Field(..., min_length=10, max_length=128)


class PushSubscriptionRequest(BaseModel):
    endpoint: str = Field(..., min_length=15, max_length=1024)
    keys: PushSubscriptionKeys
    user_agent: Optional[str] = Field(None, max_length=200)


class PushUnsubscribeRequest(BaseModel):
    endpoint: str = Field(..., min_length=15, max_length=1024)


class HealthResponse(BaseModel):
    status: str
    version: str
    mode: str
    database_backend: str
    cache_backend: str
    scheduler_running: bool
    binance_ws_connected: bool
    live_crypto_symbols: List[str]
    last_snapshot_utc: Optional[str] = None
