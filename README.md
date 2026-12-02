# CMS Pricer Pro

Static swaption replication, Normal SABR convexity adjustment, and mark-to-market roll-down engine for Constant Maturity Swaps (CMS).

---

## Core Pricing & Convexity Architecture

A CMS coupon pays $N \cdot S_{T_e}$ as a single lump-sum cashflow at $T_p$, whereas a vanilla forward swap settles over $M$ future coupons discounted by the stochastic swap annuity $A(S) = c_0 \sum_{j=1}^{M} (1+S)^{-j}$.

### 1. First-Order Delta Hedge (`Swap H0`)

Matching first-order rate sensitivity around forward rate $S_0$ at zero upfront cost sets the forward swap notional:

```math
H_0 = \frac{N \cdot P(0, T_p)}{A_{\text{fwd}, 0}}
```

Comparing the cash CMS liability with the discounted swap payout leaves a strictly concave P&L residual for a CMS seller ($L(S) \le 0$): rising rates discount swap gains harder ($A(S) < A(S_0)$), while falling rates amplify swap losses.

### 2. Geometry-Driven Replication Strip (Zero Volatility Needed)

Physical swaptions settle on $A(S) \cdot \max(\pm(S - K), 0)$. Factoring $A(S)$ out isolates $g(S) = N(S - S_0)h(S) - H_0(S - S_0)$ with $h(S) = D(S)/A(S)$. Carr-Madan yields fixed strike notionals determined strictly by curve geometry:

```math
w_{\text{CM}}(K_i) = N\left[2h'(K_i) + (K_i - S_0)h''(K_i)\right]\Delta K \approx \frac{2 N D(K_i) q \Delta K}{A(K_i)}
```

* $K_i < S_0$: OTM **Receiver** swaptions
* $K_i = S_0$: **ATM Straddle** ($0.5\text{ Rec} + 0.5\text{ Pay}$)
* $K_i > S_0$: OTM **Payer** swaptions

### 3. Single Market Strip Defines Fair CA

Pricing this static strip on the Bachelier **Normal ($\beta = 0$) SABR** volatility surface determines the market Convexity Adjustment and fair CMS coupon rate:

```math
\text{CA}_{\text{Exact}} = \frac{1}{N \cdot P(0, T_p)} \sum_{K_i} w_{\text{CM}}(K_i) \cdot \text{Price}_{\text{Bachelier}}\left(S_0, K_i, T_e, \sigma_{\text{SABR}}(K_i)\right)
```

```math
S_{\text{CMS}} = S_0 + \text{CA}_{\text{Exact}}
```

---

## Application Workflow

| Sheet | Scope | Key Convexity Outputs |
| :--- | :--- | :--- |
| **`1. Inputs`** | Deal specs, zero curve & Normal SABR surface | Presets (`EUR Curve` / `Flat 3%`), implied `1Y` forwards, $\alpha_{\text{ATM}}$, skew $\rho$, vol-of-vol $\nu$ |
| **`2. Pricing & MtM`** | $t = 0$ fair pricing & roll-down simulator | `Forward S0`, `Convexity Adj.`, `Fair CMS`, `Strip PV`, CSV export, `MtM Roll-Down` ($\tau_e = T_e - t$) |
| **`3. Benchmark & Strip`** | Cross-model validation & option weights | Analytic / Hagan / LSR / Monte-Carlo CA, `Strip Weights`, `Payoff Profile`, strike schedule CSV |

---

## Validation Methods & Assumptions

All desk replication prices on Sheet 3 are cross-checked against:

* **Analytic Approximation:** $q \sigma_{\text{ATM}}^2 T_e - \frac{T_p - T_e}{1+S_0}\sigma_{\text{ATM}}^2 T_e$
* **Continuous Hagan Quadrature:** High-resolution integration ($\Delta K = 10\text{ bp}$, $\pm 500\text{ bp}$)
* **Piterbarg Linear Swap Rate (LSR):** Constant curvature weights $w_{\text{LSR}} = 2 N h'(S_0)\Delta K$
* **SABR Monte-Carlo ($\mathbb{Q}^A \to \mathbb{Q}^{T_p}$):** Antithetic Normal SABR simulation under Radon-Nikodym measure change with martingale control variate

**Assumptions:** Single-curve annual compounding $(1+r_T)^{-T}$; unconstrained Hagan (2002) Normal SABR wing extrapolation.

---

## Run & Deploy

```bash
pip install -r requirements.txt
streamlit run app.py
```

To deploy on **Streamlit Community Cloud**, select branch **`main`** and main file **`app.py`**.
