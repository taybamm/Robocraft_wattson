"""
wattson/models.py
Shared vocabulary of the Virtual Lab: allowed values, the state of one PC,
and a small rule-checker for internally contradictory status records.

The future Device Monitor and Safety Policy can import these definitions.
"""
from dataclasses import dataclass

from wattson import sim_config as sc

POWER_STATES = ("on", "sleep", "shutdown", "unknown")
STATUSES = ("in_use", "idle", "locked", "updating", "sleep", "shutdown", "unknown")
DATA_QUALITY = ("ok", "stale", "unknown", "conflicting")   # label of the simulator, for tests only
ENERGY_SOURCE_SIMULATED = "simulated"

FLAG_COLUMNS = ["user_logged_in", "task_running", "long_task_running",
                "windows_update_running", "locked_or_protected"]


@dataclass(frozen=True)
class PCState:
    """The TRUE condition of one PC during one 15-minute step."""
    power_state: str
    status: str
    user_logged_in: bool = False
    task_running: bool = False
    long_task_running: bool = False
    windows_update_running: bool = False
    locked_or_protected: bool = False


# ---- constructors for the situations the simulator needs -------------------------
def shutdown_state() -> PCState:
    return PCState("shutdown", "shutdown")


def sleep_state() -> PCState:                    # not used by the baseline; for later Wattson actions
    return PCState("sleep", "sleep")


def idle_state(task: bool = False, long_task: bool = False) -> PCState:
    return PCState("on", "idle", task_running=task, long_task_running=long_task)


def in_use_state() -> PCState:
    return PCState("on", "in_use", user_logged_in=True)


def locked_state(user: bool = True, long_task: bool = False) -> PCState:
    return PCState("on", "locked", user_logged_in=user, task_running=long_task,
                   long_task_running=long_task, locked_or_protected=True)


def updating_state() -> PCState:
    return PCState("on", "updating", windows_update_running=True)


def protected_state() -> PCState:
    return PCState("on", "locked", locked_or_protected=True)


# ---- energy ------------------------------------------------------------------------------
def power_watts(state: PCState) -> float:
    """Nominal power of a PC in this state (before the per-PC factor)."""
    if state.power_state == "shutdown":
        return sc.SHUTDOWN_POWER_W
    if state.power_state == "sleep":
        return sc.SLEEP_POWER_W
    if state.status in ("in_use", "updating") or state.task_running:
        return sc.ACTIVE_POWER_W
    return sc.IDLE_POWER_W                       # idle or locked, nothing running


# ---- consistency rules -----------------------------------------------------------------------
def consistency_problems(rec) -> list[str]:
    """
    Return the contradictions inside ONE reported status record (dict or pandas row).
    An empty list means the record is internally consistent.
    """
    power, status = rec["power_state"], rec["status"]
    problems = []

    if (power == "unknown") != (status == "unknown"):
        problems.append("power_state and status disagree about 'unknown'")
    if power == "unknown":
        return problems                          # nothing else can be checked

    user, task = bool(rec["user_logged_in"]), bool(rec["task_running"])
    long_task, update = bool(rec["long_task_running"]), bool(rec["windows_update_running"])
    locked = bool(rec["locked_or_protected"])

    if status in ("shutdown", "sleep") and status != power:
        problems.append(f"status {status} but power_state {power}")
    if power in ("shutdown", "sleep") and status not in ("shutdown", "sleep"):
        problems.append(f"power_state {power} but status {status}")
    if power == "shutdown" and (user or task or long_task or update):
        problems.append("shutdown PC reports a user, task or update")
    if power == "sleep" and (task or long_task or update):
        problems.append("sleeping PC reports a task or update")
    if long_task and not task:
        problems.append("long task running but no task running")
    if status == "in_use" and not user:
        problems.append("in_use without a logged-in user")
    if status == "idle" and user:
        problems.append("idle with a logged-in user")
    if status == "locked" and not locked:
        problems.append("locked status but locked_or_protected is false")
    if (status == "updating") != update and power == "on":
        problems.append("windows_update_running does not match status")
    if status == "updating" and user:
        problems.append("updating with a logged-in user")
    return problems
