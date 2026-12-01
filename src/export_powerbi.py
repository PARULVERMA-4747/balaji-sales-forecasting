"""
Exports the SQL star schema + model outputs as Power BI-ready CSV files (powerbi/data/).
Run after train.py:   python src/export_powerbi.py
In Power BI Desktop:  Get data -> Folder (or Text/CSV) -> powerbi/data

Adds helper columns Power BI needs because the calendar is WEEKLY (DAX time-intelligence
functions expect daily dates): week_index, is_last_13, is_prev_year_13, is_history, week_label.
"""
import pandas as pd
import config as C
import db

OUT = C.ROOT / "powerbi" / "data"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    con = db.connect()
    q = lambda sql, p=(): pd.read_sql_query(sql, con, params=p)
    import json
    meta = json.loads((C.ROOT / "artifacts" / "metadata.json").read_text())
    run = meta["run_id"]

    d = q("SELECT * FROM dim_date ORDER BY week_start")
    d["week_index"] = range(1, len(d) + 1)
    last = d[d.is_forecast_week == 0].week_index.max()
    d["is_history"] = 1 - d.is_forecast_week
    d["is_last_13"] = ((d.week_index > last - 13) & (d.week_index <= last)).astype(int)
    d["is_prev_year_13"] = ((d.week_index > last - 65) & (d.week_index <= last - 52)).astype(int)
    d["is_last_52"] = ((d.week_index > last - 52) & (d.week_index <= last)).astype(int)
    d["festival"] = d.apply(lambda r: "Diwali" if r.diwali_week else "Pre-Diwali" if r.pre_diwali else "Navratri"
                            if r.navratri_week else "Holi" if r.holi_week else "Eid" if r.eid_week else "Normal", axis=1)
    d["week_label"] = pd.to_datetime(d.week_start).dt.strftime("%d %b %y")
    d["year_month"] = d.week_start.str[:7]
    d["in_trend_window"] = ((d.is_last_52 == 1) | (d.is_forecast_week == 1)).astype(int)        # last 52 wks + 4 forecast
    d["in_explorer_window"] = ((d.week_index > last - 26) | (d.is_forecast_week == 1)).astype(int)  # last 26 wks + 4 forecast
    tables = {
        "dim_date": d,
        "dim_product": q("SELECT * FROM dim_product"),
        "dim_distributor": q("""SELECT d.distributor_id, d.distributor_name, t.territory, t.city, t.state, t.region
                                FROM dim_distributor d JOIN dim_territory t USING (territory_id)"""),
        "fact_sales": q("""SELECT s.*, c.active_outlets FROM fact_sales s
                           JOIN fact_coverage c USING (week_start, distributor_id)"""),
        "fact_inventory": q("SELECT * FROM fact_inventory"),
        "fact_forecast": q("SELECT week_start, sku_id, distributor_id, horizon, forecast_units, lower_80, upper_80 "
                           "FROM fact_forecast WHERE run_id=?", (run,)),
        "fact_replenishment": q("""SELECT rec_id, sku_id, distributor_id, on_hand, incoming, inventory_position,
                                          forecast_next_week, safety_stock, reorder_point, stockout_prob,
                                          recommended_qty, alert, status FROM fact_replenishment WHERE run_id=?""", (run,)),
        "distributor_segments": pd.read_csv(C.ROOT / "reports" / "distributor_segments.csv"),
        "festival_uplift": db.run("festival_uplift", con),
        "backtest_models": pd.read_csv(C.ROOT / "reports" / "backtest_model_comparison.csv"),
        "backtest_by_horizon": pd.read_csv(C.ROOT / "reports" / "backtest_by_horizon.csv"),
        "backtest_by_period": pd.read_csv(C.ROOT / "reports" / "backtest_by_period.csv"),
        "backtest_diwali": pd.read_csv(C.ROOT / "reports" / "backtest_diwali.csv"),
    }
    con.close()
    for name, df in tables.items():
        df.to_csv(OUT / f"{name}.csv", index=False, encoding="utf-8")
        print(f"{name:22s} {len(df):>7,} rows")
    print(f"Power BI data -> {OUT}")


if __name__ == "__main__":
    main()
