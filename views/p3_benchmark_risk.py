"""Sheet 3 — Benchmark & Strip: Cross-Model CA Validation and Replication Portfolio."""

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

st.title("3. Benchmark & Strip")

if not stoch_buckets:
    st.warning("No stochastic buckets.")
    st.stop()

# --- 1. Model Benchmark ---
st.subheader("Model Benchmark")
mc_paths = st.select_slider(
    "MC Paths",
    options=[10_000, 30_000, 60_000],
    value=30_000,
)
bench_df = benchmark_models(analysis, spec, iv_df, sabr_params, n_paths_half=mc_paths // 2)

col_btbl, col_bplt = st.columns([1.3, 1.0])
with col_btbl:
    st.dataframe(
        bench_df.style.format(
            {
                "Fwd S0": "{:.3f} %",
                "ATM Vol": "{:.1f}",
                "Analytic": "{:+.2f}",
                "Desk Grid": "{:+.2f}",
                "Hagan": "{:+.2f}",
                "LSR": "{:+.2f}",
                "Monte-Carlo": "{:+.2f}",
                "MC Err": "{:.3f}",
            }
        ),
        width="stretch",
        hide_index=True,
    )

with col_bplt:
    fig_b = go.Figure()
    for name, col_name, color in [
        ("Analytic", "Analytic", "#94a3b8"),
        ("Hagan", "Hagan", "#38bdf8"),
        ("LSR", "LSR", "#10b981"),
        ("Monte-Carlo", "Monte-Carlo", "#f59e0b"),
    ]:
        fig_b.add_trace(go.Bar(x=bench_df["Bucket"], y=bench_df[col_name], name=name, marker_color=color))
    style_fig(fig_b, "Model CA (bp)", height=320)
    fig_b.update_layout(barmode="group")
    st.plotly_chart(fig_b, width="stretch")

st.divider()

# --- 2. Replication Strip ---
st.subheader("Replication Strip")
labels = [b["bucket"]["Label"] for b in stoch_buckets]
sel_lbl = st.radio("Bucket", labels, horizontal=True)
b_res = next(b for b in stoch_buckets if b["bucket"]["Label"] == sel_lbl)
strip_df = b_res["strip_df"]
pdf = b_res["payoff_df"]

color_map = {"Receiver": "#38bdf8", "ATM Straddle": "#f59e0b", "Payer": "#10b981"}
fig_w = go.Figure()
for tp_name, col in color_map.items():
    sub = strip_df[strip_df["Type"] == tp_name]
    fig_w.add_trace(go.Bar(x=sub["Strike"], y=sub["Exact CM"], name=tp_name, marker_color=col))
style_fig(fig_w, f"Strip Weights ({sel_lbl})", height=320)
fig_w.update_xaxes(title_text="Strike (%)")
fig_w.update_yaxes(title_text="Notional (EUR)")
st.plotly_chart(fig_w, width="stretch")

fig_p = go.Figure()
fig_p.add_trace(
    go.Scatter(
        x=pdf["S (%)"],
        y=pdf["Pre-Hedge"],
        name="Pre-Hedge",
        line=dict(color="#ef4444", width=2.2, dash="dash"),
    )
)
fig_p.add_trace(
    go.Scatter(
        x=pdf["S (%)"],
        y=pdf["Swaption Strip"],
        name="Swaption Strip",
        line=dict(color="#10b981", width=2.4),
    )
)
fig_p.add_trace(
    go.Scatter(
        x=pdf["S (%)"],
        y=pdf["Net Payoff"],
        name="Net Payoff",
        line=dict(color="#f59e0b", width=2.8),
    )
)
style_fig(fig_p, f"Payoff Profile ({sel_lbl})", height=320)
fig_p.update_xaxes(title_text="Swap Rate S (%)")
fig_p.update_yaxes(title_text="Payoff (EUR)")
st.plotly_chart(fig_p, width="stretch")

cols_strip = [
    "Strike",
    "Type",
    "Exact CM",
    "Hagan",
    "SABR IV",
    "Price (bp)",
    "Strip PV",
    "Vega",
    "Gamma",
]
st.dataframe(
    strip_df[cols_strip].style.format(
        {
            "Strike": "{:.2f} %",
            "Exact CM": "{:,.0f}",
            "Hagan": "{:,.0f}",
            "SABR IV": "{:.1f}",
            "Price (bp)": "{:.2f}",
            "Strip PV": "{:,.2f}",
            "Vega": "{:.2f}",
            "Gamma": "{:,.2f}",
        }
    ),
    width="stretch",
    hide_index=True,
)
st.download_button(
    "Export Strip",
    data=strip_df[cols_strip].to_csv(index=False).encode("utf-8"),
    file_name=f"cms_strip_{sel_lbl}.csv",
    mime="text/csv",
)
