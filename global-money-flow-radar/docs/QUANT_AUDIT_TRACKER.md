# QUANT — Independent Audit & Hardening Tracker

- **Repository:** `DtsA14/Quant-` (`global-money-flow-radar`)
- **Branch:** `main`
- **Audit Date:** 22 Desember 2026
- **Baseline Commit:** `c91c4cf` (Backend rev `00024-m9n`, Frontend rev `00029-m64`)
- **Audit Scope:** Quant Engine (`radar_engine.py`), Scheduler & Carry-Forward (`scheduler.py`), Authentication (`auth.py`), AI Multi-Layer Validator (`ai_validator.py`), Regression Tests (`test_radar_engine.py`)
- **Current Verdict:** **NOT YET DECISION-GRADE** *(Wave 1 + Wave 1 Deep + Wave 1.5 Runtime Reproduction selesai; perbaikan Wave 2 siap dieksekusi)*

---

## Ringkasan Eksekutif

Dokumen ini melacak seluruh temuan audit independen (**Wave 1** & **Wave 1 Deep**), hasil verifikasi silang terhadap source code & konfigurasi Cloud Run aktual, bukti eksekusi runtime (**Wave 1.5 — 5/5 Eksperimen Reproduksi FAIL + 2 temuan bonus**), serta backlog perbaikan berprioritas (`P0` → `P3`).

> **Prinsip utama:** Risiko terbesar bukan dashboard menampilkan `WAIT` padahal seharusnya `BUY`, melainkan menampilkan **`BUY CANDIDATE` dengan `HIGH confidence`** saat data pendukung sudah kedaluwarsa, tidak lengkap, atau belum terverifikasi.

---

## 1. Wave 1 — Initial Repository Audit (Findings 01–05)

| ID | Temuan | Lokasi Kode | Severity | Status Verifikasi Kode & Produksi | Keputusan Engineering |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **W1-01** | **Potential Auth Bypass (Fail-Open)** — Jika `FIREBASE_PROJECT_ID` dan `ADMIN_API_KEY` sama-sama kosong, `verify_mutation_auth()` return `None` untuk 16 endpoint mutasi. | `backend/app/auth.py:141-144`<br>`backend/app/main.py` | High (Conditional) | **Kode: VALID.**<br>**Cloud Run Live: AMAN** (`FIREBASE_PROJECT_ID` & `OWNER_EMAIL` terpasang aktif + GitHub OIDC RS256 `refs/heads/main`). Bukan eksploit aktif saat ini. | **P0 — Fix.** Ubah default menjadi **fail-closed** (`401/503` jika auth tidak dikonfigurasi), kecuali flag lokal eksplisit `ALLOW_UNAUTHENTICATED_LOCAL_DEV=true`. |
| **W1-02** | **Yield Curve Fallback Salah Label & Definisi** — Fallback Yahoo mengurangkan `ust_10y - ust_3m`, tetapi disimpan ke key `curve_10y_2y` dengan metric ID `curve_10y_3m`. | `backend/app/scheduler.py:178-183`<br>`backend/app/radar_engine.py:2379-2384`<br>`frontend/src/app/page.tsx:1004` | High (Confirmed Bug) | **100% VALID.** Normalnya US Treasury/FRED mengisi `10Y-2Y` asli (`radar_engine.py:729-735`), namun jika keduanya gagal, `10Y-3M` menyamar sebagai `Kurva 10Y–2Y` dan memicu inversi checklist `m1`. | **P0 — Fix.** Pisahkan murni ke key `curve_10y_3m`; jangan pernah menulis `10Y-3M` ke `curve_10y_2y`. |
| **W1-03** | **Stale Data Carry-Forward** — Snapshot lama dipertahankan saat API timeout tanpa jaminan re-evaluasi umur di seluruh downstream scoring. | `backend/app/scheduler.py:97-131, 198-202` | Critical (naik dari High setelah Wave 1.5) | **TERKONFIRMASI RUNTIME.** Guard `is_stale` sebenarnya sudah ada di `analyze_instrument` & `build_data_health_audit`, **tetapi** carry-forward `prev_inst_map` & `prev_cot` menyalin objek mentah beserta `is_stale: False` lama! | **P0 — Fix.** Hitung ulang umur terhadap `date.today()`, pisahkan status `LIVE` / `CARRIED_FORWARD` / `STALE`, dan paksa downgrade ke `WAIT — STALE DATA` / `LOW` bila basi. |
| **W1-04** | **Test Coverage Belum Sebanding Kompleksitas** — Baru ada 1 file test (312 baris, 8 test case). | `backend/tests/test_radar_engine.py` | Medium–High | **100% VALID.** Belum ada test auth, kegagalan scheduler/carry-forward, regression quant formula, Bond Math adversarial, maupun API integration. | **P1 — Fix.** Tambah regression & adversarial test suite bersamaan dengan tiap perbaikan P0–P2. |
| **W1-05** | **God Files & Maintainability** — `radar_engine.py` (125 KB), `ai_validator.py` (58 KB), `ai_assistant.py` (48 KB), `main.py` (29 KB), `page.tsx` (169 KB). | Multi-file | Medium | **VALID secara ukuran.** | **P3 — Tunda / Bertahap.** Jangan refactor besar sebelum P0–P2 selesai dan regression test menjadi jaring pengaman. |

