# QUANT — Independent Audit & Hardening Tracker

- **Repository:** `DtsA14/Quant-` (`global-money-flow-radar`)
- **Branch:** `main`
- **Audit Date:** 22 Desember 2026
- **Baseline Commit:** `c91c4cf` → **P0:** `c57020d` → **Latest P1 Commit:** `dc055a7` (Backend rev `00026-std`, Frontend rev `00029-m64`)
- **Audit Scope:** Quant Engine (`radar_engine.py`), Scheduler & Carry-Forward (`scheduler.py`), Authentication (`auth.py`), AI Multi-Layer Validator (`ai_validator.py`), Regression Tests (`test_radar_engine.py`, `test_p0_hardening.py`, `test_p1_quant_math.py`)
- **Repro Script:** [`docs/repro/wave1_5_repro.py`](./repro/wave1_5_repro.py) (offline-deterministic, zero network calls)
- **Test Environment:** Python `3.12.16` | `pandas 3.1.2` | Linux
- **Current Verdict:** **IN PROGRESS — live: backend `global-money-flow-api-00032-9zj` (`285bfae`), frontend `global-money-flow-radar-00031-rm6` (`d20ff10`). Kode terbaru `00d45a3`: `124/124` unittest & `5/5` Wave 1.5 Exp PASS. P0, P1, P1.1, P2, `AQ-08`, `NEW-01` s.d. `NEW-10` CLOSED** *(tersisa: deploy & cek live `NEW-11` s.d. `NEW-14`, cek angka `AQ-01/09`, dan sisa pemecahan `W1-05`)*

---

## Ringkasan Eksekutif

Dokumen ini berfungsi sebagai **engineering remediation & verification ledger** untuk seluruh temuan audit independen (**Wave 1** & **Wave 1 Deep**), hasil verifikasi silang terhadap source code & konfigurasi runtime, bukti reproduksi (**Wave 1.5**), urutan patch berprioritas (`P0` → `P3`), dan **Wave 2 Verification Protocol**.

> **Prinsip utama:** Risiko terbesar bukan dashboard menampilkan `WAIT` padahal seharusnya `BUY`, melainkan menampilkan **`BUY CANDIDATE` dengan `HIGH confidence`** saat data pendukung sudah kedaluwarsa, tidak lengkap, atau belum terverifikasi. Tujuan Wave 2 adalah membuat Quant **lebih jujur saat data tidak memadai**, bukan lebih sering menghasilkan `PASS` atau `BUY`.

---

## 1. Wave 1 — Initial Repository Audit (Findings `W1-01` – `W1-05`)

| ID | Temuan | Lokasi Kode | Severity | Status Verifikasi Kode & Produksi | Keputusan Engineering |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **W1-01** | **Potential Auth Bypass (Fail-Open)** — Jika `FIREBASE_PROJECT_ID` & `ADMIN_API_KEY` kosong, `verify_mutation_auth()` return `None` pada 16 endpoint mutasi. | `backend/app/auth.py:141-144`<br>`backend/app/main.py` | High (Conditional) | **Kode: VALID.**<br>**Cloud Run Live:** Env `FIREBASE_PROJECT_ID` & `OWNER_EMAIL` terpasang, **namun** belum cukup sebagai bukti final — wajib diverifikasi dengan pengujian HTTP `401` tanpa token pada seluruh 16 endpoint mutasi + cek IAM Cloud Run. | **P0 — Fix.** Ubah default menjadi **fail-closed** (`401/503` jika auth tidak terkonfigurasi), kecuali flag lokal eksplisit `ALLOW_UNAUTHENTICATED_LOCAL_DEV=true`, lalu uji seluruh 16 endpoint mutasi. |
| **W1-02** | **Yield Curve Fallback Salah Label & Definisi** — Fallback Yahoo mengurangkan `ust_10y - ust_3m`, tetapi disimpan ke key `curve_10y_2y` dengan metric ID `curve_10y_3m`. | `backend/app/scheduler.py:178-183`<br>`backend/app/radar_engine.py:2379-2384`<br>`frontend/src/app/page.tsx:1004` | High (Confirmed Bug) | **100% VALID.** Normalnya US Treasury/FRED mengisi `10Y-2Y` asli (`radar_engine.py:729-735`), tetapi saat keduanya gagal, `10Y-3M` menyamar sebagai `Kurva 10Y–2Y` dan memicu inversi checklist `m1`. | **P0 — Fix.** Pisahkan murni ke key `curve_10y_3m`; jangan pernah menulis `10Y-3M` ke `curve_10y_2y`. |
| **W1-03** | **Stale Data Carry-Forward** — Snapshot lama dipertahankan saat API timeout tanpa jaminan re-evaluasi umur pada downstream scoring. | `backend/app/scheduler.py:97-131, 198-202` | **Critical** *(naik dari High pasca Wave 1.5)* | **TERKONFIRMASI RUNTIME (`QA-09`).** Guard `is_stale` ada di `analyze_instrument` & `build_data_health_audit`, **tetapi** carry-forward `prev_inst_map` & `prev_cot` menyalin objek mentah beserta `is_stale: False` lama. | **P0 — Fix.** Terapkan model 3-timestamp (`observed_at`, `published_at`, `fetched_at`) & threshold freshness spesifik per jenis sumber berbasis UTC; paksa downgrade ke `WAIT — STALE DATA` / `LOW` saat kedaluwarsa. |
| **W1-04** | **Test Coverage Belum Sebanding Kompleksitas** — Hanya 1 file test (`312` baris, 8 test case). | `backend/tests/test_radar_engine.py` | Medium–High | **100% VALID.** Belum mencakup auth 16 endpoint, kegagalan scheduler/carry-forward, regression formula quant, Bond Math B01–B08, maupun API integration. | **P0–P2 — Fix bertahap.** Setiap batch patch wajib membawa automated regression test terkait. |
| **W1-05** | **God Files & Maintainability** — `radar_engine.py` (125 KB), `ai_validator.py` (58 KB), `ai_assistant.py` (48 KB), `main.py` (29 KB), `page.tsx` (169 KB). | Multi-file | Medium | **VALID secara ukuran.** | **P3 — Tunda / Bertahap.** Hanya dilakukan *setelah* P0–P2 selesai dan regression test menjadi pagar pelindung. |

---

## 2. Wave 1 Deep — Bedah Formula Quant, AI Validator & Adversarial QA

### A. Deep Quant Audit (`backend/app/radar_engine.py`)

