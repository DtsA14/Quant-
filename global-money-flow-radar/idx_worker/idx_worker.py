#!/usr/bin/env python3
"""
IDX Daily Foreign Flow Worker (Fase 3)
======================================
Berjalan otomatis setiap hari kerja pukul 17:00 WIB (atau sekali jalan via CLI).
Fungsi:
1. Menarik ringkasan foreign buy/sell harian dari endpoint publik IDX (atau fallback dari file CSV
   ekspor Stockbit/BEI jika IDX membatasi request non-browser).
2. Menyimpan riwayat foreign flow harian ke SQLite lokal (idx_flow_history.db) untuk menghitung
   secara deterministik akumulasi 1D, 5D, dan 20D (memisahkan horizon jangka pendek vs YTD).
3. Mengonversi akumulasi 5D & 20D menjadi `flow_score` (0-100) & `flow_20d_status` lalu
   mengirimkannya ke backend FastAPI: POST /api/v1/flows/override.

Contoh penggunaan:
  # Import sekali dari CSV (paling stabil jika di balik firewall/Cloudflare IDX):
  python idx_worker.py --csv sample_idx_foreign_flow.csv --api-url http://localhost:8000

  # Jalankan fetch langsung dari IDX API:
  python idx_worker.py --once --api-url http://localhost:8000

  # Jalankan sebagai daemon terjadwal tiap Senin-Jumat pukul 17:00 WIB:
  python idx_worker.py --daemon --api-url http://localhost:8000
"""

from __future__ import annotations

import argparse
import csv
import logging
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("idx_worker")

WATCHED_IDX_CODES = ["ADRO", "AADI", "INCO", "PTBA", "BMRI", "BBCA"]
DB_PATH = Path("idx_flow_history.db")


