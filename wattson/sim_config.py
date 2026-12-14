"""Parameters for the software-only Wattson Virtual Environment simulation."""
from wattson import config
SIM_START_DATE = "2026-09-06"
N_DAYS = 7
SIM_SEED = config.DEFAULT_SEED
STEP_MINUTES = 15
STEPS_PER_DAY = 24 * 60 // STEP_MINUTES
HOURLY_CSV = config.SIM_DATA_DIR / "pc_status_hourly.csv"
STEPS_CSV = config.SIM_DATA_DIR / "pc_status_15min.csv"
METADATA_JSON = config.SIM_DATA_DIR / "simulation_metadata.json"
ENERGY_REPORT_CSV = config.SIM_DATA_DIR / "energy_comparison.csv"
AUDIT_CSV = config.SIM_DATA_DIR / "agent_audit_log.csv"

ACTIVE_POWER_W = 60.0
IDLE_POWER_W = 20.0
SLEEP_POWER_W = 1.0
SHUTDOWN_POWER_W = 0.0
HOST_POWER_W = 10.0

# Explicitly simulated assumptions; never measured hardware values.
BASELINE_IDLE_SHARE = 0.30
WOL_VERIFIED_SHARE = 0.85
PROTECTED_STUDENT_PCS_PER_LAB = 1
WAKE_LEAD_MINUTES = 15
APPROVAL_VALID_MINUTES = 60
STALE_AFTER_MIN = 30

# Simulated supervisor who answers Class C approval requests (assumptions, not data).
SUPERVISOR_APPROVE_PROBABILITY = 0.8
SUPERVISOR_MAX_DELAY_STEPS = 4      # answer after 1-4 steps of 15 min; a reply at 60 min or later has expired

# Wake verification (assumptions, not data): a Wake-on-LAN attempt fails with this probability, is verified,
# and is retried up to MAX_WAKE_ATTEMPTS in total; after that an alert goes to the technician.
WAKE_FAILURE_PROBABILITY = 0.05
MAX_WAKE_ATTEMPTS = 3
