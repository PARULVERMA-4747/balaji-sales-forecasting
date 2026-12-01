-- =====================================================================
-- Management KPI queries (brief sections 6, 11, 18)  |  SQLite dialect
-- Each query starts with "-- name: <id>" so Python / the API can run it by name.
-- Techniques used: JOINs, CTEs, CASE, GROUP BY, window functions
-- (LAG, RANK, SUM/AVG OVER, ROWS BETWEEN), date filters, NULLIF.
-- ILLUSTRATIVE synthetic data, not actual Balaji Wafers figures.
-- =====================================================================

-- name: national_weekly
-- National secondary sales per week, with stock-out rate and a 4-week moving average.
SELECT week_start,
       SUM(units_sold)                                   AS units,
       ROUND(SUM(net_sales), 0)                          AS net_sales,
       ROUND(AVG(stockout_flag) * 100, 1)                AS stockout_rate_pct,
       ROUND(AVG(SUM(units_sold)) OVER (ORDER BY week_start
             ROWS BETWEEN 3 PRECEDING AND CURRENT ROW), 0) AS units_4wk_avg
FROM fact_sales
GROUP BY week_start
ORDER BY week_start;

-- name: region_performance
-- Last 13 weeks vs the same 13 weeks a year earlier, by region.
WITH last_wk AS (SELECT MAX(week_start) AS w FROM fact_sales),
cur AS (
    SELECT region, SUM(units_sold) AS units, SUM(net_sales) AS net_sales,
           AVG(active_outlets) AS avg_outlets, COUNT(DISTINCT week_start) AS weeks
    FROM v_sales, last_wk
    WHERE week_start > date(w, '-91 days')
    GROUP BY region),
prev AS (
    SELECT region, SUM(units_sold) AS units
    FROM v_sales, last_wk
    WHERE week_start > date(w, '-455 days') AND week_start <= date(w, '-364 days')
    GROUP BY region)
SELECT c.region,
       c.units,
       ROUND(c.net_sales, 0)                                         AS net_sales,
       ROUND((c.units - p.units) * 100.0 / NULLIF(p.units, 0), 1)    AS yoy_growth_pct
FROM cur c LEFT JOIN prev p USING (region)
ORDER BY c.units DESC;

-- name: category_mix
-- Category share of units in the last 13 weeks and YoY growth.
WITH last_wk AS (SELECT MAX(week_start) AS w FROM fact_sales),
x AS (
    SELECT category,
           SUM(CASE WHEN week_start > date(w, '-91 days') THEN units_sold ELSE 0 END) AS cur_units,
           SUM(CASE WHEN week_start > date(w, '-455 days') AND week_start <= date(w, '-364 days')
                    THEN units_sold ELSE 0 END)                                       AS prev_units
    FROM v_sales, last_wk
    GROUP BY category)
SELECT category, cur_units,
       ROUND(cur_units * 100.0 / SUM(cur_units) OVER (), 1)                 AS share_pct,
       ROUND((cur_units - prev_units) * 100.0 / NULLIF(prev_units, 0), 1)   AS yoy_growth_pct
FROM x
ORDER BY cur_units DESC;

-- name: top_skus_by_region
-- Top 3 SKUs per region in the last 13 weeks (RANK window function).
WITH last_wk AS (SELECT MAX(week_start) AS w FROM fact_sales),
r AS (
    SELECT region, product_name, SUM(units_sold) AS units,
           RANK() OVER (PARTITION BY region ORDER BY SUM(units_sold) DESC) AS rnk
    FROM v_sales, last_wk
    WHERE week_start > date(w, '-91 days')
    GROUP BY region, product_name)
SELECT region, rnk, product_name, units
FROM r WHERE rnk <= 3
ORDER BY region, rnk;

-- name: category_wow_growth
-- Week-over-week growth by category for the last 8 weeks (LAG window function).
WITH wk AS (
    SELECT category, week_start, SUM(units_sold) AS units
    FROM v_sales GROUP BY category, week_start),
g AS (
    SELECT category, week_start, units,
           LAG(units) OVER (PARTITION BY category ORDER BY week_start) AS prev_units
    FROM wk)
SELECT category, week_start, units,
       ROUND((units - prev_units) * 100.0 / NULLIF(prev_units, 0), 1) AS wow_growth_pct
FROM g
WHERE week_start > (SELECT date(MAX(week_start), '-56 days') FROM fact_sales)
ORDER BY category, week_start;

-- name: distributor_scorecard
-- Fill rate, stock-out rate, inventory days, sales per outlet and YoY growth per distributor.
WITH last_wk AS (SELECT MAX(week_start) AS w FROM fact_sales),
inv AS (
    SELECT distributor_id,
           SUM(in_transit_units) * 1.0 / NULLIF(SUM(order_units), 0)          AS fill_rate,
           AVG(closing_stock) * 1.0 / NULLIF(AVG(units_sold) / 7.0, 0)        AS inventory_days
    FROM fact_inventory, last_wk
    WHERE week_start > date(w, '-91 days')
    GROUP BY distributor_id),