| ID | Temuan | Lokasi Kode | Severity | Hasil Cross-Check & Kalibrasi |
| :--- | :--- | :--- | :---: | :--- |
| **AQ-01** | **RR Score Discontinuity** — Step function (`1.49 -> 20`, `1.50 -> 50`, `1.99 -> 50`, `2.00 -> 75`). | `radar_engine.py:1270-1284` | Medium | **VALID** (sesuai tabel PRD v1.1 awal, bukan bug fatal). **Rencana (P3):** Ganti ke piecewise linear interpolation halus. |
| **AQ-02** | **Short-History Trend Inflation** — Fallback `sma50 = ema20` dan `sma200 = sma50` saat bar `< 50` / `< 200` menggandakan skor trend pada instrumen baru (IPO). | `radar_engine.py:1461-1491` | High | **100% VALID.** **Rencana (P1):** Set `None` bila bar kurang, normalisasi bobot hanya pada indikator tersedia, dan turunkan `evidence_confidence`. |
| **AQ-03** | **Liquidity Fallback Terlalu Optimistis** — Saat `adtv_20d == 0` (volume hilang), `crowding_risk` jatuh ke `30.0` (lebih rendah dari saham likuiditas rendah `60.0` & menengah `35.0`). | `radar_engine.py:1600-1604` | Medium | **100% VALID (terbalik).** **Rencana (P0):** Jika ADTV kosong/0 (non-preservasi/non-COT), set `crowding_risk = 65.0`, tandai `liquidity_status = "UNKNOWN"`, dan turunkan confidence. |
| **AQ-04** | **Bond Math: Accrued Interest Tidak Masuk YTM Solver** — `dirty_price_pct` dihitung, tetapi YTM, Macaulay Duration & Convexity diselesaikan memakai `clean_price_pct`. | `radar_engine.py:1121-1155` | High | **100% VALID.** **Rencana (P1):** Selesaikan YTM, Macaulay Duration, Modified Duration, dan Convexity terhadap **dirty price** pada jadwal kupon aktual. |
| **AQ-05** | **Bond Math: Simplified Coupon Schedule & Validasi Input** — `n_periods = round(years_to_mat * freq)` mengabaikan tanggal kupon aktual & fractional period Act/Act. Selain itu `clean_price=0` crash `ZeroDivisionError` dan kupon negatif diterima. | `radar_engine.py:1113-1131` | High | **100% VALID.** Pada FR0103, jadwal asli punya **18 kupon**, bukan `17` periode bulat — membuat ModDur melenceng `+0.16` thn (near-coupon) dan YTM melenceng `+3.3 bps` (mid-coupon). **Rencana (P1):** Generate jadwal kupon mundur dari `maturity_date`, Act/Act fractional period, solver Newton + bisection fallback, dan validasi adversarial B01–B08. |
| **AQ-06** | **Bond Math: R:R Membandingkan Horizon Berbeda** — Pembilang memakai Total Return 12 bulan (carry + cap gain), penyebut memakai instant MTM shock tanpa carry. | `radar_engine.py:1165-1175` | High | **VALID (dengan kalibrasi).** Shock MTM instan tetap berguna sebagai alarm stress jangka pendek, tetapi R:R utama harus sepadan horizon. **Rencana (P1):** Pisahkan eksplisit **same-horizon R:R** dan pertahankan `stop_mtm_drawdown_pct` sebagai metrik stress terpisah. |
| **AQ-07** | **Relative Strength Tanpa Benchmark / Histori Pendek** — `bench_close is None` menghasilkan `rs_composite_score = 50.0` tanpa flag/penalti confidence; horizon 20D saja dinormalisasi jadi 100%. | `radar_engine.py:1237-1267` | Medium–High | **100% VALID.** **Rencana (P1):** Sertakan `benchmark_available` & `available_horizons`, turunkan `evidence_confidence` jika benchmark absen atau horizon `< 3`. |
| **AQ-08** | **Evidence Confidence & Gatekeeper Risk Gate** — `confidence` hanya cek umur OHLCV & `Default netral`; Gatekeeper belum menjadikan `risk_score` ekstrem sebagai hard gate. | `radar_engine.py:1607-1633` | High | **VALID (dengan kalibrasi).** **Rencana (P3):** Jadikan `evidence_confidence` multidimensi dan tambahkan hard risk gate eksplisit (mis. `risk_score >= 80` blokir/cap `BUY` menjadi `WATCH`). |
| **AQ-09** | **ATR SMA vs Wilder Smoothing** — `compute_atr` memakai `tr.rolling(window).mean()` alih-alih Wilder's EWM (`alpha = 1/window`). | `radar_engine.py:1229-1234` | Medium | **VALID (deviasi metodologi minor, tipikal 2–5%).** **Rencana (P3):** Migrasi ke Wilder's smoothing + dokumentasi + uji gap/outlier. |

### B. AI & Data Integrity Audit (`backend/app/ai_validator.py`)

| ID | Temuan | Lokasi Kode | Severity | Hasil Cross-Check & Kalibrasi Praktis |
| :--- | :--- | :--- | :---: | :--- |
| **AI-01** | **Unknown Publication Date Dianggap Fresh (`0` hari)** — `_parse_age_days("")` / `"fetched"` return `0`; tanggal rusak return `None` lalu lolos guard. | `ai_validator.py:218-233, 279-285, 388-394` | High | **VALID (kalibrasi: `QUARANTINE`, bukan langsung `REJECT`).** Hasil web search kadang tidak menyertakan header `published` (tanggal ada di kutipan). **Rencana (P0):** Pisahkan `published_at`, `fetched_at`, dan `UNKNOWN_DATE`. Bila `UNKNOWN_DATE` tanpa tanggal valid terdeteksi di kutipan/period → paksa **`QUARANTINE`** (tidak boleh auto-`PASS`). |
| **AI-02** | **Numeric Evidence Hanya Cek Keberadaan Digit** — `_evidence_has_number()` hanya pakai regex ada digit; ekstraksi `+$95B` vs kutipan `"$12.54 billion"` tetap `PASS` di Lapisan A. | `ai_validator.py:236-237, 296-297, 396-397` | High | **VALID (pendekatan hybrid).** Untuk `fund_flow`, wajib verifikasi deterministik bahwa nilai absolut `net_flow_usd_b` (skala B/M/亿) muncul di `evidence_quote`; untuk `flow_override`, wajibkan konteks arus dana/asing (bukan hanya harga saham) sambil tetap memakai AI Critic untuk semantik lintas bahasa ID/EN/CN. |
| **AI-03** | **Corroboration Belum Membuktikan Independensi Klaim** — 2 artikel dari domain sama (`reuters.com`) dihitung 2 sitasi; sebaliknya, 2 domain berbeda (mis. Reuters & Bloomberg) bisa saja mengutip 1 press release yang sama. | `ai_validator.py:300-303, 399-406` | High | **100% VALID (diperketat pasca review).** Unique root domain hanyalah **syarat minimum (precondition)**, bukan bukti akhir. **Rencana (P2):** Hitung unique root domain di Lapisan A **dan** wajibkan evaluasi terstruktur atas 6 dimensi klaim: *identitas instrumen, arah arus, nominal & mata uang, periode pelaporan, definisi metrik, dan independensi sumber primer* (bedakan sindikasi vs sumber terpisah). |
| **AI-04** | **Layer C Promotion Bergantung Penuh pada Judge LLM** — `corroborating_url` dari Judge tidak diikat deterministik ke daftar `indep` hasil search. | `ai_validator.py:780-877` | High | **VALID.** **Rencana (P2):** Wajibkan `corroborating_url` exact-match terhadap URL yang ada di `indep` + wajibkan structured boolean checklist (`instrument_match`, `direction_match`, `amount_currency_match`, `period_match`, `metric_match`, `independent_origin`) sebelum Python menerima `PROMOTE_PASS`. |