---

## 2. Wave 1 Deep — Bedah Formula Quant, AI Validator & Adversarial QA

### A. Deep Quant Audit (`backend/app/radar_engine.py`)

| ID | Temuan | Lokasi Kode | Severity | Hasil Cross-Check & Kalibrasi |
| :--- | :--- | :--- | :---: | :--- |
| **AQ-01** | **RR Score Discontinuity** — Step function keras (`1.49 -> 20`, `1.50 -> 50`, `1.99 -> 50`, `2.00 -> 75`). | `radar_engine.py:1270-1284` | Medium | **VALID** (sesuai tabel PRD v1.1 awal, bukan bug fatal). **Rencana (P3):** Ganti ke piecewise linear interpolation halus (`0->0`, `1.0->20`, `1.5->50`, `2.0->75`, `2.5->85`, `3.0->95`, `>=4.0->100`). |
| **AQ-02** | **Short-History Trend Inflation** — Fallback `sma50 = ema20` dan `sma200 = sma50` saat bar `< 50` / `< 200` menggandakan skor trend pada instrumen baru (IPO). | `radar_engine.py:1461-1491` | High | **100% VALID.** Aman untuk 24 ticker inti (`1y` ~250 bar), tapi langsung bocor di saham IPO baru / histori pendek. **Rencana (P1):** Set `None` bila bar kurang, normalisasi bobot hanya untuk indikator tersedia, dan turunkan `evidence_confidence`. |
| **AQ-03** | **Liquidity Fallback Terlalu Optimistis** — Saat `adtv_20d == 0` (volume hilang), `crowding_risk` jatuh ke `30.0` (lebih aman dari saham likuiditas rendah `60.0` & menengah `35.0`). | `radar_engine.py:1600-1604` | Medium | **100% VALID (terbalik).** **Rencana (P0/P1):** Jika ADTV kosong/0 (non-preservasi/non-COT), set `crowding_risk = 65.0`, tandai `liquidity_unknown`, dan turunkan confidence. |
| **AQ-04** | **Bond Math: Accrued Interest Tidak Masuk YTM Solver** — `dirty_price_pct` dihitung, tetapi YTM, Macaulay Duration & Convexity diselesaikan memakai `clean_price_pct`. | `radar_engine.py:1121-1155` | High | **100% VALID.** **Rencana (P1):** Selesaikan YTM, Macaulay Duration, Modified Duration, dan Convexity terhadap **dirty price** pada jadwal kupon aktual. |
| **AQ-05** | **Bond Math: Simplified Coupon Schedule & Validasi Input** — `n_periods = max(1, int(round(years_to_mat * freq)))` mengabaikan tanggal kupon aktual, fractional stub period, dan Act/Act. Selain itu `clean_price=0` crash `ZeroDivisionError` dan kupon negatif diterima tanpa error. | `radar_engine.py:1113-1131` | High | **100% VALID.** Pada FR0103 (22 Des 2026), jadwal asli punya **18 kupon** (`w=0.1304`), bukan `17` periode bulat — membuat ModDur melenceng `+0.16` tahun. **Rencana (P1):** Generate jadwal kupon mundur dari `maturity_date`, pakai fractional Act/Act, auto-compute AI bila tidak diisi, dan validasi ketat (`clean_price > 0`, `coupon >= 0`, `horizon <= maturity`, konvergensi bisection/Newton). |
| **AQ-06** | **Bond Math: R:R Membandingkan Horizon Berbeda** — Pembilang memakai Total Return 12 bulan (carry + cap gain), penyebut memakai instant MTM shock tanpa carry. | `radar_engine.py:1165-1175` | High | **VALID (dengan kalibrasi).** Shock MTM instan tetap penting ditampilkan sebagai alarm stress jangka pendek, namun R:R utama harus sepadan horizon. **Rencana (P1):** Hitung & tampilkan eksplisit **same-horizon R:R** (12M total return vs 12M stress / instant price-to-price) sambil tetap mempertahankan `stop_mtm_drawdown_pct` sebagai metrik stress terpisah. |
| **AQ-07** *(tambahan)* | **Relative Strength Tanpa Benchmark / Histori Pendek** — `bench_close is None` menghasilkan `rs_composite_score = 50.0` tanpa flag atau penalti confidence; 20D saja dinormalisasi jadi 100%. | `radar_engine.py:1237-1267` | Medium–High | **100% VALID.** **Rencana (P1):** Tambahkan `benchmark_available` & `available_horizons`, turunkan `evidence_confidence` jika benchmark absen atau horizon `< 3`. |
| **AQ-08** *(tambahan)* | **Evidence Confidence & Gatekeeper Risk Gate** — `confidence` hanya cek umur OHLCV & `Default netral`; Gatekeeper belum menjadikan `risk_score` ekstrem sebagai hard gate. | `radar_engine.py:1607-1633` | High | **VALID (dengan kalibrasi).** **Rencana (P0/P3):** Jadikan `evidence_confidence` multidimensi (price freshness, flow freshness, indicator completeness, benchmark/liquidity availability, carried-forward). Tambahkan hard risk gate wajar (mis. `risk_score >= 80` blokir/cap `BUY` menjadi `WATCH`). |
| **AQ-09** *(tambahan)* | **ATR SMA vs Wilder Smoothing** — `compute_atr` memakai `tr.rolling(window).mean()` alih-alih Wilder's EWM (`alpha = 1/window`). | `radar_engine.py:1229-1234` | Medium | **VALID (minor, deviasi tipikal 2–5%).** **Rencana (P3):** Migrasi ke Wilder's smoothing agar konsisten dengan standar TradingView/Stockbit + uji edge case gap/outlier. |

