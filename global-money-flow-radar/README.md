# Global Money Flow & Capital Rotation Radar (Full Monorepo Bundle)

Monorepo lengkap (Fase 1 + Fase 2 + Fase 3) untuk sistem intelijen arus modal lintas aset, rotasi kapital, dan kalkulator *Risk/Reward* deterministik yang disesuaikan dengan aksesibilitas investor dari Indonesia.

---

## Struktur Folder

```text
global-money-flow-radar/
├── README.md                     # Panduan ini
├── docker-compose.yml            # Orkestrasi FastAPI + PostgreSQL 16 + Redis 7
├── backend/                      # Fase 1 (Quant Engine) + Fase 2 (FastAPI + DB + Cache + WS)
│   ├── app/
│   │   ├── main.py               # REST API & WebSocket /ws/live
│   │   ├── radar_engine.py       # Pintu masuk Quant Core (re-export modul di bawah + CLI/demo)
│   │   ├── radar_universe.py     # Universe instrumen & daftar HSC
│   │   ├── radar_freshness.py    # Provenance, umur data, & pengaman verdict
│   │   ├── radar_fetchers.py     # FRED, CFTC Socrata, DefiLlama, yfinance, dll
│   │   ├── bond_math.py          # Bond Math SBN
│   │   ├── quant_scoring.py      # Teknikal, R:R, skoring 4D, gatekeeper
│   │   ├── radar_builders.py     # Penyusun modul snapshot
│   │   ├── database.py           # SQLAlchemy (SQLite lokal / PostgreSQL production)
│   │   ├── cache.py              # Redis dengan auto-fallback in-memory
│   │   ├── scheduler.py          # APScheduler refresh berkala (WIB)
│   │   ├── ws_live.py            # Relay Binance Public WebSocket (BTC, ETH, ALGO, NEAR)
│   │   ├── schemas.py            # Validasi Pydantic
│   │   └── config.py             # Environment config
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── frontend/                     # Fase 3 (Next.js 15 App Router + TypeScript + Tailwind + PWA)
├── idx_worker/                   # Fase 3 (Worker Harian Foreign Flow BEI 17:00 WIB)
└── docs/                         # Dashboard HTML v3 Decision-Grade (bisa dibuka offline di browser)
```

---

## Prasyarat

- **Python 3.11 / 3.12** (untuk Backend & IDX Worker)
- **Node.js 20+** (untuk Frontend Next.js)
- **Docker & Docker Compose** *(opsional, untuk stack PostgreSQL + Redis)*
- **FRED API Key** *(gratis, daftar instan di https://fred.stlouisfed.org/docs/api/api_key.html)*

---

## Opsi A: Jalankan Cepat di Lokal (Tanpa Docker)

Cocok untuk *development* & uji coba cepat (otomatis memakai **SQLite** + **In-Memory Cache**).

### 1. Jalankan Backend FastAPI (Terminal 1)
```bash
cd backend
cp .env.example .env
# (Opsional) Edit .env: isi FRED_API_KEY dan ubah DEMO_MODE=false untuk data live
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
- Cek kesehatan API: `http://localhost:8000/api/v1/health`
- Dokumentasi Swagger UI: `http://localhost:8000/docs`

### 2. Jalankan Frontend Next.js PWA (Terminal 2)
```bash
cd frontend
cp .env.local.example .env.local
npm install
npm run dev
```
- Buka dashboard di browser: `http://localhost:3000`

### 3. Jalankan IDX Daily Foreign Flow Worker (Terminal 3)
```bash
cd idx_worker
pip install -r requirements.txt

# Uji dorong dari sampel CSV ke FastAPI lokal:
python idx_worker.py --csv sample_idx_foreign_flow.csv --api-url http://localhost:8000

# Atau jalankan otomatis setiap Senin-Jumat pukul 17:00 WIB:
python idx_worker.py --daemon --api-url http://localhost:8000
```

---

## Opsi B: Jalankan Backend Production Stack (Docker Compose)

Menjalankan **FastAPI + PostgreSQL 16 + Redis 7** dalam satu perintah:

```bash
export FRED_API_KEY="api_key_fred_kamu"
export DEMO_MODE="false"
docker compose up --build -d

# Pantau log API:
docker compose logs -f backend
```

---

## Opsi C: Panduan Deploy Production (VPS OCI/GCP + Vercel)

1. **Backend (OCI / GCP VPS):**
   - Clone repo ini ke server VPS, set `FRED_API_KEY` dan `DEMO_MODE=false`, lalu jalankan `docker compose up -d`.
   - Pasang *reverse proxy* **Caddy** atau **Nginx + Certbot** agar API dapat diakses lewat HTTPS (`https://api.domainmu.com`) dan WebSocket WSS (`wss://api.domainmu.com/ws/live`).
   - Jalankan `idx_worker/idx_worker.py --daemon --api-url http://localhost:8000` di *background* (`systemd` atau `tmux`).
2. **Frontend PWA (Vercel):**
   - Impor repo ke Vercel dan set **Root Directory** ke `frontend`.
   - Tambahkan Environment Variables di Vercel:
     - `NEXT_PUBLIC_API_BASE_URL=https://api.domainmu.com`
     - `NEXT_PUBLIC_WS_URL=wss://api.domainmu.com/ws/live`
   - Deploy. Buka di Safari/Chrome HP lalu pilih **Add to Home Screen** untuk menginstalnya sebagai PWA.

---

## Ringkasan Endpoint API Utama

| Method | Endpoint | Fungsi |
|---|---|---|
| `GET` | `/api/v1/health` | Status API, mode (`DEMO`/`LIVE`), DB, Cache, Scheduler, & Binance WS |
| `GET` | `/api/v1/snapshot?base_currency=IDR` | Snapshot lengkap (16 instrumen + SBN + Makro + CFTC + Live Crypto) |
| `GET` | `/api/v1/instruments/{ticker}?base_currency=IDR` | Detail 1 instrumen (EMA/SMA, RS 20/60/120D, 3 skenario R:R, 4 skor) |
| `POST` | `/api/v1/bond-math` | Kalkulator Bond Math presisi untuk seri SBN FR (YTM, Duration, R:R) |
| `POST` | `/api/v1/flows/override` | Input arus asing BEI / fund flow mingguan (otomatis update Gatekeeper) |
| `GET` | `/api/v1/history` | Riwayat snapshot tersimpan di database |
| `WS` | `/ws/live` | Stream harga kripto real-time dari Binance Public WebSocket |
