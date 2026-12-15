"""Credit curves for counterparties and own credit: observed CDS where liquid, otherwise a rating x sector proxy.

Under IFRS 13 / ASC 820 the credit input should be market-based. Most corporate counterparties
have no liquid CDS, so a proxy curve is built from a rating x sector grid; the choice of proxy is a
key judgement an auditor challenges, so the source of every curve is recorded.
"""
from __future__ import annotations

TENORS = [1.0, 2.0, 3.0, 5.0, 7.0, 10.0]

# 5Y proxy spreads (bp) by sector and rating; term-structure shape by rating band
PROXY_5Y = {
    "Financials": {"AA": 45, "A": 70, "BBB": 120, "BB": 260, "B": 450},
    "Corporates": {"AA": 40, "A": 65, "BBB": 130, "BB": 290, "B": 480},
}
SHAPE = {
    "IG": [0.45, 0.62, 0.78, 1.00, 1.12, 1.22],   # upward sloping
    "HY": [0.70, 0.80, 0.90, 1.00, 1.04, 1.06],   # flatter: default risk front-loaded
}


def _band(rating: str) -> str:
    return "IG" if rating in ("AA", "A", "BBB") else "HY"


def proxy_curve(sector: str, rating: str) -> dict[float, float]:
    s5 = PROXY_5Y[sector][rating]
    return {t: s5 * m / 1e4 for t, m in zip(TENORS, SHAPE[_band(rating)])}


def spread_curve(entity: dict) -> tuple[dict[float, float], str]:
    """Return ({tenor: spread decimal}, source)."""
    if entity.get("cds_5y_bp") and entity["cds_5y_bp"] == entity["cds_5y_bp"]:  # not NaN
        s5 = float(entity["cds_5y_bp"])
        return {t: s5 * m / 1e4 for t, m in zip(TENORS, SHAPE[_band(entity["rating"])])}, "Observed single-name CDS"
    return proxy_curve(entity["sector"], entity["rating"]), f"Proxy: {entity['sector']} {entity['rating']} curve"
