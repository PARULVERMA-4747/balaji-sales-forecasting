# Power BI Report Guide — Snack Demand Planning Desk
Step-by-step, beginner-friendly (Hinglish). Total time: about 1.5–2 hours.
Data is synthetic and illustrative, not actual Balaji Wafers data.

---------------------------------------------------------------------
## 0. Tayyari (ek baar)
1. Microsoft Store kholein → "Power BI Desktop" search karein → **Get / Install** (free).
2. Pehle project chala lein (README ke steps). Isse `powerbi/data/` folder mein 13 CSV files ban jaati hain.
   Agar code dobara chalaya to bas `python src/export_powerbi.py` chalayein, phir Power BI mein **Refresh** dabayein.
3. Power BI Desktop kholein → **Blank report**.
4. **Theme lagayein:** View tab → Themes ke neeche chhota arrow → **Browse for themes** → `powerbi/theme.json` chunein.
5. Indian number format: File → Options and settings → Options → (Current file) Regional settings → Locale: **English (India)**. Isse 50,73,779 jaisa format aayega.

---------------------------------------------------------------------
## 1. Data load karein (Power Query)
Har file ke liye: Home → **Get data** → **Text/CSV** → `powerbi/data/<file>.csv` → **Load**.
Yeh 13 files load karein:

| File | Kya hai |
|---|---|
| dim_date | Har hafte ki row (152 weeks, inme last 4 forecast weeks), festival flags, helper columns |
| dim_product | 20 SKUs: category, flavour, pack size, MRP |
| dim_distributor | 13 distributors: territory, state, region |
| fact_sales | 37,011 rows: weekly secondary sales, promo, stock-out, outlets |
| fact_inventory | Weekly stock: opening, receipts (primary), sold, closing, orders |
| fact_forecast | Model ka next 4 weeks forecast (260 series × 4) + 80% range |
| fact_replenishment | Har series ka reorder recommendation aur alert |
| distributor_segments | Growth × service segments aur action |
| festival_uplift | Festival week vs normal weeks uplift (SQL se) |
| backtest_models / _by_horizon / _by_period / _diwali | Model accuracy results |

**Data types check (zaroori):** Load ke baad left mein **Table view** (grid icon) kholein:
- `dim_date[week_start]`, `fact_sales[week_start]`, `fact_inventory[week_start]`, `fact_forecast[week_start]` → type **Date** hona chahiye (column chunein → Column tools → Data type → Date).
- `stockout_prob`, `yoy_growth`, `fill_rate` → Decimal number, format **Percentage**.

---------------------------------------------------------------------
## 2. Relationships (Model view)
Left mein **Model view** (3 dabbe wala icon). Pehle Power BI ke apne aap bane relationships check karein. Galat ho to delete karke yeh banayein (column ko doosre column par drag karein). Sab **Many-to-one (*:1)**, single direction:

| From (many) | To (one) |
|---|---|
| fact_sales[week_start] | dim_date[week_start] |
| fact_inventory[week_start] | dim_date[week_start] |
| fact_forecast[week_start] | dim_date[week_start] |
| fact_sales[sku_id], fact_inventory[sku_id], fact_forecast[sku_id], fact_replenishment[sku_id] | dim_product[sku_id] |
| fact_sales[distributor_id], fact_inventory[distributor_id], fact_forecast[distributor_id], fact_replenishment[distributor_id] | dim_distributor[distributor_id] |
| distributor_segments[distributor_id] | dim_distributor[distributor_id] (One-to-one) |

Yeh **star schema** hai: beech mein facts, charon taraf dimensions. Bilkul SQL `schema.sql` jaisa.

**dim_date ko sort karein:** `week_label` column chunein → Column tools → **Sort by column** → `week_index`.

---------------------------------------------------------------------
## 3. Measures banayein
1. Home → **Enter data** → table ka naam `_Measures` → Load.
2. `_Measures` chunein → Modeling → **New measure** → `powerbi/measures.dax` se ek measure copy-paste karein → Enter.
3. Har measure ke neeche likha "Expected" value card par check karein. Match hua matlab measure sahi hai.
4. Format: % wale measures → Measure tools → Format → Percentage. Rupee → Currency → ₹ English (India).

---------------------------------------------------------------------
## 4. Report pages (5 pages)
Har page ke upar ek **Text box** mein title likhein, aur neeche chhote font mein:
"Synthetic, illustrative data · not Balaji Wafers data".