### B. AI & Data Integrity Audit (`backend/app/ai_validator.py`)

| ID | Temuan | Lokasi Kode | Severity | Hasil Cross-Check & Kalibrasi Praktis |
| :--- | :--- | :--- | :---: | :--- |
| **AI-01** | **Unknown Publication Date Dianggap Fresh (`0` hari)** — `_parse_age_days("")` atau `"fetched"` return `0`; tanggal rusak return `None` lalu lolos guard. | `ai_validator.py:218-233, 279-285, 388-394` | High | **VALID, TAPI JANGAN LANGSUNG `REJECT`.** Hasil DeepSeek Web Search kadang tidak memuat header `published` (tanggalnya ada di dalam kutipan). **Kalibrasi (P0):** Pisahkan `PUBLISHED_AT`, `FETCHED_AT`, `UNKNOWN_DATE`. Jika `UNKNOWN_DATE` dan tidak ada tanggal valid di kutipan/period → paksa **`QUARANTINE`** (tidak boleh auto-`PASS`). |
| **AI-02** | **Numeric Evidence Hanya Cek Keberadaan Digit** — `_evidence_has_number()` hanya pakai regex ada angka; ekstraksi `+$95B` padahal kutipan `"$12.54 billion"` tetap `PASS` di Lapisan A. | `ai_validator.py:236-237, 296-297, 396-397` | High | **VALID, PAKAI PENDEKATAN HYBRID.** Jangan mengganti AI Critic menjadi 100% regex (rapuh lintas bahasa ID/EN/CN seperti `"Rp630,54 M"` vs `"335.6亿美元"`). **Kalibrasi (P2):** Untuk `fund_flow`, wajib verifikasi deterministik bahwa nilai absolut `net_flow_usd_b` (skala B/M/亿) muncul di `evidence_quote`; untuk `flow_override`, wajibkan kata kunci arus asing/flow (bukan sekadar harga saham) di kutipan. |
| **AI-03** | **Corroboration Menghitung Artikel dari Domain Sama** — 2 artikel dari `reuters.com` dihitung `corroborating = 2` sebagai sitasi independen. | `ai_validator.py:300-303, 399-406` | High | **100% VALID.** **Rencana (P2):** Hitung corroboration berdasarkan **unique root domain** (`_root_domain(url)`), bukan jumlah artikel mentah. |
| **AI-04** | **Layer C Promotion Bergantung Penuh pada Judge LLM** — `corroborating_url` dari Judge tidak diikat deterministik ke daftar `indep` yang ditemukan search. | `ai_validator.py:780-877` | High | **VALID.** **Rencana (P2):** Wajibkan `corroborating_url` exact-match terhadap URL yang benar-benar ada di `indep` (anti-halusinasi URL) + wajibkan Judge mengisi structured boolean checklist (`ticker_match`, `direction_match`, `period_match`, `amount_consistent`) yang seluruhnya harus `true` agar Python menerima `PROMOTE_PASS`. |

