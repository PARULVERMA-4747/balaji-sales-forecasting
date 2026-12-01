# BRD — Snack Demand Forecasting & Replenishment (Balaji Wafers case study)
Steps 1–5 and 10 of the execution playbook · Version 1.0 · Nov 2026
**Illustrative case study.** Products, distributors and numbers are synthetic, not Balaji Wafers data.

## 1. Business objective (Step 1)
| Item | Value |
|---|---|
| Problem | Demand varies by SKU, territory and festival; distributors order on gut feel or last month's sales, so popular SKUs run out in peak weeks while slow SKUs pile up and expire. Primary sales (factory → distributor) hide what shops actually sell. |
| Target users | Demand planners, regional / area sales managers, supply-chain & production planning, distributor management, leadership |
| Outcome | A weekly forecast for every SKU × distributor for the next 4 weeks, turned into reorder recommendations that a planner approves, plus management dashboards |
| Scope (in) | 20 SKUs, 5 categories, 4 states, 10 territories, 13 distributors; weekly secondary sales, stock, coverage, promotions, festivals; forecasting, replenishment, distributor segmentation, KPI SQL, API, dashboard |
| Scope (out) | Retailer-level forecasts, exports, raw-material/production planning, route optimisation, real ERP integration (Release 2+) |
| Success measures | Portfolio WAPE < 25% and better than naive; abs(bias) ≤ 5%; Diwali-week error ≤ 5%; every order decision audit-reconstructable; dashboard + API live |
| Constraints | Only synthetic data; stock-out weeks hide true demand (censoring); festivals move dates every year |

## 2. Stakeholder map (Step 2)
| Role | Decision rights |
|---|---|
| Head of Sales (sponsor) | Go / no-go, priorities |
| Demand Planning lead (product owner) | Scope, backlog, UAT sign-off |
| Demand planners | Approve / override / reject orders (API role `planner`) |
| Regional & area sales managers | Read forecasts and KPIs (role `viewer`) |
| Supply chain / production | Consume forecast totals |
| Distributor management | Act on distributor segments |
| Finance | Net sales, discounts, returns |
| Data & analytics team | Model build, monitoring |
| IT security | Access control, secrets |

## 3. Current state (Step 3)
Distributor looks at last few weeks' sales → places order → factory ships what it has (fill rate 89–98%) → distributor sells to kirana / modern trade → monthly review of primary sales.
Pain points: no festival foresight (stock-out rate 23% in Diwali weeks vs 8.6% normally in the data), primary sales mistaken for consumer demand, no common SKU/territory codes, no forecast accuracy tracking.

## 4. Requirements (Step 4)
### Functional
| ID | Requirement | MoSCoW | Acceptance | Evidence |
|---|---|---|---|---|
| FR-01 | Load sales, stock, coverage, promotions into one SQL star schema | Must | Duplicates removed, 0 orphan keys | `build_db.py`, `test_no_duplicate_or_orphan_rows_loaded`, `test_dq_report_caught_duplicates` |
| FR-02 | Weekly forecast per SKU × distributor, 4 weeks ahead, with 80% range | Must | 260 × 4 rows each run | `test_forecast_covers_next_4_weeks_for_all_series` |
| FR-03 | Compare ≥ 5 methods with time-based backtesting; pick champion by WAPE and bias | Must | Champion beats naive, WAPE < 25%, abs(bias) ≤ 5% | `test_champion_beats_naive_and_meets_target` |
| FR-04 | Handle festivals and planned promotions | Must | Diwali stress test error ≤ 5% | `test_diwali_stress_test_within_5pct` |
| FR-05 | Reorder point, stock-out probability, order quantity per series | Must | IP = on hand + incoming; alerts consistent | `test_replenishment_logic_consistent` |
| FR-06 | Planner approve / override / reject with rationale | Must | Viewer gets 403; override needs rationale; no double decision | `test_viewer_cannot_decide`, `test_planner_flow_...` |
| FR-07 | Distributor segmentation (growth × service) with actions | Must | 4 segments from study §8.6 | `reports/distributor_segments.csv` |
| FR-08 | Management KPIs in SQL (primary vs secondary, fill rate, stock-outs, festival uplift, top SKUs) | Must | All named queries run; SQL = pandas | `test_every_named_sql_query_runs`, `test_sql_kpi_matches_pandas` |
| FR-09 | Brief formulas: reorder point, what-if forecast | Should | 420 and 10,815 reproduced | `test_brief_reorder_point_example`, `test_brief_what_if_example` |
| FR-10 | Interactive dashboard (overview, explorer, replenishment, distributors, accuracy) | Should | Opens at `/` | `app/dashboard.html` |
| FR-11 | New-product forecasting (Chilli Puffs launched Mar 2026) | Should | Series forecast from launch | explorer view |
| FR-12 | Retailer-level & export forecasting | Could (Release 2) | — | — |

### Non-functional
| ID | Requirement | Evidence |
|---|---|---|
| NFR-01 | No future data leaks into features | `test_no_future_leakage_in_features` |
| NFR-02 | Only version-controlled named SQL is exposed (no free-form SQL) | `test_unknown_kpi_404_no_free_sql` |
| NFR-03 | Auth on business endpoints | `test_auth_required` |
| NFR-04 | Tamper-evident audit | `test_audit_tamper_detected` |
| NFR-05 | Reproducible (seed, data hash, model version) | `artifacts/metadata.json` |

## 10. MVP baseline
MVP = FR-01…FR-11 + NFR-01…05. FR-12, production planning and real ERP feeds = Release 2.
