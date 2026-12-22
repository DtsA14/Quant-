"""Bond Math Act/Act ICMA untuk SBN seri FR."""

from __future__ import annotations

import calendar
import math
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from app.radar_freshness import (
    ACCRUED_INTEREST_TOLERANCE_PCT,
    RISK_GATE_THRESHOLD,
    apply_buy_guards,
    clamp,
)


def _shift_months(d: date, delta_months: int) -> date:
    """Menggeser tanggal secara akurat sebanyak delta_months bulan dengan clamp akhir bulan."""
    total_m = (d.year * 12 + (d.month - 1)) + delta_months
    y, m0 = divmod(total_m, 12)
    m = m0 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(d.day, last_day))


def calculate_sbn_bond_math(
    series_code: str,
    clean_price_pct: float,
    coupon_rate_pct: float,
    maturity_date_str: str,
    settlement_date_str: str,
    tax_rate: float = 0.10,
    target_yield_bps: float = -75.0,
    stop_yield_bps: float = 50.0,
    freq: int = 2,
    horizon_months: int = 12,
    accrued_interest_pct: Optional[float] = None,
    foreign_holding_idr_t: Optional[float] = None,
    foreign_mom_change_idr_t: Optional[float] = None,
    source_url: str = "https://www.djppr.kemenkeu.go.id/",
) -> Dict[str, Any]:
    """
    Kalkulator Bond Math presisi (Act/Act ICMA) untuk obligasi kupon tetap (SBN seri FR).
    - AQ-04/AQ-05: Jadwal kupon aktual mundur dari tanggal jatuh tempo, fractional period (w),
      solver YTM pada Dirty Price (bisection terjamin konvergen), serta Macaulay/Modified Duration & Convexity berbasis Dirty Price.
    - AQ-06: Memisahkan tegas same-horizon instant price R:R (`risk_reward_ratio`) dari
      carry-to-shock ratio (`carry_to_mtm_shock_ratio`) & total return horizon penuh (`stop_horizon_total_return_net_pct`).
    - Adversarial guards B01–B08: clean_price > 0, coupon >= 0, settle < maturity, AI wajar, horizon <= maturity, extreme yield stability.
    """
    if clean_price_pct is None or not math.isfinite(clean_price_pct) or clean_price_pct <= 0:
        raise ValueError("Clean price harus bernilai positif (> 0).")
    if coupon_rate_pct is None or not math.isfinite(coupon_rate_pct) or coupon_rate_pct < 0:
        raise ValueError("Tingkat kupon tidak boleh negatif.")
    if freq not in (1, 2, 4, 12):
        raise ValueError("Frekuensi kupon harus 1, 2, 4, atau 12 kali per tahun.")
    if tax_rate < 0.0 or tax_rate >= 1.0:
        raise ValueError("Tarif pajak harus berada di rentang [0, 1).")
    if stop_yield_bps <= 0:
        raise ValueError("Stop yield shift (bps) harus bernilai positif (kenaikan yield = penurunan harga).")
    if horizon_months <= 0:
        raise ValueError("Horizon investasi (bulan) harus lebih besar dari 0.")

    settle = datetime.strptime(settlement_date_str, "%Y-%m-%d").date()
    mat = datetime.strptime(maturity_date_str, "%Y-%m-%d").date()
    days_to_mat = (mat - settle).days
    if days_to_mat <= 0:
        raise ValueError("Tanggal jatuh tempo harus lebih besar dari tanggal settlement.")
    years_to_mat = days_to_mat / 365.25

    face = 100.0
    c_per_period = (coupon_rate_pct / 100.0) * face / freq
    step_months = 12 // freq

    # Generate jadwal kupon aktual mundur dari tanggal jatuh tempo sampai <= settlement (Act/Act ICMA)
    future_cpns: List[date] = []
    k_step = 0
    while True:
        cpn_dt = _shift_months(mat, -k_step * step_months)
        if cpn_dt > settle:
            future_cpns.append(cpn_dt)
            k_step += 1
        else:
            prev_cpn = cpn_dt
            break
        if k_step > 600:
            raise ValueError("Jadwal kupon melebihi batas maksimum 600 periode.")

    future_cpns.reverse()
    n_coupons = len(future_cpns)
    next_cpn = future_cpns[0]
    days_in_period = max(1, (next_cpn - prev_cpn).days)
    days_accrued = max(0, (settle - prev_cpn).days)
    days_to_next = max(0, (next_cpn - settle).days)
    w = 1.0 if settle == prev_cpn else (days_to_next / days_in_period)

    computed_ai = c_per_period * (days_accrued / days_in_period)
    ai_source = "COMPUTED_ACT_ACT_ICMA"
    ai_deviation: Optional[float] = None
    ai_warning: Optional[str] = None
    if accrued_interest_pct is None:
        eff_ai = computed_ai
    else:
        if not math.isfinite(accrued_interest_pct) or accrued_interest_pct < 0:
            raise ValueError("Accrued interest tidak boleh negatif.")
        max_ai = (c_per_period * 1.10) if c_per_period > 0 else 0.0
        if accrued_interest_pct > max_ai + 1e-6:
            raise ValueError(f"Accrued interest ({accrued_interest_pct:.3f}%) melebihi satu periode kupon ({c_per_period:.3f}%).")
        eff_ai = float(accrued_interest_pct)
        # P1.1-02: AI manual tetap dipakai, tetapi asal & penyimpangannya wajib terlihat
        ai_source = "MANUAL_INPUT"
        ai_deviation = eff_ai - computed_ai
        if abs(ai_deviation) > ACCRUED_INTEREST_TOLERANCE_PCT:
            ai_warning = (
                f"Accrued interest manual ({eff_ai:.3f}%) menyimpang {ai_deviation:+.3f} poin dari perhitungan "
                f"Act/Act ICMA ({computed_ai:.3f}%) — YTM, durasi & R:R memakai angka manual."
            )

    dirty_price_pct = clean_price_pct + eff_ai

    def pv_dirty(ytm_annual: float) -> float:
        r_p = ytm_annual / freq
        if r_p <= -0.999:
            return float("inf")
        pv_c = sum(c_per_period / ((1.0 + r_p) ** (w + idx)) for idx in range(n_coupons))
        pv_f = face / ((1.0 + r_p) ** (w + n_coupons - 1))
        return pv_c + pv_f

    # Solve YTM pada Dirty Price via bracketed bisection (monoton & terjamin konvergen)
    y_lo, y_hi = -0.50, 5.00
    f_lo = pv_dirty(y_lo) - dirty_price_pct
    f_hi = pv_dirty(y_hi) - dirty_price_pct
    if f_lo < 0 or f_hi > 0:
        raise ValueError("YTM solver gagal konvergen: harga/kupon berada di luar rentang yield wajar [-50%, 500%].")

    for _ in range(120):
        y_mid = 0.5 * (y_lo + y_hi)
        f_mid = pv_dirty(y_mid) - dirty_price_pct
        if abs(f_mid) < 1e-10 or (y_hi - y_lo) < 1e-12:
            ytm = y_mid
            break
        if f_mid > 0:
            y_lo = y_mid
        else:
            y_hi = y_mid
    else:
        ytm = 0.5 * (y_lo + y_hi)

    if abs(pv_dirty(ytm) - dirty_price_pct) > 1e-4:
        raise ValueError("YTM solver tidak mencapai toleransi konvergensi.")

    # Macaulay Duration, Modified Duration & Convexity berbasis Dirty Price & fractional schedule
    r = ytm / freq
    mac_num = sum(((w + idx) / freq) * (c_per_period / ((1.0 + r) ** (w + idx))) for idx in range(n_coupons))
    mac_num += ((w + n_coupons - 1) / freq) * (face / ((1.0 + r) ** (w + n_coupons - 1)))
    mac_dur = mac_num / dirty_price_pct
    mod_dur = mac_dur / (1.0 + r)

    conv_num = sum(
        ((w + idx) * (w + idx + 1.0)) * (c_per_period / ((1.0 + r) ** (w + idx + 2.0)))
        for idx in range(n_coupons)
    )
    conv_num += ((w + n_coupons - 1.0) * (w + n_coupons)) * (face / ((1.0 + r) ** (w + n_coupons + 1.0)))
    convexity = conv_num / (dirty_price_pct * (freq ** 2))

    # B07: Cap horizon agar tidak melebihi sisa tenor jatuh tempo
    max_horizon_m = years_to_mat * 12.0
    horizon_adjusted = horizon_months > max_horizon_m
    eff_horizon_months = round(min(float(horizon_months), max_horizon_m), 2)

    # Carry kupon bersih berbasis dirty price pada effective horizon
    net_coupon_yield_pct = (coupon_rate_pct * (1.0 - tax_rate)) * (100.0 / dirty_price_pct)
    horizon_frac = eff_horizon_months / 12.0
    carry_pct = net_coupon_yield_pct * horizon_frac

    # B08: Full repricing untuk stabilitas numerik bahkan pada yield shock ekstrem
    def exact_price_chg_pct(dy_bps: float) -> float:
        shifted_y = ytm + (dy_bps / 10000.0)
        if shifted_y / freq <= -0.95:
            shifted_y = -0.95 * freq
        new_dirty = pv_dirty(shifted_y)
        return ((new_dirty / dirty_price_pct) - 1.0) * 100.0

    # Target skenario (yield turun -> harga naik; kena pajak capital gain jika positif)
    target_cap_gain = exact_price_chg_pct(target_yield_bps)
    target_cap_gain_net = target_cap_gain * (1.0 - tax_rate) if target_cap_gain > 0 else target_cap_gain
    target_total_return_pct = carry_pct + target_cap_gain_net

    # Stop skenario (yield naik -> harga turun)
    stop_cap_loss = exact_price_chg_pct(stop_yield_bps)
    mtm_stop_shock_pct = abs(stop_cap_loss)
    stop_horizon_total_return_pct = carry_pct + stop_cap_loss

    # AQ-06: Same-horizon instant price-to-price R:R (0M target price gain net / 0M stop MTM shock)
    rr_instant = round(target_cap_gain_net / mtm_stop_shock_pct, 2) if (mtm_stop_shock_pct > 0 and target_cap_gain_net > 0) else 0.0
    # Pisahkan secara eksplisit rasio 12M total return terhadap instant MTM shock agar tidak menyamarkan horizon
    carry_to_shock_ratio = round(target_total_return_pct / mtm_stop_shock_pct, 2) if mtm_stop_shock_pct > 0 else None

    bond_risk_score = round(clamp(mod_dur * 7.5 + 15.0, 15, 85), 1)
    bond_risk_gate = bond_risk_score >= RISK_GATE_THRESHOLD
    is_staged_buy = bool(
        rr_instant >= 1.25
        and target_total_return_pct >= 8.0
        and stop_horizon_total_return_pct > 0
    )

    return {
        "ticker": series_code,
        "name": f"SBN Indonesia {series_code} (Kupon {coupon_rate_pct:.2f}%, Jatuh Tempo {maturity_date_str})",
        "bucket": "EARLY_CAPITAL_ROTATION",
        "sub_category": "FIXED_INCOME_CARRY_NON_CASH",
        "currency": "IDR",
        "observation_date": settlement_date_str,
        "source_url": source_url,
        "bond_specs": {
            "clean_price_pct": round(clean_price_pct, 3),
            "accrued_interest_pct": round(eff_ai, 3),
            "computed_accrued_interest_pct": round(computed_ai, 3),
            "accrued_interest_source": ai_source,
            "accrued_interest_deviation_pct": round(ai_deviation, 3) if ai_deviation is not None else None,
            "accrued_interest_tolerance_pct": ACCRUED_INTEREST_TOLERANCE_PCT,
            "accrued_interest_warning": ai_warning,
            "dirty_price_pct": round(dirty_price_pct, 3),
            "coupon_rate_pct": coupon_rate_pct,
            "coupon_frequency": freq,
            "coupon_count": n_coupons,
            "next_coupon_date": next_cpn.isoformat(),
            "fractional_period_w": round(w, 4),
            "day_count_convention": "ACT/ACT_ICMA",
            "maturity_date": maturity_date_str,
            "years_to_maturity": round(years_to_mat, 2),
            "tax_rate_pct": round(tax_rate * 100, 1),
            "ytm_gross_pct": round(ytm * 100, 3),
            "net_current_yield_pct": round(net_coupon_yield_pct, 3),
            "macaulay_duration_yrs": round(mac_dur, 2),
            "modified_duration_yrs": round(mod_dur, 2),
            "convexity": round(convexity, 2),
        },
        "ownership_stock": {
            "foreign_holding_idr_t": foreign_holding_idr_t,
            "foreign_mom_change_idr_t": foreign_mom_change_idr_t,
            "note": "STOCK/HOLDING bulanan DJPPR, bukan weekly net flow.",
        },
        "scenario_math": {
            "horizon_months": eff_horizon_months,
            "horizon_adjusted_to_maturity": horizon_adjusted,
            "rr_methodology": "SAME_HORIZON_INSTANT_SHOCK",
            "target_yield_shift_bps": target_yield_bps,
            "target_yield_pct": round((ytm * 100) + (target_yield_bps / 100.0), 3),
            "target_instant_cap_gain_net_pct": round(target_cap_gain_net, 2),
            "target_total_return_net_pct": round(target_total_return_pct, 2),
            "stop_yield_shift_bps": stop_yield_bps,
            "stop_yield_pct": round((ytm * 100) + (stop_yield_bps / 100.0), 3),
            "stop_mtm_drawdown_pct": round(stop_cap_loss, 2),
            "stop_horizon_total_return_net_pct": round(stop_horizon_total_return_pct, 2),
            "risk_reward_ratio": rr_instant,
            "carry_to_mtm_shock_ratio": carry_to_shock_ratio,
        },
        "scores": {
            "opportunity_score": 78 if is_staged_buy else 68,
            "momentum_score": 60,
            "risk_score": bond_risk_score,  # Eksplisit mencerminkan risiko durasi!
            "evidence_confidence": "MEDIUM",
            "risk_gate_triggered": bond_risk_gate,
        },
        "verdict": apply_buy_guards(
            "BUY CANDIDATE (STAGED, IDR BASIS)" if is_staged_buy else "WATCH", bond_risk_score, "MEDIUM"
        ),
        "warning": "BUKAN CASH EQUIVALENT: Memiliki risiko durasi dan fluktuasi harga mark-to-market."
        + (
            f" Skor risiko {bond_risk_score:g} mencapai batas {RISK_GATE_THRESHOLD:g}: verdict BUY ditahan menjadi WATCH."
            if is_staged_buy and bond_risk_gate
            else ""
        )
        + (f" PERIKSA INPUT: {ai_warning}" if ai_warning else ""),
    }
