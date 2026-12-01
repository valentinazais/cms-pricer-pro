"""Plotly styling and formatting utilities for CMS Pricer Pro."""

from __future__ import annotations

import plotly.graph_objects as go


def style_fig(fig: go.Figure, title: str = "", height: int = 360) -> go.Figure:
    """Apply clean institutional chart styling."""
    fig.update_layout(
        title=dict(text=title, font=dict(size=14), x=0.01, xanchor="left", y=0.96),
        height=height,
        margin=dict(l=48, r=20, t=44 if title else 24, b=76),
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="top", y=-0.24, xanchor="center", x=0.5),
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(148,163,184,0.06)",
    )
    fig.update_xaxes(showgrid=True, gridcolor="rgba(148,163,184,0.16)", zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor="rgba(148,163,184,0.16)", zerolinecolor="rgba(148,163,184,0.4)")
    return fig


def fmt_eur(val: float) -> str:
    """Format euro quantities cleanly."""
    return f"{val:,.0f} EUR".replace(",", " ")
