"""Sheet 3 — Static Replication Strip & Cross-Model Benchmark (Hagan / LSR / Monte-Carlo)."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from core.cms_engine import analyze_deal, benchmark_models
from core.market import build_discount_curve
from state import ensure_state, get_deal_spec
from ui.theme import style_fig

ensure_state()
spec = get_deal_spec()
zero_df = st.session_state["zero_df"]
iv_df = st.session_state["iv_df"]
sabr_params = st.session_state["sabr_params"]
curve_df = build_discount_curve(zero_df)
analysis = analyze_deal(spec, curve_df, iv_df)
stoch_buckets = [b for b in analysis["buckets"] if not b["deterministic"]]

st.title("3. Static Replication & Model Benchmark")

if not stoch_buckets:
    st.warning("No stochastic coupon buckets active under current deal specification.")
    st.stop()

# --- 1. Cross-Model Validation Benchmark ---
st.subheader("Cross-Model Validation: Analytic vs Hagan vs Piterbarg LSR vs Monte-Carlo")
mc_paths = st.select_slider(
    "Antithetic Monte-Carlo Paths (under Q^A -> Q^Tp measure change)",
    options=[10_000, 30_000, 60_000],
    value=30_000,
)
bench_df = benchmark_models(analysis, spec, iv_df, sabr_params, n_paths_half=mc_paths // 2)

col_btbl, col_bplt = st.columns([1.3, 1.0])
with col_btbl:
    st.dataframe(
        bench_df.style.format(
            {
                "Fwd S0 (%)": "{:.3f} %",
                "ATM Vol (bp)": "{:.1f}",
                "Analytic CA (bp)": "{:+.2f}",
                "Desk Grid Hagan (bp)": "{:+.2f}",
                "Continuous Hagan SABR (bp)": "{:+.2f}",
                "Piterbarg LSR SABR (bp)": "{:+.2f}",
                "Monte-Carlo SABR (bp)": "{:+.2f}",
                "MC StdErr (bp)": "{:.3f}",
            }
        ),
        width="stretch",
        hide_index=True,
    )

with col_bplt:
    fig_b = go.Figure()
    for name, col_name, color in [
        ("Analytic", "Analytic CA (bp)", "#94a3b8"),
        ("Continuous Hagan", "Continuous Hagan SABR (bp)", "#38bdf8"),
        ("Piterbarg LSR", "Piterbarg LSR SABR (bp)", "#10b981"),
        ("Monte-Carlo SABR", "Monte-Carlo SABR (bp)", "#f59e0b"),
    ]:
        fig_b.add_trace(go.Bar(x=bench_df["Bucket"], y=bench_df[col_name], name=name, marker_color=color))
    style_fig(fig_b, "Model Convergence Across Fixing Buckets (bp)", height=320)
    fig_b.update_layout(barmode="group")
    st.plotly_chart(fig_b, width="stretch")

st.divider()

# --- 2. Carr-Madan Static Replication Strip ---
st.subheader("Static Replication Strip (Swaptions & Delta Swap)")
labels = [b["bucket"]["Label"] for b in stoch_buckets]
sel_lbl = st.radio("Select Bucket:", labels, horizontal=True)
b_res = next(b for b in stoch_buckets if b["bucket"]["Label"] == sel_lbl)
strip_df = b_res["strip_df"]
pdf = b_res["payoff_df"]

color_map = {"Receiver": "#38bdf8", "ATM Straddle": "#f59e0b", "Payer": "#10b981"}
fig_w = go.Figure()
for tp_name, col in color_map.items():
    sub = strip_df[strip_df["Instrument"] == tp_name]
    fig_w.add_trace(go.Bar(x=sub["Strike K (%)"], y=sub["Exact CM Notional (EUR)"], name=tp_name, marker_color=col))
style_fig(fig_w, f"Carr-Madan Replication Notionals — {sel_lbl}", height=320)
fig_w.update_xaxes(title_text="Strike K (%)")
fig_w.update_yaxes(title_text="Notional (EUR)")
st.plotly_chart(fig_w, width="stretch")

fig_p = go.Figure()
fig_p.add_trace(
    go.Scatter(
        x=pdf["S (%)"],
        y=pdf["Unhedged Residual (EUR)"],
        name="Pre-Option Residual",
        line=dict(color="#ef4444", width=2.2, dash="dash"),
    )
)
fig_p.add_trace(
    go.Scatter(
        x=pdf["S (%)"],
        y=pdf["Swaption Strip Payoff (EUR)"],
        name="Swaption Strip Payoff",
        line=dict(color="#10b981", width=2.4),
    )
)
fig_p.add_trace(
    go.Scatter(
        x=pdf["S (%)"],
        y=pdf["Net Hedged Payoff (EUR)"],
        name="Net Hedged Payoff",
        line=dict(color="#f59e0b", width=2.8),
    )
)
style_fig(fig_p, f"Terminal Payoff Profile at Te — {sel_lbl}", height=320)
fig_p.update_xaxes(title_text="Swap Rate S at Fixing (%)")
fig_p.update_yaxes(title_text="Payoff (EUR)")
st.plotly_chart(fig_p, width="stretch")

cols_strip = [
    "Strike K (%)",
    "Instrument",
    "Exact CM Notional (EUR)",
    "Hagan Notional (EUR)",
    "SABR Smile IV (bp)",
    "SABR Price (bp)",
    "SABR Strip PV (EUR)",
    "Vega (EUR/bp)",
    "Gamma (EUR)",
]
st.dataframe(
    strip_df[cols_strip].style.format(
        {
            "Strike K (%)": "{:.2f} %",
            "Exact CM Notional (EUR)": "{:,.0f}",
            "Hagan Notional (EUR)": "{:,.0f}",
            "SABR Smile IV (bp)": "{:.1f}",
            "SABR Price (bp)": "{:.2f}",
            "SABR Strip PV (EUR)": "{:,.2f}",
            "Vega (EUR/bp)": "{:.2f}",
            "Gamma (EUR)": "{:,.2f}",
        }
    ),
    width="stretch",
    hide_index=True,
)
st.download_button(
    f"Export {sel_lbl} Replication Strip (CSV)",
    data=strip_df[cols_strip].to_csv(index=False).encode("utf-8"),
    file_name=f"cms_strip_{sel_lbl}.csv",
    mime="text/csv",
)
