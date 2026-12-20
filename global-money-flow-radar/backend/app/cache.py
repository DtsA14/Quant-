from __future__ import annotations

import json
import time
from typing import Any, Dict, Optional, Tuple

from app.config import settings

try:
    import redis
except ImportError:
    redis = None


class CacheLayer:
    """Redis cache dengan fallback otomatis ke in-memory TTL jika Redis lokal tidak aktif."""

    def __init__(self) -> None:
        self._client = None
        self._memory: Dict[str, Tuple[float, str]] = {}
        self.backend_name = "In-Memory Fallback"

        if redis is not None and settings.redis_url:
            try:
                client = redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=1.5)
                client.ping()
                self._client = client
                self.backend_name = "Redis"
            except Exception:
                self._client = None
                self.backend_name = "In-Memory Fallback (Redis Offline)"

    def get_json(self, key: str) -> Optional[Dict[str, Any]]:
        if self._client is not None:
            try:
                raw = self._client.get(key)
                return json.loads(raw) if raw else None
            except Exception:
                pass

        entry = self._memory.get(key)
        if not entry:
            return None
        expires_at, raw = entry
        if time.time() > expires_at:
            self._memory.pop(key, None)
            return None
        return json.loads(raw)

    def set_json(self, key: str, value: Dict[str, Any], ttl: Optional[int] = None) -> None:
        ttl_sec = ttl or settings.cache_ttl_seconds
        raw = json.dumps(value)
        if self._client is not None:
            try:
                self._client.setex(key, ttl_sec, raw)
                return
            except Exception:
                pass
        self._memory[key] = (time.time() + ttl_sec, raw)

    def invalidate_prefix(self, prefix: str) -> None:
        if self._client is not None:
            try:
                for k in self._client.scan_iter(f"{prefix}*"):
                    self._client.delete(k)
            except Exception:
                pass
        for k in list(self._memory.keys()):
            if k.startswith(prefix):
                self._memory.pop(k, None)


cache = CacheLayer()