### C. Adversarial QA & Temuan Bonus

| ID | Temuan | Lokasi Kode | Severity | Hasil Cross-Check |
| :--- | :--- | :--- | :---: | :--- |
| **QA-09** | **Carry-Forward Freshness Tidak Dihitung Ulang** — `prev_inst_map`, `prev_cot`, `prev_tff`, `prev_macro` membawa `is_stale: False` lama meski gagal fetch berhari-hari. | `scheduler.py:97-131, 198-202` | **Critical** | **TERKONFIRMASI RUNTIME (Exp 1).** Lihat spesifikasi model freshness spesifik-sumber di Bagian 2D. |
| **QA-10** | **CFTC 52W/3Y Index dengan Histori Kurang + Label "Persentil"** — `len(rows) < 10` tetap menghasilkan `52w_index` & `3y_index`; rumus Min-Max dilabeli "Indeks Persentil". | `radar_engine.py:592-642, 921-966` | High | **TERKONFIRMASI RUNTIME (Exp 3).** Min-Max 0–100 adalah **Larry Williams COT Index** (bukan rumus salah), namun wajib `>=52` minggu untuk `52W`, `>=156` minggu untuk `3Y` (`None` jika kurang + `history_weeks`), luruskan label Min-Max COT Index, dan tambahkan `empirical_percentile` terpisah. |
| **BONUS-01** | **`flow_override` Belum Memiliki TTL / Expiry** — `updated_at_utc` tersimpan di DB, tetapi `analyze_instrument()` tidak pernah mengecek umurnya. | `radar_engine.py:1546-1549` | **High** | **Ditemukan saat cross-check kode.** **Rencana (P0):** TTL internal berbasis UTC: `>14` hari turun ke `MEDIUM`, `>21–30` hari kedaluwarsa (`STALE`) dan kembali ke netral/COT. |
| **BONUS-02** | **Crash `TypeError` di `evaluate_monitoring_checklist` saat Cold Yahoo Outage** — `.get("opportunity_score", 0)` return `None` (key ada bernilai `None`) sehingga `:.0f` meledakkan seluruh `build_radar_snapshot()`. | `radar_engine.py:2583` | **High (Crash Bug)** | **Ditemukan saat runtime Exp 1.** **Rencana (P0):** Guard `is not None` / fallback aman di seluruh formatter `evaluate_monitoring_checklist()`. |

### D. Arsitektur Freshness Target (Model 3-Timestamp & Threshold Spesifik Sumber)

Evaluasi freshness di Wave 2 **tidak boleh** memakai satu aturan umur tunggal (`date.today()` polos), melainkan wajib membedakan **3 timestamp UTC** dan **threshold per jenis sumber**:

- **3 Timestamp Wajib:**
  - `observed_at` — kapan data/periode pasar sebenarnya berlaku (mis. tanggal trading bar atau tanggal laporan CFTC).
  - `published_at` — kapan sumber resmi/media memublikasikannya (kritis untuk berita & AI Validator).
  - `fetched_at` — kapan sistem kita menariknya (tidak pernah boleh dipakai untuk menyatakan data lama sebagai fresh).
- **Threshold Freshness Spesifik Sumber (UTC):**
  - **OHLCV (Equities/ETF/FX/Crypto):** hari perdagangan & jadwal pasar (`trading_days_stale`, non-kripto vs 24/7 kripto).
  - **CFTC COT & TFF:** jadwal rilis mingguan (hard max `21` hari kalender dari `observed_at`).
  - **Macro Plumbing (FRED / US Treasury / NY Fed / OFR / DefiLlama):** SLA per frekuensi seri (`4–14` hari kalender dari `observed_at`).
  - **Flow Override:** TTL internal (`<=14` hari fresh, `15–21` hari decay ke `MEDIUM`, `>21` hari expired/netral).
  - **Berita / AI Evidence:** umur berdasarkan `published_at` (bukan `fetched_at`); `UNKNOWN_DATE` → `QUARANTINE`.
- **Status Freshness Eksplisit:** `LIVE` | `CARRIED_FORWARD` | `STALE` (Gatekeeper wajib mengecek umur aktual dari `observed_at`, bukan mempercayai flag `is_stale` warisan).

---

## 3. Wave 1.5 — Bukti Eksekusi Runtime (Baseline Reproducible)

Perintah reproduksi (offline, deterministik, dari `global-money-flow-radar/backend`):
```bash
.venv/bin/python ../docs/repro/wave1_5_repro.py
```
**Environment:** `Python 3.12.16` · `pandas 3.1.2` · `Linux` · Commit `c91c4cf`.

### Ringkasan Status Baseline vs Target Pasca-Patch

| Eksperimen | Baseline (`c91c4cf`) | Saat Ini (`dc055a7` · Pasca-P0+P1) | Target Final (Pasca-P2) |
| :--- | :---: | :---: | :---: |
| **Exp 1 — Stale Carry-Forward & Cold Outage** (`QA-09`, `BONUS-02`) | **FAIL** | **PASS** ✅ | **PASS** (0 crash; carry-forward basi → `WAIT — STALE DATA` & `LOW`) |
| **Exp 2 — Momentum Short-History & RS** (`AQ-02`, `AQ-07`) | **FAIL** | **PASS** ✅ | **PASS** (`sma50/sma200 = None` jika bar kurang; confidence turun) |
| **Exp 3 — CFTC History & Min-Max vs Percentile** (`QA-10`) | **FAIL** | **PASS** ✅ | **PASS** (`52W/3Y = None` bila `<52`/`<156` minggu; definisi jelas) |
| **Exp 4 — Bond Math FR0103** (`AQ-04`, `AQ-05`, `AQ-06`, B01–B02) | **FAIL** | **PASS** ✅ | **PASS** (seluruh sub-check YTM, ModDur, Schedule, R:R, Input lulus) |
| **Exp 5 — AI Evidence Validator** (`AI-01`, `AI-02`, `AI-03`) | **FAIL** | **PASS** ✅ *(`b26287d`)* | **PASS** (unknown date, numeric mismatch, same-domain tidak lolos `PASS`) |

### Detail Numerik Baseline vs Pasca-Patch Wave 1.5

1. **Exp 1 — Stale Carry-Forward (`QA-09` + `BONUS-02`) — Baseline `FAIL` → Pasca-P0 (`c57020d`) `PASS` ✅**
   - Seed `GLD` fresh `2026-12-10` (`BUY CANDIDATE`, `HIGH`) & `COT GOLD` `2026-11-15`, lalu 5× gagal fetch pada `2026-12-22`:
   - **Baseline (`c91c4cf`):** `GLD` tetap `is_stale=False`, `confidence=HIGH`, `verdict=BUY CANDIDATE` ❌; `COT GOLD` tetap `is_stale=False` ❌; cold `SLV` outage crash `TypeError: NoneType.__format__` ❌.
   - **Pasca-P0 (`c57020d`):** `GLD` turun ke `is_stale=True`, `data_freshness="STALE"`, `confidence="LOW"`, `verdict="WAIT — STALE DATA"` ✅; `COT GOLD` menjadi `is_stale=True` ✅; cold `SLV` outage 0 crash (`m11` menampilkan `Opp N/A`) ✅.