### C. Adversarial QA & Temuan Bonus dari Cross-Check

| ID | Temuan | Lokasi Kode | Severity | Hasil Cross-Check |
| :--- | :--- | :--- | :---: | :--- |
| **QA-09** | **Carry-Forward Freshness Tidak Dihitung Ulang** — `prev_inst_map`, `prev_cot`, `prev_tff`, `prev_macro` membawa flag `is_stale: False` lama meski gagal fetch berhari-hari. | `scheduler.py:97-131, 198-202` | **Critical** | **TERKONFIRMASI RUNTIME (Exp 1).** Lihat detail di Bagian 3. |
| **QA-10** | **CFTC 52W/3Y Index dengan Histori Kurang + Label "Persentil"** — `len(rows) < 10` tetap menghitung `52w_index` & `3y_index`; rumus Min-Max `(x-min)/(max-min)*100` dilabeli "Indeks Persentil". | `radar_engine.py:592-642, 921-966` | High | **TERKONFIRMASI RUNTIME (Exp 3).** **Kalibrasi:** Min-Max 0–100 adalah standar **Larry Williams COT Index** (bukan rumus salah), namun wajib syarat minimum `>=52` minggu untuk `52W` dan `>=156` minggu untuk `3Y` (kalau kurang → `None` + `history_weeks`), luruskan label Min-Max COT Index, dan boleh tambahkan `empirical_percentile` terpisah. |
| **BONUS-01** | **`flow_override` Belum Memiliki TTL / Expiry** — `updated_at_utc` tersimpan di DB, tetapi `analyze_instrument()` tidak pernah mengecek umurnya. Override `POSITIVE (82)` bisa aktif selamanya tanpa berita baru. | `radar_engine.py:1546-1549` | **High** | **Ditemukan saat cross-check kode.** **Rencana (P0):** Jika umur `flow_override > 14` hari → turunkan confidence ke `MEDIUM`; jika `> 21–30` hari → anggap kedaluwarsa (`STALE`), kembali ke default netral/COT agar berita bulan lalu tidak terus memicu `BUY`. |
| **BONUS-02** | **Crash `TypeError` di `evaluate_monitoring_checklist` saat Cold Yahoo Outage** — `.get("opportunity_score", 0)` mengembalikan `None` (karena key ada bernilai `None`) sehingga `:.0f` meledakkan seluruh `build_radar_snapshot()`. | `radar_engine.py:2583` (dan cek pola serupa di checklist) | **High (Crash Bug)** | **Ditemukan saat runtime Exp 1.** **Rencana (P0):** Gunakan `(val or 0)` / guard `is not None` di seluruh format string `evaluate_monitoring_checklist()`. |

