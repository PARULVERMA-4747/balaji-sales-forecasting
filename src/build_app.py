"""
Builds app/dashboard.html: pulls KPIs from SQL + model outputs and embeds them as JSON
into app/template.html. Run after every `python src/train.py`.
"""
import json
import pandas as pd
import config as C
import db

con = db.connect()
meta = json.loads((C.ROOT / "artifacts" / "metadata.json").read_text())
run = meta["run_id"]
rep = C.ROOT / "reports"


def q(sql, params=()):
    return pd.read_sql_query(sql, con, params=params)


def rec(df):
    return json.loads(df.to_json(orient="records"))


nat = db.run("national_weekly", con)
fc_nat = q("""SELECT week_start, ROUND(SUM(forecast_units)) f, ROUND(SUM(lower_80)) lo, ROUND(SUM(upper_80)) hi
              FROM fact_forecast WHERE run_id=? GROUP BY week_start ORDER BY week_start""", (run,))
reg_week = q("""SELECT week_start, region, SUM(units_sold) units FROM v_sales GROUP BY 1,2 ORDER BY 1""")
reg_fc = q("""SELECT f.week_start, t.region, ROUND(SUM(f.forecast_units)) units FROM fact_forecast f
              JOIN dim_distributor d USING (distributor_id) JOIN dim_territory t ON t.territory_id=d.territory_id
              WHERE run_id=? GROUP BY 1,2""", (run,))
cat_week = q("""SELECT week_start, category, SUM(units_sold) units FROM v_sales GROUP BY 1,2 ORDER BY 1""")

# per-series explorer: last 26 weeks + 4 forecast weeks
hist = q("""SELECT sku_id, distributor_id, week_start, units_sold u, stockout_flag s, promotion_flag p FROM fact_sales
            WHERE week_start > (SELECT date(MAX(week_start), '-182 days') FROM fact_sales)
            ORDER BY sku_id, distributor_id, week_start""")
fcs = q("SELECT sku_id, distributor_id, week_start, forecast_units f, lower_80 lo, upper_80 hi FROM fact_forecast WHERE run_id=?", (run,))
series = {}
for (s, d), g in hist.groupby(["sku_id", "distributor_id"]):
    series[f"{s}|{d}"] = {"h": g[["week_start", "u", "s", "p"]].values.tolist()}
for (s, d), g in fcs.groupby(["sku_id", "distributor_id"]):
    series[f"{s}|{d}"]["f"] = g.sort_values("week_start")[["week_start", "f", "lo", "hi"]].values.tolist()

promo_next = q("""SELECT pc.sku_id, pc.distributor_id, pc.week_start FROM promo_calendar pc
                  JOIN dim_date d USING (week_start) WHERE d.is_forecast_week = 1""")
bt = pd.read_csv(rep / "backtest_model_comparison.csv")
data = {
    "meta": {k: meta[k] for k in ("model_version", "run_id", "origin_week", "champion", "backtest", "diwali_test", "alerts")},
    "calendar": rec(q("SELECT week_start, diwali_week, pre_diwali, navratri_week, holi_week, eid_week, is_forecast_week FROM dim_date")),
    "products": rec(q("SELECT sku_id, product_name, category, mrp FROM dim_product ORDER BY category, sku_id")),
    "distributors": rec(q("""SELECT d.distributor_id, d.distributor_name, t.territory, t.state, t.region FROM dim_distributor d
                             JOIN dim_territory t USING (territory_id) ORDER BY d.distributor_id""")),
    "national": rec(nat[["week_start", "units", "net_sales", "stockout_rate_pct"]]),
    "national_fc": rec(fc_nat),
    "region_week": rec(reg_week), "region_fc": rec(reg_fc), "category_week": rec(cat_week),
    "region_perf": rec(db.run("region_performance", con)),
    "category_mix": rec(db.run("category_mix", con)),
    "top_skus": rec(db.run("top_skus_by_region", con)),
    "segments": rec(pd.read_csv(rep / "distributor_segments.csv")),
    "festival": rec(db.run("festival_uplift", con)),
    "primary_secondary": rec(db.run("primary_vs_secondary", con)),
    "replenishment": rec(q("""SELECT r.rec_id, r.sku_id, p.product_name, p.category, r.distributor_id, d.distributor_name,
                                     t.region, r.on_hand, r.incoming, r.inventory_position, r.forecast_next_week,
                                     r.safety_stock, r.reorder_point, r.stockout_prob, r.recommended_qty, r.alert
                              FROM fact_replenishment r JOIN dim_product p USING (sku_id)
                              JOIN dim_distributor d USING (distributor_id) JOIN dim_territory t ON t.territory_id=d.territory_id
                              WHERE r.run_id=? ORDER BY r.stockout_prob DESC""", (run,))),
    "backtest": rec(bt),
    "bt_period": rec(pd.read_csv(rep / "backtest_by_period.csv")),
    "bt_horizon": rec(pd.read_csv(rep / "backtest_by_horizon.csv")),
    "bt_category": rec(pd.read_csv(rep / "backtest_by_category.csv")),
    "series": series,
    "promo_next": rec(promo_next),
}
con.close()
tpl = (C.ROOT / "app" / "template.html").read_text(encoding="utf-8")
out = tpl.replace("__DATA__", json.dumps(data, separators=(",", ":")))
(C.ROOT / "app" / "dashboard.html").write_text(out, encoding="utf-8")
print(f"Built app/dashboard.html ({len(out) / 1024:.0f} KB)")