2. **Exp 2 — Momentum Short-History (`AQ-02` + `AQ-07`) — Baseline `FAIL` → Pasca-P1 (`dc055a7`) `PASS` ✅**
   - **Baseline (`c91c4cf`):** `bars=30` menyalin `ema20=sma50=sma200=97.98` ❌; `bars=100` menyalin `sma200=sma50` ❌; `bars=30 + flow_override` keluar `confidence=HIGH` ❌.
   - **Pasca-P1 (`dc055a7`):** `bars=30` → `sma50=None`, `sma200=None`, `history_status="INSUFFICIENT_HISTORY"` ✅; `bars=100` → `sma200=None` ✅; `bars=30 + flow_override` maupun benchmark absen (`AQ-07`) → `confidence="MEDIUM"` ✅.

3. **Exp 3 — CFTC History (`QA-10`) — Baseline `FAIL` → Pasca-P1 (`dc055a7`) `PASS` ✅**
   - **Baseline (`c91c4cf`):** `n=10` menghasilkan `mm_52w=4.8`, `mm_3y=4.8` ❌; `n=52` menghasilkan `mm_3y=5.0` ❌.
   - **Pasca-P1 (`dc055a7`):** `n=10` → `mm_52w=None`, `mm_3y=None` (`INSUFFICIENT_HISTORY`) ✅; `n=52` → `mm_52w=5.0`, `mm_3y=None` ✅; `n=156` → memisahkan `managed_money_3y_index=5.0` (`MIN_MAX_RANGE_INDEX`) dan `managed_money_3y_percentile=99.4%` ✅.

4. **Exp 4 — Bond Math FR0103 (`AQ-04/05/06`, B01–B08) — Baseline `FAIL` → Pasca-P1 (`dc055a7`) `PASS` ✅**
   - **Near-coupon (`2026-12-22`, Exact Act/Act `n=18, w=0.1304, AI=2.9348%` → YTM `8.199%`, ModDur `6.08y`):**
     - **Pasca-P1:** `YTM = 8.199%` (`diff = +0.0 bps`) ✅ | `ModDur = 6.08y` (`diff = -0.00y`) ✅ | `coupon_count = 18` (`ACT/ACT_ICMA`) ✅.
   - **Mid-coupon (`2026-10-15`, Exact Act/Act `n=18, w=0.5000, AI=1.6875%` → YTM `8.175%`, ModDur `6.26y`):**
     - **Pasca-P1:** `YTM = 8.175%` (`diff = +0.0 bps`) ✅ | `ModDur = 6.26y` (`diff = -0.00y`) ✅.
   - **R:R Horizon (`AQ-06`):** `risk_reward_ratio = 1.42` (`SAME_HORIZON_INSTANT_SHOCK`, full repricing) dipisahkan tegas dari `carry_to_mtm_shock_ratio = 3.58` & `stop_horizon_total_return_net_pct = +3.47%` ✅.
   - **Adversarial Input Validation (`B01`–`B08`):** `clean_price=0`, `coupon=-5%`, `settle>=mat`, non-convergence, `AI` melebihi 1 kupon seluruhnya melempar `ValueError`; horizon melebihi maturity di-clamp aman; yield shock ekstrem stabil ✅.

5. **Exp 5 — AI Evidence Validator (`AI-01/02/03`) — Baseline `FAIL` → Pasca-P2 (`b26287d`) `PASS` ✅**
   - `5A` (`published="fetched"` + 2 URL domain sama `reuters.com` + kutipan harga): Baseline `PASS` ❌ → **Pasca-P0 `QUARANTINE` ✅**
   - `5B` (ekstraksi `+$95.0B` vs kutipan `"$12.54 billion"` + 2 URL `reuters.com`): `PASS` ❌ → **Pasca-P2 (`b26287d`) `QUARANTINE` ✅** (`Inkonsistensi nominal`; Lapisan C otomatis `REJECT`)
   - `5C` (tanggal lama `2026-12-02`, 20 hari): `REJECT` → **`PASS`** ✅
   - `5D` (tanggal rusak `"not-a-valid-date"` pada Tier-1): Baseline `PASS` ❌ → **Pasca-P0 `QUARANTINE` ✅**

---

## 4. Urutan Eksekusi Wave 2 (Dikelompokkan per Batch Kecil)

### P0 — Stabilitas, Keselamatan & Freshness *(CLOSED — Commit `c57020d` · Backend rev `00025-b4x`)*
- [x] **`QA-09` / `W1-03`:** Re-evaluasi freshness berbasis `observed_at` UTC & threshold spesifik sumber pada seluruh carry-forward (`prev_inst_map`, `prev_cot`, `prev_tff`, `prev_macro`); tambahkan `data_freshness` (`LIVE` | `CARRIED_FORWARD` | `STALE`); paksa `WAIT — STALE DATA` & `LOW` bila basi.
- [x] **`BONUS-02`:** Perbaiki crash `TypeError: NoneType.__format__` di `evaluate_monitoring_checklist()` saat instrumen tanpa OHLCV.
- [x] **`W1-01`:** Ubah `verify_mutation_auth()` menjadi **fail-closed** secara default + verifikasi HTTP `401` tanpa token pada **seluruh 16 endpoint mutasi** (ASGI test suite + live Cloud Run probe).
- [x] **`W1-02`:** Pisahkan fallback `10Y–3M` ke key `curve_10y_3m`; jangan pernah menulis ke `curve_10y_2y`.
- [x] **`AI-01`:** Pisahkan `published_at`, `fetched_at`, `UNKNOWN_DATE`; paksa `QUARANTINE` bila tanggal publikasi tidak terverifikasi.
- [x] **`BONUS-01`:** Tambahkan TTL internal berbasis UTC untuk `flow_override` (`>14d` → `MEDIUM`, `>21d` → expired/netral).
- [x] **`AQ-03`:** Ganti fallback `adtv_20d == 0` dari `crowding_risk = 30.0` menjadi konservatif `65.0` + tandai `liquidity_status = "UNKNOWN"`.

### P1 — Quant Mathematical Correctness *(CLOSED — Commit `dc055a7` · Backend rev `00026-std`)*
- [x] **`AQ-02`:** Hapus substitusi `sma50 = ema20` & `sma200 = sma50`; return `None`, normalisasi bobot indikator tersedia, turunkan confidence.
- [x] **`AQ-07`:** Tambahkan `benchmark_available` & `available_horizons` pada RS + penalti confidence jika tidak lengkap.
- [x] **`QA-10`:** Wajibkan `>=52` minggu untuk CFTC `52W` dan `>=156` minggu untuk `3Y` (`None` jika kurang + `history_weeks`), luruskan label Min-Max COT Index, dan tambahkan `empirical_percentile` terpisah.
- [x] **`AQ-04` & `AQ-05`:** Upgrade `calculate_sbn_bond_math()` ke jadwal kupon aktual Act/Act, dirty-price YTM/Duration/Convexity solver (bisection terjamin konvergen), serta validasi adversarial B01–B08.
- [x] **`AQ-06`:** Selaraskan horizon R:R Bond Math (tampilkan same-horizon R:R secara eksplisit + pertahankan instant MTM shock & carry-to-shock terpisah).

