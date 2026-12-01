"""
Steps 21-24: data, SQL, forecast-validation, API integration and security tests.
Run from the project root:  pytest -q
Each test run works on a COPY of the database so real data is never changed.
"""
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import config as C
_tmp = Path(tempfile.mkdtemp()) / "sales_test.db"
shutil.copy(C.DB_PATH, _tmp)
C.DB_PATH = _tmp                                   # point everything at the copy
import db
db.DB_PATH = _tmp
_orig_connect = db.connect
db.connect = lambda path=_tmp: _orig_connect(path)

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from api import app
import train

client = TestClient(app)
VIEW = {"X-API-Key": "viewer-demo-key"}
PLAN = {"X-API-Key": "planner-demo-key"}
META = json.loads((ROOT / "artifacts" / "metadata.json").read_text())


def con():
    return db.connect()


# ---------------- data quality & SQL (Steps 12, 21) ----------------
def test_no_duplicate_or_orphan_rows_loaded():
    c = con()
    assert c.execute("""SELECT COUNT(*) FROM (SELECT week_start, sku_id, distributor_id, COUNT(*) n
                        FROM fact_sales GROUP BY 1,2,3 HAVING n > 1)""").fetchone()[0] == 0
    assert c.execute("PRAGMA foreign_key_check").fetchall() == []


def test_dq_report_caught_duplicates():
    dq = pd.read_csv(ROOT / "reports" / "data_quality.csv")
    assert int(dq[(dq.table == "fact_sales") & (dq.check == "duplicates_removed")].value.iloc[0]) == 5


def test_sales_never_exceed_available_stock():
    c = con()
    bad = c.execute("SELECT COUNT(*) FROM fact_inventory WHERE units_sold > opening_stock + receipts_units").fetchone()[0]
    assert bad == 0


def test_every_named_sql_query_runs():
    c = con()
    for name in db.named_queries():
        df = db.run(name, c)
        assert df is not None


def test_sql_kpi_matches_pandas():
    c = con()
    sql = db.run("national_weekly", c)
    raw = pd.read_sql_query("SELECT week_start, units_sold FROM fact_sales", c).groupby("week_start").units_sold.sum()
    assert sql.set_index("week_start").units.equals(raw.astype(sql.units.dtype))


def test_window_function_rank_top3():
    df = db.run("top_skus_by_region", con())
    assert df.groupby("region").rnk.max().max() <= 3 and (df.groupby("region").size() >= 3).all()


# ---------------- forecast validation (Step 23) ----------------
def test_champion_beats_naive_and_meets_target():
    b = META["backtest"]
    assert b["champion_wape"] < b["naive_wape"]
    assert b["champion_wape"] < C.TARGET_WAPE
    assert abs(b["champion_bias"]) <= C.CHAMPION_MAX_ABS_BIAS


def test_diwali_stress_test_within_5pct():
    assert META["diwali_test"] and all(abs(r["error_pct"]) <= 5 for r in META["diwali_test"])


def test_metric_formulas():
    import numpy as np
    a, f = np.array([100, 200]), np.array([110, 180])
    assert train.wape(a, f) == pytest.approx(10.0)      # (10+20)/300
    assert train.bias(a, f) == pytest.approx(-3.333, abs=1e-3)
    assert train.mae(a, f) == 15


def test_no_future_leakage_in_features():
    """Lag features at origin t must equal sales at t, t-1 ... never the target week."""
    p, cal = train.load_panel(con())
    R = train.make_rows(p)
    s = R[(R.sku_id == "WF-MS-30") & (R.distributor_id == "D01") & (R.h == 2)].iloc[60]
    series = p[(p.sku_id == "WF-MS-30") & (p.distributor_id == "D01")].set_index("widx").units_sold
    assert s.lag0 == series[s.widx] and s.lag1 == series[s.widx - 1]
    assert s.y == series[s.widx + 2]


