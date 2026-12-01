"""Rigorous CMS replication engine: bucketing, delta hedge, Carr-Madan/Hagan strip, CA pricing, and LSR stress."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from core.market import (
    bachelier_swaption_price,
    build_discount_curve,
    discount_factor,
    forward_swap_metrics,
    normal_sabr_iv,
)


@dataclass(frozen=True)
class DealSpec:
    """CMS swap specification."""

    notional: float
    cms_tenor: int
    maturity_years: int
    convention: str  # "In-Arrears (Tp = Te)" or "In-Advance (Tp = Te + 1Y)"
    side: str  # "Short CMS (Pay CMS / Short Convexity)" or "Long CMS (Receive CMS / Long Convexity)"
    dk_bp: float
    range_bp: float
    bid_ask_bp: float


def get_bucket_dates(spec: DealSpec) -> list[dict[str, float | int | str]]:
    """Build list of CMS coupon buckets (fixing Te, payment Tp, swap tenor)."""
    buckets = []
    for i in range(1, spec.maturity_years + 1):
        if spec.convention.startswith("In-Arrears"):
            te = float(i)
            tp = float(i)
        else:
            te = float(i - 1) if i > 1 else 0.5  # Avoid Te=0 degeneracy if first coupon; or Te=i-1?
            # Standard In-Advance annual CMS fixes at Ti-1 for payment at Ti;
            # fixing at T0=0 is deterministic, so if Te=0 we handle gracefully.
            te = float(i - 1)
            tp = float(i)
        buckets.append(
            {
                "Coupon": f"T{i}",
                "idx": i,
                "Te": te,
                "Tp": tp,
                "Tenor": spec.cms_tenor,
                "Label": f"{int(te)}Y{spec.cms_tenor}Y",
            }
        )
    return buckets


def _annuity_derivatives(s: float, tenor: int, c0: float) -> tuple[float, float, float]:
    """Return A(s), A'(s), A''(s) for Hagan calibrated flat-yield annuity mapping."""
    base = 1.0 + s
    a = 0.0
    da = 0.0
    d2a = 0.0
    for j in range(1, tenor + 1):
        p_j = math.pow(base, -j)
        a += p_j
        da += -j * p_j / base
        d2a += j * (j + 1) * p_j / (base * base)
    return c0 * a, c0 * da, c0 * d2a


def _lag_derivatives(s: float, lag: float, c_lag: float) -> tuple[float, float, float]:
    """Return D(s), D'(s), D''(s) for payment lag discount factor D(s) = c_lag*(1+s)^(-lag)."""
    if lag <= 0.0:
        return 1.0, 0.0, 0.0
    base = 1.0 + s
    d = c_lag * math.pow(base, -lag)
    dd = -lag * d / base
    d2d = lag * (lag + 1.0) * d / (base * base)
    return d, dd, d2d


def _h_derivatives(
    s: float, tenor: int, c0: float, lag: float, c_lag: float
) -> tuple[float, float, float]:
    """Return h(s)=D(s)/A(s), h'(s), h''(s) via exact quotient differentiation."""
    a, da, d2a = _annuity_derivatives(s, tenor, c0)
    d, dd, d2d = _lag_derivatives(s, lag, c_lag)
    h = d / a
    hp = (dd * a - d * da) / (a * a)
    # Using d = h * a => d'' = h''*a + 2*h'*a' + h*a''
    hpp = (d2d - 2.0 * hp * da - h * d2a) / a
    return h, hp, hpp


def interpolate_iv_bp(iv_df: pd.DataFrame, te: float, strike_pct: float) -> float:
    """Linearly interpolate Normal IV (in bp) from the Expiry x Strike market IV grid."""
    if te <= 0.0:
        return 0.0
    strike_cols = [c for c in iv_df.columns if str(c).endswith("%") and c != "Fwd S0 (%)"]
    grid_k = np.array([float(str(c).replace("%", "")) for c in strike_cols])
    grid_te = iv_df["Te"].astype(float).to_numpy()
    idx_closest = int(np.argmin(np.abs(grid_te - te)))
    # If exact Te row exists, use it; otherwise interpolate along Te as well
    if abs(grid_te[idx_closest] - te) < 1e-6:
        row_ivs = iv_df.loc[idx_closest, strike_cols].astype(float).to_numpy()
    else:
        row_ivs = np.array(
            [np.interp(te, grid_te, iv_df[c].astype(float).to_numpy()) for c in strike_cols]
        )
    return float(np.interp(strike_pct, grid_k, row_ivs))


