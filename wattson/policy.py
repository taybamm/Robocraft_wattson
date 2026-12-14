"""
wattson/policy.py
Deterministic Safety Policy (Classes A-D) - step 3 of the approved Wattson workflow.

This is plain Python rules. It is NOT an LLM. The LLM (later) may only PROPOSE an action;
this module decides what is allowed, and its answer is final.

How it fits together
--------------------
    PCReport (one PC: VirtualPC + PCState + data quality + heartbeat)
        + current time + LabSchedule + proposed action (+ approval, if any)
            -> review_proposal() -> PolicyDecision

    proposed_action  : what was asked for (by the LLM later, or derived by recommend_action)
    approved_action  : what the policy lets through (None = nothing)
    executed action  : NOT decided here. The executor (later step) runs only an approved_action
                       after revalidate_before_execution() has confirmed it is still safe.

Rules (proposal page 2)
-----------------------
    A  idle (on, no user, no task) ..................... SLEEP, wake before next session. No approval.
    B  idle + Wake-on-LAN verified ..................... SHUTDOWN with a remote wake scheduled. No approval.
    C  idle without verified WoL, or busy with long task  SHUTDOWN request. Human approval, valid 1 hour.
       Non-interruptible tasks stay blocked EVEN AFTER approval.
    D  in use, locked/protected, updating, lecture/exam  NOTHING.
    Unknown, stale or conflicting status ................ NOTHING, and the PC is flagged for the report.

Order of checks (the first one that fails ends the review):
    1. data reliability   2. Class D conditions   3. action-specific rules   4. approval (Class C only)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from enum import Enum

from wattson import sim_config as sc
from wattson.models import POWER_STATES, STATUSES, DATA_QUALITY, PCState, consistency_problems
from wattson.schedule import LabSchedule
from wattson.virtual_lab import VirtualPC


# ============================================================ vocabulary ====
class Action(str, Enum):
    """The five per-PC actions of the proposal's JSON plan."""
    SLEEP = "SLEEP"
    SHUTDOWN = "SHUTDOWN"
    WAKE = "WAKE_BEFORE_SCHEDULED_USE"
    KEEP_ACTIVE = "KEEP_ACTIVE"
    LEAVE_UNCHANGED = "LEAVE_UNCHANGED"


POWER_ACTIONS = frozenset({Action.SLEEP, Action.SHUTDOWN, Action.WAKE})   # these change a PC's power state


