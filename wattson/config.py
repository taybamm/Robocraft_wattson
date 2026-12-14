"""Central configuration for the Wattson Virtual Environment."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
SIM_DATA_DIR = DATA_DIR / "sim"
PROCESSED_TIMETABLE_DIR = DATA_DIR / "processed"
TIMETABLE_CSV = PROCESSED_TIMETABLE_DIR / "weekly_timetable.csv"

# Physical inventory represented ONLY as virtual devices.
LABS = {
    "7419": {"student_pcs": 26, "admin_pcs": 1},
    "7420": {"student_pcs": 26, "admin_pcs": 1},
    "7422": {"student_pcs": 28, "admin_pcs": 1},
    "7424": {"student_pcs": 26, "admin_pcs": 1},
    "7426": {"student_pcs": 28, "admin_pcs": 1},
    "7428": {"student_pcs": 26, "admin_pcs": 1},
}
LAB_IDS = list(LABS)
STUDENT_PCS_TOTAL = sum(v["student_pcs"] for v in LABS.values())
ADMIN_PCS_TOTAL = sum(v["admin_pcs"] for v in LABS.values())
TOTAL_PCS = STUDENT_PCS_TOTAL + ADMIN_PCS_TOTAL

OPEN_HOUR = 8
CLOSE_HOUR = 16
OPEN_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]
ALL_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]

# Scheduled class hours per lab per week that the SYNTHETIC timetable must reproduce.
# Observed totals from the Phase 1 proposal, Section 03 (timetable viewed 22/11/2026): 51.5 of 240 h.
# Only these totals are used; no record of the university timetable is copied.
SCHEDULED_HOURS_PER_WEEK = {"7419": 8, "7420": 4, "7422": 10, "7424": 10, "7426": 10.5, "7428": 9}
DEFAULT_SEED = 2026
