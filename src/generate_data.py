"""
Step 8 (data analysis) + Step 18 (simulated integrations)
-----------------------------------------------------------
Generates SYNTHETIC weekly data for a regional snack manufacturer modelled on the
business described in the study: 20 SKUs in 5 categories, 4 regions, 10 territories,
13 distributors, Jan 2024 - Oct 2026, plus a 4-week planned-promotion calendar.

What makes it realistic:
  * regional taste preferences (e.g. Ratlami Sev strong in MP, Pudina wafers in Gujarat)
  * yearly seasonality, Diwali / Navratri / Holi / Eid uplifts, monsoon namkeen boost
  * planned promotions, growing outlet coverage, a new product launched in Mar 2026
  * an inventory simulation: distributors order with a naive "last 4 weeks" rule, the
    factory does not always fill the order, so sales are LOST when stock runs out
    (sales = min(demand, stock)) - exactly the "hidden demand" problem in the brief.

Outputs CSVs in data/raw/ which build_db.py loads into the SQL database.
No real Balaji Wafers data is used.
"""
import numpy as np
import pandas as pd
from config import ROOT, SEED, HISTORY_START, HISTORY_END, FORECAST_WEEKS, FESTIVALS, NAVRATRI

RAW = ROOT / "data" / "raw"

PRODUCTS = [
    # sku, name, category, family, flavour, pack_g, mrp, base packs/outlet/week, launch
    ("WF-SS-30", "Simply Salted Wafers 30g", "Wafers", "Potato wafers", "Simply Salted", 30, 10, 5.0, None),
    ("WF-SS-90", "Simply Salted Wafers 90g", "Wafers", "Potato wafers", "Simply Salted", 90, 30, 1.6, None),
    ("WF-MS-30", "Masala Wafers 30g", "Wafers", "Potato wafers", "Masala", 30, 10, 5.5, None),
    ("WF-MS-90", "Masala Wafers 90g", "Wafers", "Potato wafers", "Masala", 90, 30, 1.8, None),
    ("WF-CH-30", "Chaat Wafers 30g", "Wafers", "Potato wafers", "Chaat", 30, 10, 3.2, None),
    ("WF-TM-30", "Tomato Wafers 30g", "Wafers", "Potato wafers", "Tomato", 30, 10, 2.8, None),
    ("WF-CO-30", "Cream & Onion Wafers 30g", "Wafers", "Potato wafers", "Cream and onion", 30, 10, 2.2, None),
    ("WF-PD-30", "Pudina Wafers 30g", "Wafers", "Potato wafers", "Pudina (regional)", 30, 10, 1.5, None),
    ("NK-AS-200", "Aloo Sev 200g", "Namkeen", "Aloo Sev", "Classic", 200, 40, 1.4, None),
    ("NK-RS-200", "Ratlami Sev 200g", "Namkeen", "Ratlami Sev", "Spicy", 200, 40, 1.0, None),
    ("NK-MD-150", "Mung Dal 150g", "Namkeen", "Mung Dal", "Salted", 150, 30, 1.2, None),
    ("NK-SB-200", "Sing Bhujiya 200g", "Namkeen", "Sing Bhujiya", "Peanut", 200, 40, 0.9, None),
    ("NK-KM-200", "Khatta Meetha 200g", "Namkeen", "Khatta-meetha mix", "Sweet and sour", 200, 40, 0.8, None),
    ("NK-NM-400", "Navrattan Mix 400g", "Namkeen", "Mixed namkeen", "Mixed", 400, 80, 0.25, None),
    ("WS-MW-25", "Masala Wheels 25g", "Western Snacks", "Extruded", "Masala", 25, 10, 2.4, None),
    ("WS-CP-25", "Chilli Puffs 25g", "Western Snacks", "Extruded", "Chilli", 25, 10, 2.0, "2026-03-02"),
    ("ND-MS-70", "Masala Noodles 70g", "Noodles", "Instant noodles", "Masala", 70, 15, 1.7, None),
    ("ND-MS-280", "Masala Noodles 4-pack", "Noodles", "Instant noodles", "Masala", 280, 56, 0.3, None),
    ("CF-MC-50", "Mango Candy 50g", "Confectionery", "Candy", "Mango", 50, 10, 1.1, None),
    ("CF-TM-100", "Toffee Mix 100g", "Confectionery", "Toffee", "Assorted", 100, 20, 0.6, None),
]

