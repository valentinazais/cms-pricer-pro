# CMS Pricer Pro

Interactive Constant Maturity Swap (CMS) pricer designed to isolate, visualize, and quantify **convexity**—from yield-curve geometry to static swaption replication, cross-model validation, and mark-to-market roll-down.

---

## Application Workflow

| Sheet | Scope | Key Outputs to Observe Convexity |
| :--- | :--- | :--- |
| **1. Market Data & Deal Terms** | Deal specs, zero curve, Normal SABR ($\beta = 0$) swaption grid (`Expiry × Strike`) | Implied `1Y` forwards, forward par swap rates $S_0$, smile skew ($\rho$) & wing curvature ($\nu$) |
| **2. Pricing, Convexity Adj. & MtM** | $t = 0$ fair valuation & forward valuation simulator ($t \in [0, M]$) | `Weighted Forward S0`, `Convexity Adj. (SABR)`, `Fair CMS Coupon Rate`, `Replication Strip PV`, and roll-down MtM P&L |
| **3. Static Replication & Benchmark** | Model validation & Carr-Madan strip construction | 4-model CA convergence, OTM Receiver / ATM Straddle / Payer notionals, and terminal concavity (`∩`) vs. strip convexity (`∪`) |

---

## Theoretical Backend

### 1. Measure Change ($\mathbb{Q}^A \to \mathbb{Q}^{T_p}$)
A forward swap rate $S_{T_e}$ is a martingale under its annuity measure $\mathbb{Q}^A$ ($\mathbb{E}^{\mathbb{Q}^A}[S_{T_e}] = S_0$), whereas a CMS coupon settles as a single lump-sum cashflow at $T_p$ under $\mathbb{Q}^{T_p}$. Changing numeraire from $A(S)$ to $P(\cdot, T_p)$ generates a **Convexity Adjustment (CA)** (plus a **Timing Adjustment** when $T_p > T_e$):

$$S_{\text{CMS}} = \mathbb{E}^{\mathbb{Q}^{T_p}}[S_{T_e}] = S_0 + \text{CA}, \qquad \text{CA} = \mathbb{E}^{\mathbb{Q}^{A}}\!\left[(S_{T_e} - S_0)\left(\frac{D(S_{T_e})/A(S_{T_e})}{D(S_0)/A(S_0)} - 1\right)\right]$$

### 2. Three-Step Replication Causal Chain
1. **Delta Hedge ($H_0$) Reveals the Concave Gap (`∩`):** Matching first-order rate sensitivity via forward swap $H_0 = \frac{N \cdot P(0, T_p)}{A_{\text{fwd}, 0}}$ at zero upfront cost leaves a strictly concave residual payout $L(S) = -N(S - S_0)D(S) + H_0 A(S)(S - S_0) \le 0$ (rising rates discount future swap gains more; falling rates discount swap losses less).
2. **Curve Geometry Fixes Option Weights (Volatility-Free):** Physical swaptions pay $A(S)\max(\pm(S - K), 0)$. Factoring out Hagan's calibrated annuity $A(S) = c_0 \sum_{j=1}^M (1+S)^{-j}$ yields $V(S) = -L(S) = A(S) \cdot g(S)$. Applying Carr-Madan gives model-free static weights determined purely by curve geometry:
   $$w_{\text{CM}}(K_i) = g''(K_i)\,\Delta K = N\big[2h'(K_i) + (K_i - S_0)h''(K_i)\big]\Delta K \;\approx\; \frac{2\,N\,D(K_i)\,\tilde{q}\,\Delta K}{A(K_i)}, \qquad h(S) = \frac{D(S)}{A(S)}$$
   with OTM Receivers ($K_i < S_0$), ATM Straddle ($K_i = S_0$), and OTM Payers ($K_i > S_0$).
3. **Market Smile Defines the Exact CA (Single Strip):** Pricing this single strip using Bachelier with Normal ($\beta = 0$) SABR implied volatility $\sigma_{\text{SABR}}(K_i)$ defines the exact market convexity adjustment:
   $$\text{CA}_{\text{Exact}} = \frac{1}{N \cdot P(0, T_p)} \sum_{K_i} w_{\text{CM}}(K_i) \cdot \text{Price}_{\text{Bachelier}}\!\big(S_0, K_i, T_e, \sigma_{\text{SABR}}(K_i)\big)$$

### 3. Validation Benchmarks & Roll-Down Dynamics
* **Cross-Model Benchmark (Sheet 3):** Compares the desk grid against Analytic approximation ($q\sigma_{\text{ATM}}^2 T_e - \frac{T_p - T_e}{1+S_0}\sigma_{\text{ATM}}^2 T_e$), Continuous Hagan quadrature ($\Delta K = 10\text{ bp}, \pm 500\text{ bp}$), Piterbarg Linear Swap Rate ($w_{\text{LSR}} = 2 N h'(S_0)\Delta K$), and antithetic Normal SABR Monte-Carlo with $\mathbb{Q}^A \to \mathbb{Q}^{T_p}$ Radon-Nikodym control variate.
* **Roll-Down MtM (Sheet 2):** Uses the same Sheet-1 surface at remaining expiry $\tau_e = T_e - t$ (`Sticky-Strike` or `Sticky-Delta SABR`); settled fixings ($\tau_e = 0$) collapse to intrinsic cash with zero residual CA while static strip notionals $w_{\text{CM}}(K_i)$ remain invariant.

---

## Run & Deploy on Streamlit Cloud

**Run locally:**
```bash
pip install -r requirements.txt
streamlit run app.py
```

**Deploy online (Streamlit Community Cloud):**
1. Connect the repository in Streamlit Community Cloud.
2. Select branch **`main`** and set Main file path to **`app.py`**.

---

## Scope & Assumptions

* **Single-Curve Discounting:** Annual compounding $(1 + r_T)^{-T}$ for discounting and forward projection (multi-curve setups separate OIS discounting from term projection).
* **SABR Wings:** Uses unconstrained Hagan (2002) Normal SABR; cross-check extreme $\nu^2 T_e$ regimes against the Sheet-3 Monte-Carlo estimator.
