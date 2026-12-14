"""Step 3: check every PC of one lab with the safety policy, including extra sessions.

Step 4: hand the same proposals to the approval center. No API call; all actions are virtual.
PC states are ASSUMED: on and idle, except the demo long tasks below.
"""
import threading
from datetime import datetime, timedelta

from wattson import config
from wattson.approval_center import ApprovalCenter
from wattson.models import PCState
from wattson.policy import Action, PCReport, review_proposal
from wattson.schedule import WEEKDAY_NAMES, LabSchedule
from wattson.virtual_lab import build_virtual_labs


def schedule_with(lab: str, day, extra: list[dict]) -> LabSchedule:
    """The normal timetable plus the extra sessions from the instruction."""
    schedule = LabSchedule.from_csv()
    rows = schedule._weekly.setdefault((str(lab), WEEKDAY_NAMES[day.weekday()]), [])
    for s in extra:
        start, end = (int(s[k][:2]) * 60 + int(s[k][3:]) for k in ("start", "end"))
        rows.append((start, end, 0, "", "", s["type"]))
    rows.sort(key=lambda r: r[0])
    return schedule


RUN_DB = config.DATA_DIR / "run_agent.db"      # separate from the scripted Approvals demo
LONG_TASKS = {2: True, 3: True, 4: False}       # demo assumption: PC number -> may the task be interrupted?


def demo_state(number: int) -> PCState:
    busy = number in LONG_TASKS
    return PCState("on", "idle", task_running=busy, long_task_running=busy)


def check_lab(lab: str, day, at, extra: list[dict]) -> list[dict]:
    now = datetime.combine(day, at)
    schedule = schedule_with(lab, day, extra)
    rows = []
    for pc in build_virtual_labs(config.DEFAULT_SEED)[lab]:
        # Proposal rule: shut down if it can be woken remotely, otherwise sleep.
        action = Action.SHUTDOWN if pc.wol_verified else Action.SLEEP
        report = PCReport(pc=pc, state=demo_state(pc.number), data_quality="ok",
                          last_heartbeat=now - timedelta(minutes=1), task_interruptible=LONG_TASKS.get(pc.number))
        d = review_proposal(report, now, schedule, action)
        rows.append({"PC": pc.pc_id, "proposed": action.value, "class": d.safety_class.value,
                     "verdict": d.decision.value,
                     "wake by": d.next_wake_time.strftime("%a %H:%M") if d.next_wake_time else "",
                     "reason": d.reason})
    return rows


_START_LOCK = threading.Lock()               # two quick clicks must not fill the log twice


def start_run(lab: str, day, at, extra: list[dict], db_path=RUN_DB) -> ApprovalCenter:
    """Clear the previous run, then send one proposal per PC through the approval center."""
    with _START_LOCK:
        center = ApprovalCenter(db_path=db_path, schedule=schedule_with(lab, day, extra))
        with center._db() as db:
            for table in ("meta", "pcs", "requests", "audit"):
                db.execute(f"DELETE FROM {table}")
            db.execute("INSERT INTO meta VALUES ('clock', ?)",
                       (datetime.combine(day, at).isoformat(timespec="minutes"),))
        for pc in build_virtual_labs(config.DEFAULT_SEED)[lab]:
            center.set_pc(pc.pc_id, demo_state(pc.number), task_interruptible=LONG_TASKS.get(pc.number))
            action = Action.SHUTDOWN if pc.wol_verified else Action.SLEEP
            center.propose(pc.pc_id, action, proposer="Run agent (fixed rule)")
        return center
