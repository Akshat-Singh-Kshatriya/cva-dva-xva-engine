"""CVA / DVA from exposure profiles, Monte Carlo standard errors, CS01, and the simplified
'credit-adjusted discount rate' method that many preparers use as a shortcut."""
from __future__ import annotations

import numpy as np

from .curves import DiscountCurve, HazardCurve
from .exposure import Simulation, irs_payment_times


def default_probs(hz: HazardCurve, grid: np.ndarray) -> np.ndarray:
    q = hz.survival(grid)
    return q[:-1] - q[1:]


def cva_from_profile(ee_disc: np.ndarray, grid: np.ndarray, hz: HazardCurve, recovery: float) -> float:
    """Unilateral CVA = LGD * sum over buckets of discounted EE (bucket average) x marginal PD."""
    ee_mid = 0.5 * (ee_disc[1:] + ee_disc[:-1])
    return float((1 - recovery) * np.sum(ee_mid * default_probs(hz, grid)))


def dva_from_profile(ene_disc: np.ndarray, grid: np.ndarray, hz_own: HazardCurve, recovery_own: float) -> float:
    """Unilateral DVA (reported positive) = LGD_own * sum of discounted |ENE| x own marginal PD."""
    ene_mid = -0.5 * (ene_disc[1:] + ene_disc[:-1])
    return float((1 - recovery_own) * np.sum(ene_mid * default_probs(hz_own, grid)))


def cva_standard_error(E: np.ndarray, sim: Simulation, hz: HazardCurve, recovery: float) -> float:
    """CVA is linear in each path's exposure, so per-path CVAs give the Monte Carlo standard error.
    Antithetic pairs are averaged first so the error is not understated."""
    disc_pos = sim.D * np.maximum(E, 0.0)
    mid = 0.5 * (disc_pos[1:] + disc_pos[:-1])
    per_path = (1 - recovery) * (mid * default_probs(hz, sim.grid)[:, None]).sum(axis=0)
    half = len(per_path) // 2
    pairs = 0.5 * (per_path[:half] + per_path[half:2 * half])
    return float(pairs.std(ddof=1) / np.sqrt(len(pairs)))


def expected_cashflows(tr: dict, usd: DiscountCurve, eur: DiscountCurve, spot: float):
    """Forward-implied net cash flows (times, amounts) from the Bank's view, for the shortcut method."""
    if tr["product"] == "FXFWD":
        T = float(tr["maturity_years"])
        fwd = spot * eur.df(T) / usd.df(T)
        sign = 1.0 if tr["direction"] == "BUY" else -1.0
        return np.array([T]), np.array([sign * tr["notional"] * (fwd - tr["fx_strike"])])
    pay = irs_payment_times(tr)
    alpha = tr["freq_m"] / 12.0
    starts = pay - alpha
    g_past = 1.0 + tr["last_fixing"] * (alpha - pay[0])
    float_cf = np.where(starts < 0, g_past / usd.df(pay) - 1.0, usd.df(np.maximum(starts, 0)) / usd.df(pay) - 1.0)
    sign = 1.0 if tr["direction"] == "PAY" else -1.0
    return pay, sign * tr["notional"] * (float_cf - tr["fixed_rate"] * alpha)


def spread_discount_adjustment(trades: list[dict], usd, eur, spot, cpty_spreads: dict, own_spreads: dict) -> float:
    """Shortcut: discount the netting set's expected cash flows at OIS + counterparty spread if it is an
    asset (own spread if a liability); the adjustment is the change in PV. It ignores optionality:
    an at-the-money netting set gets almost no adjustment even though it has real potential exposure."""
    times = np.concatenate([expected_cashflows(t, usd, eur, spot)[0] for t in trades])
    cfs = np.concatenate([expected_cashflows(t, usd, eur, spot)[1] for t in trades])
    pv = float(np.sum(cfs * usd.df(times)))
    spreads = cpty_spreads if pv > 0 else own_spreads
    tenors, s = np.array(sorted(spreads)), np.array([spreads[k] for k in sorted(spreads)])
    risky = float(np.sum(cfs * usd.df(times) * np.exp(-np.interp(times, tenors, s) * times)))
    return risky - pv
