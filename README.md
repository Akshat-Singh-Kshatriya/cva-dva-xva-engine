# Non-performance risk: CVA / DVA with Monte Carlo exposure simulation

Fair value under **ASC 820 / IFRS 13** must reflect **non-performance risk**: the counterparty's credit
risk (**CVA**) and the entity's own credit risk (**DVA**). This project computes both for a bank's OTC
derivatives book (interest rate swaps and EURUSD forwards across six netting sets). It simulates
exposure with a **Hull-White** rate model and a correlated FX process, applies **ISDA netting and CSA
collateral**, and builds credit curves from **observed CDS or rating x sector proxies**. It then tests the
**shortcut method** many preparers use against the full simulation.

## Results (valuation date 31-Dec-2025, 4,000 antithetic paths, half-monthly steps to 10.25 years)

| | USD |
|---|---|
| Net derivative fair value before credit adjustments | 18.95m |
| **CVA** | **731k** (Monte Carlo standard error < 3k per netting set) |
| **DVA** | **345k** |
| **Net fair value adjustment (DVA - CVA)** | **-386k** |
| CVA without netting → with netting → with netting + CSA | 1,510k → 1,127k (**-25%**) → 731k (**a further -35%**) |
| CVA CS01 (all counterparty spreads +1bp) | 6.1k |
| Share of CVA resting on **proxy** credit curves (no liquid CDS) | **58%**: the main audit judgement |

| Netting set | Credit curve | CSA | MtM | CVA | DVA | Shortcut method adj. | Monte Carlo adj. |
|---|---|---|---|---|---|---|---|
| Dealer Alpha | Observed CDS | zero threshold | 11.9m | 37k | 50k | **-201k** | **+13k** |
| Dealer Beta | Observed CDS | 5m threshold | -2.9m | 164k | 107k | -35k | -57k |
| Gamma Manufacturing | Proxy BBB | none | 4.8m | 238k | 77k | -134k | -161k |
| Delta Shipping | Proxy BB | none | 0.7m | 61k | 35k | **+66k** | **-26k** |
| Epsilon Utilities | Proxy A | none | 8.2m | 123k | 28k | -103k | -96k |
| Zeta Retail | Observed CDS (B) | none | -3.7m | 109k | 49k | +27k | -59k |

**The shortcut method** (discount expected cash flows at OIS plus the counterparty's spread for assets, or own spread
for liabilities) lands within USD 6k of the simulation **in total, but only because its errors offset**: the gross
netting-set error is **USD 449k**. It gives Dealer Alpha a USD 201k CVA on an asset that is collateralised daily, and it
books DVA on near-the-money netting sets (Delta Shipping, Zeta Retail) whose potential future exposure is large in both
directions. An auditor should accept the shortcut only for uncollateralised, deep in- or out-of-the-money positions.

Full report: [reports/xva_report.md](reports/xva_report.md) · workbook: `reports/xva_workbook.xlsx` (CVA and DVA recomputed with Excel formulas; ties to Python exactly)

![profiles](reports/figures/exposure_profiles.png)
![netting](reports/figures/cva_netting_collateral.png)

## Method
```
OIS curves (USD SOFR, EUR €STR, bootstrapped)
  └─ Hull-White 1F (a = 3%, sigma = 95bp), fitted exactly to the USD curve; EURUSD lognormal, corr -0.2 with rates
       └─ revalue every trade on every path and date: swaps with closed-form HW bond prices,
          compounded-SOFR float leg tracked along the path; FX forwards from simulated spot and bonds
            └─ netting set = sum of trades;  CSA: collateral = value one MPoR (10 days) ago - threshold - MTA
                 └─ EE / ENE (discounted), PFE 97.5%
                      └─ CVA = LGD x sum(EE x marginal PD_cpty);  DVA = LGD_own x sum(|ENE| x marginal PD_own)
credit curves: observed CDS if liquid, else rating x sector proxy -> hazard rates bootstrapped from par spreads
```

## Key design decisions
- **Exact fit to today's curve.** Hull-White's drift is fitted analytically and the integral of the deterministic part is
  exact, so the only discretisation error is in the stochastic part (martingale test: E[D(0,T)] = P(0,T) within 0.1%).
- **Path-dependent floating leg done properly.** The SOFR compounding factor for the period in progress is read from the
  simulated discount factor, not approximated with a forward rate fixed at the reset.
- **Margin period of risk on the grid.** Half-monthly steps make one step about 10 business days, so collateral lags
  exposure exactly one step. This produces the familiar exposure spikes on payment dates.
- **Posted collateral is exposure too.** In an earlier version of the book, the Bank was a net poster to Dealer Alpha, and
  the zero-threshold CSA *raised* CVA (posted, non-segregated collateral is at risk over the MPoR). The model captures
  this rather than assuming a CSA always helps.
- **Credit curve source is recorded** for every counterparty, and the SQL layer reports CVA by observed vs proxy curves:
  proxy selection (sector, rating, region) is the key Level 2 / Level 3 judgement in a fair value hierarchy assessment.
- **Monte Carlo error is reported**, with antithetic pairs averaged before the standard error so it isn't understated.
- **Excel recomputation.** The workbook rebuilds each counterparty's CVA and DVA from the exposure profile and survival
  curves with formulas (marginal PD, bucket-average EE, LGD), so a reviewer can tie out without Python.

## SQL (SQLite)
`sql/schema.sql`: counterparties, CSAs, trades, exposure profiles, results (keys, checks, foreign keys).
`sql/xva_queries.sql`: CVA by observed vs proxy curve, netting and collateral benefit per set, peak-exposure timing
(`ROW_NUMBER() OVER (PARTITION BY ...)`), shortcut-vs-simulation diagnosis (`CASE`), and trade mix.

## Run it
```powershell
python -m venv .venv; .venv\Scripts\activate; pip install -r requirements.txt
python -m xva.portfolio   # market data, counterparties, CSAs, trades -> data/
python -m xva.run_xva     # simulation, CVA/DVA -> reports/, data/xva.db  (about 5 seconds)
pytest                    # 8 tests
```
Tests: OIS bootstrap reprices quotes; Hull-White reproduces today's curve and passes the martingale test; a par swap is
worth zero with a humped EE profile; **FX-forward EE matches the analytic Black formula** (within 2%); the hazard
bootstrap reprices CDS spreads; netting and a zero-threshold CSA reduce CVA; CVA rises with spread; and the expected
cash flows used by the shortcut reprice the swap.

## Limitations
- Hull-White parameters are set at typical levels, not calibrated to the swaption surface; one rate factor (no EUR rate
  volatility; the FX drift uses the deterministic rate differential).
- Unilateral CVA/DVA (no first-to-default), credit independent of exposure (no wrong-way risk), 40% recovery.
- No FVA/KVA/MVA (outside the accounting fair value scope of this exercise). Market data is illustrative.
