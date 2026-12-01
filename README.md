# Snack Demand Forecasting & Replenishment — Balaji Wafers case study

Predictive sales analytics for a regional snack manufacturer, built on the business model in the
Workoopolis company study of Balaji Wafers. **All data is synthetic and illustrative. It is not Balaji Wafers data,
and the project is not affiliated with the company.**

**Stack:** Python (pandas, scikit-learn) · SQL (SQLite star schema, 11 KPI queries) · Power BI (star model + DAX) · FastAPI · Docker · GitHub Actions · Render

## Run it

```bash
pip install -r requirements.txt
python src/generate_data.py     # synthetic weekly sales, stock, outlets, promos -> data/raw/
python src/build_db.py          # data-quality checks + SQL star schema -> data/sales.db
python src/train.py             # backtest 6 methods, forecast next 4 weeks, reorder recommendations
python src/build_app.py         # web dashboard -> app/dashboard.html
python src/export_powerbi.py    # Power BI CSVs -> powerbi/data/
pytest -q                       # 21 tests
uvicorn src.api:app --reload    # http://127.0.0.1:8000  and  /docs
```

Demo keys (header `X-API-Key`): `viewer-demo-key` (read), `planner-demo-key` (approve orders).
Power BI: follow `powerbi/POWER_BI_GUIDE.md`, measures in `powerbi/measures.dax`, theme `powerbi/theme.json`.

## Results (backtest, 4 rolling origins Jul–Sep 2026, uncensored weeks)

| Method | WAPE | Bias |
|---|---|---|
| **Gradient boosting (champion)** | **9.96%** | −0.1% |
| Exponential smoothing | 12.31% | −0.8% |
| 4-week moving average | 12.62% | −1.2% |
| Weighted avg 0.5/0.3/0.2 | 12.96% | −1.3% |
| Naive (last week) | 14.94% | −1.4% |
| Same week last year | 16.03% | −6.9% |

Diwali 2025 stress test: forecast 3,58,728 vs actual 3,60,486 packets (−0.5%); naive −6.8%.
Festival weeks: 11.2% WAPE vs 19.5% naive.

## Folder map
| Path | What |
|---|---|
| `src/config.py` | every planning rule and threshold |
| `src/generate_data.py` | synthetic data with festivals, promos, launches and stock-outs |
| `src/build_db.py` | data-quality checks + load into SQL |
| `sql/schema.sql` | star schema (dims, facts, outputs, audit, view) |
| `sql/kpi_queries.sql` | 11 named management KPI queries |
| `src/db.py` | runs named SQL queries |
| `src/train.py` | features, backtest, champion, forecast, replenishment, segments |
| `src/api.py` | FastAPI: KPIs, forecasts, orders, planner decisions, audit |
| `src/audit.py` | hash-chained audit log |
| `src/build_app.py`, `app/` | web dashboard |
| `src/export_powerbi.py`, `powerbi/` | Power BI data, DAX, theme, guide |
| `tests/` | 21 tests |
| `reports/` | data quality, backtests, segments, charts |
| `docs/` | BRD, process & data model, architecture, test & runbook |
