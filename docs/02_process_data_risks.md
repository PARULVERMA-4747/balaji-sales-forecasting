# Process, Data Model, Business Rules and Risk Register
Steps 6–9, 12 of the playbook. Synthetic, illustrative data.

## As-is vs to-be process (Step 6)
| Stage | As-is (typical FMCG) | To-be (this platform) |
|---|---|---|
| Demand view | Monthly primary sales | Weekly secondary sales per SKU × distributor, plus stock and stock-out flags |
| Planning | Distributor orders from last weeks' sales | Model forecasts next 4 weeks incl. festivals & planned promos |
| Ordering | Gut feel | Reorder point + stock-out probability + recommended qty |
| Approval | Informal | Planner approves / overrides / rejects with rationale (API, role `planner`) |
| Review | Primary-sales targets | Dashboards: secondary sales, fill rate, stock-outs, forecast accuracy |
| Learning | None | Backtest every run; accuracy by category, region, horizon, festival |

Weekly cycle (Steps 30–34): **Intake** (sales, stock, outlets, promos into SQL) → **Data checks** (duplicates, orphan keys, negatives, gaps) → **Automated forecast + recommendation** → **Planner review** → **Final plan + audit**.

## Business rules (Step 7) — all in `src/config.py`
| Rule | Value |
|---|---|
| Planning horizon | 4 weeks, weekly buckets (Monday start) |
| Lead time factory → distributor | 1 week |
| Service level | 95% (z = 1.645) |
| Safety stock | z × σ(next-week forecast) × √lead time |
| Reorder point | forecast over lead time + safety stock (= avg daily demand × lead time + SS) |
| Order quantity | forecast for weeks 1–2 + safety stock − (on hand + in transit), never negative |
| HIGH_RISK alert | stock-out probability > 50% |
| REORDER alert | inventory position < reorder point |
| EXCESS alert | inventory position > 4 weeks of forecast |
| Uncertainty floor | σ ≥ 15% of forecast |
| Champion model | lowest WAPE among models with abs(bias) ≤ 5% |
| Override control | rationale ≥ 10 characters; qty ≤ 5× recommendation; one decision per order |
| Segments | growth split at median distributor; service split at 95% fill rate |

## Data model (Steps 8, 12) — `sql/schema.sql`
Star schema, as recommended in section 10 of the study.

| Table | Grain | Key columns |
|---|---|---|
| dim_date | week | week_start, festival flags (Diwali, pre-Diwali, Navratri, Holi, Eid), monsoon, is_forecast_week |
| dim_product | SKU | sku_id, category, family, flavour, pack_grams, mrp, launch_date |
| dim_territory | territory | territory_id, city, state, region |
| dim_distributor | distributor | distributor_id, territory_id |
| fact_sales | week × SKU × distributor | units_sold, gross/net sales, discount, returns, promotion_flag, stockout_flag |
| fact_inventory | week × SKU × distributor | opening, receipts (= primary sales), sold, closing, order, in transit |
| fact_coverage | week × distributor | active_outlets |
| promo_calendar | week × SKU × distributor | planned promotions (incl. next 4 weeks) |
| fact_forecast | run × week × SKU × distributor | forecast, lower_80, upper_80, horizon, model_version |
| fact_replenishment | run × SKU × distributor | inventory position, safety stock, reorder point, stock-out prob, qty, alert, status, planner decision |
| audit_log | event | hash-chained events |
| v_sales (view) | — | sales joined to all dimensions |

**Data-quality results** (`reports/data_quality.csv`): 5 duplicate sales rows removed (a re-sent file), 0 orphan keys, 0 negative values, 0 missing series-weeks, 0 foreign-key violations.

## Gap & risk register (Step 9)
| ID | Risk / gap | Impact | Mitigation | Owner |
|---|---|---|---|---|
| R1 | Synthetic data; real patterns may differ | High | Re-run backtest on real ERP data before use | Analytics |
| R2 | Stock-outs hide true demand (censoring) | High | Stock-out weeks excluded from training targets & scoring; flag in explorer | Analytics |
| R3 | Festival dates move each year | Medium | Festival calendar in dim_date; Diwali stress test each year | Planning |
| R4 | Only distributor-level data; no retailer view | Medium | Retailer-level forecasting in Release 2 | Sales ops |
| R5 | SQLite on free hosting resets on restart (planner decisions lost) | Medium | Move to PostgreSQL / Azure SQL in production | IT |
| R6 | Demo API keys | High | Secrets manager + SSO | Security |
| R7 | New products have little history | Medium | Launch ramp feature; review weekly for 8 weeks | Planning |
| R8 | Power BI Service needs a work/school account | Low | Share PDF export or the web dashboard | PO |