### P1.1 — Residual Verification *(Selesai di kode — Commit `b26287d` & `df72668`, menunggu deploy)*
- [x] **`P1.1-01` (`BONUS-01` Residual — Override Timestamp Kosong/Rusak/Masa Depan):** Saat `updated_at_utc` kosong (`None`/`""`), tidak bisa diparse, atau bertanggal masa depan (`> ref_date`), jangan dianggap `FRESH` — tandai `UNKNOWN_TIMESTAMP` / `AGING`, turunkan `evidence_confidence` maksimal `MEDIUM`, dan tambahkan regression test-nya.
- [x] **`P1.1-02` (`AQ-04/05` Residual — Benchmark Independen Bond Math & Guard AI Manual):** Verifikasi `calculate_sbn_bond_math()` terhadap benchmark/library obligasi yang benar-benar terpisah (bukan helper duplikat), dan munculkan warning + provenance eksplisit bila `accrued_interest_pct` manual menyimpang di luar toleransi dari `computed_accrued_interest_pct`.
- [x] **`P1.1-03` (`QA-10` Residual — Guard Urutan Tanggal CFTC):** Sort eksplisit baris CFTC COT & TFF berdasarkan `report_date_as_yyyy_mm_dd DESC` di sisi Python sebelum memakai `series[0]`, agar kebal jika urutan respons Socrata API berubah.
- [x] **`P1.1-04` (`AQ-02` UI Clarity — Tampilkan Kelengkapan Indikator Momentum):** Tampilkan status kelengkapan indikator (`available_trend_indicators` / `history_status`) berdampingan dengan angka Momentum Score di UI agar histori pendek (`<200` bar) tidak disalahartikan sebagai konfirmasi lengkap.

### P2 — Evidence & Corroboration Integrity *(Selesai di kode — Commit `b26287d`, menunggu deploy)*
- [x] **`AI-02`:** Verifikasi deterministik nominal `net_flow_usd_b` di `evidence_quote` (`fund_flow`) dan konteks arus dana/asing pada `flow_override`.
- [x] **`AI-03`:** Terapkan unique root domain sebagai syarat minimum Lapisan A + pemeriksaan 6 dimensi klaim (*instrumen, arah, nominal/mata uang, periode, definisi metrik, independensi sumber primer*).
- [x] **`AI-04`:** Ikat `corroborating_url` Layer C exact-match ke daftar `indep` + wajibkan structured boolean match checklist sebelum `PROMOTE_PASS`.

### P3 — Model Refinement & Modularization *(Selesai di kode — Commit `df72668` & `9021da1`, menunggu deploy; `W1-05` tahap 1)*
- [x] **`AQ-08`:** Kalibrasi `evidence_confidence` multidimensi & hard risk gate pada Gatekeeper (`risk_score >= 80`).
- [x] **`AQ-01`:** Ganti step function `rr_to_score()` ke piecewise linear interpolation halus.
- [x] **`AQ-09`:** Migrasi `compute_atr()` ke Wilder's smoothing (`ewm(alpha=1/window, adjust=False)`) + uji gap/outlier.
- [ ] **`W1-05`:** Modularisasi bertahap `radar_engine.py` & `page.tsx` setelah seluruh regression test P0–P2 hijau. *(Tahap 1 selesai: `radar_engine.py` 3.390 → 428 baris + 6 modul; `page.tsx` 3.5rb → 3.252 baris. Sisa: tiap view di `page.tsx`, `ai_validator.py`, `ai_assistant.py`.)*

### Temuan Baru
- [x] **`NEW-01` (`BONUS-01` Residual — Umur Override Selalu Diperbarui):** `upsert_flow_override()` selalu menulis `updated_at_utc = now`, sehingga login (sinkronisasi Firestore), server start, dan persetujuan karantina membuat data lama tampak `FRESH` dan batas 14/21 hari tidak pernah tercapai. **Perbaikan (`60ea2b5`):** tanggal asli (`updatedAt` / `created_at_utc`) ikut dibawa; saat login & start, data lama tidak menimpa yang lebih baru; tanggal kosong/rusak/masa depan menjadi `UNKNOWN_TIMESTAMP`. *(Selesai di kode, menunggu deploy backend + frontend.)*
- [x] **`NEW-02` (Arus Asing BEI — Basis Pasar Tercampur):** 1D memakai seluruh pasar (−Rp490,88 M, 22 Des), YTD memakai pasar reguler (−Rp133,13 T; pembanding seluruh pasar −Rp105,97 T per 18 Des). **Perbaikan (`8f17c59`):** `foreign_flow.py` membaca basis dari kutipan sumber; hanya seluruh pasar yang diterima. YTD tanpa keterangan pasar harus wajar terhadap angka terverifikasi sebelumnya (maks. Rp1,5 T per hari bursa, minimal Rp2 T). Data campuran yang sudah tersimpan kembali ke acuan seluruh pasar. *(Selesai di kode, menunggu deploy backend + frontend.)*
- [x] **`NEW-03` (Validator Menolak Semua Kandidat):** run 23 Des 2026 menolak 24/24 (0 lolos, 0 karantina). Perbaikan di `ffeeedc`, *menunggu deploy backend + frontend*:
  - **Penyebab:** URL yang ditemukan pencarian bawaan model tidak ada di daftar sitasi, sehingga tanggalnya selalu `FETCHED_AT` (1 keraguan). Kutipan baris tabel seperti `(BBCA) - Rp97,69 miliar` atau sumber `TIER_3` menjadi keraguan kedua, dan 2 keraguan = `REJECT`.
  - **Tanggal & kutipan:** `source_verify.py` membuka halaman sumber (SSRF guard di tiap redirect, maks. 12 halaman, 14 detik), membaca tanggal terbit, dan mengecek kutipannya. Arah baris tabel diambil dari judul/bagian halaman.
  - **Aturan 2 keraguan:** tanggal yang tidak terbaca tidak lagi dihitung, kecuali ada pelanggaran nyata. Item tanpa tanggal tetap tidak pernah `PASS` langsung dari Rule Guard (`AI-01` tetap berlaku).
  - **Penjaga baru:** total kategori/indeks untuk satu ETF (QQQ +$40B), arus sama dari dua penyedia (SoSoValue & Farside −$0,90B), basis pasar arus mingguan BEI, dan sumber berupa halaman depan situs.
  - **UI:** alasan aturan yang menolak kini ditampilkan, plus label `Disetujui manual` / `Ditolak manual`. Sebelumnya item yang disetujui manual tertulis `Ditolak`.
  - **Simulasi ulang 24 item asli:** 7 karantina, 17 ditolak (12 di antaranya bersumber halaman depan situs). Isi halaman disimulasikan; pengambilan halaman berita asli belum diuji live.
  - **Sisa:** data lama tidak dibersihkan otomatis. Override QQQ skor 78 dan entri ganda ETF Bitcoin masih aktif di live.