def test_forecast_covers_next_4_weeks_for_all_series():
    c = con()
    n = c.execute("SELECT COUNT(DISTINCT week_start), COUNT(*) FROM fact_forecast WHERE run_id=?", (META["run_id"],)).fetchone()
    assert n[0] == 4 and n[1] == 260 * 4
    assert c.execute("SELECT COUNT(*) FROM fact_forecast WHERE lower_80 > forecast_units OR upper_80 < forecast_units").fetchone()[0] == 0


def test_replenishment_logic_consistent():
    r = pd.read_sql_query("SELECT * FROM fact_replenishment WHERE run_id=?", con(), params=(META["run_id"],))
    assert (r.inventory_position == r.on_hand + r.incoming).all()
    assert (r[r.alert == "HIGH_RISK"].stockout_prob > C.HIGH_RISK_PROB).all()
    assert (r.recommended_qty >= 0).all()


# ---------------- brief formulas (Step 23) ----------------
def test_brief_reorder_point_example():
    r = client.post("/planning/reorder-point", json={"avg_daily_demand": 100, "lead_time_days": 3, "safety_stock": 120})
    assert r.json()["reorder_point"] == 420


def test_brief_what_if_example():
    r = client.post("/planning/what-if", json={"current_weekly_demand": 10000, "outlet_growth_pct": 5, "productivity_growth_pct": 3})
    assert r.json()["forecast_weekly_demand"] == pytest.approx(10815, abs=0.5)


# ---------------- API integration & security (Steps 22, 24) ----------------
def test_health_public():
    assert client.get("/health").json()["status"] == "ok"


def test_auth_required():
    assert client.get("/replenishment").status_code == 401
    assert client.get("/kpis/national_weekly").status_code == 401


def test_unknown_kpi_404_no_free_sql():
    assert client.get("/kpis/DROP TABLE fact_sales", headers=VIEW).status_code == 404


def test_forecast_endpoint():
    r = client.get("/forecast", params={"sku_id": "WF-MS-30", "distributor_id": "D01"}, headers=VIEW).json()
    assert len(r["history"]) == 26 and len(r["forecast"]) == 4


def test_viewer_cannot_decide():
    rec = client.get("/replenishment", params={"status": "PROPOSED", "limit": 1}, headers=VIEW).json()[0]
    r = client.post(f"/replenishment/{rec['rec_id']}/decision", headers=VIEW,
                    json={"decision": "APPROVE", "planner_id": "p1"})
    assert r.status_code == 403


def test_planner_flow_override_needs_rationale_and_is_audited():
    rec = client.get("/replenishment", params={"status": "PROPOSED", "limit": 3}, headers=VIEW).json()
    a, b, c3 = rec[0]["rec_id"], rec[1]["rec_id"], rec[2]["rec_id"]
    assert client.post(f"/replenishment/{a}/decision", headers=PLAN,
                       json={"decision": "OVERRIDE", "final_qty": 100, "planner_id": "pl-01"}).status_code == 422
    r = client.post(f"/replenishment/{a}/decision", headers=PLAN,
                    json={"decision": "OVERRIDE", "final_qty": 100, "planner_id": "pl-01",
                          "rationale": "Distributor confirmed festival display order"})
    assert r.status_code == 200 and r.json()["status"] == "OVERRIDDEN"
    assert client.post(f"/replenishment/{a}/decision", headers=PLAN,
                       json={"decision": "APPROVE", "planner_id": "pl-01"}).status_code == 409
    assert client.post(f"/replenishment/{b}/decision", headers=PLAN,
                       json={"decision": "APPROVE", "planner_id": "pl-01"}).json()["status"] == "APPROVED"
    assert client.post(f"/replenishment/{c3}/decision", headers=PLAN,
                       json={"decision": "OVERRIDE", "final_qty": 10_000_000, "planner_id": "pl-01",
                             "rationale": "typo test with a huge number"}).status_code == 422
    assert client.get("/audit/verify", headers=VIEW).json()["valid"] is True


def test_audit_tamper_detected():
    c = con()
    c.execute("UPDATE audit_log SET actor='attacker' WHERE event_id = (SELECT MIN(event_id) FROM audit_log)")
    c.commit()
    assert client.get("/audit/verify", headers=VIEW).json()["valid"] is False