---

## 3. Wave 1.5 — Bukti Eksekusi Runtime (5 Eksperimen Reproduksi)

Dijalankan terhadap kode aktual (`c91c4cf`) pada **22 Desember 2026**. **Hasil: 5/5 FAIL (seluruh cacat utama terkonfirmasi secara numerik).**

### Exp 1 — Stale Data Carry-Forward (`QA-09` + `BONUS-02`) — **FAIL**
- **Skenario:** Seed `GLD` fresh pada `2026-12-10` (`verdict = BUY CANDIDATE`, `confidence = HIGH`) dan `COT GOLD` bertanggal `2026-11-15`, lalu simulasikan 5× kegagalan fetch berturut-turut pada `2026-12-22`.
- **Expected:** `GLD` (umur 12 hari kalender) turun ke `is_stale = True`, `confidence = LOW`, `verdict = "WAIT — STALE DATA"`; `COT GOLD` (umur 37 hari > 21 hari) menjadi `is_stale = True`.
- **Actual:**
  - `GLD`: `is_stale = False`, `confidence = HIGH`, `verdict = "BUY CANDIDATE (PULLBACK/CONDITIONAL)"` ❌
  - `COT GOLD`: `is_stale = False` ❌
  - **Bonus Crash (`BONUS-02`):** Saat `SLV` belum ada di cache dan Yahoo outage total → `build_radar_snapshot()` crash `TypeError: unsupported format string passed to NoneType.__format__` di `radar_engine.py:2583` ❌

### Exp 2 — Momentum & Short-History Trend Inflation (`AQ-02` + `AQ-07`) — **FAIL**
- **Skenario:** Potong series uptrend yang sama ke panjang `30`, `50`, `100`, dan `200` bar.
- **Expected:** Pada `< 50` bar, `sma50` & `sma200` harus `None` (tidak menyalin `ema20`); pada `< 200` bar, `sma200` harus `None` dan `evidence_confidence` tidak boleh `HIGH`.
- **Actual:**
  - `bars = 30`: `ema20 = 97.98`, `sma50 = 97.98`, `sma200 = 97.98` (identik 3-3nya) → `momentum_score = 66.7` ❌
  - `bars = 50`: `sma50 = 95.21`, `sma200 = 95.21` (`sma200 == sma50`) → `momentum_score = 66.7` ❌
  - `bars = 100`: `sma50 = 95.21`, `sma200 = 95.21` → `momentum_score = 75.0` (sama persis dengan `200` bar) ❌
  - `bars = 30` + `flow_override`: `evidence_confidence = HIGH` ❌

### Exp 3 — CFTC History Length & Min-Max vs Percentile (`QA-10`) — **FAIL**
- **Skenario:** Berikan `10`, `52`, dan `156` minggu observasi dengan 1 outlier ekstrem (`1000.0` di antara `0..39`, nilai terbaru `50.0`).
- **Expected:** `n = 10` → `52W = None`, `3Y = None`; `n = 52` → `3Y = None`.
- **Actual:**
  - `n = 10`: `mm_52w_index = 4.8`, `mm_3y_index = 4.8` ❌
  - `n = 52`: `mm_52w_index = 5.0`, `mm_3y_index = 5.0` ❌
  - `n = 156`: Min-Max Index = **`5.0`** vs True Empirical Percentile Rank = **`99.4%`** (bukti perbedaan definisi signifikan saat ada outlier ekstrem).

### Exp 4 — Bond Math FR0103 Exact Comparison (`AQ-04`, `AQ-05`, `AQ-06`) — **FAIL**
- **Skenario:** FR0103 (kupon `6.75%` semiannual 15 Jan & 15 Jul, jatuh tempo `2035-07-15`, settlement `2026-12-22`, clean price `91.20%`).
- **Independent Exact Act/Act Dirty-Price Benchmark:** `18` kupon aktual, fractional `w = 0.1304`, AI `2.9348%`, Dirty `94.1348%` → **Exact YTM = `8.199%`**, **Exact ModDur = `6.08` thn**.
- **Actual (`calculate_sbn_bond_math` sekarang, `n = 17` bulat, clean-price solver):**
  - `ytm_gross_pct = 8.208%` (deviasi `+0.9 bps` pada 22 Des; berpotensi lebih lebar di tengah periode kupon) ❌
  - `modified_duration_yrs = 6.24` thn (deviasi **`+0.16` tahun**) ❌
  - Mixed-horizon R:R = **`3.53`** vs same-horizon instant price-to-price R:R (`-75 bps` net / `+50 bps`) = **`1.35`** ❌
  - `clean_price = 0` → crash `ZeroDivisionError` (bukan `ValueError`) ❌
  - `coupon_rate = -5.0%` → **diterima tanpa error** ❌

