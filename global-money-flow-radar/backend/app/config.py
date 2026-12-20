from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    app_name: str = "Global Money Flow & Capital Rotation Radar API"
    app_version: str = "1.1.0-prd"
    demo_mode: bool = os.getenv("DEMO_MODE", "true").lower() in ("1", "true", "yes")
    default_base_currency: str = os.getenv("DEFAULT_BASE_CURRENCY", "IDR").upper()
    fred_api_key: str = os.getenv("FRED_API_KEY", "")
    finnhub_api_key: str = os.getenv("FINNHUB_API_KEY", "")
    admin_api_key: str = os.getenv("ADMIN_API_KEY", "")
    firebase_project_id: str = os.getenv("FIREBASE_PROJECT_ID", "")
    owner_email: str = os.getenv("OWNER_EMAIL", "")
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./radar_local.db")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    cache_ttl_seconds: int = int(os.getenv("CACHE_TTL_SECONDS", "300"))
    enable_binance_ws: bool = os.getenv("ENABLE_BINANCE_WS", "true").lower() in ("1", "true", "yes")
    cors_origins: str = os.getenv("CORS_ORIGINS", "*")
    refresh_interval_minutes: int = int(os.getenv("REFRESH_INTERVAL_MINUTES", "15"))


settings = Settings()
