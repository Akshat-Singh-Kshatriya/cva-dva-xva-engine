"""Market data, counterparties, CSAs and trades for the audit client (a regional bank).

The Bank faces two dealers under CSAs (collateralised) and four corporates without CSAs.
All data is synthetic and illustrative. Run: python -m xva.portfolio
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
VAL_DATE = "2025-12-31"

USD_OIS = {1 / 12: 0.0370, 0.25: 0.0365, 0.5: 0.0355, 1: 0.0345, 2: 0.0335, 3: 0.0335, 5: 0.0345, 7: 0.0360,
           10: 0.0380, 15: 0.0400, 20: 0.0410, 30: 0.0405}
EUR_OIS = {1 / 12: 0.0193, 0.25: 0.0195, 0.5: 0.0197, 1: 0.0200, 2: 0.0210, 3: 0.0220, 5: 0.0235, 7: 0.0250,
           10: 0.0270, 15: 0.0290, 20: 0.0295, 30: 0.0285}
MODEL = {"hw_a": 0.03, "hw_sigma": 0.0095, "eurusd_spot": 1.17, "eurusd_vol": 0.08, "rho_rates_fx": -0.20}

COUNTERPARTIES = [
    # name, sector, rating, observed 5Y CDS (bp) or NaN, recovery, csa
    ("Own credit (the Bank)", "Financials", "A", 95, 0.40, ""),
    ("Dealer Alpha", "Financials", "A", 65, 0.40, "CSA-1"),
    ("Dealer Beta", "Financials", "BBB", 110, 0.40, "CSA-2"),
    ("Gamma Manufacturing", "Corporates", "BBB", np.nan, 0.40, ""),
    ("Delta Shipping", "Corporates", "BB", np.nan, 0.40, ""),
    ("Epsilon Utilities", "Corporates", "A", np.nan, 0.40, ""),
    ("Zeta Retail", "Corporates", "B", 420, 0.40, ""),
]
CSAS = [
    # csa_id, threshold_cpty, threshold_own, mta, mpor_days
    ("CSA-1", 0.0, 0.0, 500_000.0, 10),
    ("CSA-2", 5_000_000.0, 5_000_000.0, 1_000_000.0, 10),
]


def generate(seed: int = 11) -> None:
    rng = np.random.default_rng(seed)
    DATA.mkdir(exist_ok=True)
    pd.DataFrame([("USD", t, r) for t, r in USD_OIS.items()] + [("EUR", t, r) for t, r in EUR_OIS.items()],
                 columns=["curve", "maturity_years", "par_rate"]).to_csv(DATA / "ois_quotes.csv", index=False)
    pd.DataFrame([MODEL]).to_csv(DATA / "model_params.csv", index=False)
    pd.DataFrame(COUNTERPARTIES, columns=["name", "sector", "rating", "cds_5y_bp", "recovery", "csa_id"]
                 ).to_csv(DATA / "counterparties.csv", index=False)
    pd.DataFrame(CSAS, columns=["csa_id", "threshold_cpty", "threshold_own", "mta", "mpor_days"]
                 ).to_csv(DATA / "csas.csv", index=False)

    # counterparty: (n swaps, n fx forwards, the Bank's swap direction, fixed-rate centre)
    # Corporate hedges were struck in 2023-24 when rates were higher: corporates pay fixed ~4.4%
    # (an asset for the Bank, so CVA); Zeta receives fixed (a liability for the Bank, so DVA).
    plan = {
        "Dealer Alpha": (5, 2, "REC", 0.0410), "Dealer Beta": (5, 2, None, None),
        "Gamma Manufacturing": (2, 1, "REC", 0.0440), "Delta Shipping": (1, 2, "REC", 0.0455),
        "Epsilon Utilities": (2, 0, "REC", 0.0425), "Zeta Retail": (1, 1, "PAY", 0.0450),
    }
    rows, k = [], 0
    for cpty, (n_irs, n_fx, bias, centre) in plan.items():
        for _ in range(n_irs):
            k += 1
            freq = int(rng.choice([3, 6]))
            n_periods = int(rng.integers(2, 10 * 12 // freq + 1))
            direction = bias or str(rng.choice(["PAY", "REC"]))
            T = (int(rng.integers(1, freq + 1)) + freq * (n_periods - 1)) / 12
            rows.append({
                "trade_id": f"T{k:03d}", "counterparty": cpty, "product": "IRS", "direction": direction,
                "notional": float(rng.choice([25, 50, 75, 100, 150])) * 1e6,
                "fixed_rate": round((centre if centre else 0.034 + 0.0025 * min(T, 10) / 10) + rng.normal(0, 0.003 if centre else 0.0045), 4),
                "freq_m": freq, "first_payment_m": int(round(T * 12)) - freq * (n_periods - 1),
                "n_periods": n_periods, "last_fixing": round(0.0385 + rng.normal(0, 0.001), 5),
                "maturity_years": round(T, 4), "fx_strike": np.nan,
            })
        for _ in range(n_fx):
            k += 1
            T = float(rng.choice([0.5, 1.0, 1.5, 2.0]))
            fwd = MODEL["eurusd_spot"] * np.exp((0.035 - 0.021) * T)
            rows.append({
                "trade_id": f"T{k:03d}", "counterparty": cpty, "product": "FXFWD",
                "direction": str(rng.choice(["BUY", "SELL"])),  # BUY = the Bank buys EUR
                "notional": float(rng.choice([20, 40, 60])) * 1e6, "fixed_rate": np.nan, "freq_m": np.nan,
                "first_payment_m": np.nan, "n_periods": np.nan, "last_fixing": np.nan,
                "maturity_years": T, "fx_strike": round(fwd * np.exp(rng.normal(0, 0.03)), 4),
            })
    pd.DataFrame(rows).to_csv(DATA / "trades.csv", index=False)
    print(f"{len(rows)} trades across {len(plan)} counterparties -> {DATA}")


if __name__ == "__main__":
    generate()
