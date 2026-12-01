"""Shared session state and market data presets for CMS Pricer Pro."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from core.cms_engine import DealSpec
from core.market import build_discount_curve, build_sabr_iv_grid, forward_swap_metrics

MARKET_STRIKES = [0.005 * i for i in range(1, 13)]  # 0.50% .. 6.00% step 0.50%
MAX_PILLARS = 15
SCHEMA_VERSION = 3


def load_preset(preset_name: str) -> None:
    """Populate session_state with EUR swap market curves or flat benchmark."""
    if preset_name == "flat":
        zero_rates = [3.00] * MAX_PILLARS
        st.session_state["deal_cfg"] = {
            "notional": 10_000_000,
            "cms_tenor": 3,
            "maturity_years": 3,
            "convention": "In-Arrears",
            "side": "Short CMS",
            "dk_bp": 25.0,
            "range_bp": 250.0,
            "bid_ask_bp": 1.5,
        }
        atm_vols = {te: 100.0 for te in range(1, 7)}
        rho, nu = 0.0, 0.0
    else:
        zero_rates = [
            2.35, 2.50, 2.68, 2.85, 3.00, 3.12, 3.22, 3.30,
            3.37, 3.43, 3.48, 3.52, 3.55, 3.57, 3.58,
        ]
        st.session_state["deal_cfg"] = {
            "notional": 10_000_000,
            "cms_tenor": 3,
            "maturity_years": 3,
            "convention": "In-Arrears",
            "side": "Short CMS",
            "dk_bp": 25.0,
            "range_bp": 250.0,
            "bid_ask_bp": 1.5,
        }
        atm_vols = {1: 82.0, 2: 88.0, 3: 92.0, 4: 94.0, 5: 95.0, 6: 95.0}
        rho, nu = -0.22, 0.25

    st.session_state["zero_df"] = pd.DataFrame(
        {"Tenor": list(range(1, MAX_PILLARS + 1)), "Zero (%)": zero_rates}
    )
    st.session_state["sabr_params"] = {"atm_vols": atm_vols, "rho": rho, "nu": nu}
    regenerate_iv_from_sabr()
    st.session_state["preset_name"] = preset_name
    st.session_state["_schema_version"] = SCHEMA_VERSION


def regenerate_iv_from_sabr() -> None:
    """Rebuild the Expiry x Strike Normal IV matrix from curve forwards and SABR parameters."""
    curve = build_discount_curve(st.session_state["zero_df"])
    cfg = st.session_state["deal_cfg"]
    tenor = int(cfg["cms_tenor"])
    expiries = list(range(1, 7))
    s0_map = {te: forward_swap_metrics(curve, float(te), tenor)["S0"] for te in expiries}
    sabr = st.session_state["sabr_params"]
    st.session_state["iv_df"] = build_sabr_iv_grid(
        expiries=expiries,
        strikes=MARKET_STRIKES,
        s0_map=s0_map,
        atm_vols_bp=sabr["atm_vols"],
        rho=float(sabr["rho"]),
        nu=float(sabr["nu"]),
    )


def ensure_state() -> None:
    """Initialize defaults and reset automatically if stale session schema is detected."""
    zero_df = st.session_state.get("zero_df")
    iv_df = st.session_state.get("iv_df")
    schema_ok = (
        st.session_state.get("_schema_version") == SCHEMA_VERSION
        and "deal_cfg" in st.session_state
        and zero_df is not None
        and {"Tenor", "Zero (%)"}.issubset(zero_df.columns)
        and iv_df is not None
        and "Fwd S0" in iv_df.columns
    )
    if not schema_ok:
        preset = st.session_state.get("preset_name", "eur_curve")
        load_preset(preset if preset in {"eur_curve", "flat"} else "eur_curve")


def get_deal_spec() -> DealSpec:
    """Construct immutable DealSpec from session_state config."""
    c = st.session_state["deal_cfg"]
    return DealSpec(
        notional=float(c["notional"]),
        cms_tenor=int(c["cms_tenor"]),
        maturity_years=int(c["maturity_years"]),
        convention=str(c["convention"]),
        side=str(c["side"]),
        dk_bp=float(c["dk_bp"]),
        range_bp=float(c["range_bp"]),
        bid_ask_bp=float(c.get("bid_ask_bp", 1.5)),
    )
