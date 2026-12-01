"""
Demand Planning API (Steps 14, 17, 19, 30-36).

Run:   uvicorn src.api:app --reload        (from the project root)
Docs:  http://127.0.0.1:8000/docs          Dashboard: http://127.0.0.1:8000/

Roles (header X-API-Key): viewer (sales / management, read-only) and planner (can decide orders).

The weekly planning cycle this API supports:
  intake (sales + stock in SQL) -> data checks -> automated forecast + reorder recommendation
  -> planner approves / overrides / rejects with a rationale -> final plan + hash-chained audit.
ILLUSTRATIVE synthetic data, not actual Balaji Wafers figures.
"""
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

import pandas as pd
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit
import config as C
import db

API_KEYS = {os.getenv("SALES_VIEWER_KEY", "viewer-demo-key"): "viewer",
            os.getenv("SALES_PLANNER_KEY", "planner-demo-key"): "planner"}
META = json.loads((C.ROOT / "artifacts" / "metadata.json").read_text())

app = FastAPI(title="Snack Demand Planning API (case study)", version=META["model_version"],
              description="Weekly SKU x distributor demand forecasts, reorder recommendations and planner "
                          "approvals. Synthetic, illustrative data only.")
logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("demand")
METRICS = Counter()


@app.middleware("http")
async def log_requests(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    METRICS["requests_total"] += 1
    METRICS[f"status_{response.status_code}"] += 1
    log.info(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), "method": request.method,
                         "path": request.url.path, "status": response.status_code,
                         "ms": round((time.perf_counter() - t0) * 1000, 1)}))
    return response


def role_of(key: Optional[str]) -> str:
    if key not in API_KEYS:
        raise HTTPException(401, "invalid or missing X-API-Key")
    return API_KEYS[key]


def records(df: pd.DataFrame):
    return json.loads(df.to_json(orient="records"))


# ------------------------------------------------------------------ public
@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def home():
    page = C.ROOT / "app" / "dashboard.html"
    if page.exists():
        return HTMLResponse(page.read_text(encoding="utf-8"))
    return {"message": "API running. Open /docs"}


@app.api_route("/health", methods=["GET", "HEAD"])
def health():
    con = db.connect()
    try:
        n = con.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
    finally:
        con.close()
    return {"status": "ok", "model_version": META["model_version"], "run_id": META["run_id"], "sales_rows": n}


class WhatIf(BaseModel):
    current_weekly_demand: float = Field(..., gt=0, examples=[10000])
    outlet_growth_pct: float = Field(0, ge=-50, le=100, examples=[5])
    productivity_growth_pct: float = Field(0, ge=-50, le=100, examples=[3])


@app.post("/planning/what-if")
def what_if(w: WhatIf):
    """Brief section 13: Forecast = Current demand x (1 + outlet growth) x (1 + productivity growth)."""
    f = w.current_weekly_demand * (1 + w.outlet_growth_pct / 100) * (1 + w.productivity_growth_pct / 100)
    return {"forecast_weekly_demand": round(f, 1), "formula": "current x (1+outlet growth) x (1+productivity growth)"}


class ROPIn(BaseModel):
    avg_daily_demand: float = Field(..., ge=0, examples=[100])
    lead_time_days: float = Field(..., ge=0, examples=[3])
    safety_stock: float = Field(0, ge=0, examples=[120])


@app.post("/planning/reorder-point")
def reorder_point(r: ROPIn):
    """Brief section 8.3: Reorder point = average daily demand x lead time + safety stock."""
    return {"reorder_point": round(r.avg_daily_demand * r.lead_time_days + r.safety_stock, 1)}


# ------------------------------------------------------------------ read (viewer or planner)
@app.get("/kpis")
def list_kpis(x_api_key: Optional[str] = Header(None)):
    role_of(x_api_key)
    return {"queries": list(db.named_queries().keys())}


@app.get("/kpis/{name}")
def kpi(name: str, x_api_key: Optional[str] = Header(None)):
    """Runs one named, version-controlled SQL query from sql/kpi_queries.sql (no free-form SQL)."""
    role_of(x_api_key)
    if name not in db.named_queries():
        raise HTTPException(404, f"unknown KPI query '{name}'")
    return {"query": name, "rows": records(db.run(name))}


@app.get("/forecast")
def forecast(sku_id: str, distributor_id: str, x_api_key: Optional[str] = Header(None)):
    role_of(x_api_key)
    con = db.connect()
    try:
        hist = pd.read_sql_query("""SELECT week_start, units_sold, stockout_flag, promotion_flag FROM fact_sales
                                    WHERE sku_id=? AND distributor_id=? ORDER BY week_start DESC LIMIT 26""",
                                 con, params=(sku_id, distributor_id))
        fc = pd.read_sql_query("""SELECT week_start, horizon, forecast_units, lower_80, upper_80 FROM fact_forecast
                                  WHERE run_id=? AND sku_id=? AND distributor_id=? ORDER BY week_start""",
                               con, params=(META["run_id"], sku_id, distributor_id))
    finally:
        con.close()
    if hist.empty:
        raise HTTPException(404, "unknown sku_id / distributor_id combination")
    return {"sku_id": sku_id, "distributor_id": distributor_id, "run_id": META["run_id"],
            "history": records(hist.iloc[::-1]), "forecast": records(fc)}