### Page 1 — Overview
| Visual | Fields |
|---|---|
| 6 × **Card** (upar ek line mein) | Units L13W · YoY Growth % · Net Sales L13W · Next Week Forecast · Champion WAPE % · Orders to Review |
| **Line chart** "National weekly sales and next 4 weeks" | X-axis: dim_date[week_start] · Y-axis: Total Units, Forecast Units · Filter pane (is visual par): dim_date[in_trend_window] = 1 · X-axis type: Continuous |
| ↳ 80% range (optional) | Line chart select → Analytics pane (magnifier icon) → **Error bars** → Forecast Units → Upper bound: Forecast High 80, Lower bound: Forecast Low 80 |
| **Line chart** "Sales by region" | X: dim_date[week_start] · Y: Total Units · Legend: dim_distributor[region] · Filter: in_trend_window = 1 |
| **Matrix** "Region scorecard" | Rows: dim_distributor[region] · Values: Units L13W, YoY Growth %, Net Sales L13W |
| **Clustered bar chart** "Category mix" | Y: dim_product[category] · X: Units L13W · Tooltips: YoY Growth % |
| **Line chart** "Primary vs secondary" | X: dim_date[year_month] · Y: Primary Units, Secondary Units · Filter: dim_date[is_history] = 1 |
| **Slicers** | dim_distributor[region], dim_product[category] (Format → Slicer settings → Style: Dropdown) |

### Page 2 — Forecast explorer
| Visual | Fields |
|---|---|
| **Slicer** SKU | dim_product[product_name] · Slicer settings → Selection → **Single select** ON |
| **Slicer** Distributor | dim_distributor[distributor_name] · Single select ON |
| **Line chart** | X: dim_date[week_start] · Y: Total Units, Forecast Units · Filter: in_explorer_window = 1 · Error bars as Page 1 |
| **Table** "Stock-out weeks" | dim_date[week_start], fact_sales[units_sold], fact_sales[stockout_flag], fact_sales[promotion_flag] · Filter: stockout_flag = 1, in_explorer_window = 1 |
| **Cards** | Forecast Units (next 4 weeks) · Recommended Qty |

Tip: SKU "Simply Salted Wafers 30g" + distributor "Mumbai North Distribution" chunein. Yahi sabse HIGH RISK series hai.

### Page 3 — Replenishment
| Visual | Fields |
|---|---|
| **Cards** | High Risk Orders · Orders to Review · Recommended Qty |
| **Table** "Orders to place for week of 2 Nov" | dim_product[product_name], dim_distributor[distributor_name], dim_distributor[region], fact_replenishment[alert], inventory_position, forecast_next_week, reorder_point, stockout_prob, recommended_qty · Sort: stockout_prob descending |
| ↳ Conditional formatting | `alert` column → Cell elements → Background colour ON → Format style: **Field value** → Alert Colour. `stockout_prob` → **Data bars** ON |
| **Slicers** | fact_replenishment[alert], dim_distributor[region], dim_product[category] |
| **What-if** | Modeling → New parameter → **Numeric range** → name `Outlet Growth`, Min 0, Max 0.2, Increment 0.01, Default 0.05 → OK. Phir dobara `Productivity Growth` (Default 0.03). Phir `What-if Forecast` measure banayein aur ek Card mein lagayein. Slider chalane par number badlega. |

### Page 4 — Distributors
| Visual | Fields |
|---|---|
| **Scatter chart** | X: distributor_segments[yoy_growth] (Don't summarize / Average) · Y: distributor_segments[fill_rate] · Values: distributor_segments[distributor_name] · Legend: distributor_segments[segment] |
| ↳ Quadrant lines | Analytics pane → **Median line** on X axis · **Constant line** on Y axis = 0.95 |
| ↳ Labels | Format → Category label ON |
| **Table** "Scorecard" | distributor_name, region, cur_units, yoy_growth, fill_rate, stockout_rate, inventory_days, segment, action |

### Page 5 — Accuracy & festivals
| Visual | Fields |
|---|---|
| **Clustered bar chart** "Which method wins?" | Y: backtest_models[model] · X: wape_pct · Sort ascending |
| **Table** | backtest_by_period (period, wape_champion, wape_naive, bias_champion) |
| **Table** | backtest_by_horizon (h, wape_champion, wape_naive, bias_champion) |
| **Table / Cards** "Diwali stress test" | backtest_diwali: forecast_made_on, actual_units, forecast_units, error_pct, naive_error_pct |
| **Matrix** "Festival uplift" | Rows: festival_uplift[state] · Columns: festival_uplift[category] · Values: uplift_pct (Average) · Conditional formatting → Background colour → Gradient |
| **Slicer** | festival_uplift[period] (Single select, default Diwali) |

---------------------------------------------------------------------
## 5. Save, share, refresh
- **Save:** File → Save as → `Snack_Demand_Planning.pbix`.
- **PDF:** File → Export → **Export to PDF**. Resume ya email mein bhejne ke liye best.
- **Refresh:** Python se naya forecast banane ke baad `python src/export_powerbi.py` chalayein, phir Power BI mein Home → **Refresh**.
- **Online publish (Power BI Service):** iske liye **work ya school (college) email** chahiye. Gmail se sign-in nahi hota. College email ho to Home → **Publish** → My workspace.
- Iske bina bhi project ka **live web dashboard** (Render par) kisi ko bhi link se dikha sakti hain.

---------------------------------------------------------------------
## 6. Interview mein kya bolein
"Python mein data pipeline aur gradient-boosting forecast banaya, results SQLite star schema mein likhe, SQL se KPIs nikale, aur Power BI mein star-schema model + DAX measures se 5-page planning report banayi. Report replenishment alerts, distributor segments aur forecast accuracy dikhati hai."
