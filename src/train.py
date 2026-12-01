"""
Demand forecasting + replenishment pipeline (Steps 13, 17, 23, 32, 38).

Run:  python src/train.py
Reads the SQL database, then:
  1. builds a weekly panel per SKU x distributor (260 series)
  2. creates forecasting rows: at origin week t, predict week t+h (h = 1..4)
  3. backtests 5 baselines + a global gradient-boosting model with 4 rolling origins
  4. picks the champion (lowest WAPE with |bias| <= 5%)
  5. trains the champion on all history and forecasts the next 4 weeks (incl. Diwali)
  6. turns forecasts into reorder points, stock-out probabilities and order quantities
  7. segments distributors (growth x service), writes everything back to SQL + reports
"""
import json
import hashlib
from datetime import datetime, timezone
from math import erf, sqrt

import joblib
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.ensemble import HistGradientBoostingRegressor

import config as C
import db
import audit

ART, REP = C.ROOT / "artifacts", C.ROOT / "reports"
ART.mkdir(exist_ok=True); REP.mkdir(exist_ok=True)
H = list(range(1, C.FORECAST_WEEKS + 1))
CAT_FEATS = ["sku_code", "dist_code", "cat_code", "state_code"]
TARGET_FLAGS = ["diwali_week", "pre_diwali", "navratri_week", "holi_week", "eid_week", "monsoon"]


# ------------------------------------------------------------------ metrics
def wape(a, f):
    return float(np.abs(a - f).sum() / max(a.sum(), 1) * 100)


def bias(a, f):
    return float((f - a).sum() / max(a.sum(), 1) * 100)          # + = over-forecast


def mae(a, f):
    return float(np.abs(a - f).mean())


def norm_cdf(x):
    return 0.5 * (1 + erf(x / sqrt(2)))


# ------------------------------------------------------------------ data
def load_panel(con):
    sales = pd.read_sql_query("SELECT * FROM v_sales", con)
    cal = pd.read_sql_query("SELECT * FROM dim_date ORDER BY week_start", con)
    promo = pd.read_sql_query("SELECT week_start, sku_id, distributor_id, 1 AS promo FROM promo_calendar", con)
    prod = pd.read_sql_query("SELECT * FROM dim_product", con)
    dist = pd.read_sql_query("""SELECT d.distributor_id, t.state, t.region FROM dim_distributor d
                                JOIN dim_territory t USING (territory_id)""", con)
    cal["widx"] = np.arange(len(cal))
    series = sales.groupby(["sku_id", "distributor_id"]).week_start.min().reset_index(name="first_week")
    grid = series.merge(cal[["week_start", "widx"]], how="cross")
    grid = grid[grid.week_start >= grid.first_week].drop(columns="first_week")
    p = grid.merge(sales[["week_start", "sku_id", "distributor_id", "units_sold", "stockout_flag", "active_outlets"]],
                   on=["week_start", "sku_id", "distributor_id"], how="left")
    p = p.merge(cal.drop(columns=["widx"]), on="week_start").merge(promo, on=["week_start", "sku_id", "distributor_id"], how="left")
    p = p.merge(prod[["sku_id", "category", "mrp", "launch_date"]], on="sku_id").merge(dist, on="distributor_id")
    p["promo"] = p.promo.fillna(0).astype(int)
    p = p.sort_values(["sku_id", "distributor_id", "widx"]).reset_index(drop=True)
    for col, cats in [("sku_code", "sku_id"), ("dist_code", "distributor_id"), ("cat_code", "category"), ("state_code", "state")]:
        p[col] = p[cats].astype("category").cat.codes
    first = p.groupby(["sku_id", "distributor_id"]).widx.transform("min")
    p["weeks_selling"] = p.widx - first
    return p, cal


