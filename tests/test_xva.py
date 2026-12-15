import math

import numpy as np
import pytest
from scipy.special import ndtr

from xva.curves import HazardCurve, bootstrap_hazard, bootstrap_ois, cds_legs
from xva.exposure import apply_csa, fxfwd_mtm, irs_mtm, profiles, simulate
from xva.hullwhite import HullWhite
from xva.portfolio import EUR_OIS, MODEL, USD_OIS
from xva.xva import cva_from_profile, expected_cashflows

USD, EUR = bootstrap_ois(USD_OIS), bootstrap_ois(EUR_OIS)


@pytest.fixture(scope="module")
def sim():
    return simulate(USD, EUR, MODEL, horizon=10.25, n_paths=4000, seed=7)


def _swap(rate, direction="PAY", freq=6, first=6, n=20):
    return {"product": "IRS", "notional": 100e6, "fixed_rate": rate, "direction": direction, "freq_m": freq,
            "first_payment_m": first, "n_periods": n, "last_fixing": 0.0, "maturity_years": (first + freq * (n - 1)) / 12}


def _par_rate(freq=6, n=20):
    pay = np.arange(1, n + 1) * freq / 12
    return (1 - USD.df(pay[-1])) / (freq / 12 * USD.df(pay).sum())


def test_ois_bootstrap_reprices_quotes():
    for T, r in USD_OIS.items():
        if T > 1:
            pay = np.arange(1, int(T) + 1, dtype=float)
            assert (1 - USD.df(T)) / USD.df(pay).sum() == pytest.approx(r, abs=1e-10)


def test_hull_white_fits_todays_curve_and_is_arbitrage_free(sim):
    hw = HullWhite(USD, 0.03, 0.0095)
    assert hw.zcb(0.0, [2.0, 7.0], np.zeros(1))[:, 0] == pytest.approx(USD.df(np.array([2.0, 7.0])), rel=1e-12)
    for T in (2.0, 5.0, 10.0):                        # martingale test: E[D(0,T)] = P(0,T)
        i = int(round(T * 24))
        assert sim.D[i].mean() == pytest.approx(USD.df(T), rel=1e-3)


def test_swap_value_at_t0_matches_curve_pricing(sim):
    par = _par_rate()
    v = irs_mtm(_swap(par), sim)
    assert abs(v[0].mean()) < 1.0                     # a par swap is worth zero today
    ee = profiles(v, sim).ee.values
    assert 0.5 < np.argmax(ee) / 24 < 6.0              # humped EE: peak in the middle of the swap's life


def test_fx_forward_expected_exposure_matches_black_formula():
    """With (almost) no rate volatility, EE of an FX forward is a call on the forward: check MC vs Black."""
    params = dict(MODEL, hw_sigma=1e-6)
    s = simulate(USD, EUR, params, horizon=2.0, n_paths=20000, seed=3)
    T, K, N = 2.0, 1.20, 10e6
    tr = {"notional": N, "fx_strike": K, "maturity_years": T, "direction": "BUY"}
    ee = profiles(fxfwd_mtm(tr, s), s).ee.values
    t, i = 1.0, 24
    pf, pd_ = EUR.df(T) / EUR.df(t), USD.df(T) / USD.df(t)
    fwd = MODEL["eurusd_spot"] * EUR.df(t) / USD.df(t)
    k_eff, sd = K * pd_ / pf, MODEL["eurusd_vol"] * math.sqrt(t)
    d1 = (math.log(fwd / k_eff) + 0.5 * sd * sd) / sd
    black = N * pf * (fwd * ndtr(d1) - k_eff * ndtr(d1 - sd))
    assert ee[i] == pytest.approx(black, rel=0.02)


def test_hazard_bootstrap_reprices_spreads():
    spreads = {1.0: 0.006, 3.0: 0.009, 5.0: 0.012, 10.0: 0.015}
    hz = bootstrap_hazard(spreads, USD, 0.4)
    for T, s in spreads.items():
        prot, rpv01 = cds_legs(hz, USD, T, 0.4)
        assert prot / rpv01 == pytest.approx(s, rel=1e-8)


def test_netting_and_collateral_reduce_cva(sim):
    hz = HazardCurve([10.0], [0.02])
    a, b = irs_mtm(_swap(0.04, "PAY"), sim), irs_mtm(_swap(0.03, "REC", n=12), sim)
    cva = lambda v: cva_from_profile(profiles(v, sim).ee_disc.values, sim.grid, hz, 0.4)  # noqa: E731
    standalone, netted = cva(a) + cva(b), cva(a + b)
    csa = {"threshold_cpty": 0.0, "threshold_own": 0.0, "mta": 0.0, "mpor_days": 10}
    collateralised = cva(apply_csa(a + b, csa))
    assert netted <= standalone
    assert collateralised < 0.3 * netted


def test_cva_increases_with_counterparty_spread(sim):
    v = irs_mtm(_swap(_par_rate()), sim)
    ee = profiles(v, sim).ee_disc.values
    low = cva_from_profile(ee, sim.grid, HazardCurve([10.0], [0.01]), 0.4)
    high = cva_from_profile(ee, sim.grid, HazardCurve([10.0], [0.03]), 0.4)
    assert high > 2.5 * low > 0


def test_expected_cashflows_reprice_the_swap():
    par = _par_rate()
    t, cf = expected_cashflows(_swap(par), USD, EUR, MODEL["eurusd_spot"])
    assert float(np.sum(cf * USD.df(t))) == pytest.approx(0.0, abs=1e-4)
