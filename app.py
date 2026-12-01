"""Entrypoint — CMS Pricer Pro (Market Data, Pricing & MtM, Replication & Benchmark)."""

from __future__ import annotations

import streamlit as st

from core.cms_engine import analyze_deal
from core.market import build_discount_curve
from state import ensure_state, get_deal_spec

st.set_page_config(
    page_title="CMS Pricer Pro",
    layout="wide",
)

ensure_state()

pages = [
    st.Page("views/p1_inputs.py", title="1. Market Data & Deal Terms"),
    st.Page("views/p2_pricing_mtm.py", title="2. Pricing, Convexity Adj. & MtM", default=True),
    st.Page("views/p3_benchmark_risk.py", title="3. Replication & Model Benchmark"),
]

with st.sidebar:
    spec = get_deal_spec()
    curve_df = build_discount_curve(st.session_state["zero_df"])
    summary = analyze_deal(spec, curve_df, st.session_state["iv_df"])
    st.markdown("### CMS Quote Summary")
    st.caption(
        f"{spec.side.split('(')[0].strip()} | CMS {spec.cms_tenor}Y | "
        f"{spec.maturity_years}Y | {spec.convention.split('(')[0].strip()}"
    )
    st.metric("Weighted Forward S0", f"{summary['weighted_fwd_rate']*100:.3f} %")
    st.metric("Convexity Adjustment (SABR)", f"{summary['weighted_ca_sabr_bp']:+.2f} bp")
    st.metric("Fair CMS Coupon Rate", f"{summary['weighted_cms_rate']*100:.4f} %")
    st.caption(f"Replication Strip PV: **{summary['total_pv_sabr_eur']:,.0f} EUR**".replace(",", " "))

pg = st.navigation(pages)
pg.run()