def analyze_bucket(
    bucket: dict[str, float | int | str],
    spec: DealSpec,
    curve_df: pd.DataFrame,
    iv_df: pd.DataFrame,
) -> dict:
    """Run full 5-step quantitative calculation for a single CMS coupon bucket."""
    te = float(bucket["Te"])
    tp = float(bucket["Tp"])
    tenor = int(bucket["Tenor"])
    n = spec.notional
    lag = max(tp - te, 0.0)

    p_tp = discount_factor(curve_df, tp)
    if te <= 0.0:
        # First In-Advance coupon fixed today at t=0: deterministic!
        mkt = forward_swap_metrics(curve_df, 0.0, tenor)
        s0 = mkt["S0"]
        return {
            "bucket": bucket,
            "deterministic": True,
            "S0": s0,
            "P_Tp": p_tp,
            "P_Te": 1.0,
            "A_spot_0": mkt["A_spot_0"],
            "A_fwd_0": mkt["A_fwd_0"],
            "c0": 1.0,
            "c_lag": p_tp / math.pow(1.0 + s0, -lag),
            "H0": 0.0,
            "q0": 0.0,
            "ca_approx_bp": 0.0,
            "ta_approx_bp": 0.0,
            "ca_flat_bp": 0.0,
            "ca_sabr_bp": 0.0,
            "pv_flat_eur": 0.0,
            "pv_sabr_eur": 0.0,
            "atm_iv_bp": 0.0,
            "dv01_swap_eur": 0.0,
            "vega_tot_eur": 0.0,
            "gamma_tot_eur": 0.0,
            "bid_ask_eur": 0.0,
            "strip_df": pd.DataFrame(),
            "payoff_df": pd.DataFrame(),
            "annuity_fn": lambda s: mkt["A_spot_0"],
            "lag_fn": lambda s: p_tp,
        }

    mkt = forward_swap_metrics(curve_df, te, tenor)
    s0 = mkt["S0"]
    a_spot_0 = mkt["A_spot_0"]
    a_fwd_0 = mkt["A_fwd_0"]
    p_te = mkt["P_Te"]

    # Calibration factors so Hagan curve mapping matches t=0 market forward curve identically at S=S0
    raw_a0 = sum(math.pow(1.0 + s0, -j) for j in range(1, tenor + 1))
    c0 = a_spot_0 / raw_a0
    raw_lag0 = math.pow(1.0 + s0, -lag) if lag > 0 else 1.0
    c_lag = (p_tp / p_te) / raw_lag0 if lag > 0 else 1.0

    # Step 2: Delta hedge swap notional
    h0 = (n * p_tp) / a_fwd_0

    # Step 3: Curvature & Carr-Madan strip
    a0_chk, da0, _ = _annuity_derivatives(s0, tenor, c0)
    q0 = -da0 / a0_chk

    dk = spec.dk_bp / 10_000.0
    half_n = max(1, int(round(spec.range_bp / spec.dk_bp)))
    strikes = [max(0.0005, round(s0 + m * dk, 6)) for m in range(-half_n, half_n + 1)]

    atm_iv_bp = interpolate_iv_bp(iv_df, te, s0 * 100.0)
    atm_sigma = atm_iv_bp / 10_000.0

    # Short CMS -> Short Convexity -> Long swaptions (+1); Long CMS -> Short swaptions (-1)
    side_sign = 1.0 if spec.side.startswith("Short") else -1.0

    rows = []
    for k in strikes:
        if abs(k - s0) < 1e-6:
            opt_type = "ATM Straddle"
        elif k < s0:
            opt_type = "Receiver"
        else:
            opt_type = "Payer"

        _, hp_k, hpp_k = _h_derivatives(k, tenor, c0, lag, c_lag)
        g_pp_k = n * (2.0 * hp_k + (k - s0) * hpp_k)
        w_cm = max(0.0, g_pp_k * dk)

        a_k, da_k, _ = _annuity_derivatives(k, tenor, c0)
        eff_q = q0 - (lag / (1.0 + k) if lag > 0 else 0.0)
        d_k, _, _ = _lag_derivatives(k, lag, c_lag)
        w_hagan = max(0.0, 2.0 * n * d_k * eff_q * dk / a_k)

        iv_bp = interpolate_iv_bp(iv_df, te, k * 100.0)
        sigma_k = iv_bp / 10_000.0

        res_flat = bachelier_swaption_price(s0, k, te, atm_sigma, a_fwd_0, opt_type)
        res_sabr = bachelier_swaption_price(s0, k, te, sigma_k, a_fwd_0, opt_type)

        pv_flat = w_cm * res_flat["price_per_1"]
        pv_sabr = w_cm * res_sabr["price_per_1"]
        vega_eur = w_cm * res_sabr["vega_1bp_per_1"]
        gamma_eur = w_cm * res_sabr["gamma_per_1"]
        bid_ask_cost = 0.5 * spec.bid_ask_bp * vega_eur

        rows.append(
            {
                "Expiry": bucket["Label"],
                "Te": te,
                "Strike K (%)": round(k * 100.0, 3),
                "K": k,
                "Instrument": opt_type,
                "A(K)": round(a_k, 4),
                "Exact CM Notional (EUR)": round(w_cm, 2),
                "Hagan Notional (EUR)": round(w_hagan, 2),
                "ATM Flat IV (bp)": round(atm_iv_bp, 2),
                "SABR Smile IV (bp)": round(iv_bp, 2),
                "Flat Price (bp)": round(res_flat["price_per_1"] * 10_000.0, 2),
                "SABR Price (bp)": round(res_sabr["price_per_1"] * 10_000.0, 2),
                "Flat Strip PV (EUR)": round(pv_flat, 2),
                "SABR Strip PV (EUR)": round(pv_sabr, 2),
                "Vega (EUR/bp)": round(vega_eur, 4),
                "Gamma (EUR)": round(gamma_eur, 2),
                "Est. Bid-Ask (EUR)": round(bid_ask_cost, 2),
            }
        )

    strip_df = pd.DataFrame(rows)
    pv_flat_tot = float(strip_df["Flat Strip PV (EUR)"].sum())
    pv_sabr_tot = float(strip_df["SABR Strip PV (EUR)"].sum())

    ca_flat_bp = (pv_flat_tot / (n * p_tp)) * 10_000.0
    ca_sabr_bp = (pv_sabr_tot / (n * p_tp)) * 10_000.0
    ca_approx_bp = q0 * (atm_sigma ** 2) * te * 10_000.0
    ta_approx_bp = -(lag / (1.0 + s0)) * (atm_sigma ** 2) * te * 10_000.0 if lag > 0 else 0.0

    # Payoff curve at t=Te for S around S0 (+/- 200 bp)
    s_grid = np.linspace(max(0.002, s0 - 0.02), s0 + 0.02, 81)
    payoff_rows = []
    for s in s_grid:
        a_s, _, _ = _annuity_derivatives(float(s), tenor, c0)
        d_s, _, _ = _lag_derivatives(float(s), lag, c_lag)
        client_var = -side_sign * n * (float(s) - s0) * d_s
        swap_pnl = side_sign * h0 * a_s * (float(s) - s0)
        net_no_opt = client_var + swap_pnl

        strip_pay = 0.0
        for r_st in rows:
            kk = r_st["K"]
            w_k = r_st["Exact CM Notional (EUR)"]
            tp_opt = r_st["Instrument"]
            if tp_opt == "Receiver":
                strip_pay += w_k * a_s * max(kk - float(s), 0.0)
            elif tp_opt == "Payer":
                strip_pay += w_k * a_s * max(float(s) - kk, 0.0)
            else:
                strip_pay += 0.5 * w_k * a_s * abs(float(s) - kk)
        strip_pay *= side_sign

        payoff_rows.append(
            {
                "S (%)": float(s) * 100.0,
                "CMS Leg Variable (EUR)": client_var,
                "Delta Swap H0 (EUR)": swap_pnl,
                "Unhedged Residual (EUR)": net_no_opt,
                "Swaption Strip Payoff (EUR)": strip_pay,
                "Net Hedged Payoff (EUR)": net_no_opt + strip_pay,
            }
        )

    return {
        "bucket": bucket,
        "deterministic": False,
        "S0": s0,
        "P_Tp": p_tp,
        "P_Te": p_te,
        "A_spot_0": a_spot_0,
        "A_fwd_0": a_fwd_0,
        "c0": c0,
        "c_lag": c_lag,
        "lag": lag,
        "H0": h0,
        "q0": q0,
        "ca_approx_bp": ca_approx_bp + ta_approx_bp,
        "ca_pure_approx_bp": ca_approx_bp,
        "ta_approx_bp": ta_approx_bp,
        "ca_flat_bp": ca_flat_bp,
        "ca_sabr_bp": ca_sabr_bp,
        "pv_flat_eur": pv_flat_tot,
        "pv_sabr_eur": pv_sabr_tot,
        "atm_iv_bp": atm_iv_bp,
        "dv01_swap_eur": h0 * a_fwd_0 * 1e-4,
        "vega_tot_eur": float(strip_df["Vega (EUR/bp)"].sum()),
        "gamma_tot_eur": float(strip_df["Gamma (EUR)"].sum()),
        "bid_ask_eur": float(strip_df["Est. Bid-Ask (EUR)"].sum()),
        "strip_df": strip_df,
        "payoff_df": pd.DataFrame(payoff_rows),
        "annuity_fn": lambda s, _t=tenor, _c=c0: _annuity_derivatives(float(s), _t, _c)[0],
        "lag_fn": lambda s, _l=lag, _cl=c_lag: _lag_derivatives(float(s), _l, _cl)[0],
    }