- [x] **`NEW-04` (IHSG YTD — Basis Salah):** `radar_builders.py` menghitung YTD dari penutupan hari bursa pertama 2026, bukan penutupan terakhir 2025. Live 23 Des 2026: −40,68% (basis tersirat ±8.748), seharusnya −39,99% (5.189,20 vs 8.646,94). Dampak: angka tampilan & AI Brief; ambang checklist (≤ −15%) tidak berubah. *(CLOSED, `fd68d11`)*
- [x] **`NEW-05` (Skor netral sesaat saat server menyala):** Permintaan pertama dilayani sebelum override dimuat (live 23 Des: 0 override, `BBCA` 82 → 50 ±3 detik). **Perbaikan:** Endpoint skor menunggu data tersimpan selesai dimuat; lewat 20 detik → 503, bukan skor netral. *(kode `75c27e6`, sudah live)*
- [x] **`NEW-06` (Bukti override baru hilang):** Kunci karantina override hanya ticker, jadi `BBCA`/`BBRI` 23 Des terbuang karena entri 22 Des sudah PASS. **Perbaikan:** Bukti yang lebih baru tetap masuk karantina, kecuali sumber & statusnya sama. *(kode `75c27e6`, sudah live)*
- [x] **`NEW-07` (Arah kutipan kalah oleh judul):** `BMRI` (paling banyak dibeli) terbaca OUT dari judul "asing net sell". **Perbaikan:** Arah di kutipan selalu menang; "dibeli/dijual bersih" dikenali. *(kode `75c27e6`, sudah live)*
- [x] **`NEW-08` (Duplikat beda nama):** "Global Bonds" −2,22 & emas 0,71 masuk antrean lagi walau sudah tersimpan. **Perbaikan:** Ulangan periode sama dilewati (`skipped_duplicates`); angka sama tetapi periode beda → karantina dengan peringatan. *(kode `75c27e6`, sudah live)*
- [x] **`NEW-09` (Klaim AI Brief):** Arah kurs terbalik; "IHSG +22%" dari judul berita tanpa periode. **Perbaikan:** Aturan arah kurs di prompt (kepatuhan model belum terbukti); persentase IHSG yang tidak cocok snapshot dibuang oleh kode. *(kode `75c27e6`, sudah live)*
- [x] **`NEW-10` (IHSG 1 hari terbalik):** −0,05%, seharusnya +0,05% (5.186,45 → 5.189,20). Angkanya cocok dengan pembanding 21 Des (5.191,83), jadi bar 22 Des diduga hilang di Yahoo. **Perbaikan:** Bila ada celah hari kerja: hari yang hilang diisi dari candle 1 jam, hanya bila cocok dengan dua bar harian yang ada; selain itu kosong. Percobaan pertama (`75c27e6`, `previousClose` Yahoo) GAGAL di live `00031-6dc`: −0,04% karena field itu ikut basi. *(kode `75c27e6`, sudah live)*
- [x] **`NEW-11` (Lolos otomatis dengan angka yang salah):** `TLT` 80 lolos karena angka latar 2 Des ($1,63 M) cocok, padahal kutipannya angka 18 Des dan belum terbaca. **Perbaikan:** Nominal di kutipan harus disebut sumber pembanding; bila tidak terbaca, tetap di karantina. *(kode `00d45a3`, menunggu deploy)*
- [x] **`NEW-12` (AI Brief: order untuk WATCH & istilah kurva):** `MEDC`/`AADI`/`TINS` (WATCH) ikut disarankan pasang order; "steepening" padahal 10Y–2Y menyempit. **Perbaikan:** Setup & ajakan order disaring kode menurut verdict; istilah kurva mengikuti data. *(kode `00d45a3`, menunggu deploy)*
- [x] **`NEW-13` (Jadwal pagi telat):** Jadwal GitHub 07:23 WIB baru menyala 13:25 WIB. **Perbaikan:** Cloud Scheduler 07:53 WIB lewat akun khusus; GitHub jadi cadangan dan dilewati bila hari itu sudah selesai. *(kode `00d45a3`, menunggu deploy)*
- [x] **`NEW-14` (Duplikat nominal kecil):** Arus ETF Ether $0,05 miliar pekan yang sama masuk antrean lagi karena batas minimum $0,1 miliar. **Perbaikan:** Nominal kecil dianggap duplikat bila nilai dan periodenya sama. *(kode `00d45a3`, menunggu deploy)*

### Catatan Metodologi P3
- **`AQ-01`:** Skor pada R:R 1,5 / 2,0 / 2,5 / 3,0 sama dengan tabel PRD v1.1; di antaranya interpolasi linear, di bawah 1,5 menurun ke 20 (R:R 1,0) lalu 0. Ambang gatekeeper (1,5 & 2,0) tidak berubah.
- **`AQ-08`:** Empat dimensi (`price`, `technical`, `flow`, `liquidity`). `LOW` bila harga stale atau ≥3 dimensi lemah; histori pendek & RS parsial dihitung satu dimensi. `risk_score >= 80`, risiko kosong, atau bukti `LOW` menahan `BUY` menjadi `WATCH`, juga untuk instrumen carry-forward dan kalkulator SBN (SBN tenor ~20 tahun ke atas kini `WATCH`).
- **`AQ-09`:** Wilder dengan nilai awal rata-rata 14 TR pertama, bukan TR bar pertama seperti `ewm(adjust=False)` polos, agar satu bar awal tidak mendominasi histori pendek. Level stop/target/entry ikut bergeser.

---

## 5. Wave 2 Verification Protocol & Remediation Ledger

Setiap patch di Wave 2 **wajib** melewati 5 tahap berikut sebelum status diubah menjadi `CLOSED`:

1. **Baseline:** Reproduksi bug/deviasi pada kode sebelum patch (tercatat di `docs/repro/wave1_5_repro.py` atau test suite).
2. **Patch:** Perubahan minimal, fokus pada satu kelompok masalah (dimulai dari batch `P0` terlebih dahulu).
3. **Regression Test:** Jalankan ulang skenario gagal + seluruh existing unit/integration tests (`unittest` / `pytest`).
4. **Independent Verification:** Bandingkan output terhadap benchmark/perhitungan independen (contoh: Act/Act Bond Math benchmark, uji live HTTP `401` endpoint).
5. **Acceptance:** Status menjadi `PASS / CLOSED` **hanya jika** seluruh kriteria terpenuhi tanpa regresi.

### Remediation Tracking Ledger