class SafetyClass(str, Enum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class Verdict(str, Enum):
    ALLOW = "ALLOW"                        # approved_action may go to the executor (after revalidation)
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"  # Class C: waiting for the supervisor; nothing is approved yet
    NO_ACTION = "NO_ACTION"                # blocked, denied, expired, or unsafe: the PC stays unchanged


class Reason(str, Enum):
    """Machine-readable reason, so the audit log and the tests do not depend on wording."""
    UNKNOWN_STATUS = "UNKNOWN_STATUS"
    STALE_STATUS = "STALE_STATUS"
    CONFLICTING_STATUS = "CONFLICTING_STATUS"
    PROTECTED_PC = "PROTECTED_PC"
    ADMIN_PC_PROTECTED = "ADMIN_PC_PROTECTED"
    LOCKED_OR_PROTECTED = "LOCKED_OR_PROTECTED"
    IN_USE = "IN_USE"
    UPDATING = "UPDATING"
    IN_LECTURE = "IN_LECTURE"
    TASK_RUNNING = "TASK_RUNNING"
    NON_INTERRUPTIBLE_TASK = "NON_INTERRUPTIBLE_TASK"
    NOT_POWERED_ON = "NOT_POWERED_ON"
    ALREADY_ON = "ALREADY_ON"
    WOL_NOT_VERIFIED = "WOL_NOT_VERIFIED"
    NO_SAFE_WAKE_TIME = "NO_SAFE_WAKE_TIME"
    NO_UPCOMING_SESSION = "NO_UPCOMING_SESSION"
    CLASS_A_ALLOWED = "CLASS_A_ALLOWED"
    CLASS_B_ALLOWED = "CLASS_B_ALLOWED"
    WAKE_ALLOWED = "WAKE_ALLOWED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    APPROVAL_GRANTED = "APPROVAL_GRANTED"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
    APPROVAL_MISMATCH = "APPROVAL_MISMATCH"
    NO_POWER_CHANGE = "NO_POWER_CHANGE"
    DEVICE_MISMATCH = "DEVICE_MISMATCH"
    CLOCK_ERROR = "CLOCK_ERROR"
    NOTHING_TO_EXECUTE = "NOTHING_TO_EXECUTE"


# ============================================================== settings ====
@dataclass(frozen=True)
class PolicySettings:
    wake_lead_minutes: int = 15                       # assumption: wake a PC 15 min before a class
    approval_valid_for: timedelta = timedelta(hours=1)   # from proposal: Class C approval expires after 1 hour
    max_heartbeat_age_min: int = sc.STALE_AFTER_MIN      # older heartbeat = stale (same limit as the simulator)


DEFAULT_SETTINGS = PolicySettings()


# ============================================================ input / output ====
@dataclass(frozen=True)
class PCReport:
    """Everything the policy needs to know about ONE PC right now."""
    pc: VirtualPC                         # fixed properties: pc_id, lab_id, is_protected, wol_verified ...
    state: PCState                        # reported condition (power_state, status, user/task/update flags)
    data_quality: str                     # "ok" | "stale" | "unknown" | "conflicting" (from the monitor)
    last_heartbeat: datetime | None       # when the PC last reported
    task_interruptible: bool | None = None   # None/False = a running task must not be interrupted (fail-safe)


@dataclass(frozen=True)
class ApprovalInfo:
    """The supervisor's answer to one approval request (Class C)."""
    device_id: str                        # the PC the request is about (pc_id)
    action: Action                        # the action the request is about
    requested_at: datetime
    response: str | None = None           # None = no reply yet, "approved" or "rejected"
    responded_at: datetime | None = None


@dataclass(frozen=True)
class PolicyDecision:
    device_id: str
    safety_class: SafetyClass
    proposed_action: Action               # what was asked for
    approved_action: Action | None        # what the policy lets through (None = nothing)
    requires_human_approval: bool
    decision: Verdict
    reason: str                           # clear sentence for people
    reason_code: Reason                   # same thing for programs
    next_wake_time: datetime | None       # when the PC must be woken (SLEEP/SHUTDOWN), if applicable
    flag_for_morning_report: bool         # unknown / stale / conflicting status
    approval_status: str                  # not_required | missing | pending | approved | rejected | expired | invalid
    evaluated_at: datetime

    def as_dict(self) -> dict:
        """Plain dict for the audit log / CSV / JSON."""
        out = {}
        for key, value in asdict(self).items():
            out[key] = value.value if isinstance(value, Enum) else (
                value.isoformat() if isinstance(value, datetime) else value)
        return out


def can_execute(decision: PolicyDecision) -> bool:
    """True only for an ALLOWed POWER action. (KEEP_ACTIVE / LEAVE_UNCHANGED have nothing to execute.)"""
    return decision.decision == Verdict.ALLOW and decision.approved_action in POWER_ACTIONS


# ============================================================== helpers ====
def _fmt(when: datetime | None) -> str:
    return "n/a" if when is None else when.strftime("%Y-%m-%d %H:%M")


def _flag(value) -> bool:
    """Record values may be None / pandas NA (unknown status): treat them as False."""
    try:
        return bool(value)
    except TypeError:
        return False


def report_from_record(pc: VirtualPC, record, task_interruptible: bool | None = None) -> PCReport:
    """Build a PCReport from one simulator record (dict or pandas row)."""
    heartbeat = record["last_heartbeat"]
    if hasattr(heartbeat, "to_pydatetime"):
        heartbeat = heartbeat.to_pydatetime()
    state = PCState(
        power_state=record["power_state"], status=record["status"],
        user_logged_in=_flag(record["user_logged_in"]), task_running=_flag(record["task_running"]),
        long_task_running=_flag(record["long_task_running"]),
        windows_update_running=_flag(record["windows_update_running"]),
        locked_or_protected=_flag(record["locked_or_protected"]),
    )
    return PCReport(pc=pc, state=state, data_quality=record["data_quality"],
                    last_heartbeat=heartbeat, task_interruptible=task_interruptible)


def _decision(report: PCReport, now: datetime, safety_class: SafetyClass, proposed: Action,
              verdict: Verdict, approved: Action | None, code: Reason, reason: str, *,
              requires_approval: bool = False, wake: datetime | None = None,
              flag: bool = False, approval_status: str = "not_required") -> PolicyDecision:
    return PolicyDecision(
        device_id=report.pc.pc_id, safety_class=safety_class, proposed_action=proposed,
        approved_action=approved, requires_human_approval=requires_approval, decision=verdict,
        reason=reason, reason_code=code, next_wake_time=wake, flag_for_morning_report=flag,
        approval_status=approval_status, evaluated_at=now)


# ====================================================== check 1: reliability ====
def _reliability_problems(report: PCReport, now: datetime, settings: PolicySettings):
    """Unknown, stale or conflicting data -> list of (Reason, text). Empty list = data can be trusted.
    The monitor's data_quality label is respected, but the policy also checks the raw fields itself."""
    problems = []
    state = report.state

    if report.data_quality not in DATA_QUALITY:
        problems.append((Reason.UNKNOWN_STATUS, f"unrecognised data quality '{report.data_quality}'"))
    elif report.data_quality != "ok":
        code = {"unknown": Reason.UNKNOWN_STATUS, "stale": Reason.STALE_STATUS,
                "conflicting": Reason.CONFLICTING_STATUS}[report.data_quality]
        problems.append((code, f"the monitor labelled the status '{report.data_quality}'"))

    if state.power_state not in POWER_STATES or state.status not in STATUSES \
            or state.power_state == "unknown" or state.status == "unknown":
        problems.append((Reason.UNKNOWN_STATUS, "power state or status is unknown"))
    else:
        contradictions = consistency_problems(asdict(state))
        if contradictions:
            problems.append((Reason.CONFLICTING_STATUS, "conflicting data (" + "; ".join(contradictions) + ")"))

    if report.last_heartbeat is None:
        problems.append((Reason.STALE_STATUS, "no heartbeat has been received"))
    else:
        age = (now - report.last_heartbeat).total_seconds() / 60
        if age < 0:
            problems.append((Reason.CONFLICTING_STATUS, "the heartbeat is dated in the future"))
        elif age > settings.max_heartbeat_age_min:
            problems.append((Reason.STALE_STATUS,
                             f"last heartbeat {int(age)} min ago (limit {settings.max_heartbeat_age_min} min)"))
    return problems


_PRIORITY = [Reason.UNKNOWN_STATUS, Reason.CONFLICTING_STATUS, Reason.STALE_STATUS]


# ====================================================== check 2: Class D ====
def _class_d_reasons(report: PCReport, now: datetime, schedule: LabSchedule):
    """Conditions that forbid every power action. Returns a list of (Reason, text)."""
    pc, state = report.pc, report.state
    found = []
    if getattr(pc, "is_admin_pc", False) or getattr(pc, "role", "Student") == "Admin":
        found.append((Reason.ADMIN_PC_PROTECTED, "Admin PCs are protected from automated power actions in the Virtual Environment"))
    if pc.is_protected:
        found.append((Reason.PROTECTED_PC, "this PC is a protected PC"))
    if state.locked_or_protected or state.status == "locked":
        found.append((Reason.LOCKED_OR_PROTECTED, "the PC is locked or protected"))
    if state.status == "in_use" or state.user_logged_in:
        found.append((Reason.IN_USE, "a user is using the PC"))
    if state.status == "updating" or state.windows_update_running:
        found.append((Reason.UPDATING, "Windows updates are running"))
    if schedule.session_active(pc.lab_id, now):
        found.append((Reason.IN_LECTURE, f"lab {pc.lab_id} has a lecture or exam right now"))
    return found


# ================================================ check 3 helpers: wake plan ====
def _wake_plan(report: PCReport, now: datetime, schedule: LabSchedule, settings: PolicySettings):
    """('ok' | 'too_soon' | 'no_session', wake_time, next_session_start)."""
    next_start = schedule.next_session_start(report.pc.lab_id, now)
    if next_start is None:
        return "no_session", None, None
    wake_time = next_start - timedelta(minutes=settings.wake_lead_minutes)
    if wake_time <= now:
        return "too_soon", wake_time, next_start
    return "ok", wake_time, next_start


def _classify(report: PCReport, action: Action) -> SafetyClass:
    """Class of a proposal that already passed checks 1 and 2 (so no user, no update, no lecture)."""
    state = report.state
    if state.power_state == "sleep":
        return SafetyClass.A
    if state.power_state == "shutdown":
        return SafetyClass.B
    # powered on and not Class D
    if not state.task_running:                                   # idle
        if action == Action.SLEEP:
            return SafetyClass.A
        return SafetyClass.B if report.pc.wol_verified else SafetyClass.C
    return SafetyClass.C if state.long_task_running else SafetyClass.D     # busy


# ======================================================== check 4: approval ====
def _check_approval(approval: ApprovalInfo | None, report: PCReport, action: Action,
                    now: datetime, settings: PolicySettings):
    """Returns (approval_status, Reason, text, granted)."""
    if approval is None:
        return "missing", Reason.APPROVAL_REQUIRED, "no approval request has been answered yet", False
    if approval.device_id != report.pc.pc_id or approval.action != action:
        return "invalid", Reason.APPROVAL_MISMATCH, \
            f"the approval is for {approval.device_id}/{approval.action.value}, not {report.pc.pc_id}/{action.value}", False
    if approval.requested_at > now:
        return "invalid", Reason.APPROVAL_MISMATCH, "the approval request is dated in the future", False

    expires_at = approval.requested_at + settings.approval_valid_for
    if approval.response == "rejected":
        return "rejected", Reason.APPROVAL_REJECTED, "the supervisor rejected the request", False
    if approval.response is None:
        if now >= expires_at:
            return "expired", Reason.APPROVAL_EXPIRED, \
                f"no reply before the request expired at {_fmt(expires_at)}", False
        return "pending", Reason.APPROVAL_PENDING, \
            f"waiting for the supervisor (request expires at {_fmt(expires_at)})", False
    if approval.response != "approved":
        return "invalid", Reason.APPROVAL_MISMATCH, f"unknown approval response '{approval.response}'", False

    answered = approval.responded_at
    if answered is None or answered < approval.requested_at or answered > now:
        return "invalid", Reason.APPROVAL_MISMATCH, "the approval has no valid response time", False
    if answered >= expires_at or now >= expires_at:
        return "expired", Reason.APPROVAL_EXPIRED, \
            f"the approval is no longer valid (the request expired at {_fmt(expires_at)})", False
    return "approved", Reason.APPROVAL_GRANTED, \
        f"the supervisor approved at {_fmt(answered)}; valid until {_fmt(expires_at)}", True


def _class_c_shutdown(report, now, schedule, approval, settings, why: str) -> PolicyDecision:
    """Class C shutdown: needs a valid human approval. Approval only satisfies the human step;
    reliability, Class D and task checks have already been passed by the caller."""
    status, code, text, granted = _check_approval(approval, report, Action.SHUTDOWN, now, settings)
    if granted:
        return _decision(report, now, SafetyClass.C, Action.SHUTDOWN, Verdict.ALLOW, Action.SHUTDOWN,
                         Reason.APPROVAL_GRANTED, f"Class C ({why}): shutdown allowed because {text}. "
                         "No remote wake is scheduled for this PC.",
                         requires_approval=True, approval_status=status)
    if status in ("missing", "pending"):
        next_start = schedule.next_session_start(report.pc.lab_id, now)
        context = f" Next session in lab {report.pc.lab_id}: {_fmt(next_start)}."
        return _decision(report, now, SafetyClass.C, Action.SHUTDOWN, Verdict.REQUIRE_APPROVAL, None,
                         code, f"Class C ({why}): a shutdown needs supervisor approval; {text}.{context}",
                         requires_approval=True, approval_status=status)
    return _decision(report, now, SafetyClass.C, Action.SHUTDOWN, Verdict.NO_ACTION, None, code,
                     f"Class C ({why}): no action because {text}.",
                     requires_approval=True, approval_status=status)


# =========================================================== main review ====
def _review(report: PCReport, now: datetime, schedule: LabSchedule, action: Action,
            approval: ApprovalInfo | None, settings: PolicySettings) -> PolicyDecision:
    state, pc = report.state, report.pc

    # ---- 1. data reliability: unknown / stale / conflicting -> NO ACTION, flag the PC
    problems = _reliability_problems(report, now, settings)
    if problems:
        code = next(c for c in _PRIORITY if any(p[0] == c for p in problems))
        text = "; ".join(t for _, t in problems)
        return _decision(report, now, SafetyClass.D, action, Verdict.NO_ACTION, None, code,
                         f"Status is unreliable ({text}). No action; PC flagged for the morning report.",
                         flag=True)

    is_power_action = action in POWER_ACTIONS

    # ---- 2. Class D: nothing may be done to a PC in use, locked/protected, updating, or in a lecture
    d_reasons = _class_d_reasons(report, now, schedule)
    if d_reasons:
        text = "; ".join(t for _, t in d_reasons)
        if is_power_action:
            return _decision(report, now, SafetyClass.D, action, Verdict.NO_ACTION, None, d_reasons[0][0],
                             f"Class D: no power action allowed ({text}).")
        return _decision(report, now, SafetyClass.D, action, Verdict.ALLOW, action, Reason.NO_POWER_CHANGE,
                         f"{action.value} changes nothing. The PC is Class D ({text}).")

    # ---- no-op proposals: nothing can go wrong
    if not is_power_action:
        return _decision(report, now, _classify(report, Action.SHUTDOWN), action, Verdict.ALLOW, action,
                         Reason.NO_POWER_CHANGE, f"{action.value} changes no power state; nothing to execute.")

    # ---- 3. action-specific rules
    if action == Action.WAKE:
        return _review_wake(report, now, schedule, settings)

    # SLEEP and SHUTDOWN both need a powered-on PC
    if state.power_state != "on":
        return _decision(report, now, _classify(report, action), action, Verdict.NO_ACTION, None,
                         Reason.NOT_POWERED_ON, f"The PC is already {state.power_state}; {action.value} does nothing.")

    if action == Action.SLEEP:
        return _review_sleep(report, now, schedule, settings)
    return _review_shutdown(report, now, schedule, approval, settings)


def _review_sleep(report, now, schedule, settings) -> PolicyDecision:
    state = report.state
    if state.task_running:
        kind = "long" if state.long_task_running else "short"
        return _decision(report, now, _classify(report, Action.SLEEP), Action.SLEEP, Verdict.NO_ACTION, None,
                         Reason.TASK_RUNNING,
                         f"A {kind} task is running; sleeping would interrupt it. Only an idle PC may sleep (Class A).")
    plan, wake_time, next_start = _wake_plan(report, now, schedule, settings)
    if plan == "too_soon":
        return _decision(report, now, SafetyClass.A, Action.SLEEP, Verdict.NO_ACTION, None, Reason.NO_SAFE_WAKE_TIME,
                         f"Class A: the next session starts at {_fmt(next_start)}, so the wake-up time "
                         f"({_fmt(wake_time)}) has already passed. Not safe to sleep now.")
    when = (f"wake scheduled for {_fmt(wake_time)} (session at {_fmt(next_start)})" if plan == "ok"
            else "no upcoming session, so no wake-up is needed")
    return _decision(report, now, SafetyClass.A, Action.SLEEP, Verdict.ALLOW, Action.SLEEP, Reason.CLASS_A_ALLOWED,
                     f"Class A: idle PC (powered on, no user, no task); sleep allowed without approval; {when}.",
                     wake=wake_time)


def _review_shutdown(report, now, schedule, approval, settings) -> PolicyDecision:
    state, pc = report.state, report.pc

    if state.task_running:
        if not state.long_task_running:
            return _decision(report, now, SafetyClass.D, Action.SHUTDOWN, Verdict.NO_ACTION, None,
                             Reason.TASK_RUNNING,
                             "A short task is running. The PC is not idle and is not covered by Class A, B or C; "
                             "no action (it will be re-checked at the next status check).")
        if report.task_interruptible is not True:
            return _decision(report, now, SafetyClass.C, Action.SHUTDOWN, Verdict.NO_ACTION, None,
                             Reason.NON_INTERRUPTIBLE_TASK,
                             "Class C: a long-running task is active and it is not known to be safe to interrupt. "
                             "It is never interrupted, and no approval can change that, so no request is created.")
        return _class_c_shutdown(report, now, schedule, approval, settings, "busy with an interruptible long task")

    # idle PC
    if not pc.wol_verified:
        return _class_c_shutdown(report, now, schedule, approval, settings, "idle, Wake-on-LAN not verified")

    plan, wake_time, next_start = _wake_plan(report, now, schedule, settings)
    if plan == "too_soon":
        return _decision(report, now, SafetyClass.B, Action.SHUTDOWN, Verdict.NO_ACTION, None, Reason.NO_SAFE_WAKE_TIME,
                         f"Class B: the next session starts at {_fmt(next_start)}; no safe wake-up schedule "
                         f"is possible (wake time {_fmt(wake_time)} has passed). No shutdown.")
    when = (f"remote wake scheduled for {_fmt(wake_time)} (session at {_fmt(next_start)})" if plan == "ok"
            else "no upcoming session, so no wake-up is needed")
    return _decision(report, now, SafetyClass.B, Action.SHUTDOWN, Verdict.ALLOW, Action.SHUTDOWN,
                     Reason.CLASS_B_ALLOWED,
                     f"Class B: idle PC with verified Wake-on-LAN; shutdown allowed without approval; {when}.",
                     wake=wake_time)


def _review_wake(report, now, schedule, settings) -> PolicyDecision:
    state, pc = report.state, report.pc
    if state.power_state == "on":
        return _decision(report, now, SafetyClass.A, Action.WAKE, Verdict.NO_ACTION, None, Reason.ALREADY_ON,
                         "The PC is already powered on; nothing to wake.")
    safety_class = _classify(report, Action.WAKE)
    if state.power_state == "shutdown" and not pc.wol_verified:
        return _decision(report, now, safety_class, Action.WAKE, Verdict.NO_ACTION, None, Reason.WOL_NOT_VERIFIED,
                         "The PC is shut down and Wake-on-LAN is not verified, so it cannot be woken remotely.")
    next_start = schedule.next_session_start(pc.lab_id, now)
    if next_start is None:
        return _decision(report, now, safety_class, Action.WAKE, Verdict.NO_ACTION, None, Reason.NO_UPCOMING_SESSION,
                         "There is no upcoming session, so there is no reason to wake this PC.")
    return _decision(report, now, safety_class, Action.WAKE, Verdict.ALLOW, Action.WAKE, Reason.WAKE_ALLOWED,
                     f"Class {safety_class.value}: wake the {state.power_state} PC before the session at {_fmt(next_start)}.")


# ============================================================ public API ====
def recommend_action(report: PCReport, now: datetime, schedule: LabSchedule,
                     settings: PolicySettings = DEFAULT_SETTINGS) -> Action:
    """The power action the policy itself would suggest (used when no proposal is given).
    Shutdown (Class B) saves most, then sleep (Class A); a PC that needs waking is woken inside its
    wake-up lead time; everything else is left unchanged. The suggestion still goes through the full review."""
    if _reliability_problems(report, now, settings):
        return Action.LEAVE_UNCHANGED
    if report.state.power_state == "on":
        for action in (Action.SHUTDOWN, Action.SLEEP):
            if _review(report, now, schedule, action, None, settings).decision == Verdict.ALLOW:
                return action
    elif report.state.power_state in ("sleep", "shutdown"):
        next_start = schedule.next_session_start(report.pc.lab_id, now)
        if next_start is not None and timedelta(0) < next_start - now <= timedelta(minutes=settings.wake_lead_minutes):
            if _review(report, now, schedule, Action.WAKE, None, settings).decision == Verdict.ALLOW:
                return Action.WAKE
    return Action.LEAVE_UNCHANGED


def review_proposal(report: PCReport, now: datetime, schedule: LabSchedule,
                    proposed_action: Action | None = None, approval: ApprovalInfo | None = None,
                    settings: PolicySettings = DEFAULT_SETTINGS) -> PolicyDecision:
    """Policy review of ONE proposal (workflow step 3).
    proposed_action None -> the policy derives its own recommendation first (recommend_action)."""
    if proposed_action is None:
        proposed_action = recommend_action(report, now, schedule, settings)
    return _review(report, now, schedule, proposed_action, approval, settings)


def revalidate_before_execution(decision: PolicyDecision, latest_report: PCReport, now: datetime,
                                schedule: LabSchedule, approval: ApprovalInfo | None = None,
                                settings: PolicySettings = DEFAULT_SETTINGS) -> PolicyDecision:
    """Recheck EVERYTHING immediately before executing (workflow step 5).
    Pass the PC's latest status, the current time, the current timetable and the approval record again.
    Execute only if the returned decision is ALLOW with the same approved_action (see can_execute)."""
    pc_id = latest_report.pc.pc_id
    if decision.device_id != pc_id:
        return _decision(latest_report, now, SafetyClass.D, decision.proposed_action, Verdict.NO_ACTION, None,
                         Reason.DEVICE_MISMATCH,
                         f"Revalidation failed: the decision is for {decision.device_id}, the status is for {pc_id}.")
    if decision.decision != Verdict.ALLOW or decision.approved_action not in POWER_ACTIONS:
        return _decision(latest_report, now, decision.safety_class, decision.proposed_action, Verdict.NO_ACTION, None,
                         Reason.NOTHING_TO_EXECUTE, "Revalidation: the earlier decision approved no power action.")
    if now < decision.evaluated_at:
        return _decision(latest_report, now, SafetyClass.D, decision.proposed_action, Verdict.NO_ACTION, None,
                         Reason.CLOCK_ERROR, "Revalidation failed: the current time is earlier than the original decision.")

    fresh = _review(latest_report, now, schedule, decision.proposed_action, approval, settings)
    if fresh.decision == Verdict.ALLOW and fresh.approved_action == decision.approved_action:
        return replace(fresh, reason=f"Revalidated just before execution: {fresh.reason}")
    return replace(fresh, decision=Verdict.NO_ACTION, approved_action=None, next_wake_time=None,
                   reason=f"Revalidation failed, execution cancelled: {fresh.reason}")