def make_rows(p):
    """One row per (series, origin t, horizon h). Features only use information known at t
    (plus the calendar and the planned promo calendar for week t+h)."""
    g = p.groupby(["sku_id", "distributor_id"], sort=False)
    u = p.units_sold
    f = pd.DataFrame(index=p.index)
    for k in range(4):
        f[f"lag{k}"] = g.units_sold.shift(k)
    for w in (4, 8, 13):
        f[f"rm{w}"] = g.units_sold.transform(lambda s: s.rolling(w, min_periods=1).mean())
    f["ewm"] = g.units_sold.transform(lambda s: s.ewm(alpha=0.3, adjust=False).mean())
    f["so_lag0"] = p.stockout_flag
    f["so_cnt4"] = g.stockout_flag.transform(lambda s: s.rolling(4, min_periods=1).sum())
    f["outlets"] = p.active_outlets
    rows = []
    for h in H:
        r = p[["sku_id", "distributor_id", "widx", "week_start", "category", "region", "state"] + CAT_FEATS].copy()
        r = pd.concat([r, f], axis=1)
        r["h"] = h
        r["target_widx"] = r.widx + h
        tgt = g.shift(-h)[["units_sold", "stockout_flag", "week_start", "promo", "weeks_selling"] + TARGET_FLAGS + ["week_of_year", "month"]]
        tgt.columns = ["y", "y_stockout", "target_week", "t_promo", "t_weeks_selling"] + [f"t_{c}" for c in TARGET_FLAGS] + ["t_woy", "t_month"]
        r = pd.concat([r, tgt], axis=1)
        r["ly"] = g.units_sold.shift(52 - h)                    # same week last year (known at origin)
        r["ly_fest"] = (g.diwali_week.shift(52 - h).fillna(0) + g.navratri_week.shift(52 - h).fillna(0)
                        + g.pre_diwali.shift(52 - h).fillna(0))
        rows.append(r)
    R = pd.concat(rows, ignore_index=True)
    R = R[R.lag0.notna() & R.target_week.notna()].copy()       # origin must have actuals, target must exist
    R["base"] = R.rm8 + 1.0
    for c in ["lag0", "lag1", "lag2", "lag3", "rm4", "rm13", "ewm", "ly"]:
        R[f"{c}_r"] = R[c] / R.base
    R["woy_sin"] = np.sin(2 * np.pi * R.t_woy / 52)
    R["woy_cos"] = np.cos(2 * np.pi * R.t_woy / 52)
    return R


FEATURES = (CAT_FEATS + ["h", "lag0_r", "lag1_r", "lag2_r", "lag3_r", "rm4_r", "rm13_r", "ewm_r", "ly_r", "ly_fest",
            "so_lag0", "so_cnt4", "outlets", "t_promo", "t_weeks_selling", "woy_sin", "woy_cos", "t_month"]
            + [f"t_{c}" for c in TARGET_FLAGS])


def fit_gbm(train):
    tr = train[train.y_stockout == 0]                          # censored weeks understate demand -> skip as targets
    m = HistGradientBoostingRegressor(max_iter=400, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=40,
                                      l2_regularization=1.0, categorical_features=[FEATURES.index(c) for c in CAT_FEATS],
                                      random_state=C.SEED)
    m.fit(tr[FEATURES], tr.y / tr.base, sample_weight=tr.base)
    return m


def predict_gbm(m, R):
    return np.clip(m.predict(R[FEATURES]), 0, None) * R.base.values


def baselines(R):
    return {
        "naive": R.lag0.values,
        "seasonal_naive": R.ly.fillna(R.lag0).values,
        "weighted_avg_3wk": (0.5 * R.lag0 + 0.3 * R.lag1.fillna(R.lag0) + 0.2 * R.lag2.fillna(R.lag0)).values,
        "moving_avg_4wk": R.rm4.values,
        "exp_smoothing": R["ewm"].values,
    }