def analyze_deal(
    spec: DealSpec, curve_df: pd.DataFrame, iv_df: pd.DataFrame
) -> dict:
    """Compute complete multi-bucket analysis and aggregate desk summary."""
    buckets = get_bucket_dates(spec)
    results = [analyze_bucket(b, spec, curve_df, iv_df) for b in buckets]

    total_pv_p_tp = sum(r["P_Tp"] for r in results)
    # Fair CMS flat coupon rate C such that sum P(0,Tp)*C = sum P(0,Tp)*(S0 + CA)
    weighted_fwd = sum(r["P_Tp"] * r["S0"] for r in results) / max(total_pv_p_tp, 1e-12)
    weighted_cms_sabr = (
        sum(r["P_Tp"] * (r["S0"] + r["ca_sabr_bp"] * 1e-4) for r in results)
        / max(total_pv_p_tp, 1e-12)
    )
    weighted_ca_sabr_bp = (weighted_cms_sabr - weighted_fwd) * 10_000.0
    total_pv_sabr_eur = sum(r["pv_sabr_eur"] for r in results)
    total_pv_flat_eur = sum(r["pv_flat_eur"] for r in results)
    total_bid_ask_eur = sum(r["bid_ask_eur"] for r in results)
    total_vega_eur = sum(r["vega_tot_eur"] for r in results)
    total_dv01_eur = sum(r["dv01_swap_eur"] for r in results)
    total_tickets = sum(len(r["strip_df"]) for r in results if not r["deterministic"])

    return {
        "buckets": results,
        "weighted_fwd_rate": weighted_fwd,
        "weighted_cms_rate": weighted_cms_sabr,
        "weighted_ca_sabr_bp": weighted_ca_sabr_bp,
        "sum_ca_sabr_bp": sum(r["ca_sabr_bp"] for r in results),
        "total_pv_sabr_eur": total_pv_sabr_eur,
        "total_pv_flat_eur": total_pv_flat_eur,
        "total_bid_ask_eur": total_bid_ask_eur,
        "total_vega_eur": total_vega_eur,
        "total_dv01_eur": total_dv01_eur,
        "total_tickets": total_tickets,
    }