def init_local_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS idx_foreign_flow (
            trade_date TEXT NOT NULL,
            stock_code TEXT NOT NULL,
            foreign_buy_idr REAL NOT NULL,
            foreign_sell_idr REAL NOT NULL,
            net_foreign_idr REAL NOT NULL,
            PRIMARY KEY (trade_date, stock_code)
        )
        """
    )
    conn.commit()
    return conn


def fetch_idx_public_summary(trade_date_str: str) -> List[Tuple[str, str, float, float]]:
    """
    Mencoba menarik Stock Summary dari endpoint publik IDX.
    Catatan: IDX sering memasang Cloudflare protection; jika gagal (HTTP 403), gunakan mode --csv.
    """
    ymd = trade_date_str.replace("-", "")
    url = f"https://www.idx.co.id/primary/TradingSummary/GetStockSummary?date={ymd}&start=0&length=9999"
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.idx.co.id/id/data-pasar/ringkasan-perdagangan/ringkasan-saham/",
    }
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    payload = resp.json()
    rows = payload.get("data", [])
    out: List[Tuple[str, str, float, float]] = []
    for r in rows:
        code = str(r.get("StockCode", "")).upper().strip()
        if code in WATCHED_IDX_CODES:
            fb = float(r.get("ForeignBuy", 0.0) or 0.0)
            fs = float(r.get("ForeignSell", 0.0) or 0.0)
            out.append((trade_date_str, code, fb, fs))
    return out


def load_from_csv(csv_path: Path) -> List[Tuple[str, str, float, float]]:
    rows: List[Tuple[str, str, float, float]] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for r in reader:
            code = r["stock_code"].upper().strip()
            if code in WATCHED_IDX_CODES:
                rows.append((
                    r["trade_date"].strip(),
                    code,
                    float(r["foreign_buy_idr"]),
                    float(r["foreign_sell_idr"]),
                ))
    return rows


def save_rows(conn: sqlite3.Connection, rows: List[Tuple[str, str, float, float]]) -> None:
    for dt_str, code, fb, fs in rows:
        net = fb - fs
        conn.execute(
            """
            INSERT INTO idx_foreign_flow (trade_date, stock_code, foreign_buy_idr, foreign_sell_idr, net_foreign_idr)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(trade_date, stock_code) DO UPDATE SET
                foreign_buy_idr=excluded.foreign_buy_idr,
                foreign_sell_idr=excluded.foreign_sell_idr,
                net_foreign_idr=excluded.net_foreign_idr
            """,
            (dt_str, code, fb, fs, net),
        )
    conn.commit()


def compute_rolling_flow_score(conn: sqlite3.Connection, code: str) -> Dict[str, Any]:
    """Menghitung net foreign flow 1D, 5D, dan 20D secara deterministik."""
    cur = conn.execute(
        """
        SELECT trade_date, net_foreign_idr
        FROM idx_foreign_flow
        WHERE stock_code = ?
        ORDER BY trade_date DESC
        LIMIT 20
        """,
        (code,),
    )
    recs = cur.fetchall()
    if not recs:
        return {"flow_score": 50.0, "flow_20d_status": "NEUTRAL", "note": "Belum ada riwayat foreign flow"}

    net_1d = recs[0][1]
    net_5d = sum(r[1] for r in recs[:5])
    net_20d = sum(r[1] for r in recs[:20])
    last_dt = recs[0][0]

    # Aturan deterministik (PRD Bagian 5B)
    if net_20d > 0 and net_5d > 0:
        status = "POSITIVE"
        score = 85.0 if net_1d > 0 else 75.0
    elif net_20d > 0 and net_5d <= 0:
        status = "NEUTRAL"
        score = 55.0
    elif net_20d < 0 and net_5d > 0:
        status = "NEGATIVE"
        score = 35.0  # Pantulan jangka pendek belum membalik tren 20D
    else:
        status = "NEGATIVE"
        score = 18.0

    def fmt_b(val: float) -> str:
        return f"Rp{val / 1e9:+,.1f}M"

    note = f"IDX Flow ({last_dt}): 1D {fmt_b(net_1d)} | 5D {fmt_b(net_5d)} | 20D {fmt_b(net_20d)} ({len(recs)} sesi)"
    return {"flow_score": score, "flow_20d_status": status, "note": note}


def push_overrides_to_api(conn: sqlite3.Connection, api_url: str, dry_run: bool = False) -> None:
    endpoint = f"{api_url.rstrip('/')}/api/v1/flows/override"
    for code in WATCHED_IDX_CODES:
        res = compute_rolling_flow_score(conn, code)
        payload = {
            "ticker": f"{code}.JK",
            "flow_score": res["flow_score"],
            "flow_20d_status": res["flow_20d_status"],
            "note": res["note"],
            "source_url": "https://www.idx.co.id/id/data-pasar/ringkasan-perdagangan/ringkasan-saham/",
        }
        if dry_run:
            logger.info("[DRY-RUN] %s -> %s", payload["ticker"], payload)
            continue
        try:
            r = requests.post(endpoint, json=payload, timeout=15)
            r.raise_for_status()
            logger.info("[PUSH OK] %s (%s, score=%.1f)", payload["ticker"], payload["flow_20d_status"], payload["flow_score"])
        except Exception as exc:
            logger.error("[PUSH FAIL] %s: %s", payload["ticker"], exc)


def run_job(api_url: str, csv_file: str | None = None, dry_run: bool = False) -> None:
    conn = init_local_db()
    try:
        if csv_file:
            rows = load_from_csv(Path(csv_file))
            logger.info("Memuat %d baris dari CSV %s", len(rows), csv_file)
        else:
            today_str = date.today().strftime("%Y-%m-%d")
            rows = fetch_idx_public_summary(today_str)
            logger.info("Menarik %d emiten dari IDX API (%s)", len(rows), today_str)
        if rows:
            save_rows(conn, rows)
        push_overrides_to_api(conn, api_url=api_url, dry_run=dry_run)
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="IDX Daily Foreign Flow Worker (17:00 WIB)")
    parser.add_argument("--api-url", default="http://localhost:8000", help="Base URL FastAPI Fase 2")
    parser.add_argument("--csv", default=None, help="Path file CSV fallback ekspor foreign flow BEI")
    parser.add_argument("--once", action="store_true", help="Jalankan sekali lalu keluar")
    parser.add_argument("--daemon", action="store_true", help="Jalankan terjadwal tiap Senin-Jumat pukul 17:00 WIB")
    parser.add_argument("--dry-run", action="store_true", help="Hitung tanpa mengirim HTTP POST ke FastAPI")
    args = parser.parse_args()

    if args.daemon:
        from apscheduler.schedulers.blocking import BlockingScheduler
        sched = BlockingScheduler(timezone="Asia/Jakarta")
        sched.add_job(run_job, "cron", day_of_week="mon-fri", hour=17, minute=0, kwargs={"api_url": args.api_url, "dry_run": args.dry_run})
        logger.info("IDX Worker daemon aktif (jadwal: Senin-Jumat 17:00 WIB)...")
        sched.start()
    else:
        run_job(api_url=args.api_url, csv_file=args.csv, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
