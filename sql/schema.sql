-- =====================================================================
-- Snack demand-planning star schema (Steps 8, 12)  |  SQLite dialect,
-- portable to PostgreSQL / Snowflake / Fabric with minor type changes.
-- Mirrors the "Recommended Data Model" (section 10) of the company study.
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------------- dimensions ----------------
CREATE TABLE dim_date (
    week_start       TEXT PRIMARY KEY,          -- Monday, ISO yyyy-mm-dd
    week_end         TEXT NOT NULL,
    year             INTEGER NOT NULL,
    week_of_year     INTEGER NOT NULL,
    month            INTEGER NOT NULL,
    diwali_week      INTEGER NOT NULL DEFAULT 0,
    holi_week        INTEGER NOT NULL DEFAULT 0,
    eid_week         INTEGER NOT NULL DEFAULT 0,
    pre_diwali       INTEGER NOT NULL DEFAULT 0,
    navratri_week    INTEGER NOT NULL DEFAULT 0,
    monsoon          INTEGER NOT NULL DEFAULT 0,
    is_forecast_week INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE dim_product (
    sku_id        TEXT PRIMARY KEY,
    product_name  TEXT NOT NULL,
    category      TEXT NOT NULL,
    family        TEXT NOT NULL,
    flavour       TEXT NOT NULL,
    pack_grams    INTEGER NOT NULL CHECK (pack_grams > 0),
    mrp           REAL NOT NULL CHECK (mrp > 0),
    launch_date   TEXT
);

CREATE TABLE dim_territory (
    territory_id  TEXT PRIMARY KEY,
    territory     TEXT NOT NULL,
    city          TEXT NOT NULL,
    state         TEXT NOT NULL,
    region        TEXT NOT NULL
);

CREATE TABLE dim_distributor (
    distributor_id    TEXT PRIMARY KEY,
    distributor_name  TEXT NOT NULL,
    territory_id      TEXT NOT NULL REFERENCES dim_territory(territory_id)
);

-- ---------------- facts ----------------
CREATE TABLE fact_sales (                        -- secondary sales: distributor -> retailers, weekly
    week_start      TEXT NOT NULL REFERENCES dim_date(week_start),
    sku_id          TEXT NOT NULL REFERENCES dim_product(sku_id),
    distributor_id  TEXT NOT NULL REFERENCES dim_distributor(distributor_id),
    units_sold      INTEGER NOT NULL CHECK (units_sold >= 0),
    gross_sales     REAL NOT NULL,
    discount        REAL NOT NULL DEFAULT 0,
    return_units    INTEGER NOT NULL DEFAULT 0,
    net_sales       REAL NOT NULL,
    promotion_flag  INTEGER NOT NULL DEFAULT 0,
    stockout_flag   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (week_start, sku_id, distributor_id)
);

CREATE TABLE fact_inventory (                    -- distributor stock snapshot, weekly
    week_start        TEXT NOT NULL REFERENCES dim_date(week_start),
    sku_id            TEXT NOT NULL REFERENCES dim_product(sku_id),
    distributor_id    TEXT NOT NULL REFERENCES dim_distributor(distributor_id),
    opening_stock     INTEGER NOT NULL,
    receipts_units    INTEGER NOT NULL,          -- = primary sales (factory -> distributor)
    units_sold        INTEGER NOT NULL,
    return_units      INTEGER NOT NULL,
    closing_stock     INTEGER NOT NULL CHECK (closing_stock >= 0),
    order_units       INTEGER NOT NULL,          -- what the distributor ordered
    in_transit_units  INTEGER NOT NULL,          -- what the factory shipped (arrives next week)
    PRIMARY KEY (week_start, sku_id, distributor_id)
);

CREATE TABLE fact_coverage (
    week_start      TEXT NOT NULL REFERENCES dim_date(week_start),
    distributor_id  TEXT NOT NULL REFERENCES dim_distributor(distributor_id),
    active_outlets  INTEGER NOT NULL CHECK (active_outlets >= 0),
    PRIMARY KEY (week_start, distributor_id)
);

CREATE TABLE promo_calendar (                    -- planned promotions, known in advance
    week_start      TEXT NOT NULL REFERENCES dim_date(week_start),
    sku_id          TEXT NOT NULL REFERENCES dim_product(sku_id),
    distributor_id  TEXT NOT NULL REFERENCES dim_distributor(distributor_id),
    PRIMARY KEY (week_start, sku_id, distributor_id)
);

-- ---------------- outputs written back by the model ----------------
CREATE TABLE fact_forecast (
    run_id          TEXT NOT NULL,
    week_start      TEXT NOT NULL REFERENCES dim_date(week_start),
    sku_id          TEXT NOT NULL REFERENCES dim_product(sku_id),
    distributor_id  TEXT NOT NULL REFERENCES dim_distributor(distributor_id),
    horizon         INTEGER NOT NULL,
    forecast_units  REAL NOT NULL,
    lower_80        REAL NOT NULL,
    upper_80        REAL NOT NULL,
    model_version   TEXT NOT NULL,
    PRIMARY KEY (run_id, week_start, sku_id, distributor_id)
);

CREATE TABLE fact_replenishment (                -- recommendations a planner approves / overrides
    rec_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              TEXT NOT NULL,
    sku_id              TEXT NOT NULL REFERENCES dim_product(sku_id),
    distributor_id      TEXT NOT NULL REFERENCES dim_distributor(distributor_id),
    on_hand             INTEGER NOT NULL,
    incoming            INTEGER NOT NULL,
    inventory_position  INTEGER NOT NULL,
    forecast_next_week  REAL NOT NULL,
    safety_stock        REAL NOT NULL,
    reorder_point       REAL NOT NULL,
    stockout_prob       REAL NOT NULL,
    recommended_qty     INTEGER NOT NULL,
    alert               TEXT NOT NULL,           -- HIGH_RISK / REORDER / EXCESS / OK
    status              TEXT NOT NULL DEFAULT 'PROPOSED',   -- PROPOSED / APPROVED / OVERRIDDEN / REJECTED
    final_qty           INTEGER,
    planner_id          TEXT,
    rationale           TEXT,
    decided_at          TEXT
);

CREATE TABLE audit_log (                         -- append-only, hash-chained (Step 19, 34)
    event_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts           TEXT NOT NULL,
    event        TEXT NOT NULL,
    ref          TEXT NOT NULL,
    actor        TEXT NOT NULL,
    payload      TEXT NOT NULL,
    prev_hash    TEXT NOT NULL,
    hash         TEXT NOT NULL
);

CREATE INDEX ix_sales_sku_dist ON fact_sales (sku_id, distributor_id, week_start);
CREATE INDEX ix_inv_sku_dist   ON fact_inventory (sku_id, distributor_id, week_start);
CREATE INDEX ix_rec_status     ON fact_replenishment (status, alert);

-- One flat, analysis-ready view used by Python for features and by the KPI queries
CREATE VIEW v_sales AS
SELECT s.week_start, s.sku_id, p.product_name, p.category, p.family, p.mrp,
       s.distributor_id, d.distributor_name, t.territory_id, t.territory, t.state, t.region,
       s.units_sold, s.gross_sales, s.discount, s.return_units, s.net_sales,
       s.promotion_flag, s.stockout_flag, c.active_outlets
FROM fact_sales s
JOIN dim_product p      ON p.sku_id = s.sku_id
JOIN dim_distributor d  ON d.distributor_id = s.distributor_id
JOIN dim_territory t    ON t.territory_id = d.territory_id
JOIN fact_coverage c    ON c.week_start = s.week_start AND c.distributor_id = s.distributor_id;