def curve_twist_stress(
    bucket_res: dict,
    spec: DealSpec,
    parallel_bp: float,
    twist_bp_per_yr: float,
) -> dict[str, float]:
    """Compare hedged P&L under parallel shift vs non-parallel curve twist (LSR stress).

    Under a curve twist of `twist_bp_per_yr`, coupon j at Te+j is discounted at yield
    S + twist*(j - avg_j), so true annuity diverges slightly from Hagan A(S).
    """
    if bucket_res["deterministic"]:
        return {"net_parallel_eur": 0.0, "net_twisted_eur": 0.0, "lsr_residual_eur": 0.0}

    s0 = bucket_res["S0"]
    s_new = max(0.001, s0 + parallel_bp * 1e-4)
    tenor = int(bucket_res["bucket"]["Tenor"])
    c0 = bucket_res["c0"]
    lag = bucket_res["lag"]
    c_lag = bucket_res["c_lag"]
    h0 = bucket_res["H0"]
    n = spec.notional
    side_sign = 1.0 if spec.side.startswith("Short") else -1.0

    mid_j = 0.5 * (1.0 + tenor)
    a_parallel = bucket_res["annuity_fn"](s_new)
    a_twisted = c0 * sum(
        math.pow(1.0 + max(0.001, s_new + (twist_bp_per_yr * 1e-4) * (j - mid_j)), -j)
        for j in range(1, tenor + 1)
    )

    d_lag_par = bucket_res["lag_fn"](s_new)
    d_lag_twist = (
        c_lag * math.pow(1.0 + max(0.001, s_new - (twist_bp_per_yr * 1e-4) * mid_j), -lag)
        if lag > 0
        else 1.0
    )

    def _net_with_annuity(a_val: float, d_val: float) -> float:
        client = -side_sign * n * (s_new - s0) * d_val
        swap = side_sign * h0 * a_val * (s_new - s0)
        opt = 0.0
        for _, row in bucket_res["strip_df"].iterrows():
            kk = float(row["K"])
            wk = float(row["Exact CM Notional (EUR)"])
            tp_opt = row["Instrument"]
            if tp_opt == "Receiver":
                opt += wk * a_val * max(kk - s_new, 0.0)
            elif tp_opt == "Payer":
                opt += wk * a_val * max(s_new - kk, 0.0)
            else:
                opt += 0.5 * wk * a_val * abs(s_new - kk)
        return client + swap + side_sign * opt

    net_par = _net_with_annuity(a_parallel, d_lag_par)
    net_tw = _net_with_annuity(a_twisted, d_lag_twist)
    return {
        "a_parallel": a_parallel,
        "a_twisted": a_twisted,
        "net_parallel_eur": net_par,
        "net_twisted_eur": net_tw,
        "lsr_residual_eur": net_tw - net_par,
    }