TERRITORIES = [
    # territory_id, territory, city, state, region
    ("T01", "Rajkot", "Rajkot", "Gujarat", "West"),
    ("T02", "Ahmedabad", "Ahmedabad", "Gujarat", "West"),
    ("T03", "Surat", "Surat", "Gujarat", "West"),
    ("T04", "Mumbai", "Mumbai", "Maharashtra", "West"),
    ("T05", "Pune", "Pune", "Maharashtra", "West"),
    ("T06", "Nagpur", "Nagpur", "Maharashtra", "Central"),
    ("T07", "Indore", "Indore", "Madhya Pradesh", "Central"),
    ("T08", "Bhopal", "Bhopal", "Madhya Pradesh", "Central"),
    ("T09", "Jaipur", "Jaipur", "Rajasthan", "North-West"),
    ("T10", "Udaipur", "Udaipur", "Rajasthan", "North-West"),
]

DISTRIBUTORS = [
    # id, name, territory, outlets at start, weekly outlet growth, fill rate mean, stock cover weeks
    ("D01", "Rajkot Central Distributors", "T01", 820, 0.0010, 0.985, 1.6),
    ("D02", "Saurashtra Snack Agency", "T01", 540, 0.0008, 0.975, 1.5),
    ("D03", "Ahmedabad East Traders", "T02", 760, 0.0012, 0.980, 1.6),
    ("D04", "Ahmedabad West Supply", "T02", 610, 0.0006, 0.925, 1.32),
    ("D05", "Surat Retail Link", "T03", 650, 0.0014, 0.975, 1.5),
    ("D06", "Mumbai North Distribution", "T04", 700, 0.0025, 0.920, 1.25),
    ("D07", "Mumbai South Agencies", "T04", 520, 0.0020, 0.970, 1.5),
    ("D08", "Pune Fresh Foods", "T05", 480, 0.0022, 0.975, 1.5),
    ("D09", "Nagpur Orange City Traders", "T06", 360, 0.0018, 0.960, 1.4),
    ("D10", "Indore Malwa Distributors", "T07", 590, 0.0021, 0.980, 1.6),
    ("D11", "Bhopal Lake City Supply", "T08", 380, 0.0004, 0.915, 1.32),
    ("D12", "Jaipur Pink City Agencies", "T09", 300, 0.0045, 0.965, 1.4),
    ("D13", "Udaipur Lakes Distribution", "T10", 180, 0.0050, 0.930, 1.3),
]

STATE_PREF = {   # demand multiplier by state x category (regional taste)
    "Gujarat":        {"Wafers": 1.25, "Namkeen": 1.30, "Western Snacks": 0.90, "Noodles": 0.85, "Confectionery": 1.0},
    "Maharashtra":    {"Wafers": 1.00, "Namkeen": 0.85, "Western Snacks": 1.20, "Noodles": 1.15, "Confectionery": 1.0},
    "Madhya Pradesh": {"Wafers": 0.95, "Namkeen": 1.20, "Western Snacks": 0.90, "Noodles": 1.00, "Confectionery": 1.1},
    "Rajasthan":      {"Wafers": 0.90, "Namkeen": 1.10, "Western Snacks": 0.95, "Noodles": 0.95, "Confectionery": 1.1},
}
SKU_STATE_PREF = {("NK-RS-200", "Madhya Pradesh"): 2.2, ("WF-PD-30", "Gujarat"): 2.0,
                  ("WF-PD-30", "Maharashtra"): 0.5, ("NK-KM-200", "Gujarat"): 1.5,
                  ("WF-CO-30", "Maharashtra"): 1.4}