# ------------------------------------------------------------------ pipeline
def main():
    print("=" * 72, f"\nDemand-forecasting pipeline | {C.MODEL_VERSION}")
    con = db.connect()
    p, cal = load_panel(con)
    last_hist = int(cal[cal.is_forecast_week == 0].widx.max())
    R = make_rows(p)
    hist_rows = R[R.target_widx <= last_hist]
    print(f"[data] series={p.groupby(['sku_id','distributor_id']).ngroups} weeks={last_hist + 1} "
          f"training rows={len(hist_rows):,}")

    # ---- 3. rolling-origin backtest ----------------------------------------
    origins = [last_hist - 4 * k for k in range(C.BACKTEST_FOLDS, 0, -1)]
    preds = []
    for o in origins:
        train = hist_rows[hist_rows.target_widx <= o]          # only targets already observed at the origin
        test = hist_rows[hist_rows.widx == o].copy()
        m = fit_gbm(train)
        test["gradient_boosting"] = predict_gbm(m, test)
        for name, v in baselines(test).items():
            test[name] = v
        test["origin"] = o
        preds.append(test)
        print(f"[backtest] origin={cal.week_start[o]} train_rows={len(train):,} test_rows={len(test):,}")
    BT = pd.concat(preds, ignore_index=True)
    models = ["naive", "seasonal_naive", "weighted_avg_3wk", "moving_avg_4wk", "exp_smoothing", "gradient_boosting"]
    ev = BT[BT.y_stockout == 0]                                # score only on weeks where sales = demand
    rows = []
    for mname in models:
        rows.append({"model": mname, "wape_pct": round(wape(ev.y, ev[mname]), 2),
                     "bias_pct": round(bias(ev.y, ev[mname]), 2), "mae_units": round(mae(ev.y, ev[mname]), 1)})
    met = pd.DataFrame(rows).sort_values("wape_pct")
    met.to_csv(REP / "backtest_model_comparison.csv", index=False)
    print("[backtest] (uncensored target weeks)\n" + met.to_string(index=False))

    ok = met[met.bias_pct.abs() <= C.CHAMPION_MAX_ABS_BIAS]
    champion = ok.iloc[0].model if len(ok) else met.iloc[0].model
    print(f"[select] champion = {champion}")

    def breakdown(col):
        out = []
        for key, g in ev.groupby(col):
            out.append({col: key, "wape_champion": round(wape(g.y, g[champion]), 1),
                        "wape_naive": round(wape(g.y, g.naive), 1), "bias_champion": round(bias(g.y, g[champion]), 1),
                        "actual_units": int(g.y.sum())})
        return pd.DataFrame(out)
    by_h = breakdown("h"); by_cat = breakdown("category"); by_reg = breakdown("region")
    ev = ev.assign(period=np.where((ev.t_diwali_week + ev.t_pre_diwali + ev.t_navratri_week) > 0, "Festival weeks", "Normal weeks"))
    by_period = breakdown("period")
    for name, df in [("horizon", by_h), ("category", by_cat), ("region", by_reg), ("period", by_period)]:
        df.to_csv(REP / f"backtest_by_{name}.csv", index=False)
    print("[backtest] by horizon\n" + by_h.to_string(index=False))
    print("[backtest] by period\n" + by_period.to_string(index=False))

    # ---- festival stress test: forecast LAST year's Diwali week from 1 and 2 weeks before ----
    cal_hist = cal[cal.is_forecast_week == 0]
    dw_weeks = cal_hist[cal_hist.diwali_week == 1].widx.tolist()
    diwali_rows = []
    if len(dw_weeks) >= 2:
        dw = dw_weeks[-1]
        for h in (1, 2):
            o = dw - h
            m = fit_gbm(hist_rows[hist_rows.target_widx <= o])
            te = hist_rows[(hist_rows.widx == o) & (hist_rows.target_widx == dw)].copy()
            te["gradient_boosting"] = predict_gbm(m, te)
            u = te[te.y_stockout == 0]
            diwali_rows.append({"diwali_week": cal.week_start[dw], "forecast_made_on": cal.week_start[o], "horizon": h,
                                "actual_units": int(u.y.sum()), "forecast_units": int(round(u.gradient_boosting.sum())),
                                "naive_units": int(u.naive.sum()) if "naive" in u else int(u.lag0.sum()),
                                "error_pct": round((u.gradient_boosting.sum() - u.y.sum()) / u.y.sum() * 100, 1),
                                "naive_error_pct": round((u.lag0.sum() - u.y.sum()) / u.y.sum() * 100, 1)})
    diwali_df = pd.DataFrame(diwali_rows)
    diwali_df.to_csv(REP / "backtest_diwali.csv", index=False)
    print("[backtest] Diwali stress test (uncensored series)\n" + diwali_df.to_string(index=False))

    # uncertainty: relative error spread per category x horizon
    ev2 = ev[ev[champion] > 0]
    rel = ((ev2.y - ev2[champion]) / ev2[champion]).groupby([ev2.category, ev2.h]).std().rename("sigma_pct").reset_index()
    rel["sigma_pct"] = rel.sigma_pct.clip(lower=C.MIN_SIGMA_PCT)

    # ---- 5. final model + next 4 weeks forecast -----------------------------
    final = fit_gbm(hist_rows)
    fut = R[R.widx == last_hist].copy()
    fut["forecast"] = predict_gbm(final, fut) if champion == "gradient_boosting" else baselines(fut)[champion]
    fut = fut.merge(rel, on=["category", "h"], how="left")
    fut["sigma"] = fut.sigma_pct.fillna(C.MIN_SIGMA_PCT) * fut.forecast
    fut["lower_80"] = (fut.forecast - 1.2816 * fut.sigma).clip(lower=0)
    fut["upper_80"] = fut.forecast + 1.2816 * fut.sigma
    run_id = f"RUN-{cal.week_start[last_hist].replace('-', '')}-001"
    con.execute("DELETE FROM fact_forecast WHERE run_id = ?", (run_id,))
    con.execute("DELETE FROM fact_replenishment WHERE run_id = ?", (run_id,))
    fc = fut[["target_week", "sku_id", "distributor_id", "h", "forecast", "lower_80", "upper_80"]].copy()
    fc.columns = ["week_start", "sku_id", "distributor_id", "horizon", "forecast_units", "lower_80", "upper_80"]
    fc[["forecast_units", "lower_80", "upper_80"]] = fc[["forecast_units", "lower_80", "upper_80"]].round(1)
    fc.insert(0, "run_id", run_id)
    fc["model_version"] = C.MODEL_VERSION
    fc.to_sql("fact_forecast", con, if_exists="append", index=False)
    tot = fc.groupby("week_start").forecast_units.sum().round(0)
    print("[forecast] national units next 4 weeks:\n" + tot.to_string())

    # ---- 6. replenishment ---------------------------------------------------
    inv = pd.read_sql_query("SELECT sku_id, distributor_id, closing_stock, in_transit_units FROM fact_inventory WHERE week_start = ?",
                            con, params=(cal.week_start[last_hist],))
    f1 = fut[fut.h == 1][["sku_id", "distributor_id", "forecast", "sigma"]].rename(columns={"forecast": "f1", "sigma": "s1"})
    f2 = fut[fut.h == 2][["sku_id", "distributor_id", "forecast"]].rename(columns={"forecast": "f2"})
    rp = inv.merge(f1, on=["sku_id", "distributor_id"]).merge(f2, on=["sku_id", "distributor_id"])
    rp["inventory_position"] = rp.closing_stock + rp.in_transit_units
    rp["safety_stock"] = C.SERVICE_LEVEL_Z * rp.s1 * np.sqrt(C.LEAD_TIME_WEEKS)
    rp["reorder_point"] = rp.f1 * C.LEAD_TIME_WEEKS + rp.safety_stock           # = avg daily demand x lead time + SS
    rp["stockout_prob"] = [1 - norm_cdf((ip - f) / max(s, 1e-6)) for ip, f, s in zip(rp.inventory_position, rp.f1, rp.s1)]
    rp["recommended_qty"] = np.maximum(0, np.round(rp.f1 + rp.f2 + rp.safety_stock - rp.inventory_position)).astype(int)
    rp["alert"] = np.select([rp.stockout_prob > C.HIGH_RISK_PROB, rp.inventory_position < rp.reorder_point,
                             rp.inventory_position > C.EXCESS_WEEKS_COVER * rp.f1], ["HIGH_RISK", "REORDER", "EXCESS"], "OK")
    out = pd.DataFrame({"run_id": run_id, "sku_id": rp.sku_id, "distributor_id": rp.distributor_id,
                        "on_hand": rp.closing_stock, "incoming": rp.in_transit_units,
                        "inventory_position": rp.inventory_position, "forecast_next_week": rp.f1.round(1),
                        "safety_stock": rp.safety_stock.round(1), "reorder_point": rp.reorder_point.round(1),
                        "stockout_prob": rp.stockout_prob.round(3), "recommended_qty": rp.recommended_qty,
                        "alert": rp.alert, "status": "PROPOSED"})
    out.to_sql("fact_replenishment", con, if_exists="append", index=False)
    print("[replenishment] alerts:", out.alert.value_counts().to_dict())

    # ---- 7. distributor segmentation ---------------------------------------
    sc = db.run("distributor_scorecard", con)
    g_thr = sc.yoy_growth.median() if C.SEG_GROWTH_THRESHOLD == "median" else float(C.SEG_GROWTH_THRESHOLD)
    hi_g = sc.yoy_growth >= g_thr
    hi_s = sc.fill_rate >= C.SEG_SERVICE_THRESHOLD
    sc["segment"] = np.select([hi_g & hi_s, hi_g & ~hi_s, ~hi_g & hi_s], ["High growth, high service",
                              "High growth, weak service", "Low growth, strong service"], "Low growth, weak service")
    action = {"High growth, high service": "Expand coverage and assortment.",
              "High growth, weak service": "Improve stock planning and delivery capacity.",
              "Low growth, strong service": "Review assortment, pricing and retail activation.",
              "Low growth, weak service": "Investigate root causes and create a recovery plan."}
    sc["action"] = sc.segment.map(action)
    sc.to_csv(REP / "distributor_segments.csv", index=False)
    print("[segments]\n" + sc[["distributor_name", "yoy_growth", "fill_rate", "segment"]].to_string(index=False))

    # ---- charts ---------------------------------------------------------------
    nat_hist = p[p.widx <= last_hist].groupby("week_start").units_sold.sum()
    bt_nat = BT.groupby("target_week")[[champion, "naive"]].sum()
    fig, ax = plt.subplots(1, 2, figsize=(15, 4.5), gridspec_kw={"width_ratios": [1, 2]})
    ax[0].barh(met.model, met.wape_pct, color=["#2b6cb0" if m == champion else "#a0aec0" for m in met.model])
    ax[0].invert_yaxis(); ax[0].set_xlabel("WAPE % (lower is better)"); ax[0].set_title("Backtest: model comparison")
    tail = nat_hist.iloc[-30:]
    ax[1].plot(pd.to_datetime(tail.index), tail.values, "k-", label="actual sales")
    ax[1].plot(pd.to_datetime(bt_nat.index), bt_nat[champion], "o--", color="#2b6cb0", label=f"backtest ({champion})")
    ax[1].plot(pd.to_datetime(bt_nat.index), bt_nat.naive, ":", color="#a0aec0", label="backtest (naive)")
    fw = fc.groupby("week_start")[["forecast_units", "lower_80", "upper_80"]].sum()
    ax[1].plot(pd.to_datetime(fw.index), fw.forecast_units, "s-", color="#c05621", label="forecast next 4 weeks")
    ax[1].fill_between(pd.to_datetime(fw.index), fw.lower_80, fw.upper_80, color="#c05621", alpha=0.15)
    ax[1].set_title("National weekly units: actual, backtest and forecast"); ax[1].legend(fontsize=8)
    plt.tight_layout(); plt.savefig(REP / "forecast_charts.png", dpi=110); plt.close()

    # ---- persist ------------------------------------------------------------------
    joblib.dump({"model": final, "features": FEATURES}, ART / "demand_model.joblib")
    raw_hash = hashlib.sha256((C.ROOT / "data" / "raw" / "fact_sales.csv").read_bytes()).hexdigest()[:16]
    champ_row = met[met.model == champion].iloc[0]
    naive_row = met[met.model == "naive"].iloc[0]
    meta = {"model_version": C.MODEL_VERSION, "trained_at_utc": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id, "origin_week": cal.week_start[last_hist], "data_sha256_16": raw_hash, "seed": C.SEED,
            "champion": champion, "features": FEATURES,
            "backtest": {"folds": C.BACKTEST_FOLDS, "origins": [cal.week_start[o] for o in origins],
                         "champion_wape": float(champ_row.wape_pct), "champion_bias": float(champ_row.bias_pct),
                         "naive_wape": float(naive_row.wape_pct),
                         "improvement_vs_naive_pct": round((1 - champ_row.wape_pct / naive_row.wape_pct) * 100, 1)},
            "diwali_test": diwali_df.to_dict("records"),
            "alerts": out.alert.value_counts().to_dict()}
    (ART / "metadata.json").write_text(json.dumps(meta, indent=2))
    audit.write(con, "FORECAST_RUN_PUBLISHED", run_id, "forecast-engine",
                {"model_version": C.MODEL_VERSION, "champion": champion, "wape": float(champ_row.wape_pct),
                 "series": int(len(out)), "alerts": meta["alerts"]})
    con.close()
    print(f"[done] run {run_id} written to SQL; artifacts -> {ART}\n" + "=" * 72)
    return meta


if __name__ == "__main__":
    main()