def benchmark_models(
    deal_res: dict,
    spec: DealSpec,
    iv_df: pd.DataFrame,
    sabr_params: dict,
    n_paths_half: int = 20_000,
) -> pd.DataFrame:
    """Compare CA (bp) across 4 theoretical methods per stochastic bucket:
    1. Analytic Normal (+ Timing Adj)
    2. Hagan Geometric Annuity (Carr-Madan + SABR, fine grid +/-500bp dK=10bp)
    3. LSR Piterbarg Linear Swap Rate (Carr-Madan + SABR, fine grid +/-500bp dK=10bp)
    4. Vectorized Antithetic Normal SABR Monte-Carlo (Q^A -> Q^{Tp} measure change)
    """
    rng = np.random.default_rng(42)
    rho = float(sabr_params["rho"])
    nu = float(sabr_params["nu"])
    tenor = int(spec.cms_tenor)
    rows = []

    for r in deal_res["buckets"]:
        if r["deterministic"]:
            rows.append(
                {
                    "Bucket": r["bucket"]["Label"],
                    "Fwd S0 (%)": r["S0"] * 100.0,
                    "ATM Vol (bp)": 0.0,
                    "Analytic CA (bp)": 0.0,
                    "Desk Grid Hagan (bp)": 0.0,
                    "Continuous Hagan SABR (bp)": 0.0,
                    "Piterbarg LSR SABR (bp)": 0.0,
                    "Monte-Carlo SABR (bp)": 0.0,
                    "MC StdErr (bp)": 0.0,
                }
            )
            continue

        te = float(r["bucket"]["Te"])
        s0 = float(r["S0"])
        c0 = float(r["c0"])
        lag = float(r["lag"])
        c_lag = float(r["c_lag"])
        a_fwd_0 = float(r["A_fwd_0"])
        p_tp = float(r["P_Tp"])
        alpha0 = interpolate_iv_bp(iv_df, te, s0 * 100.0) / 10_000.0

        # Fine Carr-Madan integration (+/- 500 bp, step 10 bp) for Hagan vs LSR
        dk = 0.0010
        ks = [s0 + m * dk for m in range(-50, 51)]
        h0_val, hp0, _ = _h_derivatives(s0, tenor, c0, lag, c_lag)
        pv_hagan = 0.0
        pv_lsr = 0.0
        for k in ks:
            k_safe = max(k, -0.05)
            typ = "ATM Straddle" if abs(k - s0) < 1e-9 else ("Receiver" if k < s0 else "Payer")
            _, hp_k, hpp_k = _h_derivatives(k_safe, tenor, c0, lag, c_lag)
            w_hag = max(0.0, (2.0 * hp_k + (k - s0) * hpp_k) * dk)
            w_lsr = max(0.0, 2.0 * hp0 * dk)
            iv_k = normal_sabr_iv(s0, k, te, alpha0, rho, nu)
            px_k = bachelier_swaption_price(s0, k, te, iv_k, a_fwd_0, typ)["price_per_1"]
            pv_hagan += w_hag * px_k
            pv_lsr += w_lsr * px_k

        # Note: pv_hagan/pv_lsr are discounted from Te using A_fwd_0 = P(0,Te)*A(S0),
        # while p_tp = P(0, Tp). Dividing by p_tp translates PV at t=0 into rate pickup at Tp.
        ca_hagan_cont = (pv_hagan / p_tp) * 10_000.0
        ca_lsr_cont = (pv_lsr / p_tp) * 10_000.0

        # Antithetic vectorized Normal SABR Monte-Carlo under Q^A -> Radon-Nikodym Q^{Tp}
        n_steps = max(12, int(round(24 * te)))
        dt = te / n_steps
        sq_dt = math.sqrt(dt)
        z1_h = rng.standard_normal((n_paths_half, n_steps))
        z2_h = rng.standard_normal((n_paths_half, n_steps))
        z1 = np.concatenate([z1_h, -z1_h], axis=0)
        z2 = np.concatenate([z2_h, -z2_h], axis=0)
        dw1 = sq_dt * z1
        dw2 = sq_dt * (rho * z1 + math.sqrt(max(0.0, 1.0 - rho * rho)) * z2)

        s_sim = np.full(2 * n_paths_half, s0)
        sig_sim = np.full(2 * n_paths_half, alpha0)
        for step in range(n_steps):
            s_sim = s_sim + sig_sim * dw1[:, step]
            if nu > 1e-8:
                sig_sim = sig_sim * np.exp(-0.5 * nu * nu * dt + nu * dw2[:, step])

        s_safe = np.maximum(s_sim, -0.05)
        base = 1.0 + s_safe
        a_vec = c0 * sum(np.power(base, -j) for j in range(1, tenor + 1))
        d_vec = c_lag * np.power(base, -lag) if lag > 0 else np.ones_like(a_vec)
        ratio = (d_vec / a_vec) / h0_val
        # Exact zero-mean control variate under Q^A: E[(S-S0)*ratio] = E[(S-S0)*(ratio - 1)]
        samples = (s_safe - s0) * (ratio - 1.0) / np.mean(ratio)
        ca_mc_bp = float(np.mean(samples)) * 10_000.0
        mc_se_bp = float(np.std(samples, ddof=1) / math.sqrt(len(samples))) * 10_000.0

        rows.append(
            {
                "Bucket": r["bucket"]["Label"],
                "Fwd S0 (%)": s0 * 100.0,
                "ATM Vol (bp)": alpha0 * 10_000.0,
                "Analytic CA (bp)": r["ca_approx_bp"],
                "Desk Grid Hagan (bp)": r["ca_sabr_bp"],
                "Continuous Hagan SABR (bp)": ca_hagan_cont,
                "Piterbarg LSR SABR (bp)": ca_lsr_cont,
                "Monte-Carlo SABR (bp)": ca_mc_bp,
                "MC StdErr (bp)": mc_se_bp,
            }
        )

    return pd.DataFrame(rows)