@app.get("/replenishment")
def replenishment(alert: Optional[Literal["HIGH_RISK", "REORDER", "EXCESS", "OK"]] = None,
                  status: Optional[Literal["PROPOSED", "APPROVED", "OVERRIDDEN", "REJECTED"]] = None,
                  region: Optional[str] = None, limit: int = 50, x_api_key: Optional[str] = Header(None)):
    role_of(x_api_key)
    sql = """SELECT r.rec_id, r.sku_id, p.product_name, r.distributor_id, d.distributor_name, t.region,
                    r.on_hand, r.incoming, r.inventory_position, r.forecast_next_week, r.safety_stock,
                    r.reorder_point, r.stockout_prob, r.recommended_qty, r.alert, r.status, r.final_qty,
                    r.planner_id, r.rationale
             FROM fact_replenishment r
             JOIN dim_product p USING (sku_id)
             JOIN dim_distributor d USING (distributor_id)
             JOIN dim_territory t ON t.territory_id = d.territory_id
             WHERE r.run_id = ?"""
    params = [META["run_id"]]
    for col, val in (("r.alert", alert), ("r.status", status), ("t.region", region)):
        if val:
            sql += f" AND {col} = ?"          # column names are fixed above; values are bound parameters
            params.append(val)
    sql += " ORDER BY r.stockout_prob DESC, r.recommended_qty DESC LIMIT ?"
    params.append(max(1, min(limit, 500)))
    con = db.connect()
    try:
        return records(pd.read_sql_query(sql, con, params=params))
    finally:
        con.close()


class Decision(BaseModel):
    decision: Literal["APPROVE", "OVERRIDE", "REJECT"]
    final_qty: Optional[int] = Field(None, ge=0)
    rationale: Optional[str] = None
    planner_id: str = Field(..., min_length=2)


@app.post("/replenishment/{rec_id}/decision")
def decide(rec_id: int, d: Decision, x_api_key: Optional[str] = Header(None)):
    if role_of(x_api_key) != "planner":
        raise HTTPException(403, "only planners can decide replenishment orders")
    con = db.connect()
    try:
        row = con.execute("SELECT status, recommended_qty, forecast_next_week FROM fact_replenishment WHERE rec_id=?",
                          (rec_id,)).fetchone()
        if not row:
            raise HTTPException(404, "recommendation not found")
        status, rec_qty, f1 = row
        if status != "PROPOSED":
            raise HTTPException(409, f"recommendation already {status}")
        if d.decision in ("OVERRIDE", "REJECT") and (not d.rationale or len(d.rationale.strip()) < 10):
            raise HTTPException(422, "a rationale of at least 10 characters is required to override or reject")
        if d.decision == "OVERRIDE":
            if d.final_qty is None:
                raise HTTPException(422, "final_qty is required for OVERRIDE")
            if d.final_qty > 5 * max(rec_qty, f1, 1):                 # override control
                raise HTTPException(422, "final_qty is more than 5x the recommendation/forecast; split or escalate")
        final_qty = {"APPROVE": rec_qty, "OVERRIDE": d.final_qty, "REJECT": 0}[d.decision]
        new_status = {"APPROVE": "APPROVED", "OVERRIDE": "OVERRIDDEN", "REJECT": "REJECTED"}[d.decision]
        now = datetime.now(timezone.utc).isoformat()
        con.execute("""UPDATE fact_replenishment SET status=?, final_qty=?, planner_id=?, rationale=?, decided_at=?
                       WHERE rec_id=?""", (new_status, final_qty, d.planner_id, d.rationale, now, rec_id))
        con.commit()
        h = audit.write(con, f"REPLENISHMENT_{new_status}", f"rec:{rec_id}", f"planner:{d.planner_id}",
                        {"recommended_qty": rec_qty, "final_qty": final_qty, "rationale": d.rationale})
        METRICS[f"decision_{new_status}"] += 1
        return {"rec_id": rec_id, "status": new_status, "final_qty": final_qty, "audit_hash": h}
    finally:
        con.close()


@app.get("/accuracy")
def accuracy(x_api_key: Optional[str] = Header(None)):
    role_of(x_api_key)
    rep = C.ROOT / "reports"
    out = {"champion": META["champion"], "summary": META["backtest"], "diwali_test": META.get("diwali_test", [])}
    for n in ("model_comparison", "by_horizon", "by_category", "by_region", "by_period"):
        out[n] = records(pd.read_csv(rep / f"backtest_{n}.csv"))
    return out


@app.get("/segments")
def segments(x_api_key: Optional[str] = Header(None)):
    role_of(x_api_key)
    return records(pd.read_csv(C.ROOT / "reports" / "distributor_segments.csv"))


@app.get("/audit/verify")
def verify(x_api_key: Optional[str] = Header(None)):
    role_of(x_api_key)
    con = db.connect()
    try:
        return audit.verify(con)
    finally:
        con.close()


@app.get("/metrics")
def metrics():
    con = db.connect()
    try:
        st = dict(con.execute("SELECT status, COUNT(*) FROM fact_replenishment WHERE run_id=? GROUP BY status",
                              (META["run_id"],)).fetchall())
    finally:
        con.close()
    decided = sum(v for k, v in st.items() if k != "PROPOSED")
    return {"counters": dict(METRICS), "recommendation_status": st,
            "override_rate": round(st.get("OVERRIDDEN", 0) / decided, 3) if decided else 0.0,
            "backtest_wape_pct": META["backtest"]["champion_wape"]}
