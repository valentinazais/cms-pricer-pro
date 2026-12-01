"""Market curve construction, Normal SABR (beta=0) IV generation, and Bachelier swaption pricing."""

from __future__ import annotations

import math
from typing import Iterable

import numpy as np
import pandas as pd
from scipy.stats import norm


def build_discount_curve(zero_rates_df: pd.DataFrame) -> pd.DataFrame:
    """Compute discount factors P(0, T) and 1Y implied forward rates from annual zero rates.

    Args:
        zero_rates_df: DataFrame with columns ['Tenor (Y)', 'Zero Rate (%)'].

    Returns:
        Enriched DataFrame with 'P(0, T)' and '1Y Forward (%)'.
    """
    df = zero_rates_df.sort_values("Tenor (Y)").reset_index(drop=True).copy()
    t = df["Tenor (Y)"].astype(float)
    r = df["Zero Rate (%)"].astype(float) / 100.0
    df["P(0, T)"] = np.power(1.0 + r, -t)

    fwds = []
    prev_p = 1.0
    prev_t = 0.0
    for ti, pi in zip(t, df["P(0, T)"]):
        dt = max(ti - prev_t, 1e-6)
        fwd = (math.pow(prev_p / pi, 1.0 / dt) - 1.0) * 100.0
        fwds.append(fwd)
        prev_p = pi
        prev_t = ti
    df["1Y Forward (%)"] = fwds
    return df


def discount_factor(curve_df: pd.DataFrame, t: float) -> float:
    """Interpolate log-linearly P(0, t) from the discount curve DataFrame."""
    if t <= 0.0:
        return 1.0
    ts = curve_df["Tenor (Y)"].astype(float).to_numpy()
    log_ps = np.log(curve_df["P(0, T)"].astype(float).to_numpy())
    if t <= ts[-1]:
        return float(np.exp(np.interp(t, ts, log_ps)))
    last_fwd = (log_ps[-2] - log_ps[-1]) / max(ts[-1] - ts[-2], 1e-6)
    return float(np.exp(log_ps[-1] - last_fwd * (t - ts[-1])))


def forward_swap_metrics(
    curve_df: pd.DataFrame, expiry: float, tenor: int
) -> dict[str, float]:
    """Compute forward par swap rate S0, forward annuity A_fwd_0, and spot-at-Te annuity A0.

    Assumes annual fixed-leg payments at expiry + 1, ..., expiry + tenor.
    """
    p_start = discount_factor(curve_df, expiry)
    p_end = discount_factor(curve_df, expiry + tenor)
    pay_dates = [expiry + j for j in range(1, tenor + 1)]
    p_coupons = [discount_factor(curve_df, dt) for dt in pay_dates]
    a_fwd_0 = float(sum(p_coupons))
    s0 = float((p_start - p_end) / a_fwd_0)
    a_spot_0 = float(a_fwd_0 / p_start)
    return {
        "S0": s0,
        "A_fwd_0": a_fwd_0,
        "A_spot_0": a_spot_0,
        "P_Te": p_start,
        "P_end": p_end,
    }


def normal_sabr_iv(
    forward: float,
    strike: float,
    expiry: float,
    alpha_atm: float,
    rho: float,
    nu: float,
) -> float:
    """Hagan (2002) Normal (beta=0) SABR implied volatility (in absolute rate units)."""
    if alpha_atm <= 0.0:
        return 0.0
    if nu <= 1e-8 or expiry <= 0.0:
        return alpha_atm

    diff = forward - strike
    if abs(diff) < 1e-7:
        corr = 1.0 + ((2.0 - 3.0 * rho * rho) / 24.0) * (nu * nu) * expiry
        return alpha_atm * corr

    zeta = (nu / alpha_atm) * diff
    disc = max(1.0 - 2.0 * rho * zeta + zeta * zeta, 1e-12)
    x_zeta = math.log((math.sqrt(disc) + zeta - rho) / (1.0 - rho))
    if abs(x_zeta) < 1e-10:
        ratio = 1.0
    else:
        ratio = zeta / x_zeta
    corr = 1.0 + ((2.0 - 3.0 * rho * rho) / 24.0) * (nu * nu) * expiry
    return float(alpha_atm * ratio * corr)


def build_sabr_iv_grid(
    expiries: Iterable[int],
    strikes: Iterable[float],
    s0_map: dict[int, float],
    atm_vols_bp: dict[int, float],
    rho: float,
    nu: float,
) -> pd.DataFrame:
    """Generate an editable IV grid (Bachelier Normal IV in bp) indexed by Expiry x Strike."""
    rows = []
    for te in expiries:
        s0 = s0_map[te]
        alpha = atm_vols_bp[te] / 10_000.0
        row: dict[str, float | str] = {"Expiry": f"{te}Y", "Te": te, "Fwd S0 (%)": round(s0 * 100.0, 4)}
        for k in strikes:
            iv = normal_sabr_iv(s0, k, float(te), alpha, rho, nu)
            row[f"{k * 100:.2f}%"] = round(iv * 10_000.0, 2)
        rows.append(row)
    return pd.DataFrame(rows)


def bachelier_swaption_price(
    forward: float,
    strike: float,
    expiry: float,
    sigma_n: float,
    a_fwd_0: float,
    opt_type: str,
) -> dict[str, float]:
    """Price and Greeks (per 1 EUR notional) of a physical swaption under Bachelier."""
    std = max(sigma_n * math.sqrt(max(expiry, 1e-9)), 1e-12)

    def _vanilla(is_payer: bool) -> tuple[float, float, float, float]:
        sign = 1.0 if is_payer else -1.0
        d = sign * (forward - strike) / std
        pdf_d = float(norm.pdf(d))
        cdf_d = float(norm.cdf(d))
        undisc = sign * (forward - strike) * cdf_d + std * pdf_d
        price = a_fwd_0 * undisc
        delta = a_fwd_0 * sign * cdf_d
        vega_1bp = a_fwd_0 * math.sqrt(expiry) * pdf_d * 1e-4
        gamma = a_fwd_0 * (pdf_d / std)
        return price, delta, vega_1bp, gamma

    if opt_type == "Payer":
        p, d, v, g = _vanilla(True)
    elif opt_type == "Receiver":
        p, d, v, g = _vanilla(False)
    else:
        p1, d1, v1, g1 = _vanilla(False)
        p2, d2, v2, g2 = _vanilla(True)
        p = 0.5 * (p1 + p2)
        d = 0.5 * (d1 + d2)
        v = 0.5 * (v1 + v2)
        g = 0.5 * (g1 + g2)

    return {
        "price_per_1": float(p),
        "delta_per_1": float(d),
        "vega_1bp_per_1": float(v),
        "gamma_per_1": float(g),
    }
