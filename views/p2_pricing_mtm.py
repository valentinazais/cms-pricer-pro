"""Sheet 2 — Pricing & MtM: Spot Valuation, Schedule & Roll-Down Simulator."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from core.cms_engine import analyze_deal, simulate_mtm_at_date
from core.market import build_discount_curve
from state import ensure_state, get_deal_spec
from ui.theme import fmt_eur

ensure_state()
spec = get_deal_spec()
zero_df = st.session_state["zero_df"]
iv_df = st.session_state["iv_df"]
sabr_params = st.session_state["sabr_params"]
curve_df = build_discount_curve(zero_df)
analysis = analyze_deal(spec, curve_df, iv_df)
buckets = analysis["buckets"]

st.title("2. Pricing & MtM")

# --- Spot Valuation (t=0) ---
st.subheader("Valuation (t=0)")
k1, k2, k3, k4 = st.columns(4)
k1.metric("Forward S0", f"{analysis['weighted_fwd_rate']*100:.3f} %")
k2.metric("Convexity Adj.", f"{analysis['weighted_ca_sabr_bp']:+.2f} bp")
k3.metric("Fair CMS", f"{analysis['weighted_cms_rate']*100:.4f} %")
k4.metric("Strip PV", fmt_eur(analysis["total_pv_sabr_eur"]))

if spec.convention.startswith("In-Advance"):
    sum_p_tp = max(sum(r["P_Tp"] for r in buckets), 1e-12)
    w_ta_approx = sum(r["P_Tp"] * r["ta_approx_bp"] for r in buckets) / sum_p_tp
    st.caption(f"Timing Adj: {w_ta_approx:+.2f} bp")

# --- Full-Width Schedule ---
rows = []
for r in buckets:
    b = r["bucket"]
    rows.append(
        {
            "Coupon": b["Coupon"],
            "Bucket": b["Label"],
            "P(0, Tp)": r["P_Tp"],
            "Fwd S0": r["S0"] * 100.0,
            "ATM Vol": r["atm_iv_bp"],
            "Swap H0": r["H0"],
            "SABR CA": r["ca_sabr_bp"],
            "Fair CMS": r["S0"] * 100.0 + r["ca_sabr_bp"] / 100.0,
            "Strip PV": r["pv_sabr_eur"],
        }
    )

df_sched = pd.DataFrame(rows)
st.dataframe(
    df_sched.style.format(
        {
            "P(0, Tp)": "{:.5f}",
            "Fwd S0": "{:.3f} %",
            "ATM Vol": "{:.1f}",
            "Swap H0": "{:,.0f}",
            "SABR CA": "{:+.2f}",
            "Fair CMS": "{:.4f} %",
            "Strip PV": "{:,.0f}",
        }
    ),
    width="stretch",
    hide_index=True,
)
st.download_button(
    "Export CSV",
    data=df_sched.to_csv(index=False).encode("utf-8"),
    file_name=f"cms_{spec.cms_tenor}y_{spec.maturity_years}y_pricing.csv",
    mime="text/csv",
)

st.divider()

# --- MtM Roll-Down ---
st.subheader("MtM Roll-Down")

s1, s2, s3, s4 = st.columns([1.2, 1.2, 1.2, 1.1])
with s1:
    eval_t = st.slider(
        "Val Date (Y)",
        min_value=0.0,
        max_value=float(spec.maturity_years),
        value=min(1.0, float(spec.maturity_years)),
        step=0.25,
    )
with s2:
    shock_r_bp = st.slider("Rate Shift (bp)", -200, 200, 100, step=10)
with s3:
    shock_vol_bp = st.slider("Vol Shift (bp)", -50, 50, 0, step=5)
with s4:
    sticky_mode = st.selectbox("Smile Mode", ["Sticky-Strike", "Sticky-Delta"])

mtm = simulate_mtm_at_date(
    deal_res=analysis,
    spec=spec,
    zero_df=zero_df,
    iv_df=iv_df,
    sabr_params=sabr_params,
    eval_t=float(eval_t),
    shock_r_bp=float(shock_r_bp),
    shock_vol_bp=float(shock_vol_bp),
    sticky_mode=sticky_mode,
)

m1, m2, m3, m4 = st.columns(4)
m1.metric("CMS MtM", fmt_eur(mtm["tot_delta_cms"]))
m2.metric("Swap MtM", fmt_eur(mtm["tot_swap_mtm"]))
m3.metric("Strip MtM", fmt_eur(mtm["tot_strip_net"]))
m4.metric("Net P&L", f"{mtm['tot_net_pnl']:+,.2f} EUR".replace(",", " "))

st.dataframe(
    mtm["df"].style.format(
        {
            "Rem. Expiry": "{:.2f}",
            "Shocked S(t)": "{:.3f} %",
            "Resid. CA": "{:+.2f}",
            "CMS MtM": "{:+,.0f}",
            "Swap MtM": "{:+,.0f}",
            "Strip MtM": "{:+,.0f}",
            "Net P&L": "{:+,.2f}",
        }
    ),
    width="stretch",
    hide_index=True,
)
