"""
Central, version-controlled configuration (Steps 7, 10, 13, 38).
Every planning number the business governs lives here; changing one = a reviewed
code change with a new MODEL_VERSION.

ILLUSTRATIVE ONLY: all products, territories and numbers are synthetic and are NOT
actual Balaji Wafers data. The project is a case study based on the public business
model described in the Workoopolis company study.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "sales.db"

MODEL_VERSION = "snack-demand-gbm-v1.0.0"
SEED = 7

# ---- calendar ---------------------------------------------------------------
HISTORY_START = "2024-01-01"      # Monday
HISTORY_END = "2026-10-26"        # last week with actual sales (week starting Monday)
FORECAST_WEEKS = 4                # planning horizon: next 4 weeks

# Festival dates (used to flag weeks). Navratri is a range.
FESTIVALS = {
    "diwali":   ["2024-11-01", "2025-10-21", "2026-11-08"],
    "holi":     ["2024-03-25", "2025-03-14", "2026-03-04"],
    "eid":      ["2024-04-10", "2025-03-31", "2026-03-20"],
}
NAVRATRI = [("2024-10-03", "2024-10-11"), ("2025-09-22", "2025-10-01"), ("2026-10-11", "2026-10-19")]

# ---- backtesting (Step 23) ------------------------------------------------------
BACKTEST_FOLDS = 4                # rolling origins, each forecasting 4 weeks ahead
CHAMPION_MAX_ABS_BIAS = 5.0       # % ; champion must not be systematically high/low

# ---- replenishment policy (Steps 7, 13) ---------------------------------------
LEAD_TIME_WEEKS = 1               # factory -> distributor
SERVICE_LEVEL_Z = 1.645           # 95% cycle service level
MIN_SIGMA_PCT = 0.15              # uncertainty floor as % of forecast
EXCESS_WEEKS_COVER = 4            # stock above 4 weeks of forecast = excess
HIGH_RISK_PROB = 0.50             # stock-out probability above this = high risk

# ---- distributor segmentation (brief section 8.6) --------------------------------
SEG_GROWTH_THRESHOLD = "median"   # YoY growth split at the median distributor (relative performance)
SEG_SERVICE_THRESHOLD = 0.95      # fill rate

# ---- forecast acceptance thresholds (Step 1 success measures) ------------------
TARGET_WAPE = 25.0                # % ; portfolio WAPE of champion must be below this
