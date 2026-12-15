# Non-performance risk: CVA / DVA report

Valuation date 31-Dec-2025 · 6 netting sets · 4,000 Monte Carlo paths (antithetic) · 246 half-monthly time steps · Hull-White a = 0.03, sigma = 95bp · EURUSD vol 8%, rates-FX correlation -0.2

## Headline

- Net derivative fair value before credit adjustments: **USD 18,952,963**.
- CVA **USD 731,431**, DVA **USD 345,091**: net fair value adjustment **USD -386,341**.
- Netting cuts CVA by **25%** and CSAs cut the netted CVA by a further **35%** (no netting USD 1,510,185 -> netting USD 1,126,898 -> netting + CSA USD 731,431).
- CVA CS01 (all counterparty spreads +1bp): **USD 6,054**.
- The shortcut 'spread-adjusted discounting' method gives **USD -380,476** against USD -386,341 from the full simulation. The totals are close only because errors offset: the gross netting-set error is **USD 449,178**, because the shortcut ignores collateral and the potential exposure of near-the-money netting sets.

## By netting set
| counterparty | credit curve | csa | MtM | peak PFE 97.5% | CVA | CVA std err | DVA | FV adj (DVA-CVA) | shortcut adj | CVA CS01 |
|---|---|---|---|---|---|---|---|---|---|---|
| Dealer Alpha | Observed single-name CDS | CSA-1 | 11,899,011 | 10,437,450 | 36,784 | 56.13 | 49,723 | 12,939 | -201,472 | 535 |
| Dealer Beta | Observed single-name CDS | CSA-2 | -2,863,503 | 8,984,774 | 164,086 | 693 | 106,598 | -57,488 | -34,696 | 1,169 |
| Gamma Manufacturing | Proxy: Corporates BBB curve | None | 4,759,979 | 15,726,366 | 237,512 | 2,287 | 76,727 | -160,786 | -134,265 | 1,654 |
| Delta Shipping | Proxy: Corporates BB curve | None | 660,821 | 15,371,943 | 60,932 | 1,227 | 35,008 | -25,923 | 65,888 | 240 |
| Epsilon Utilities | Proxy: Corporates A curve | None | 8,243,046 | 19,165,097 | 123,470 | 632 | 27,772 | -95,698 | -102,943 | 2,180 |
| Zeta Retail | Observed single-name CDS | None | -3,746,390 | 17,859,920 | 108,648 | 1,813 | 49,262 | -59,386 | 27,012 | 275 |

## Method

- **Exposure:** USD rates follow one-factor Hull-White fitted exactly to the SOFR OIS curve; EURUSD is lognormal around the curve-implied forward, correlated with rates. Every trade is revalued on every path and date (swaps with closed-form Hull-White bond prices; forwards from simulated spot and bond prices).
- **Netting and collateral:** trades are summed within each ISDA netting set. Under a CSA, collateral at t is the value one margin period of risk earlier (10 business days) less the threshold and minimum transfer amount.
- **Credit:** hazard rates are bootstrapped from CDS spreads (observed single-name where liquid, otherwise a rating x sector proxy curve); 40% recovery.
- **CVA** = LGD x sum of discounted EE x marginal default probability of the counterparty; **DVA** is the mirror image on the negative exposure using the Bank's own credit. Both are unilateral.
- **Standard error** from per-path CVA with antithetic pairs averaged.

## SQL analytics (`sql/xva_queries.sql`)

### CVA by credit-curve source (observed CDS vs proxy: the key audit judgement)
| curve_source | netting_sets | cva_usd | share_of_cva_pct | cva_cs01_usd |
|---|---|---|---|---|
| Observed CDS | 3 | 309,517 | 42.30 | 1,980 |
| Proxy curve | 3 | 421,914 | 57.70 | 4,074 |

### Collateral and netting benefit by netting set
| counterparty | csa | cva_no_netting | cva_netted | cva_final | total_reduction_pct |
|---|---|---|---|---|---|
| Dealer Beta | CSA-2 | 394,799 | 212,244 | 164,086 | 58.40 |
| Dealer Alpha | CSA-1 | 394,715 | 384,093 | 36,784 | 90.70 |
| Zeta Retail | None | 253,218 | 108,648 | 108,648 | 57.10 |
| Gamma Manufacturing | None | 238,933 | 237,512 | 237,512 | 0.60 |
| Epsilon Utilities | None | 123,472 | 123,470 | 123,470 | 0.00 |
| Delta Shipping | None | 105,048 | 60,932 | 60,932 | 42.00 |

### Peak exposure timing per netting set (window function)
| counterparty | peak_time_years | peak_pfe_975 | ee_at_peak |
|---|---|---|---|
| Epsilon Utilities | 1.13 | 19,165,097 | 7,309,523 |
| Zeta Retail | 1.96 | 17,859,920 | 3,653,199 |
| Gamma Manufacturing | 0.46 | 15,726,366 | 5,218,422 |
| Delta Shipping | 1.96 | 15,371,943 | 2,227,203 |
| Dealer Alpha | 0.50 | 10,437,450 | 2,987,712 |
| Dealer Beta | 0.50 | 8,984,774 | 1,685,219 |

### Shortcut method vs Monte Carlo (where the shortcut misleads)
| counterparty | mtm_usd | monte_carlo_adj | shortcut_adj | shortcut_error | assessment |
|---|---|---|---|---|---|
| Dealer Alpha | 11,899,011 | 12,939 | -201,472 | -214,412 | Collateralised: shortcut ignores the CSA |
| Delta Shipping | 660,821 | -25,923 | 65,888 | 91,812 | Near the money: shortcut misses potential exposure |
| Zeta Retail | -3,746,390 | -59,386 | 27,012 | 86,397 | Near the money: shortcut misses potential exposure |
| Gamma Manufacturing | 4,759,979 | -160,786 | -134,265 | 26,521 | Directional: shortcut broadly captures it |
| Dealer Beta | -2,863,503 | -57,488 | -34,696 | 22,792 | Collateralised: shortcut ignores the CSA |
| Epsilon Utilities | 8,243,046 | -95,698 | -102,943 | -7,245 | Directional: shortcut broadly captures it |

### Trade mix per netting set
| counterparty | swaps | fx_forwards | gross_notional_mm | longest_maturity_years |
|---|---|---|---|---|
| Dealer Alpha | 5 | 2 | 510 | 10.00 |
| Dealer Beta | 5 | 2 | 480 | 9.80 |
| Delta Shipping | 1 | 2 | 220 | 2.00 |
| Zeta Retail | 1 | 1 | 210 | 2.90 |
| Epsilon Utilities | 2 | 0 | 175 | 5.20 |
| Gamma Manufacturing | 2 | 1 | 135 | 9.20 |

## Figures
![profiles](figures/exposure_profiles.png)

![netting](figures/cva_netting_collateral.png)

![shortcut](figures/mc_vs_shortcut.png)