### Exp 5 — AI Evidence Validator (`AI-01`, `AI-02`, `AI-03`) — **FAIL**
- **Case 5A** (`published = "fetched"` + 2 URL dari domain sama `reuters.com` + kutipan harga `"BBCA naik 2% kemarin di harga 5950"`):
  - **Actual:** `PASS` (`corroborating = 2`) | **Expected:** `QUARANTINE` ❌
- **Case 5B** (Ekstraksi salah `+$95.0B` vs kutipan `"$12.54 billion"` + 2 URL `reuters.com`):
  - **Actual:** `PASS` di Lapisan A | **Expected:** `QUARANTINE` / `REJECT` ❌
- **Case 5C** (Tanggal lama `2026-12-02`, 20 hari):
  - **Actual:** `REJECT` | **Expected:** `REJECT` ✅
- **Case 5D** (Tanggal rusak `"not-a-valid-date"` pada Tier-1 `idx.co.id`):
  - **Actual:** `PASS` | **Expected:** `QUARANTINE` ❌

---

## 4. Prioritized Action Backlog (Wave 2 Hardening)

### P0 — Immediate (Data Freshness, Crash Fix & Security)
- [ ] **`QA-09` / `W1-03`:** Hitung ulang `is_stale` terhadap `date.today()` untuk seluruh objek carry-forward (`prev_inst_map`, `prev_cot`, `prev_tff`, `prev_macro`), tambahkan tag `data_freshness` (`LIVE` | `CARRIED_FORWARD` | `STALE`), dan paksa `verdict = "WAIT — STALE DATA"` & `confidence = "LOW"` jika melewati batas umur (`scheduler.py`, `radar_engine.py`).
- [ ] **`BONUS-01`:** Tambahkan TTL/expiry untuk `flow_override` berbasis `updated_at_utc` (>14 hari → `MEDIUM` confidence, >21–30 hari → kedaluwarsa/netral) (`radar_engine.py`).
- [ ] **`BONUS-02`:** Perbaiki crash `NoneType.__format__` pada `evaluate_monitoring_checklist()` saat instrumen tanpa OHLCV (`radar_engine.py:2583` & seluruh formatter terkait).
- [ ] **`W1-02`:** Pisahkan fallback `10Y–3M` ke key `curve_10y_3m`; jangan pernah menulis ke `curve_10y_2y` (`scheduler.py:178-183`).
- [ ] **`W1-01`:** Jadikan `verify_mutation_auth()` **fail-closed** secara default kecuali flag eksplisit lokal (`auth.py`, `config.py`).
- [ ] **`AI-01`:** Bedakan `PUBLISHED_AT`, `FETCHED_AT`, `UNKNOWN_DATE`; paksa `QUARANTINE` bila tanggal tidak terverifikasi di metadata maupun kutipan (`ai_validator.py`).
- [ ] **`AQ-03`:** Ubah fallback ADTV=0 dari `crowding_risk = 30.0` menjadi konservatif `65.0` + tandai `liquidity_unknown` (`radar_engine.py`).