def week_calendar():
    weeks = pd.date_range(HISTORY_START, pd.Timestamp(HISTORY_END) + pd.Timedelta(weeks=FORECAST_WEEKS), freq="W-MON")
    cal = pd.DataFrame({"week_start": weeks})
    cal["week_end"] = cal.week_start + pd.Timedelta(days=6)
    cal["year"] = cal.week_start.dt.isocalendar().year.astype(int)
    cal["week_of_year"] = cal.week_start.dt.isocalendar().week.astype(int)
    cal["month"] = cal.week_start.dt.month
    for name, dates in FESTIVALS.items():
        ds = pd.to_datetime(dates)
        cal[f"{name}_week"] = cal.apply(lambda r: int(any(r.week_start <= d <= r.week_end for d in ds)), axis=1)
    dw = pd.to_datetime(FESTIVALS["diwali"])
    cal["pre_diwali"] = cal.apply(lambda r: int(any(0 < (d - r.week_end).days <= 14 for d in dw)), axis=1)
    nav = [(pd.Timestamp(a), pd.Timestamp(b)) for a, b in NAVRATRI]
    cal["navratri_week"] = cal.apply(lambda r: int(any(r.week_start <= b and r.week_end >= a for a, b in nav)), axis=1)
    cal["monsoon"] = cal.month.isin([7, 8, 9]).astype(int)
    cal["is_forecast_week"] = (cal.week_start > pd.Timestamp(HISTORY_END)).astype(int)
    return cal


