from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Set

from fastapi import WebSocket

from app.config import settings

try:
    import websockets
except ImportError:
    websockets = None

try:
    import requests
except ImportError:
    requests = None

logger = logging.getLogger("radar.ws")

# PRD v1.1+ §5 T1: Live BTC, ETH, SOL, ALGO, NEAR (Spot + Funding Rate + Open Interest)
BINANCE_STREAMS = [
    "btcusdt@miniTicker",
    "ethusdt@miniTicker",
    "solusdt@miniTicker",
    "algousdt@miniTicker",
    "nearusdt@miniTicker",
]
SYMBOL_TO_TICKER = {
    "BTCUSDT": "BTC-USD",
    "ETHUSDT": "ETH-USD",
    "SOLUSDT": "SOL-USD",
    "ALGOUSDT": "ALGO-USD",
    "NEARUSDT": "NEAR-USD",
}


class LiveCryptoManager:
    """Relay publik Binance WebSocket + Futures Funding/OI -> broadcast ke frontend via /ws/live."""

    def __init__(self) -> None:
        self.connected_clients: Set[WebSocket] = set()
        self.latest_ticks: Dict[str, Dict[str, Any]] = {}
        self.derivatives_cache: Dict[str, Dict[str, Any]] = {}
        self.binance_connected: bool = False
        self._task: asyncio.Task | None = None
        self._deriv_task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        if not settings.enable_binance_ws or websockets is None:
            logger.info("Binance WS dinonaktifkan atau library websockets belum terpasang.")
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._binance_loop())
        self._deriv_task = asyncio.create_task(self._derivatives_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        for t in (self._task, self._deriv_task):
            if t:
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass
        self.binance_connected = False

    async def connect_client(self, ws: WebSocket) -> None:
        await ws.accept()
        self.connected_clients.add(ws)
        if self.latest_ticks:
            await ws.send_json({"type": "initial_ticks", "data": self.latest_ticks})

    def disconnect_client(self, ws: WebSocket) -> None:
        self.connected_clients.discard(ws)

    async def broadcast(self, message: Dict[str, Any]) -> None:
        dead = []
        for ws in list(self.connected_clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.connected_clients.discard(ws)

    def _fetch_derivatives_sync(self) -> Dict[str, Dict[str, Any]]:
        """Menarik Funding Rate & Open Interest publik dari Binance Futures REST (tanpa API key)."""
        if requests is None:
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for sym, ticker in SYMBOL_TO_TICKER.items():
            info: Dict[str, Any] = {}
            try:
                r1 = requests.get(
                    "https://fapi.binance.com/fapi/v1/premiumIndex",
                    params={"symbol": sym},
                    timeout=6,
                )
                if r1.ok:
                    d1 = r1.json()
                    info["funding_rate_pct"] = round(float(d1.get("lastFundingRate", 0.0)) * 100.0, 4)
                    info["mark_price"] = round(float(d1.get("markPrice", 0.0)), 4)
            except Exception:
                pass
            try:
                r2 = requests.get(
                    "https://fapi.binance.com/fapi/v1/openInterest",
                    params={"symbol": sym},
                    timeout=6,
                )
                if r2.ok:
                    d2 = r2.json()
                    info["open_interest"] = round(float(d2.get("openInterest", 0.0)), 2)
            except Exception:
                pass
            if info:
                out[ticker] = info
        return out

    async def _derivatives_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                deriv = await asyncio.to_thread(self._fetch_derivatives_sync)
                if deriv:
                    self.derivatives_cache.update(deriv)
                    for ticker, d in deriv.items():
                        if ticker in self.latest_ticks:
                            self.latest_ticks[ticker].update(d)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Fetch Binance Futures Funding/OI gagal: %s", exc)
            await asyncio.sleep(60)

    async def _binance_loop(self) -> None:
        url = f"wss://stream.binance.com:9443/stream?streams={'/'.join(BINANCE_STREAMS)}"
        while not self._stop_event.is_set():
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=20) as conn:
                    self.binance_connected = True
                    logger.info("Terhubung ke Binance Public WebSocket.")
                    async for raw in conn:
                        if self._stop_event.is_set():
                            break
                        msg = json.loads(raw)
                        data = msg.get("data", {})
                        sym = data.get("s")
                        if sym in SYMBOL_TO_TICKER:
                            ticker = SYMBOL_TO_TICKER[sym]
                            tick = {
                                "ticker": ticker,
                                "symbol": sym,
                                "price": float(data["c"]),
                                "open_24h": float(data["o"]),
                                "high_24h": float(data["h"]),
                                "low_24h": float(data["l"]),
                                "volume_24h": float(data["v"]),
                                "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                **self.derivatives_cache.get(ticker, {}),
                            }
                            self.latest_ticks[ticker] = tick
                            if self.connected_clients:
                                await self.broadcast({"type": "tick", "data": tick})
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.binance_connected = False
                logger.warning("Koneksi Binance WS terputus (%s), mencoba ulang dalam 10 detik...", exc)
                await asyncio.sleep(10)


live_crypto = LiveCryptoManager()