### P1 — Quant Mathematical Correctness
- [ ] **`AQ-04` & `AQ-05`:** Upgrade `calculate_sbn_bond_math()` ke jadwal kupon aktual (mundur dari `maturity_date`), Act/Act fractional period, dirty-price YTM solver (Newton + bisection fallback), durasi/konveksitas berbasis dirty price, serta validasi adversarial (`clean_price > 0`, `coupon >= 0`, `horizon <= maturity`, `accrued_interest` wajar).
- [ ] **`AQ-06`:** Selaraskan horizon R:R Bond Math (tampilkan same-horizon R:R secara eksplisit + pertahankan instant MTM shock sebagai metrik stress terpisah).
- [ ] **`AQ-02` & `AQ-07`:** Hapus fallback `sma50 = ema20` dan `sma200 = sma50`; return `None` + normalisasi bobot indikator tersedia + `benchmark_available` & `available_horizons` pada RS + penalti `evidence_confidence`.
- [ ] **`QA-10`:** Wajibkan `>= 52` observasi untuk CFTC `52W` dan `>= 156` untuk `3Y` (kalau kurang → `None` + `history_weeks`), luruskan terminologi Min-Max COT Index, dan tambahkan `empirical_percentile` secara eksplisit.
- [ ] **`W1-04`:** Bangun automated regression & adversarial test suite (`backend/tests/`) yang mencakup seluruh 5 eksperimen Wave 1.5, auth fail-closed, yield curve fallback, Bond Math B01–B08, dan `BONUS-01/02`.

### P2 — AI Evidence & Corroboration Integrity
- [ ] **`AI-02`:** Verifikasi deterministik bahwa nominal `net_flow_usd_b` muncul di `evidence_quote` (skala B/M/亿) untuk `fund_flow`, dan kutipan `flow_override` mengandung konteks arus dana/asing (bukan hanya harga saham).
- [ ] **`AI-03`:** Hitung corroboration berdasarkan **unique root domain**, bukan jumlah artikel mentah.
- [ ] **`AI-04`:** Ikat `corroborating_url` Layer C secara exact-match ke daftar `indep` + wajibkan structured match checklist (`ticker_match`, `direction_match`, `period_match`, `amount_consistent`) sebelum Python menerima `PROMOTE_PASS`.

### P3 — Model Refinement & Modularization
- [ ] **`AQ-08`:** Kalibrasi `evidence_confidence` multidimensi & tambahkan hard risk gate pada Gatekeeper (mis. `risk_score >= 80`).
- [ ] **`AQ-01`:** Ganti step function `rr_to_score()` menjadi piecewise linear interpolation halus.
- [ ] **`AQ-09`:** Migrasi `compute_atr()` ke Wilder's smoothing (`ewm(alpha=1/window, adjust=False)`) + dokumentasi metodologi.
- [ ] **`W1-05`:** Modularisasi bertahap `radar_engine.py` & `page.tsx` **setelah** regression test suite lengkap dan hijau.

---

## 5. Acceptance Criteria (Menuju Status `DECISION-GRADE`)

1. **Freshness:** Data carry-forward melewati batas umur tidak pernah menghasilkan `HIGH confidence` atau `BUY CANDIDATE` (Exp 1 **PASS**).
2. **No Cold-Start Crash:** Total outage Yahoo/CFTC/FRED menghasilkan snapshot terdegradasi yang aman tanpa exception (`BONUS-02` **PASS**).
3. **Momentum & RS Honesty:** Indikator yang historinya belum cukup tidak disubstitusi oleh indikator lebih pendek dan menurunkan confidence (Exp 2 **PASS**).
4. **CFTC Integrity:** Indeks `52W` / `3Y` hanya keluar jika observasi mencukupi, dengan definisi Min-Max vs Empirical Percentile yang jujur (Exp 3 **PASS**).
5. **Bond Math Precision:** YTM dan Modified Duration FR0103 cocok dalam toleransi `< 1 bps` / `< 0.02` thn terhadap independent Act/Act benchmark; seluruh adversarial cases B01–B08 tertangani bersih (Exp 4 **PASS**).
6. **AI Validator & Layer C:** Unknown date masuk `QUARANTINE`, angka salah terblokir di Lapisan A, corroboration wajib lintas domain unik, dan Layer C URL terikat deterministik (Exp 5 **PASS**).
7. **Auth & Yield Curve:** Endpoint mutasi fail-closed by default; `curve_10y_3m` tidak pernah menyamar menjadi `curve_10y_2y`.
8. **Automated Regression:** Seluruh skenario di atas lulus 100% di `unittest` / `pytest`.
