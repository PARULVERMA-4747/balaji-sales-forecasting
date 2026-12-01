"""
Step 12 (data architecture) + Step 31 (data verification)
----------------------------------------------------------
Loads the raw CSV feeds into the SQL star schema after data-quality checks:
  1. duplicate rows (same week + SKU + distributor) are removed and counted
  2. orphan keys (SKU / distributor / week not in a dimension) are rejected
  3. negative units / stock are rejected
  4. missing weeks per series are reported
Results go to reports/data_quality.csv so every load is evidenced.
"""
import sqlite3
import pandas as pd
from config import ROOT, DB_PATH

RAW = ROOT / "data" / "raw"
REP = ROOT / "reports"


def load():
    REP.mkdir(exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    con.executescript((ROOT / "sql" / "schema.sql").read_text(encoding="utf-8"))

    dq = []
    dims = {t: pd.read_csv(RAW / f"{t}.csv") for t in ["dim_date", "dim_product", "dim_territory", "dim_distributor"]}
    for t, df in dims.items():
        df.to_sql(t, con, if_exists="append", index=False)
        dq.append((t, "rows_loaded", len(df)))

    keys = {"week_start": set(dims["dim_date"].week_start), "sku_id": set(dims["dim_product"].sku_id),
            "distributor_id": set(dims["dim_distributor"].distributor_id)}

    for t, pk in [("fact_coverage", ["week_start", "distributor_id"]),
                  ("promo_calendar", ["week_start", "sku_id", "distributor_id"]),
                  ("fact_sales", ["week_start", "sku_id", "distributor_id"]),
                  ("fact_inventory", ["week_start", "sku_id", "distributor_id"])]:
        df = pd.read_csv(RAW / f"{t}.csv")
        n0 = len(df)
        df = df.drop_duplicates(subset=pk, keep="first")
        dq.append((t, "duplicates_removed", n0 - len(df)))
        bad = pd.Series(False, index=df.index)
        for k in pk:
            bad |= ~df[k].isin(keys[k])
        dq.append((t, "orphan_keys_rejected", int(bad.sum())))
        df = df[~bad]
        num = [c for c in ("units_sold", "closing_stock", "active_outlets") if c in df.columns]
        neg = (df[num] < 0).any(axis=1) if num else pd.Series(False, index=df.index)
        dq.append((t, "negative_values_rejected", int(neg.sum())))
        df = df[~neg]
        df.to_sql(t, con, if_exists="append", index=False)
        dq.append((t, "rows_loaded", len(df)))

    # completeness: every series should have a row every week after it starts selling
    gaps = con.execute("""
        WITH span AS (SELECT sku_id, distributor_id, MIN(week_start) AS first_wk, COUNT(*) AS n
                      FROM fact_sales GROUP BY 1, 2)
        SELECT COALESCE(SUM((SELECT COUNT(*) FROM dim_date d
                             WHERE d.week_start >= s.first_wk AND d.is_forecast_week = 0) - s.n), 0)
        FROM span s""").fetchone()[0]
    dq.append(("fact_sales", "missing_series_weeks", int(gaps)))
    fk = con.execute("PRAGMA foreign_key_check").fetchall()
    dq.append(("all", "foreign_key_violations", len(fk)))
    con.commit()
    con.close()
    out = pd.DataFrame(dq, columns=["table", "check", "value"])
    out.to_csv(REP / "data_quality.csv", index=False)
    print(out.to_string(index=False))
    print(f"SQL database ready -> {DB_PATH}")


if __name__ == "__main__":
    load()