def generate():
    rng = np.random.default_rng(SEED)
    cal = week_calendar()
    prod = pd.DataFrame(PRODUCTS, columns=["sku_id", "product_name", "category", "family", "flavour",
                                           "pack_grams", "mrp", "base_rate", "launch_date"])
    terr = pd.DataFrame(TERRITORIES, columns=["territory_id", "territory", "city", "state", "region"])
    dist = pd.DataFrame(DISTRIBUTORS, columns=["distributor_id", "distributor_name", "territory_id",
                                               "outlets_start", "outlet_growth", "fill_rate_mean", "cover_weeks"])
    dist = dist.merge(terr[["territory_id", "state"]], on="territory_id")
    hist = cal[cal.is_forecast_week == 0].reset_index(drop=True)
    n_hist, n_all = len(hist), len(cal)

    # promo calendar for history AND the next 4 weeks (planned in advance)
    promo_rows = []
    for _, p in prod.iterrows():
        for _, d in dist.iterrows():
            flags = (rng.random(n_all) < 0.07).astype(int)
            for w, f in zip(cal.week_start, flags):
                if f:
                    promo_rows.append((w, p.sku_id, d.distributor_id))
    promo = pd.DataFrame(promo_rows, columns=["week_start", "sku_id", "distributor_id"])
    promo_set = set(zip(promo.week_start, promo.sku_id, promo.distributor_id))

    # outlets per distributor per week
    cov_rows = []
    for _, d in dist.iterrows():
        outlets = d.outlets_start * (1 + d.outlet_growth) ** np.arange(n_all)
        outlets = outlets * (1 + rng.normal(0, 0.01, n_all))
        for w, o in zip(cal.week_start, outlets):
            cov_rows.append((w, d.distributor_id, int(round(o))))
    cov = pd.DataFrame(cov_rows, columns=["week_start", "distributor_id", "active_outlets"])
    cov_map = {(r.week_start, r.distributor_id): r.active_outlets for r in cov.itertuples()}

    doy = hist.week_start.dt.dayofyear.values
    sales_rows, inv_rows = [], []
    for _, p in prod.iterrows():
        cat = p.category
        season = 1 + 0.08 * np.sin(2 * np.pi * (doy - 30) / 365)                   # gentle yearly cycle
        if cat == "Namkeen":
            season *= 1 + 0.12 * hist.monsoon.values
        if cat == "Noodles":
            season *= 1 + 0.15 * hist.monsoon.values - 0.10 * hist.month.isin([4, 5]).values
        if cat == "Confectionery":
            season *= 1 + 0.10 * hist.month.isin([4, 5, 6]).values
        fest_cat = {"Wafers": (0.30, 0.20), "Namkeen": (0.60, 0.35), "Western Snacks": (0.15, 0.10),
                    "Noodles": (0.05, 0.0), "Confectionery": (0.25, 0.15)}[cat]
        launch = pd.Timestamp(p.launch_date) if p.launch_date else None
        for _, d in dist.iterrows():
            pref = STATE_PREF[d.state][cat] * SKU_STATE_PREF.get((p.sku_id, d.state), 1.0)
            fest = (1 + fest_cat[0] * hist.diwali_week.values + fest_cat[1] * hist.pre_diwali.values
                    + (0.40 if d.state == "Gujarat" else 0.08) * hist.navratri_week.values * (cat in ("Wafers", "Namkeen"))
                    + (0.20 if d.state in ("Rajasthan", "Madhya Pradesh") else 0.06) * hist.holi_week.values
                    + (0.15 if d.state == "Maharashtra" else 0.04) * hist.eid_week.values)
            series_noise = rng.lognormal(0, 0.12)
            stock = None
            in_transit = 0.0
            hist_sales = []
            for i, w in enumerate(hist.week_start):
                outlets = cov_map[(w, d.distributor_id)]
                promo_f = (w, p.sku_id, d.distributor_id) in promo_set
                ramp = 1.0
                if launch is not None:
                    wk = (w - launch).days // 7
                    ramp = 0.0 if wk < 0 else min(1.0, 0.25 + 0.1 * wk)
                mean = (p.base_rate * outlets * pref * season[i] * fest[i] * series_noise * ramp
                        * (1.25 if promo_f else 1.0) * rng.lognormal(0, 0.10))
                demand = int(rng.poisson(mean)) if mean > 0 else 0
                if ramp == 0:
                    continue                                   # product not launched yet
                if stock is None:                              # pipeline fill at first selling week
                    stock = mean * d.cover_weeks
                opening = stock
                receipts = in_transit
                available = opening + receipts
                sold = int(min(demand, available))
                stockout = int(demand > available and demand > 0)
                returns = int(rng.binomial(sold, 0.008)) if sold else 0
                closing = available - sold
                hist_sales.append(sold)
                # distributor's naive order rule: cover the last-4-week average (no festival foresight)
                avg4 = np.mean(hist_sales[-4:])
                target = avg4 * d.cover_weeks
                order = max(0.0, target - closing)
                fill = float(np.clip(rng.normal(d.fill_rate_mean, 0.03), 0.6, 1.0))
                in_transit = round(order * fill)
                stock = closing
                gross = sold * p.mrp
                disc = round(gross * 0.10, 2) if promo_f else 0.0
                net = round(gross - disc - returns * p.mrp, 2)
                if True:
                    sales_rows.append((w.date().isoformat(), p.sku_id, d.distributor_id, sold, round(gross, 2), disc,
                                       returns, net, int(promo_f), stockout))
                    inv_rows.append((w.date().isoformat(), p.sku_id, d.distributor_id, int(round(opening)),
                                     int(receipts), sold, returns, int(round(closing)), int(round(order)),
                                     int(in_transit)))

    sales = pd.DataFrame(sales_rows, columns=["week_start", "sku_id", "distributor_id", "units_sold", "gross_sales",
                                              "discount", "return_units", "net_sales", "promotion_flag", "stockout_flag"])
    inv = pd.DataFrame(inv_rows, columns=["week_start", "sku_id", "distributor_id", "opening_stock", "receipts_units",
                                          "units_sold", "return_units", "closing_stock", "order_units", "in_transit_units"])

    # Realistic data-quality issues for the DQ checks to find (Step 12)
    dup = sales.sample(5, random_state=SEED)
    sales = pd.concat([sales, dup], ignore_index=True)                 # 5 duplicate rows from a re-sent file

    RAW.mkdir(parents=True, exist_ok=True)
    cal_out = cal.copy()
    cal_out["week_start"] = cal_out.week_start.dt.date.astype(str)
    cal_out["week_end"] = cal_out.week_end.dt.date.astype(str)
    cal_out.to_csv(RAW / "dim_date.csv", index=False)
    prod.drop(columns=["base_rate"]).to_csv(RAW / "dim_product.csv", index=False)
    terr.to_csv(RAW / "dim_territory.csv", index=False)
    dist[["distributor_id", "distributor_name", "territory_id"]].to_csv(RAW / "dim_distributor.csv", index=False)
    cov["week_start"] = cov.week_start.dt.date.astype(str)
    cov.to_csv(RAW / "fact_coverage.csv", index=False)
    promo["week_start"] = promo.week_start.dt.date.astype(str)
    promo.to_csv(RAW / "promo_calendar.csv", index=False)
    sales.to_csv(RAW / "fact_sales.csv", index=False)
    inv.to_csv(RAW / "fact_inventory.csv", index=False)
    print(f"weeks={n_hist} (+{FORECAST_WEEKS} future) skus={len(prod)} distributors={len(dist)} "
          f"sales_rows={len(sales):,} stockout_rate={sales.stockout_flag.mean():.1%} "
          f"units={sales.units_sold.sum():,}")


if __name__ == "__main__":
    generate()