sal AS (
    SELECT distributor_id, distributor_name, region, territory,
           SUM(CASE WHEN week_start > date(w, '-91 days') THEN units_sold END)            AS cur_units,
           SUM(CASE WHEN week_start > date(w, '-455 days') AND week_start <= date(w, '-364 days')
                    THEN units_sold END)                                                  AS prev_units,
           AVG(CASE WHEN week_start > date(w, '-91 days') THEN stockout_flag END)        AS stockout_rate,
           SUM(CASE WHEN week_start > date(w, '-91 days') THEN units_sold END) * 1.0
             / NULLIF(SUM(CASE WHEN week_start > date(w, '-91 days') THEN active_outlets END)
                      / COUNT(DISTINCT sku_id), 0)                                        AS weekly_units_per_outlet
    FROM v_sales, last_wk
    GROUP BY distributor_id, distributor_name, region, territory)
SELECT s.distributor_id, s.distributor_name, s.region, s.territory, s.cur_units,
       ROUND((s.cur_units - s.prev_units) * 1.0 / NULLIF(s.prev_units, 0), 3) AS yoy_growth,
       ROUND(i.fill_rate, 3)                                                    AS fill_rate,
       ROUND(s.stockout_rate, 3)                                                AS stockout_rate,
       ROUND(i.inventory_days, 1)                                               AS inventory_days,
       ROUND(s.weekly_units_per_outlet, 1)                                      AS weekly_units_per_outlet
FROM sal s JOIN inv i USING (distributor_id)
ORDER BY s.cur_units DESC;

-- name: festival_uplift
-- Festival-week packets vs the average of the normal weeks in the 8 weeks before it,
-- by state and category. Comparing with nearby weeks removes growth and launch effects.
WITH tagged AS (
    SELECT v.state, v.category, v.week_start, SUM(v.units_sold) AS units,
           CASE WHEN d.diwali_week = 1 THEN 'Diwali'
                WHEN d.pre_diwali = 1 THEN 'Pre-Diwali'
                WHEN d.navratri_week = 1 THEN 'Navratri'
                WHEN d.holi_week = 1 THEN 'Holi'
                WHEN d.eid_week = 1 THEN 'Eid'
                ELSE 'Normal' END AS period
    FROM v_sales v JOIN dim_date d USING (week_start)
    GROUP BY v.state, v.category, v.week_start),
based AS (
    SELECT *, AVG(CASE WHEN period = 'Normal' THEN units END)
                  OVER (PARTITION BY state, category ORDER BY week_start
                        ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING) AS baseline
    FROM tagged)
SELECT state, category, period,
       COUNT(*)                                          AS festival_weeks,
       ROUND(AVG(units), 0)                              AS avg_units,
       ROUND(AVG(units / baseline - 1) * 100, 1)         AS uplift_pct
FROM based
WHERE period <> 'Normal' AND baseline > 0
GROUP BY state, category, period
ORDER BY period, uplift_pct DESC;

-- name: primary_vs_secondary
-- Monthly primary sales (factory -> distributor receipts) vs secondary sales (distributor -> retail).
-- Shows why primary sales alone can mislead (brief section 6).
SELECT substr(week_start, 1, 7)                          AS month,
       SUM(receipts_units)                               AS primary_units,
       SUM(units_sold)                                   AS secondary_units,
       SUM(receipts_units) - SUM(units_sold)             AS pipeline_change,
       ROUND(AVG(closing_stock), 0)                      AS avg_closing_stock
FROM fact_inventory
GROUP BY substr(week_start, 1, 7)
ORDER BY month;

-- name: stockout_hotspots
-- Series with the most stock-out weeks in the last 26 weeks: where sales are being lost.
SELECT product_name, distributor_name, region,
       SUM(stockout_flag)                       AS stockout_weeks,
       SUM(units_sold)                          AS units_26wk
FROM v_sales
WHERE week_start > (SELECT date(MAX(week_start), '-182 days') FROM fact_sales)
GROUP BY product_name, distributor_name, region
HAVING SUM(stockout_flag) > 0
ORDER BY stockout_weeks DESC, units_26wk DESC
LIMIT 15;

-- name: replenishment_alerts
-- Latest planning run: recommendations by alert type and region.
SELECT r.alert, t.region, COUNT(*) AS series, SUM(r.recommended_qty) AS recommended_units
FROM fact_replenishment r
JOIN dim_distributor d ON d.distributor_id = r.distributor_id
JOIN dim_territory t   ON t.territory_id = d.territory_id
WHERE r.run_id = (SELECT MAX(run_id) FROM fact_replenishment)
GROUP BY r.alert, t.region
ORDER BY r.alert, series DESC;

-- name: forecast_by_region
-- Latest run: next 4 weeks forecast by region (the regional table in brief section 8.4).
SELECT f.week_start, t.region, ROUND(SUM(f.forecast_units), 0) AS forecast_units
FROM fact_forecast f
JOIN dim_distributor d ON d.distributor_id = f.distributor_id
JOIN dim_territory t   ON t.territory_id = d.territory_id
WHERE f.run_id = (SELECT MAX(run_id) FROM fact_forecast)
GROUP BY f.week_start, t.region
ORDER BY f.week_start, forecast_units DESC;
