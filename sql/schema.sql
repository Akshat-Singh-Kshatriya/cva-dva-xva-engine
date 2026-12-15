-- XVA data model (SQLite). Loaded by xva/run_xva.py.
DROP TABLE IF EXISTS xva_results;
DROP TABLE IF EXISTS exposure_profiles;
DROP TABLE IF EXISTS trades;
DROP TABLE IF EXISTS counterparties;
DROP TABLE IF EXISTS csas;

CREATE TABLE csas (
    csa_id         TEXT PRIMARY KEY,
    threshold_cpty REAL NOT NULL,
    threshold_own  REAL NOT NULL,
    mta            REAL NOT NULL,
    mpor_days      INTEGER NOT NULL
);

CREATE TABLE counterparties (
    name      TEXT PRIMARY KEY,
    sector    TEXT NOT NULL,
    rating    TEXT NOT NULL,
    cds_5y_bp REAL,                -- NULL: no liquid CDS, proxy curve used
    recovery  REAL NOT NULL,
    csa_id    TEXT                 -- '' : uncollateralised
);

CREATE TABLE trades (
    trade_id        TEXT PRIMARY KEY,
    counterparty    TEXT NOT NULL REFERENCES counterparties(name),
    product         TEXT NOT NULL CHECK (product IN ('IRS', 'FXFWD')),
    direction       TEXT NOT NULL,
    notional        REAL NOT NULL,
    fixed_rate      REAL,
    freq_m          REAL,
    first_payment_m REAL,
    n_periods       REAL,
    last_fixing     REAL,
    maturity_years  REAL NOT NULL,
    fx_strike       REAL
);

CREATE TABLE exposure_profiles (
    counterparty  TEXT NOT NULL REFERENCES counterparties(name),
    t             REAL NOT NULL,
    ee_disc       REAL,
    ene_disc      REAL,
    ee            REAL,
    ene           REAL,
    pfe_975       REAL,
    nfe_025       REAL,
    survival_cpty REAL,
    survival_own  REAL,
    PRIMARY KEY (counterparty, t)
);

CREATE TABLE xva_results (
    counterparty       TEXT PRIMARY KEY REFERENCES counterparties(name),
    rating             TEXT,
    credit_source      TEXT,
    spread_5y_bp       REAL,
    csa                TEXT,
    trades             INTEGER,
    mtm_usd            REAL,
    epe_1y_usd         REAL,
    peak_pfe_usd       REAL,
    cva_standalone_usd REAL,
    cva_netted_usd     REAL,
    cva_usd            REAL,
    cva_se_usd         REAL,
    dva_usd            REAL,
    fair_value_adj_usd REAL,
    shortcut_adj_usd   REAL,
    cva_cs01_usd       REAL,
    dva_cs01_usd       REAL
);