def simulate_mtm_at_date(
    deal_res: dict,
    spec: DealSpec,
    zero_df: pd.DataFrame,
    iv_df: pd.DataFrame,
    sabr_params: dict,
    eval_t: float,
    shock_r_bp: float,
    shock_vol_bp: float,
    sticky_mode: str = "Sticky-Strike",
) -> dict:
    """Evaluate MtM of CMS deal and static hedge at valuation date eval_t
    under parallel rate and vol shocks, reusing the Sheet-1 IV surface via roll-down (Te - eval_t).
    """
    shocked_zero = zero_df.copy()
    shocked_zero["Zero Rate (%)"] = shocked_zero["Zero Rate (%)"].astype(float) + shock_r_bp / 100.0
    curve_base = build_discount_curve(zero_df)
    curve_sh = build_discount_curve(shocked_zero)

    p0_t = discount_factor(curve_base, eval_t) if eval_t > 0 else 1.0
    p_sh_t = discount_factor(curve_sh, eval_t) if eval_t > 0 else 1.0
    tenor = int(spec.cms_tenor)
    n = spec.notional
    side_sign = 1.0 if spec.side.startswith("Short") else -1.0
    rho = float(sabr_params["rho"])
    nu = float(sabr_params["nu"])

    rows = []
    tot_delta_cms = 0.0
    tot_swap_mtm = 0.0
    tot_strip_mtm = 0.0
    tot_strip_cost_cap = 0.0

    for r in deal_res["buckets"]:
        b = r["bucket"]
        te = float(b["Te"])
        tp = float(b["Tp"])
        tau_e = max(0.0, te - eval_t)
        tau_p = tp - eval_t
        s0 = float(r["S0"])
        ca0_dec = float(r["ca_sabr_bp"]) * 1e-4

        df_t_tp = discount_factor(curve_sh, tp) / max(p_sh_t, 1e-12)
        df_t_te = discount_factor(curve_sh, te) / max(p_sh_t, 1e-12)

        if r["deterministic"]:
            s_new = s0
            ca_t_bp = 0.0
            statut = "Settled" if tau_p < -1e-9 else "Fixed at t=0"
            delta_cms = 0.0
            swap_mtm = 0.0
            strip_mtm = 0.0
            strip_cap = 0.0
        else:
            mkt_sh = forward_swap_metrics(curve_sh, te, tenor)
            s_new = mkt_sh["S0"]
            a_fwd_t = mkt_sh["A_fwd_0"] / max(p_sh_t, 1e-12)
            a_spot_new = r["annuity_fn"](s_new)
            h0 = float(r["H0"])
            strip_df = r["strip_df"]
            strip_cap = side_sign * float(r["pv_sabr_eur"]) / max(p0_t, 1e-12)

            if tau_e <= 1e-9:
                statut = "Settled (Cash)" if tau_p < -1e-9 else "Fixed (tau=0)"
                ca_t_bp = 0.0
                delta_cms = -side_sign * n * df_t_tp * ((s_new) - (s0 + ca0_dec))
                swap_mtm = side_sign * h0 * (df_t_te * a_spot_new) * (s_new - s0)
                opt_pay = 0.0
                for _, sr in strip_df.iterrows():
                    kk = float(sr["K"])
                    wk = float(sr["Exact CM Notional (EUR)"])
                    tp_opt = sr["Instrument"]
                    if tp_opt == "Receiver":
                        opt_pay += wk * max(kk - s_new, 0.0)
                    elif tp_opt == "Payer":
                        opt_pay += wk * max(s_new - kk, 0.0)
                    else:
                        opt_pay += 0.5 * wk * abs(s_new - kk)
                strip_mtm = side_sign * (df_t_te * a_spot_new) * opt_pay
            else:
                statut = f"Live (tau={tau_e:.1f}Y)"
                atm_tau_bp = interpolate_iv_bp(iv_df, tau_e, s_new * 100.0)
                atm_tau_sigma = max(1e-5, (atm_tau_bp + shock_vol_bp) / 10_000.0)

                strip_val_t = 0.0
                for _, sr in strip_df.iterrows():
                    kk = float(sr["K"])
                    wk = float(sr["Exact CM Notional (EUR)"])
                    tp_opt = sr["Instrument"]
                    if sticky_mode.startswith("Sticky-Strike"):
                        iv_k = max(1e-5, (interpolate_iv_bp(iv_df, tau_e, kk * 100.0) + shock_vol_bp) / 10_000.0)
                    else:
                        iv_k = max(1e-5, normal_sabr_iv(s_new, kk, tau_e, atm_tau_sigma, rho, nu))
                    px_t = bachelier_swaption_price(s_new, kk, tau_e, iv_k, a_fwd_t, tp_opt)["price_per_1"]
                    strip_val_t += wk * px_t

                dk = spec.dk_bp / 10_000.0
                half_n = max(1, int(round(spec.range_bp / spec.dk_bp)))
                raw_a_new = sum(math.pow(1.0 + s_new, -j) for j in range(1, tenor + 1))
                c0_t = a_spot_new / raw_a_new
                lag_t = float(r["lag"])
                raw_lag_new = math.pow(1.0 + s_new, -lag_t) if lag_t > 0 else 1.0
                c_lag_t = (df_t_tp / max(df_t_te, 1e-12)) / raw_lag_new if lag_t > 0 else 1.0

                ca_pv_new = 0.0
                for m in range(-half_n, half_n + 1):
                    kk = max(0.0005, round(s_new + m * dk, 6))
                    tp_k = "ATM Straddle" if abs(kk - s_new) < 1e-6 else ("Receiver" if kk < s_new else "Payer")
                    _, hp_k, hpp_k = _h_derivatives(kk, tenor, c0_t, lag_t, c_lag_t)
                    wk_new = max(0.0, n * (2.0 * hp_k + (kk - s_new) * hpp_k) * dk)
                    if sticky_mode.startswith("Sticky-Strike"):
                        iv_k2 = max(1e-5, (interpolate_iv_bp(iv_df, tau_e, kk * 100.0) + shock_vol_bp) / 10_000.0)
                    else:
                        iv_k2 = max(1e-5, normal_sabr_iv(s_new, kk, tau_e, atm_tau_sigma, rho, nu))
                    px_k2 = bachelier_swaption_price(s_new, kk, tau_e, iv_k2, a_fwd_t, tp_k)["price_per_1"]
                    ca_pv_new += wk_new * px_k2

                ca_t_bp = (ca_pv_new / max(n * df_t_tp, 1e-12)) * 10_000.0
                ca_t_dec = ca_t_bp * 1e-4
                delta_cms = -side_sign * n * df_t_tp * ((s_new + ca_t_dec) - (s0 + ca0_dec))
                swap_mtm = side_sign * h0 * a_fwd_t * (s_new - s0)
                strip_mtm = side_sign * strip_val_t

        net_pnl = delta_cms + swap_mtm + (strip_mtm - strip_cap)
        tot_delta_cms += delta_cms
        tot_swap_mtm += swap_mtm
        tot_strip_mtm += strip_mtm
        tot_strip_cost_cap += strip_cap

        rows.append(
            {
                "Bucket": b["Label"],
                "Status": statut,
                "Rem. Expiry (Y)": round(tau_e, 2),
                "Shocked Fwd S(t) (%)": s_new * 100.0,
                "Residual CA (bp)": ca_t_bp,
                "CMS Leg MtM Chg (EUR)": delta_cms,
                "Delta Swap H0 MtM (EUR)": swap_mtm,
                "Net Strip MtM (EUR)": strip_mtm - strip_cap,
                "Net Hedged P&L (EUR)": net_pnl,
            }
        )

    return {
        "df": pd.DataFrame(rows),
        "tot_delta_cms": tot_delta_cms,
        "tot_swap_mtm": tot_swap_mtm,
        "tot_strip_net": tot_strip_mtm - tot_strip_cost_cap,
        "tot_net_pnl": tot_delta_cms + tot_swap_mtm + (tot_strip_mtm - tot_strip_cost_cap),
    }
