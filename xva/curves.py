"""OIS discount curves (bootstrapped from par quotes) and piecewise-constant hazard curves."""
from __future__ import annotations

import numpy as np
from scipy.optimize import brentq


def _scalar(x):
    x = np.asarray(x)
    return float(x) if x.ndim == 0 else x


class DiscountCurve:
    """Log-linear interpolation of discount factors; times in years from the valuation date."""

    def __init__(self, times, dfs, name: str = ""):
        self.name = name
        self.times = np.concatenate([[0.0], np.asarray(times, float)])
        self.log_dfs = np.concatenate([[0.0], np.log(np.asarray(dfs, float))])

    def df(self, t):
        t = np.asarray(t, float)
        x = np.interp(t, self.times, self.log_dfs)
        slope = (self.log_dfs[-1] - self.log_dfs[-2]) / (self.times[-1] - self.times[-2])
        x = np.where(t > self.times[-1], self.log_dfs[-1] + slope * (t - self.times[-1]), x)
        return _scalar(np.exp(np.where(t < 0, 0.0, x)))

    def zero(self, t):
        t = np.maximum(np.asarray(t, float), 1e-8)
        return _scalar(-np.log(self.df(t)) / t)

    def inst_forward(self, t, h: float = 1e-4):
        t = np.asarray(t, float)
        return _scalar(-(np.log(self.df(t + h)) - np.log(self.df(np.maximum(t - h, 0.0)))) / (t + h - np.maximum(t - h, 0.0)))


def bootstrap_ois(quotes: dict[float, float]) -> DiscountCurve:
    """quotes: {maturity in years: par rate}. <= 1Y: single period, longer: annual fixed leg (ACT/365 simplification)."""
    times, dfs = [], []
    for T, rate in sorted(quotes.items()):
        if T <= 1.0:
            df = 1.0 / (1.0 + rate * T)
        else:
            pay = np.arange(T - np.floor(T - 1e-9), T + 1e-9, 1.0)
            pay = pay[pay > 1e-9]
            accr = np.diff(np.concatenate([[0.0], pay]))

            def err(x, pay=pay, accr=accr, T=T, rate=rate):
                c = DiscountCurve(times + [T], dfs + [x])
                return rate * float(np.sum(accr * c.df(pay))) - (1.0 - x)

            df = brentq(err, 1e-4, 1.5, xtol=1e-14)
        times.append(T)
        dfs.append(df)
    return DiscountCurve(times, dfs)


class HazardCurve:
    def __init__(self, times, hazards):
        self.times = np.asarray(times, float)
        self.hazards = np.asarray(hazards, float)
        self._knots = np.concatenate([[0.0], self.times])
        self._cum = np.concatenate([[0.0], np.cumsum(self.hazards * np.diff(self._knots))])

    def survival(self, t):
        t = np.maximum(np.asarray(t, float), 0.0)
        idx = np.minimum(np.searchsorted(self.times, t, side="left"), len(self.times) - 1)
        return _scalar(np.exp(-(self._cum[idx] + self.hazards[idx] * (t - self._knots[idx]))))


def cds_legs(hz: HazardCurve, disc: DiscountCurve, T: float, recovery: float, steps_per_year: int = 48):
    """(protection PV, risky annuity) per unit notional; quarterly premiums, accrual on default."""
    pay = np.arange(0.25, T + 1e-9, 0.25)
    if len(pay) == 0 or pay[-1] < T - 1e-9:
        pay = np.append(pay, T)
    start = np.concatenate([[0.0], pay[:-1]])
    q_s, q_e, df = hz.survival(start), hz.survival(pay), disc.df(pay)
    a = pay - start
    rpv01 = float(np.sum(a * df * q_e + 0.5 * a * df * (q_s - q_e)))
    grid = np.linspace(0.0, T, max(int(np.ceil(T * steps_per_year)), 1) + 1)
    q = hz.survival(grid)
    prot = (1 - recovery) * float(np.sum(disc.df(0.5 * (grid[1:] + grid[:-1])) * (q[:-1] - q[1:])))
    return prot, rpv01


def bootstrap_hazard(spreads: dict[float, float], disc: DiscountCurve, recovery: float) -> HazardCurve:
    """spreads: {maturity in years: par spread (decimal)} -> hazard curve repricing each par spread."""
    times, hz = [], []
    for T, s in sorted(spreads.items()):
        def err(h, T=T, s=s):
            prot, rpv01 = cds_legs(HazardCurve(times + [T], hz + [h]), disc, T, recovery)
            return prot - s * rpv01

        h = brentq(err, 1e-9, 5.0, xtol=1e-13)
        times.append(T)
        hz.append(h)
    return HazardCurve(times, hz)
