"""Monte Carlo exposure: simulate USD rates (Hull-White) and EURUSD, revalue trades on every path and date,
then apply netting and collateral (CSA threshold, MTA, margin period of risk)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .curves import DiscountCurve
from .hullwhite import HullWhite

STEPS_PER_YEAR = 24  # half-month grid: one step is about the 10-business-day margin period of risk


@dataclass
class Simulation:
    grid: np.ndarray        # (n+1,) years
    x: np.ndarray           # (n+1, P) Hull-White state
    D: np.ndarray           # (n+1, P) stochastic discount factor D(0,t)
    fx: np.ndarray          # (n+1, P) EURUSD spot
    hw: HullWhite
    usd: DiscountCurve
    eur: DiscountCurve

    @property
    def n_paths(self) -> int:
        return self.x.shape[1]


def simulate(usd: DiscountCurve, eur: DiscountCurve, params: dict, horizon: float, n_paths: int = 4000,
             seed: int = 2025, antithetic: bool = True) -> Simulation:
    grid = np.linspace(0.0, horizon, int(round(horizon * STEPS_PER_YEAR)) + 1)
    hw = HullWhite(usd, params["hw_a"], params["hw_sigma"])
    rng = np.random.default_rng(seed)
    half = n_paths // 2 if antithetic else n_paths

    class _Anti:  # mirror the normals for antithetic variates (same generator interface)
        def __init__(self, r):
            self.r = r

        def standard_normal(self, shape):
            z = self.r.standard_normal((shape[0], half))
            return np.concatenate([z, -z], axis=1) if antithetic else z

    x, D, z_rates = hw.simulate(grid, n_paths, _Anti(rng))
    z_ind = _Anti(rng).standard_normal((len(grid) - 1, n_paths))
    rho, vol = params["rho_rates_fx"], params["eurusd_vol"]
    z_fx = rho * z_rates + np.sqrt(1 - rho * rho) * z_ind
    dt = np.diff(grid)[:, None]
    w = np.vstack([np.zeros((1, n_paths)), np.cumsum(np.sqrt(dt) * z_fx, axis=0)])
    t = grid[:, None]
    fwd = params["eurusd_spot"] * eur.df(t) / usd.df(t)
    fx = fwd * np.exp(vol * w - 0.5 * vol * vol * t)
    return Simulation(grid, x, D, fx, hw, usd, eur)


def irs_payment_times(tr: dict) -> np.ndarray:
    return (tr["first_payment_m"] + tr["freq_m"] * np.arange(int(tr["n_periods"]))) / 12.0


def irs_mtm(tr: dict, sim: Simulation) -> np.ndarray:
    """Fixed vs compounded SOFR swap on every path/date, from the Bank's view (PAY = Bank pays fixed).

    Float leg (single curve): N * (G - P(t, T_last)), G = growth of the period in progress up to t:
      period started before today: (1 + last_fixing * elapsed) / D(0,t); otherwise D(0,s) / D(0,t).
    """
    N, K = float(tr["notional"]), float(tr["fixed_rate"])
    alpha = tr["freq_m"] / 12.0
    pay = irs_payment_times(tr)
    sign = 1.0 if tr["direction"] == "PAY" else -1.0
    out = np.zeros_like(sim.x)
    g_past = 1.0 + float(tr["last_fixing"]) * (alpha - pay[0])  # accrued part of the current period
    for i, t in enumerate(sim.grid):
        future = pay[pay > t + 1e-9]
        if len(future) == 0:
            break
        P = sim.hw.zcb(t, future, sim.x[i])                      # (J, paths)
        s = future[0] - alpha
        if s < 0:
            G = g_past / sim.D[i]
        else:
            j = int(round(s * STEPS_PER_YEAR))
            G = sim.D[j] / sim.D[i]
        out[i] = sign * N * ((G - P[-1]) - K * alpha * P.sum(axis=0))
    return out


def fxfwd_mtm(tr: dict, sim: Simulation) -> np.ndarray:
    """EUR notional forward settled in USD: N * (S(t) Pf(t,T) - K Pd(t,T)); BUY = the Bank buys EUR."""
    N, K, T = float(tr["notional"]), float(tr["fx_strike"]), float(tr["maturity_years"])
    sign = 1.0 if tr["direction"] == "BUY" else -1.0
    out = np.zeros_like(sim.x)
    for i, t in enumerate(sim.grid):
        if t >= T - 1e-9:
            break
        pf = sim.eur.df(T) / sim.eur.df(t)
        pd_ = sim.hw.zcb(t, T, sim.x[i])[0]
        out[i] = sign * N * (sim.fx[i] * pf - K * pd_)
    return out


def trade_mtm(tr: dict, sim: Simulation) -> np.ndarray:
    return irs_mtm(tr, sim) if tr["product"] == "IRS" else fxfwd_mtm(tr, sim)


def apply_csa(V: np.ndarray, csa: dict | None) -> np.ndarray:
    """Exposure after collateral. Collateral at t reflects the value one MPoR earlier (the last call
    the defaulter honoured), less thresholds; the MTA is folded into the threshold (standard simplification)."""
    if csa is None:
        return V
    lag = max(int(round(csa["mpor_days"] / 252 * STEPS_PER_YEAR)), 1)
    lagged = np.vstack([np.repeat(V[:1], lag, axis=0), V[:-lag]])
    h_c = csa["threshold_cpty"] + csa["mta"]
    h_o = csa["threshold_own"] + csa["mta"]
    collateral = np.maximum(lagged - h_c, 0.0) - np.maximum(-lagged - h_o, 0.0)
    return V - collateral


def profiles(E: np.ndarray, sim: Simulation) -> pd.DataFrame:
    """Discounted EE / ENE (used for CVA/DVA) and undiscounted EE / PFE 97.5% (used for limits)."""
    pos, neg = np.maximum(E, 0.0), np.minimum(E, 0.0)
    return pd.DataFrame({
        "t": sim.grid,
        "ee_disc": (sim.D * pos).mean(axis=1),
        "ene_disc": (sim.D * neg).mean(axis=1),
        "ee": pos.mean(axis=1),
        "ene": neg.mean(axis=1),
        "pfe_975": np.quantile(E, 0.975, axis=1),
        "nfe_025": np.quantile(E, 0.025, axis=1),
    })
