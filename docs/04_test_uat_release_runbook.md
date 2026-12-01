# Testing, UAT, Release and Runbook
Steps 16, 21–29, 35–39 and closure.

## Sprint plan (Step 16)
| Sprint | Epic | Stories |
|---|---|---|
| 1 | Data foundation | synthetic feeds, star schema, data-quality loader |
| 2 | Forecasting | features, baselines, gradient boosting, rolling backtest, Diwali test |
| 3 | Replenishment & KPIs | reorder logic, segments, SQL KPI queries |
| 4 | Serving | API, planner decisions, audit, tests |
| 5 | BI & release | Power BI model + report, web dashboard, CI, Docker, Render |

## Automated tests (Steps 21–24) — `pytest -q`, 21 tests
| Area | Tests |
|---|---|
| Data & SQL (21) | no duplicates/orphans, DQ report caught 5 duplicates, sales ≤ available stock, all SQL queries run, SQL total = pandas total, RANK top-3 |
| Forecast validation (23) | champion beats naive & WAPE < 25% & abs(bias) ≤ 5%, Diwali test within 5%, metric formulas, no future leakage, 260 × 4 forecasts with valid ranges, replenishment consistency |
| Study formulas (23) | reorder point 420, what-if 10,815 |
| Integration (22) | health, forecast endpoint, planner flow |
| Security (24) | auth required, viewer cannot decide, no free-form SQL, override controls, tamper detection |

## UAT scenarios (Step 25)
| # | Scenario | Expected | Result | Signed |
|---|---|---|---|---|
| U1 | Open dashboard Overview | KPIs: 50.7 L packets L13W, +13.3% YoY | | |
| U2 | Explorer: Simply Salted 30g @ Mumbai North | Stock-out markers, forecast peak in Diwali week | | |
| U3 | Replenishment filter HIGH_RISK | 2 orders, Mumbai North & Nagpur | | |
| U4 | Planner overrides an order without rationale | 422 refused | | |
| U5 | Planner approves an order | status APPROVED, audit event | | |
| U6 | Viewer tries to approve | 403 | | |
| U7 | Power BI cards match "Expected" values in measures.dax | All match | | |
| U8 | Festival matrix: Navratri | Gujarat wafers ≈ +34%, other states ≈ 0 | | |

## Release checklist (Steps 26–29)
- [ ] Version `snack-demand-gbm-v1.0.0`, run `RUN-20261026-001`
- [ ] CI green (train, 21 tests, bandit, pip-audit)
- [ ] Render env vars set: `SALES_VIEWER_KEY`, `SALES_PLANNER_KEY`
- [ ] Deploy; smoke test: `/health` ok, `/forecast` returns 4 weeks, `/audit/verify` valid
- [ ] Rollback: Render → previous deploy → Rollback
- [ ] Go / no-go recorded with open risks R1–R8 accepted

## Monitoring (Steps 35–36)
| What | Threshold | Action |
|---|---|---|
| `/health` | down | restart / rollback |
| Weekly WAPE (actual vs last week's forecast) | > 15% two weeks running | review model |
| Bias | outside ±5% | review model / promotions data |
| Stock-out rate | > 8% | review safety stock, distributor service |
| Override rate | > 20% of decisions | review model or rules with planners |
| Fill rate per distributor | < 92% | distributor review |

## Incidents (Step 37)
Log → severity (P1 dashboard/API down, P2 wrong forecasts, P3 minor) → inform planning + sales → restore (rollback) → root cause → fix → postmortem.

## Model / rule change (Steps 38–39)
Change data or `src/config.py` → bump `MODEL_VERSION` → `generate_data / build_db / train / build_app / export_powerbi` → `pytest` → PR review → CI → deploy → refresh Power BI → release note.

## Closure (Section 9)
Hand over repo, docs, reports, Power BI file, runbook, risks R1–R8; archive test output and backtest reports; lessons learned; close after PO acceptance.
