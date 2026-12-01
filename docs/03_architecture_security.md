# Solution Architecture, Forecasting Design, API and Security
Steps 11, 13, 14, 15.

## Layers (Step 11) — mirrors section 9 of the study
| Study layer | This project | File |
|---|---|---|
| Data sources | Synthetic sales, stock, outlets, promotions feeds | `src/generate_data.py` → `data/raw/*.csv` |
| Ingestion + data-quality checks | Loader with dedupe, key, range and gap checks | `src/build_db.py` |
| Storage / common data model | SQLite star schema (portable to Azure SQL / Snowflake) | `sql/schema.sql`, `data/sales.db` |
| Transformation / KPIs | 11 named SQL queries (CTEs, window functions) | `sql/kpi_queries.sql`, `src/db.py` |
| Forecasting | Global gradient-boosting model + 5 baselines, rolling backtest | `src/train.py` |
| Optimisation | Reorder point, stock-out probability, order quantity | `src/train.py` (section 6) |
| BI | Power BI report (star model + DAX) and a live web dashboard | `powerbi/`, `app/dashboard.html` |
| Serving | FastAPI service | `src/api.py` |
| Monitoring | JSON request logs, `/metrics`, accuracy reports | `src/api.py`, `reports/` |
| Governance | API-key roles, hash-chained audit, versioned config | `src/audit.py`, `src/config.py` |
| CI/CD | GitHub Actions, Docker, Render | `.github/`, `Dockerfile`, `render.yaml` |

## Forecasting design (Step 13)
- **Grain:** SKU × distributor × week, 4 weeks ahead (direct multi-horizon: horizon is a feature).
- **Features known at the forecast date:** last 4 weeks' sales, 4/8/13-week averages, exponential smoothing level, same week last year, recent stock-outs, active outlets, weeks since launch; for the target week: week-of-year, month, festival flags, monsoon, planned promotion.
- **Target scaling:** each series' sales ÷ its 8-week average, so one model learns across big and small series; weighted by volume (matches WAPE).
- **Censoring:** weeks with stock-outs are not used as training targets (sales < demand).
- **Candidates:** naive, same week last year, weighted average 0.5/0.3/0.2 (study §8.1), 4-week moving average, exponential smoothing, gradient boosting.
- **Backtest:** 4 rolling origins (Jul–Sep 2026), each trained only on data before the origin.
- **Selection:** lowest WAPE with abs(bias) ≤ 5%. Result: gradient boosting, WAPE 9.96% vs naive 14.94%.
- **Uncertainty:** error spread by category × horizon from the backtest → 80% range, safety stock.
- **Human in the loop:** the model recommends; planners decide. Every decision is audited.

## API contract (Step 14)
| Method | Path | Role | Purpose |
|---|---|---|---|
| GET/HEAD | / | public | dashboard |
| GET/HEAD | /health | public | liveness, model version, run id |
| POST | /planning/what-if | public | study §13 formula |
| POST | /planning/reorder-point | public | study §8.3 formula |
| GET | /kpis, /kpis/{name} | viewer, planner | run a named SQL KPI query (no free-form SQL) |
| GET | /forecast?sku_id&distributor_id | viewer, planner | 26 weeks history + 4 weeks forecast |
| GET | /replenishment?alert&status&region | viewer, planner | recommendations |
| POST | /replenishment/{rec_id}/decision | planner | APPROVE / OVERRIDE / REJECT |
| GET | /accuracy, /segments | viewer, planner | backtest and segments |
| GET | /audit/verify | viewer, planner | verify hash chain |
| GET | /metrics | public | counters, override rate, WAPE |

Errors: 401 missing/invalid key · 403 wrong role · 404 unknown item · 409 already decided · 422 invalid input or failed override control.

## Security (Step 15)
- Roles via `X-API-Key`; keys from env vars `SALES_VIEWER_KEY`, `SALES_PLANNER_KEY` (demo defaults only locally).
- SQL injection: only named, version-controlled queries; filters use bound parameters.
- Audit: append-only table, each row stores the previous row's SHA-256 hash.
- No personal data; synthetic business data only.
- Environments: laptop → GitHub Actions → Render (Docker), same image everywhere.
