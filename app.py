"""Entrypoint — CMS Pricer Pro (Inputs, Pricing & MtM, Benchmark & Strip)."""

from __future__ import annotations

import streamlit as st

from core.cms_engine import analyze_deal
from core.market import build_discount_curve
from state import ensure_state, get_deal_spec

st.set_page_config(
    page_title="CMS Pricer",
    layout="wide",
)

ensure_state()

pages = [
    st.Page("views/p1_inputs.py", title="1. Inputs"),
    st.Page("views/p2_pricing_mtm.py", title="2. Pricing & MtM", default=True),
    st.Page("views/p3_benchmark_risk.py", title="3. Benchmark & Strip"),
]

with st.sidebar:
    spec = get_deal_spec()
    curve_df = build_discount_curve(st.session_state["zero_df"])
    summary = analyze_deal(spec, curve_df, st.session_state["iv_df"])
    st.markdown("### CMS Quote")
    st.caption(
        f"{spec.side} | {spec.cms_tenor}Y | "
        f"{spec.maturity_years}Y | {spec.convention}"
    )
    st.metric("Forward S0", f"{summary['weighted_fwd_rate']*100:.3f} %")
    st.metric("Convexity Adj.", f"{summary['weighted_ca_sabr_bp']:+.2f} bp")
    st.metric("Fair CMS", f"{summary['weighted_cms_rate']*100:.4f} %")
    st.caption(f"Strip PV: **{summary['total_pv_sabr_eur']:,.0f} EUR**".replace(",", " "))

pg = st.navigation(pages)
pg.run()
