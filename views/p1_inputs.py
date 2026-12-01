"""Sheet 1 — Market Data & Deal Terms: Zero Curve, Normal SABR Swaption Cube, Contract Specs."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

from core.market import build_discount_curve
from state import ensure_state, load_preset, regenerate_iv_from_sabr
from ui.theme import style_fig

ensure_state()

st.title("1. Market Data & Deal Terms")

# --- Market Data Snapshots ---
p1, p2, p3 = st.columns([1.2, 1.2, 2.6])
with p1:
    if st.button("EUR Steep Curve + SABR Smile", width="stretch"):
        load_preset("eur_curve")
        st.rerun()
with p2:
    if st.button("Flat 3.00% Benchmark Curve", width="stretch"):
        load_preset("flat")
        st.rerun()
with p3:
    lbl = "Flat 3.00% Benchmark" if st.session_state.get("preset_name") == "flat" else "EUR Steep Curve + SABR"
    st.caption(f"Loaded Market Snapshot: {lbl}")

st.divider()

# --- 1. Contract & Replication Grid ---
st.subheader("Contract Specification & Replication Grid")
cfg = st.session_state["deal_cfg"]
c1, c2, c3, c4 = st.columns(4)
with c1:
    cfg["notional"] = st.number_input(
        "Notional (EUR)",
        min_value=100_000,
        max_value=500_000_000,
        value=int(cfg["notional"]),
        step=500_000,
    )
    cfg["side"] = st.selectbox(
        "Position",
        ["Short CMS (Pay CMS / Short Convexity)", "Long CMS (Receive CMS / Long Convexity)"],
        index=0 if cfg["side"].startswith("Short") else 1,
    )
with c2:
    prev_tenor = int(cfg["cms_tenor"])
    cfg["cms_tenor"] = st.selectbox(
        "CMS Index Tenor (Y)",
        [2, 3, 5, 7, 10],
        index=[2, 3, 5, 7, 10].index(prev_tenor) if prev_tenor in [2, 3, 5, 7, 10] else 1,
    )
    if int(cfg["cms_tenor"]) != prev_tenor:
        regenerate_iv_from_sabr()
    cfg["maturity_years"] = st.slider("Swap Maturity (Y)", 1, 5, int(cfg["maturity_years"]))
with c3:
    cfg["convention"] = st.selectbox(
        "Fixing / Payment Convention",
        ["In-Arrears (Tp = Te)", "In-Advance (Tp = Te + 1Y)"],
        index=0 if cfg["convention"].startswith("In-Arrears") else 1,
    )
    cfg["bid_ask_bp"] = st.number_input(
        "Swaption Vol Bid-Ask Spread (bp)",
        min_value=0.0,
        max_value=10.0,
        value=float(cfg["bid_ask_bp"]),
        step=0.25,
    )
with c4:
    cfg["dk_bp"] = st.select_slider(
        "Strike Grid Step dK (bp)",
        options=[10.0, 25.0, 50.0, 100.0],
        value=float(cfg["dk_bp"]) if float(cfg["dk_bp"]) in [10.0, 25.0, 50.0, 100.0] else 25.0,
    )
    cfg["range_bp"] = st.select_slider(
        "Strike Wing Span +/- (bp)",
        options=[150.0, 200.0, 250.0, 300.0],
        value=float(cfg["range_bp"]) if float(cfg["range_bp"]) in [150.0, 200.0, 250.0, 300.0] else 250.0,
    )

st.divider()

# --- 2. Zero-Coupon & Forward Curve ---
st.subheader("Zero-Coupon Curve & Implied Forward Curve")
col_tbl, col_plot = st.columns([1.05, 1.35])

with col_tbl:
    edited_zeros = st.data_editor(
        st.session_state["zero_df"],
        width="stretch",
        hide_index=True,
        num_rows="fixed",
        disabled=["Tenor (Y)"],
        column_config={
            "Tenor (Y)": st.column_config.NumberColumn(format="%dY"),
            "Zero Rate (%)": st.column_config.NumberColumn(min_value=-1.0, max_value=15.0, step=0.05, format="%.2f %%"),
        },
        key="zero_editor_en",
    )
    if not edited_zeros.equals(st.session_state["zero_df"]):
        st.session_state["zero_df"] = edited_zeros.copy()
        regenerate_iv_from_sabr()

curve_df = build_discount_curve(st.session_state["zero_df"])

with col_plot:
    fig_c = go.Figure()
    fig_c.add_trace(
        go.Scatter(
            x=curve_df["Tenor (Y)"],
            y=curve_df["Zero Rate (%)"],
            name="Zero Rate (%)",
            mode="lines+markers",
            line=dict(color="#38bdf8", width=2.4),
        )
    )
    fig_c.add_trace(
        go.Scatter(
            x=curve_df["Tenor (Y)"],
            y=curve_df["1Y Forward (%)"],
            name="1Y Implied Forward (%)",
            mode="lines+markers",
            line=dict(color="#f59e0b", width=2.2, dash="dash"),
        )
    )
    style_fig(fig_c, "Yield Curve Term Structure", height=300)
    fig_c.update_xaxes(title_text="Tenor (Y)", dtick=1)
    fig_c.update_yaxes(title_text="Rate (%)")
    st.plotly_chart(fig_c, width="stretch")

    with st.expander("Discount Factors P(0, T) & 1Y Forwards"):
        st.dataframe(
            curve_df.style.format(
                {"Zero Rate (%)": "{:.2f} %", "P(0, T)": "{:.6f}", "1Y Forward (%)": "{:.3f} %"}
            ),
            width="stretch",
            hide_index=True,
        )

st.divider()

# --- 3. Normal SABR Swaption Volatility Surface ---
st.subheader("Swaption Implied Volatility Surface (Bachelier Normal, bp)")
sabr = st.session_state["sabr_params"]
sc1, sc2, sc3, sc4 = st.columns([1.1, 1.1, 1.8, 1.0])
with sc1:
    sabr["rho"] = st.slider("SABR Skew (rho)", -0.80, 0.80, float(sabr["rho"]), step=0.05)
with sc2:
    sabr["nu"] = st.slider("SABR Vol-of-Vol (nu)", 0.0, 1.20, float(sabr["nu"]), step=0.05)
with sc3:
    atm_row = st.columns(3)
    for idx_te, te in enumerate([1, 2, 3]):
        with atm_row[idx_te]:
            sabr["atm_vols"][te] = st.number_input(
                f"ATM Vol {te}Y (bp)",
                min_value=10.0,
                max_value=300.0,
                value=float(sabr["atm_vols"][te]),
                step=2.0,
            )
    for te_extra in [4, 5, 6]:
        sabr["atm_vols"].setdefault(te_extra, sabr["atm_vols"][3])
with sc4:
    st.write("")
    st.write("")
    if st.button("Recalibrate Surface from SABR", width="stretch"):
        regenerate_iv_from_sabr()
        st.rerun()

iv_df = st.session_state["iv_df"]
strike_cols = [c for c in iv_df.columns if str(c).endswith("%") and c != "Fwd S0 (%)"]

edited_iv = st.data_editor(
    iv_df,
    width="stretch",
    hide_index=True,
    disabled=["Expiry", "Te", "Fwd S0 (%)"],
    column_config={
        "Expiry": st.column_config.TextColumn("Expiry"),
        "Te": None,
        "Fwd S0 (%)": st.column_config.NumberColumn("Fwd S0 (%)", format="%.3f %%"),
        **{c: st.column_config.NumberColumn(c, min_value=5.0, max_value=400.0, step=1.0, format="%.1f") for c in strike_cols},
    },
    key="iv_editor_en",
)
if not edited_iv.equals(iv_df):
    st.session_state["iv_df"] = edited_iv.copy()

fig_iv = go.Figure()
k_vals = [float(c.replace("%", "")) for c in strike_cols]
palette = ["#38bdf8", "#10b981", "#f59e0b", "#a78bfa", "#f472b6", "#94a3b8"]
for idx_r, row in st.session_state["iv_df"].iterrows():
    if idx_r < int(cfg["maturity_years"]) + 1:
        fig_iv.add_trace(
            go.Scatter(
                x=k_vals,
                y=[float(row[c]) for c in strike_cols],
                name=f"{row['Expiry']} (S0={row['Fwd S0 (%)']:.2f}%)",
                mode="lines+markers",
                line=dict(color=palette[idx_r % len(palette)], width=2.2),
            )
        )
style_fig(fig_iv, "Normal SABR Swaption Volatility Smiles by Expiry (bp)", height=300)
fig_iv.update_xaxes(title_text="Strike K (%)")
fig_iv.update_yaxes(title_text="Implied Vol (bp)")
st.plotly_chart(fig_iv, width="stretch")
