"""One-factor Hull-White short-rate model fitted exactly to today's OIS curve.

r(t) = x(t) + phi(t),  dx = -a x dt + sigma dW,  x(0) = 0.
Zero-coupon bond (Brigo-Mercurio):
  P(t,T) = P(0,T)/P(0,t) * exp( 0.5 [V(t,T) - V(0,T) + V(0,t)] - B(t,T) x(t) )
"""
from __future__ import annotations

import numpy as np

from .curves import DiscountCurve


class HullWhite:
    def __init__(self, curve: DiscountCurve, a: float, sigma: float):
        self.curve, self.a, self.sigma = curve, a, sigma

    def B(self, t, T):
        return (1.0 - np.exp(-self.a * (T - t))) / self.a

    def V(self, t, T):
        a, s, tau = self.a, self.sigma, T - t
        return s * s / (a * a) * (tau + 2.0 / a * np.exp(-a * tau) - 0.5 / a * np.exp(-2.0 * a * tau) - 1.5 / a)

    def zcb(self, t: float, T, x):
        """P(t,T) for scalar t, array (or scalar) T and path states x (shape (P,)). Returns shape (len(T), P)."""
        T = np.atleast_1d(np.asarray(T, float))[:, None]
        p0 = self.curve.df(T) / self.curve.df(t)
        conv = 0.5 * (self.V(t, T) - self.V(0.0, T) + self.V(0.0, t))
        return p0 * np.exp(conv - self.B(t, T) * np.asarray(x)[None, :])

    def simulate(self, grid: np.ndarray, n_paths: int, rng: np.random.Generator):
        """Exact OU steps for x; returns x, stochastic discount factor D(0,t) and the normal shocks used.

        The integral of phi is taken analytically, so only the integral of x uses the trapezoid
        rule; E[D(0,t)] = P(0,t) up to that discretisation error (tested).
        """
        a, s = self.a, self.sigma
        n = len(grid) - 1
        z = rng.standard_normal((n, n_paths))
        x = np.zeros((n + 1, n_paths))
        int_x = np.zeros((n + 1, n_paths))
        for i in range(n):
            dt = grid[i + 1] - grid[i]
            x[i + 1] = x[i] * np.exp(-a * dt) + s * np.sqrt((1 - np.exp(-2 * a * dt)) / (2 * a)) * z[i]
            int_x[i + 1] = int_x[i] + 0.5 * (x[i] + x[i + 1]) * dt
        t = grid[:, None]
        int_phi = -np.log(self.curve.df(t)) + s * s / (2 * a * a) * (
            t - 2.0 * (1 - np.exp(-a * t)) / a + (1 - np.exp(-2 * a * t)) / (2 * a))
        D = np.exp(-(int_phi + int_x))
        return x, D, z