| ID | Priority | Baseline | Patch Commit | Test Evidence | Independent Review | Final Status |
| :--- | :---: | :---: | :---: | :--- | :---: | :---: |
| **QA-09 / W1-03** | P0 | FAIL (Exp 1) | `c57020d` | `test_p0_hardening.py` (2 tests) + `wave1_5_repro.py` Exp 1 **PASS** | Live snapshot `00025-b4x` (`data_freshness: LIVE`, `data_health: OK`) | **PASS / CLOSED** |
| **BONUS-02** | P0 | FAIL (Exp 1 Crash) | `c57020d` | `test_qa09_and_bonus02_*` + Exp 1 cold `SLV` **PASS** (0 crash) | Live `m11` verified (`GLD Opp 79 \| SLV Opp 83`) | **PASS / CLOSED** |
| **W1-01** | P0 | CONDITIONAL (Code fail-open) | `c57020d` | `test_w1_01_all_16_mutation_endpoints_fail_closed` (16/16 → `401`) | Live Cloud Run probes (`POST /refresh`, `/flows/override`, `/quarantine/clear`, `DELETE /universe/custom/TLKM.JK` → **HTTP 401**) | **PASS / CLOSED** |
| **W1-02** | P0 | FAIL (Code defect) | `c57020d` | `test_w1_02_yahoo_yield_fallback_writes_curve_10y_3m_*` **PASS** | Live snapshot `00025-b4x`: `curve_10y_2y=0.16%` terpisah dari `curve_10y_3m=0.57%` | **PASS / CLOSED** |
| **AI-01** | P0 | FAIL (Exp 5A/5D) | `c57020d` | `test_ai01_unknown_and_fetched_dates_quarantined` + Exp 5A/5D → `QUARANTINE` | `FETCHED_AT` / `UNKNOWN_DATE` tidak pernah auto-`PASS` | **PASS / CLOSED** |
| **BONUS-01** | P0 | FAIL (No TTL) | `c57020d` | `test_bonus01_flow_override_ttl_decay_and_expiry` (2d FRESH / 18d AGING→MEDIUM / 30d STALE→neutral) | Live `BBCA.JK` `flow_freshness: FRESH` *(residual missing/future ts → `P1.1-01`)* | **PASS / CLOSED** |
| **AQ-03** | P0 | FAIL (Fallback 30.0) | `c57020d` | `test_aq03_missing_volume_liquidity_fallback_is_conservative` (`LiqCrowd(65.0)`, `UNKNOWN`, `MEDIUM`) | Live `BBCA.JK` `liquidity_status: VERIFIED` | **PASS / CLOSED** |
| **AQ-02** | P1 | FAIL (Exp 2) | `dc055a7` | `test_aq02_short_history_*` + `wave1_5_repro.py` Exp 2 **PASS** | Live `BBCA.JK` (`history_bars: 240`, `FULL`); `<200` bar → `sma200=None`, `MEDIUM` *(UI label → `P1.1-04`)* | **PASS / CLOSED** |
| **AQ-07** | P1 | FAIL (Exp 2) | `dc055a7` | `test_aq07_relative_strength_*` + Exp 2 **PASS** | Live `BBCA.JK` (`benchmark_available: true`, `["20D","60D","120D"]`); missing bench → `MEDIUM` | **PASS / CLOSED** |
| **QA-10** | P1 | FAIL (Exp 3) | `dc055a7` | `test_qa10_cftc_cot_and_tff_*` + `wave1_5_repro.py` Exp 3 **PASS** | Live `CFTC GOLD` `00026-std` (`160w`, `MIN_MAX_RANGE_INDEX` 31.2 vs `percentile` 50.0%) *(explicit sort guard → `P1.1-03`)* | **PASS / CLOSED** |
| **AQ-04 / AQ-05** | P1 | FAIL (Exp 4 ModDur, Mid-YTM, B01–B02) | `dc055a7` | `test_aq04_05_06_*` + `test_bond_math_adversarial_cases_b01_to_b08` + Exp 4 **PASS** | Live `FR0103` `00026-std` (`n=18`, `AI=2.935%`, `YTM=8.199%`, `ModDur=6.08y`) *(independent lib check & manual AI guard → `P1.1-02`)* | **PASS / CLOSED** |
| **AQ-06** | P1 | FAIL (Exp 4 R:R) | `dc055a7` | `test_aq04_05_06_*` + `test_radar_engine.py` **PASS** | Live `FR0103` `00026-std`: `SAME_HORIZON_INSTANT_SHOCK` R:R `1.42` terpisah dari `carry_to_mtm_shock_ratio` `3.58` & 12M stop return `+3.47%` | **PASS / CLOSED** |
| **P1.1-01** | P1.1 | OPEN (Missing/future `updated_at_utc` → FRESH) | `b26287d` | `TestP11FlowOverrideTimestamp` **PASS** | 8 bentuk timestamp tidak valid → `UNKNOWN_TIMESTAMP` / `MEDIUM`. Live `00028-p5s`: 8 override bertanggal asli → `FRESH` (jalur timestamp rusak hanya dari test) | **PASS / CLOSED** |
| **P1.1-02** | P1.1 | OPEN (Independent Bond lib + manual AI warning) | `b26287d` | `TestP11BondMath` **PASS** | QuantLib: 48 kasus (AI, YTM, Macaulay, ModDur, Convexity) cocok dalam batas pembulatan output. Live `00028-p5s`: FR0103 2035 → `COMPUTED_ACT_ACT_ICMA`, YTM 8,199% | **PASS / CLOSED** |
| **P1.1-03** | P1.1 | OPEN (CFTC explicit `DESC` sort guard) | `b26287d` | `TestP11CftcOrdering` **PASS** | Urutan terbalik & acak → output identik (COT & TFF). Live `00028-p5s`: CFTC GOLD 160 minggu, observasi terbaru 2026-12-16 | **PASS / CLOSED** |
| **P1.1-04** | P1.1 | OPEN (UI momentum completeness label) | `df72668` | `tsc` + `next build` **PASS** (tidak ada unit test frontend) | Dicek di browser (iPhone 13 & desktop) dengan snapshot simulasi: kartu, tabel, grafik, panel detail. Live `00030-cmk`: `BBCA` → "Skor Momentum 66 · Lengkap" (laporan deploy) | **PASS / CLOSED** |
| **AI-02** | P2 | FAIL (Exp 5B) | `b26287d` | `TestAI02NumericEvidence` + Exp 5B **PASS** | Parser nominal EN/ID/CN offline. Sudah live. Run live 23 Des 12:40 UTC: klaim yang tidak didukung kutipan tertahan | **PASS / CLOSED** |
| **AI-03** | P2 | FAIL (Exp 5A/5B) | `b26287d` | `TestAI03Corroboration` **PASS** | Tiap dimensi diuji dapat memblokir; judul saja tidak cukup. Sudah live. Run live 23 Des 12:40 UTC: semua dimensi pembanding tercatat | **PASS / CLOSED** |
| **AI-04** | P2 | OPEN (No URL binding) | `b26287d` | `TestAI04LayerCBinding` **PASS** | Judge di-mock; pengecualian wire bursa resmi dihapus. Sudah live. Run live 23 Des 12:40 UTC: 12 dicek, 0 dipromosikan, 2 ditolak | **PASS / CLOSED** |
| **AQ-08** | P3 | OPEN | `df72668` | `TestAQ08ConfidenceAndRiskGate` **PASS** | Termasuk SBN 30 tahun & carry-forward. Live `00028-p5s`: `evidence_dimensions` 30/30 non-RDPU; FR0103 2055 → `WATCH`, gate `true` | **PASS / CLOSED** |
| **AQ-01** | P3 | OPEN (PRD step fn) | `df72668` | `TestAQ01RRScore` **PASS** | Kontinu & monoton pada R:R 0,01–4,00. Sudah live; angka live belum dihitung ulang secara independen | **LIVE / cek angka independen pending** |
| **AQ-09** | P3 | OPEN (SMA ATR) | `df72668` | `TestAQ09WilderATR` **PASS** | Cocok dengan definisi rekursif; uji gap, outlier, histori pendek. Data sintetis: selisih vs SMA rata-rata 5,5%, maks 16,2%. Sudah live; angka live belum dihitung ulang secara independen | **LIVE / cek angka independen pending** |
| **W1-05** | P3 | OPEN (God files) | `9021da1` | `54/54` + Exp 1–5 **PASS** | 51 definisi AST-identik; snapshot demo identik sebelum/sesudah | **TAHAP 1 PASS (kode) / sisa OPEN** |
| **NEW-01** | P1.1 | FAIL (data 30 hari → `FRESH`) | `60ea2b5` | `test_new01_override_ttl.py` (SQL & JSON store) **PASS** | Test yang sama gagal di kode sebelumnya. Sinkronisasi login di frontend baru lolos `tsc`/build. Live `00028-p5s`: 8 override mempertahankan tanggal asli setelah server start. Sinkronisasi login live (23 Des, ±12:32 UTC): tanggal `QQQ` berubah dari 10:50:43 ke tanggal dokumen tersimpan 10:54:39 UTC, bukan jam login; 7 override lain tetap | **PASS / CLOSED** |
| **NEW-02** | — | FAIL (1D seluruh pasar vs YTD reguler) | `8f17c59` | `test_foreign_flow_basis.py` **PASS** | Memakai kutipan asli run 23 Des 2026. Live `00028-p5s`: YTD −105,97 T (18 Des), basis `ALL`; data campuran tersimpan terabaikan | **PASS / CLOSED** |
| **NEW-03** | — | FAIL (24/24 ditolak, run 23 Des 2026) | `ffeeedc` | `test_new03_source_verify.py` (16 test) **PASS** | Simulasi ulang 24 item asli: 7 karantina, 17 ditolak; UI dicek di iPhone 13 (emulasi) dengan data live. Sudah live; pengambilan halaman berita asli belum terbukti. Run live 23 Des 12:40 UTC: 15 karantina, 11 ditolak; kutipan ditemukan di halaman berita asli | **PASS / CLOSED** |
| **NEW-04** | — | FAIL (−40,68% vs −39,99%) | `fd68d11` | `test_new04_ihsg_ytd.py` (3/3) **PASS** | Dihitung dari penutupan terakhir tahun sebelumnya (`prev_yr_closes.iloc[-1]`, 2025 = `8.646,94`) + fetch `2y` untuk `^JKSE`. Live `00030-p77`: IHSG `5.189,20` → YTD `−39,99%` (`2026-12-23`) | **PASS / CLOSED** |
| **NEW-05** | — | FAIL (live 23 Des 2026) | `75c27e6` | `test_run_23dec_fixes.py` **PASS** | Endpoint skor menunggu data tersimpan selesai dimuat; lewat 20 detik → 503, bukan skor netral. Live `00031-6dc` & `00032-9zj`: 8 override termuat pada tes setelah deploy; kondisi server baru menyala belum diuji terpisah | **PASS / CLOSED** |
| **NEW-06** | — | FAIL (live 23 Des 2026) | `75c27e6` | `test_run_23dec_fixes.py` **PASS** | Bukti yang lebih baru tetap masuk karantina, kecuali sumber & statusnya sama. Sudah live. Run 24 Des: bukti baru `BTC`/`ETH`/`QQQ` tetap masuk karantina walau entri lama sudah disetujui | **PASS / CLOSED** |
| **NEW-07** | — | FAIL (live 23 Des 2026) | `75c27e6` | `test_run_23dec_fixes.py` **PASS** | Arah di kutipan selalu menang; "dibeli/dijual bersih" dikenali. Sudah live. Run 24 Des: `BMRI` net buy terbaca IN pada artikel berjudul net sell | **PASS / CLOSED** |
| **NEW-08** | — | FAIL (live 23 Des 2026) | `75c27e6` | `test_run_23dec_fixes.py` **PASS** | Ulangan periode sama dilewati (`skipped_duplicates`); angka sama tetapi periode beda → karantina dengan peringatan. Sudah live. Run 24 Des: 1 ulangan dilewati; sisa kasus nominal kecil dilanjutkan di `NEW-14` | **PASS / CLOSED** |
| **NEW-09** | — | FAIL (live 23 Des 2026) | `75c27e6` | `test_run_23dec_fixes.py` **PASS** | Aturan arah kurs di prompt (kepatuhan model belum terbukti); persentase IHSG yang tidak cocok snapshot dibuang oleh kode. Sudah live. Run 24 Des: arah kurs benar, tidak ada klaim IHSG tanpa periode | **PASS / CLOSED** |
| **NEW-10** | — | FAIL (live 23 Des 2026) | `75c27e6` | `test_run_23dec_fixes.py` **PASS** | Bila ada celah hari kerja: hari yang hilang diisi dari candle 1 jam, hanya bila cocok dengan dua bar harian yang ada; selain itu kosong. Percobaan pertama (`75c27e6`, `previousClose` Yahoo) GAGAL di live `00031-6dc`: −0,04% karena field itu ikut basi. `285bfae` live `00032-9zj`: +0,05% dibanding 22 Des. Data Yahoo asli: bar harian 22 Des null, candle 1 jam 5.186,45 | **PASS / CLOSED** |
| **NEW-11** | — | FAIL (live 24 Des 2026) | `00d45a3` | `test_run_24dec_fixes.py` **PASS** | Nominal di kutipan harus disebut sumber pembanding; bila tidak terbaca, tetap di karantina | **PASS (kode) / verifikasi live pending** |
| **NEW-12** | — | FAIL (live 24 Des 2026) | `00d45a3` | `test_run_24dec_fixes.py` **PASS** | Setup & ajakan order disaring kode menurut verdict; istilah kurva mengikuti data | **PASS (kode) / verifikasi live pending** |
| **NEW-13** | — | FAIL (live 24 Des 2026) | `00d45a3` | `test_run_24dec_fixes.py` **PASS** | Cloud Scheduler 07:53 WIB lewat akun khusus; GitHub jadi cadangan dan dilewati bila hari itu sudah selesai | **PASS (kode) / verifikasi live pending** |
| **NEW-14** | — | FAIL (live 24 Des 2026) | `00d45a3` | `test_run_24dec_fixes.py` **PASS** | Nominal kecil dianggap duplikat bila nilai dan periodenya sama | **PASS (kode) / verifikasi live pending** |
