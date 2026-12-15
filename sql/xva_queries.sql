-- name: CVA by credit-curve source (observed CDS vs proxy: the key audit judgement)
SELECT CASE WHEN c.cds_5y_bp IS NULL THEN 'Proxy curve' ELSE 'Observed CDS' END AS curve_source,
       COUNT(*)                                            AS netting_sets,
       ROUND(SUM(x.cva_usd), 0)                             AS cva_usd,
       ROUND(100.0 * SUM(x.cva_usd) / (SELECT SUM(cva_usd) FROM xva_results), 1) AS share_of_cva_pct,
       ROUND(SUM(x.cva_cs01_usd), 0)                        AS cva_cs01_usd
FROM xva_results x
JOIN counterparties c ON c.name = x.counterparty
WHERE c.name <> 'Own credit (the Bank)'
GROUP BY curve_source;

-- name: Collateral and netting benefit by netting set
SELECT x.counterparty, x.csa,
       ROUND(x.cva_standalone_usd, 0)                                         AS cva_no_netting,
       ROUND(x.cva_netted_usd, 0)                                             AS cva_netted,
       ROUND(x.cva_usd, 0)                                                    AS cva_final,
       ROUND(100.0 * (1 - x.cva_usd / NULLIF(x.cva_standalone_usd, 0)), 1)    AS total_reduction_pct
FROM xva_results x
ORDER BY cva_no_netting DESC;

-- name: Peak exposure timing per netting set (window function)
SELECT counterparty, ROUND(t, 2) AS peak_time_years, ROUND(pfe_975, 0) AS peak_pfe_975, ROUND(ee, 0) AS ee_at_peak
FROM (
    SELECT p.*, ROW_NUMBER() OVER (PARTITION BY counterparty ORDER BY pfe_975 DESC) AS rn
    FROM exposure_profiles p
)
WHERE rn = 1
ORDER BY peak_pfe_975 DESC;

-- name: Shortcut method vs Monte Carlo (where the shortcut misleads)
SELECT counterparty,
       ROUND(mtm_usd, 0)            AS mtm_usd,
       ROUND(fair_value_adj_usd, 0) AS monte_carlo_adj,
       ROUND(shortcut_adj_usd, 0)   AS shortcut_adj,
       ROUND(shortcut_adj_usd - fair_value_adj_usd, 0) AS shortcut_error,
       CASE WHEN csa <> 'None' THEN 'Collateralised: shortcut ignores the CSA'
            WHEN ABS(mtm_usd) < 0.25 * peak_pfe_usd THEN 'Near the money: shortcut misses potential exposure'
            ELSE 'Directional: shortcut broadly captures it' END AS assessment
FROM xva_results
ORDER BY ABS(shortcut_adj_usd - fair_value_adj_usd) DESC;

-- name: Trade mix per netting set
SELECT counterparty,
       SUM(product = 'IRS')   AS swaps,
       SUM(product = 'FXFWD') AS fx_forwards,
       ROUND(SUM(notional) / 1e6, 0) AS gross_notional_mm,
       ROUND(MAX(maturity_years), 1) AS longest_maturity_years
FROM trades
GROUP BY counterparty
ORDER BY gross_notional_mm DESC;
