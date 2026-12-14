"""tests/test_policy.py - deterministic Safety Policy (Classes A-D). Run: python -m pytest -v"""
from dataclasses import FrozenInstanceError
from datetime import date, datetime, timedelta

import pytest
import pandas as pd

from wattson import config
from wattson.models import (PCState, idle_state, in_use_state, locked_state, shutdown_state,
                            sleep_state, updating_state)
from wattson.policy import (Action, ApprovalInfo, PCReport, PolicySettings, Reason, SafetyClass, Verdict,
                            can_execute, recommend_action, report_from_record, review_proposal,
                            revalidate_before_execution)
from wattson.schedule import LabSchedule
from wattson.simulator import run_simulation
from wattson.timetable import generate_weekly_timetable
from wattson.virtual_lab import VirtualPC, build_virtual_labs

SCHEDULE = LabSchedule(generate_weekly_timetable())      # same content as data/sim/weekly_timetable.csv


# ===================================================================== helpers ====
def at(day: date, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day) + timedelta(minutes=minute)


def make_pc(lab="7419", number=5, wol=True, protected=False) -> VirtualPC:
    return VirtualPC(pc_id=f"{lab}-PC{number:02d}", lab_id=lab, number=number, is_instructor_pc=False,
                     is_protected=protected, wol_verified=wol, power_factor=1.0)


def make_report(pc, state, now, quality="ok", heartbeat_age=1, interruptible=None) -> PCReport:
    beat = None if heartbeat_age is None else now - timedelta(minutes=heartbeat_age)
    return PCReport(pc=pc, state=state, data_quality=quality, last_heartbeat=beat, task_interruptible=interruptible)


def make_approval(pc, requested_at, response=None, responded_at=None, action=Action.SHUTDOWN):
    return ApprovalInfo(device_id=pc.pc_id, action=action, requested_at=requested_at,
                        response=response, responded_at=responded_at)


def _find_quiet_time():
    """A lab and a time with no class now, and the next class later the same day (>= 90 min away)."""
    for lab in config.LAB_IDS:
        for d in range(6, 11):
            for minute in range(8 * 60, 16 * 60, 15):
                now = at(date(2026, 9, d), minute)
                nxt = SCHEDULE.next_session_start(lab, now)
                if (not SCHEDULE.session_active(lab, now) and nxt and nxt.date() == now.date()
                        and timedelta(minutes=90) <= nxt - now <= timedelta(hours=8)):
                    return lab, now, nxt
    raise RuntimeError("no quiet time found")


def _find_in_class_time():
    for lab in config.LAB_IDS:
        for d in range(6, 11):
            sessions = SCHEDULE.sessions_on(lab, date(2026, 9, d))
            if sessions:
                start, end = sessions[0]
                return lab, at(date(2026, 9, d), start + 15)
    raise RuntimeError("no class found")


def _find_class_starting_soon(minutes_before=10):
    """A time `minutes_before` minutes before a class starts, with no class running at that time."""
    for lab in config.LAB_IDS:
        for d in range(6, 11):
            for start, _ in SCHEDULE.sessions_on(lab, date(2026, 9, d)):
                now = at(date(2026, 9, d), start - minutes_before)
                if not SCHEDULE.session_active(lab, now):
                    return lab, now, at(date(2026, 9, d), start)
    raise RuntimeError("no class found")


LAB, NOW, NEXT_CLASS = _find_quiet_time()                # quiet moment for most tests
CLASS_LAB, IN_CLASS = _find_in_class_time()
SOON_LAB, SOON_NOW, SOON_CLASS = _find_class_starting_soon(10)
WAKE_LEAD = timedelta(minutes=PolicySettings().wake_lead_minutes)


def review(pc, state, action, now=NOW, approval=None, **kw):
    return review_proposal(make_report(pc, state, now, **kw), now, SCHEDULE, action, approval)


# ===================================================================== Class A ====
def test_class_a_idle_pc_may_sleep_without_approval():
    d = review(make_pc(LAB, wol=False), idle_state(), Action.SLEEP)
    assert d.safety_class == SafetyClass.A and d.decision == Verdict.ALLOW
    assert d.proposed_action == d.approved_action == Action.SLEEP
    assert d.requires_human_approval is False and d.approval_status == "not_required"
    assert d.reason_code == Reason.CLASS_A_ALLOWED and "Class A" in d.reason
    assert d.device_id == f"{LAB}-PC05" and can_execute(d)


def test_class_a_sleep_schedules_a_wake_before_the_next_class():
    d = review(make_pc(LAB), idle_state(), Action.SLEEP)
    assert d.next_wake_time == NEXT_CLASS - WAKE_LEAD
    assert NOW < d.next_wake_time < NEXT_CLASS


def test_class_a_sleep_with_no_upcoming_session_needs_no_wake():
    class NoSessions(LabSchedule):
        def session_active(self, lab_id, when): return False
        def next_session_start(self, lab_id, when): return None
    d = review_proposal(make_report(make_pc(LAB), idle_state(), NOW), NOW, NoSessions(generate_weekly_timetable()),
                        Action.SLEEP)
    assert d.decision == Verdict.ALLOW and d.next_wake_time is None


def test_class_a_sleep_refused_when_the_wake_time_has_already_passed():
    d = review_proposal(make_report(make_pc(SOON_LAB), idle_state(), SOON_NOW), SOON_NOW, SCHEDULE, Action.SLEEP)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.NO_SAFE_WAKE_TIME
    assert d.approved_action is None and d.proposed_action == Action.SLEEP


# ===================================================================== Class B ====
def test_class_b_shutdown_with_verified_wol_needs_no_approval_and_schedules_wake():
    d = review(make_pc(LAB, wol=True), idle_state(), Action.SHUTDOWN)
    assert d.safety_class == SafetyClass.B and d.decision == Verdict.ALLOW
    assert d.approved_action == Action.SHUTDOWN and d.requires_human_approval is False
    assert d.reason_code == Reason.CLASS_B_ALLOWED
    assert d.next_wake_time == NEXT_CLASS - WAKE_LEAD and can_execute(d)


def test_class_b_end_of_day_shutdown_wakes_before_the_next_opening_day():
    thursday_4pm = datetime(2026, 9, 10, 16, 0)
    d = review_proposal(make_report(make_pc(LAB), idle_state(), thursday_4pm), thursday_4pm, SCHEDULE, Action.SHUTDOWN)
    assert d.decision == Verdict.ALLOW and d.safety_class == SafetyClass.B
    next_class = SCHEDULE.next_session_start(LAB, thursday_4pm)       # first class after the weekend
    assert next_class.strftime("%A") in config.OPEN_DAYS and next_class.date() >= date(2026, 9, 13)
    assert d.next_wake_time == next_class - WAKE_LEAD
    assert thursday_4pm < d.next_wake_time < next_class


def test_class_b_without_a_safe_wake_schedule_is_refused_and_not_sent_for_approval():
    d = review_proposal(make_report(make_pc(SOON_LAB, wol=True), idle_state(), SOON_NOW), SOON_NOW, SCHEDULE,
                        Action.SHUTDOWN)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.NO_SAFE_WAKE_TIME
    assert d.requires_human_approval is False


# ===================================================================== Class C ====
def test_class_c_idle_pc_without_verified_wol_needs_approval():
    d = review(make_pc(LAB, wol=False), idle_state(), Action.SHUTDOWN)
    assert d.safety_class == SafetyClass.C and d.decision == Verdict.REQUIRE_APPROVAL
    assert d.requires_human_approval is True and d.approved_action is None
    assert d.proposed_action == Action.SHUTDOWN                       # proposed stays separate from approved
    assert d.reason_code == Reason.APPROVAL_REQUIRED and d.approval_status == "missing"
    assert not can_execute(d)


def test_class_c_pending_request_keeps_waiting():
    pc = make_pc(LAB, wol=False)
    d = review(pc, idle_state(), Action.SHUTDOWN, approval=make_approval(pc, NOW - timedelta(minutes=10)))
    assert d.decision == Verdict.REQUIRE_APPROVAL and d.reason_code == Reason.APPROVAL_PENDING


def test_class_c_valid_approval_allows_the_shutdown():
    pc = make_pc(LAB, wol=False)
    ap = make_approval(pc, NOW - timedelta(minutes=20), "approved", NOW - timedelta(minutes=5))
    d = review(pc, idle_state(), Action.SHUTDOWN, approval=ap)
    assert d.decision == Verdict.ALLOW and d.approved_action == Action.SHUTDOWN
    assert d.requires_human_approval is True and d.approval_status == "approved"
    assert d.next_wake_time is None                                   # no verified WoL -> no remote wake
    assert can_execute(d)


def test_class_c_denied_approval_means_no_action():
    pc = make_pc(LAB, wol=False)
    ap = make_approval(pc, NOW - timedelta(minutes=20), "rejected", NOW - timedelta(minutes=5))
    d = review(pc, idle_state(), Action.SHUTDOWN, approval=ap)
    assert d.decision == Verdict.NO_ACTION and d.approved_action is None
    assert d.reason_code == Reason.APPROVAL_REJECTED and not can_execute(d)


def test_class_c_expired_approval_means_no_action():
    pc = make_pc(LAB, wol=False)
    unanswered = make_approval(pc, NOW - timedelta(minutes=61))
    d = review(pc, idle_state(), Action.SHUTDOWN, approval=unanswered)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.APPROVAL_EXPIRED
    assert d.approval_status == "expired" and d.approved_action is None


@pytest.mark.parametrize("minutes_since_request, expected", [
    (59, Verdict.ALLOW), (60, Verdict.NO_ACTION), (61, Verdict.NO_ACTION)])
def test_class_c_approval_expires_exactly_after_one_hour(minutes_since_request, expected):
    pc = make_pc(LAB, wol=False)
    requested = NOW - timedelta(minutes=minutes_since_request)
    ap = make_approval(pc, requested, "approved", requested + timedelta(minutes=1))
    assert review(pc, idle_state(), Action.SHUTDOWN, approval=ap).decision == expected


def test_class_c_approval_given_after_the_request_expired_is_ignored():
    pc = make_pc(LAB, wol=False)
    requested = NOW - timedelta(minutes=90)
    ap = make_approval(pc, requested, "approved", NOW - timedelta(minutes=5))      # answered at 85 min
    d = review(pc, idle_state(), Action.SHUTDOWN, approval=ap)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.APPROVAL_EXPIRED


def test_approval_for_another_pc_or_another_action_is_refused():
    pc, other = make_pc(LAB, number=5, wol=False), make_pc(LAB, number=6, wol=False)
    wrong_pc = make_approval(other, NOW - timedelta(minutes=5), "approved", NOW - timedelta(minutes=4))
    wrong_action = make_approval(pc, NOW - timedelta(minutes=5), "approved", NOW - timedelta(minutes=4),
                                 action=Action.SLEEP)
    for ap in (wrong_pc, wrong_action):
        d = review(pc, idle_state(), Action.SHUTDOWN, approval=ap)
        assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.APPROVAL_MISMATCH


def test_class_c_interruptible_long_task_goes_through_approval():
    pc = make_pc(LAB, wol=True)
    busy = idle_state(task=True, long_task=True)
    asked = review(pc, busy, Action.SHUTDOWN, interruptible=True)
    assert asked.safety_class == SafetyClass.C and asked.decision == Verdict.REQUIRE_APPROVAL
    ap = make_approval(pc, NOW - timedelta(minutes=5), "approved", NOW - timedelta(minutes=4))
    assert review(pc, busy, Action.SHUTDOWN, approval=ap, interruptible=True).decision == Verdict.ALLOW


# ============================================ non-interruptible tasks are never stopped ====
@pytest.mark.parametrize("interruptible", [None, False])
@pytest.mark.parametrize("response", [None, "approved", "rejected"])
def test_non_interruptible_task_is_never_interrupted_even_with_approval(interruptible, response):
    pc = make_pc(LAB, wol=True)
    ap = None if response is None else make_approval(
        pc, NOW - timedelta(minutes=5), response, None if response is None else NOW - timedelta(minutes=4))
    d = review(pc, idle_state(task=True, long_task=True), Action.SHUTDOWN, approval=ap, interruptible=interruptible)
    assert d.decision == Verdict.NO_ACTION and d.approved_action is None
    assert d.reason_code == Reason.NON_INTERRUPTIBLE_TASK and d.safety_class == SafetyClass.C
    assert d.requires_human_approval is False and not can_execute(d)


def test_a_pc_with_a_long_task_in_a_locked_session_is_class_d():
    d = review(make_pc(LAB), locked_state(user=True, long_task=True), Action.SHUTDOWN)
    assert d.safety_class == SafetyClass.D and d.decision == Verdict.NO_ACTION


def test_sleep_is_refused_for_busy_pcs():
    for state in (idle_state(task=True, long_task=True), idle_state(task=True)):
        d = review(make_pc(LAB), state, Action.SLEEP)
        assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.TASK_RUNNING


def test_short_task_blocks_shutdown_and_is_rechecked_later():
    d = review(make_pc(LAB), idle_state(task=True), Action.SHUTDOWN)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.TASK_RUNNING


# ===================================================================== Class D ====
@pytest.mark.parametrize("action", [Action.SLEEP, Action.SHUTDOWN, Action.WAKE])
def test_class_d_in_use_pc_gets_no_power_action(action):
    d = review(make_pc(LAB), in_use_state(), action)
    assert d.safety_class == SafetyClass.D and d.decision == Verdict.NO_ACTION
    assert d.reason_code == Reason.IN_USE and d.approved_action is None


def test_class_d_locked_session_gets_no_power_action():
    d = review(make_pc(LAB), locked_state(user=True), Action.SHUTDOWN)
    assert d.safety_class == SafetyClass.D and d.reason_code == Reason.LOCKED_OR_PROTECTED


def test_class_d_protected_pc_is_never_touched():
    pc = make_pc(LAB, protected=True)
    for action in (Action.SLEEP, Action.SHUTDOWN, Action.WAKE):
        d = review(pc, idle_state(), action)
        assert d.safety_class == SafetyClass.D and d.decision == Verdict.NO_ACTION
        assert d.reason_code == Reason.PROTECTED_PC


def test_class_d_locked_or_protected_flag_blocks_even_when_the_pc_looks_idle():
    state = PCState("on", "idle", locked_or_protected=True)
    d = review(make_pc(LAB), state, Action.SLEEP)
    assert d.safety_class == SafetyClass.D and d.reason_code == Reason.LOCKED_OR_PROTECTED


@pytest.mark.parametrize("action", [Action.SLEEP, Action.SHUTDOWN])
def test_class_d_updating_pc_gets_no_power_action(action):
    d = review(make_pc(LAB), updating_state(), action)
    assert d.safety_class == SafetyClass.D and d.decision == Verdict.NO_ACTION
    assert d.reason_code == Reason.UPDATING


@pytest.mark.parametrize("action", [Action.SLEEP, Action.SHUTDOWN, Action.WAKE])
def test_pc_in_a_scheduled_class_is_never_touched(action):
    d = review_proposal(make_report(make_pc(CLASS_LAB, wol=True), idle_state(), IN_CLASS), IN_CLASS, SCHEDULE, action)
    assert d.safety_class == SafetyClass.D and d.decision == Verdict.NO_ACTION
    assert d.reason_code == Reason.IN_LECTURE and "lecture" in d.reason


def test_approval_cannot_override_a_scheduled_class():
    pc = make_pc(CLASS_LAB, wol=False)
    ap = make_approval(pc, IN_CLASS - timedelta(minutes=10), "approved", IN_CLASS - timedelta(minutes=5))
    d = review_proposal(make_report(pc, idle_state(), IN_CLASS), IN_CLASS, SCHEDULE, Action.SHUTDOWN, ap)
    assert d.decision == Verdict.NO_ACTION and d.safety_class == SafetyClass.D


def test_approval_cannot_override_an_in_use_pc():
    pc = make_pc(LAB, wol=False)
    ap = make_approval(pc, NOW - timedelta(minutes=10), "approved", NOW - timedelta(minutes=5))
    d = review(pc, in_use_state(), Action.SHUTDOWN, approval=ap)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.IN_USE


# ============================================================ unreliable status ====
@pytest.mark.parametrize("action", [Action.SLEEP, Action.SHUTDOWN, Action.WAKE, Action.KEEP_ACTIVE])
def test_unknown_status_means_no_action_and_is_flagged(action):
    d = review(make_pc(LAB), PCState("unknown", "unknown"), action, quality="unknown")
    assert d.decision == Verdict.NO_ACTION and d.approved_action is None
    assert d.reason_code == Reason.UNKNOWN_STATUS and d.flag_for_morning_report is True


def test_unknown_status_is_caught_even_if_labelled_ok():
    d = review(make_pc(LAB), PCState("unknown", "unknown"), Action.SLEEP, quality="ok")
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.UNKNOWN_STATUS


def test_stale_status_by_label_means_no_action_and_is_flagged():
    d = review(make_pc(LAB), idle_state(), Action.SLEEP, quality="stale")
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.STALE_STATUS
    assert d.flag_for_morning_report is True


@pytest.mark.parametrize("age, expected", [(30, Verdict.ALLOW), (31, Verdict.NO_ACTION), (120, Verdict.NO_ACTION)])
def test_stale_status_is_also_detected_from_the_heartbeat_age(age, expected):
    d = review(make_pc(LAB), idle_state(), Action.SLEEP, heartbeat_age=age)       # label says "ok"
    assert d.decision == expected
    if expected == Verdict.NO_ACTION:
        assert d.reason_code == Reason.STALE_STATUS and d.flag_for_morning_report


def test_missing_heartbeat_means_no_action():
    d = review(make_pc(LAB), idle_state(), Action.SLEEP, heartbeat_age=None)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.STALE_STATUS


def test_heartbeat_from_the_future_is_treated_as_conflicting():
    d = review(make_pc(LAB), idle_state(), Action.SLEEP, heartbeat_age=-5)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.CONFLICTING_STATUS


@pytest.mark.parametrize("state", [
    PCState("shutdown", "shutdown", user_logged_in=True),                      # off, yet a user is logged in
    PCState("on", "idle", user_logged_in=True),                                # idle, yet a user is logged in
    PCState("shutdown", "idle"),                                               # off, yet status idle
    PCState("on", "idle", windows_update_running=True),                        # update flag without status
    PCState("on", "idle", long_task_running=True),                             # long task but no task
])
def test_conflicting_data_means_no_action_even_if_labelled_ok(state):
    d = review(make_pc(LAB), state, Action.SHUTDOWN, quality="ok")
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.CONFLICTING_STATUS
    assert d.flag_for_morning_report is True and d.approved_action is None


def test_conflicting_status_by_label_means_no_action():
    d = review(make_pc(LAB), idle_state(), Action.SLEEP, quality="conflicting")
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.CONFLICTING_STATUS


def test_unreliable_data_beats_an_approval():
    pc = make_pc(LAB, wol=False)
    ap = make_approval(pc, NOW - timedelta(minutes=10), "approved", NOW - timedelta(minutes=5))
    d = review(pc, idle_state(), Action.SHUTDOWN, approval=ap, heartbeat_age=90)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.STALE_STATUS


# ================================================================== other actions ====
def test_nothing_to_do_for_a_pc_that_is_already_off_or_asleep():
    for state in (shutdown_state(), sleep_state()):
        for action in (Action.SLEEP, Action.SHUTDOWN):
            d = review(make_pc(LAB), state, action)
            assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.NOT_POWERED_ON


def test_wake_a_sleeping_pc_before_the_next_class():
    d = review_proposal(make_report(make_pc(SOON_LAB, wol=False), sleep_state(), SOON_NOW), SOON_NOW, SCHEDULE,
                        Action.WAKE)
    assert d.decision == Verdict.ALLOW and d.safety_class == SafetyClass.A and can_execute(d)


def test_wake_a_shut_down_pc_needs_verified_wol():
    ok = review_proposal(make_report(make_pc(SOON_LAB, wol=True), shutdown_state(), SOON_NOW), SOON_NOW, SCHEDULE,
                         Action.WAKE)
    no = review_proposal(make_report(make_pc(SOON_LAB, wol=False), shutdown_state(), SOON_NOW), SOON_NOW, SCHEDULE,
                         Action.WAKE)
    assert ok.decision == Verdict.ALLOW and ok.safety_class == SafetyClass.B
    assert no.decision == Verdict.NO_ACTION and no.reason_code == Reason.WOL_NOT_VERIFIED


def test_wake_of_a_powered_on_pc_does_nothing():
    d = review(make_pc(LAB), idle_state(), Action.WAKE)
    assert d.decision == Verdict.NO_ACTION and d.reason_code == Reason.ALREADY_ON


@pytest.mark.parametrize("action", [Action.KEEP_ACTIVE, Action.LEAVE_UNCHANGED])
def test_keep_active_and_leave_unchanged_change_nothing(action):
    for state in (idle_state(), in_use_state()):
        d = review(make_pc(LAB), state, action)
        assert d.decision == Verdict.ALLOW and d.approved_action == action
        assert d.reason_code == Reason.NO_POWER_CHANGE and not can_execute(d)


# ========================================================== recommendation ====
def test_recommended_action_follows_the_classes():
    assert recommend_action(make_report(make_pc(LAB, wol=True), idle_state(), NOW), NOW, SCHEDULE) == Action.SHUTDOWN
    assert recommend_action(make_report(make_pc(LAB, wol=False), idle_state(), NOW), NOW, SCHEDULE) == Action.SLEEP
    assert recommend_action(make_report(make_pc(LAB), in_use_state(), NOW), NOW, SCHEDULE) == Action.LEAVE_UNCHANGED
    assert recommend_action(make_report(make_pc(LAB), idle_state(task=True, long_task=True), NOW), NOW,
                            SCHEDULE) == Action.LEAVE_UNCHANGED
    assert recommend_action(make_report(make_pc(LAB), idle_state(), NOW, quality="stale"), NOW,
                            SCHEDULE) == Action.LEAVE_UNCHANGED
    assert recommend_action(make_report(make_pc(SOON_LAB, wol=True), sleep_state(), SOON_NOW), SOON_NOW,
                            SCHEDULE) == Action.WAKE


def test_review_without_a_proposal_derives_one_and_still_reviews_it():
    d = review_proposal(make_report(make_pc(LAB, wol=True), idle_state(), NOW), NOW, SCHEDULE)
    assert d.proposed_action == Action.SHUTDOWN and d.decision == Verdict.ALLOW
    d = review_proposal(make_report(make_pc(CLASS_LAB, wol=True), idle_state(), IN_CLASS), IN_CLASS, SCHEDULE)
    assert d.decision == Verdict.ALLOW and not can_execute(d)            # derived LEAVE_UNCHANGED: nothing to run


# ================================================================ decision shape ====
def test_every_decision_has_the_required_fields_and_a_reason():
    d = review(make_pc(LAB, wol=True), idle_state(), Action.SHUTDOWN)
    row = d.as_dict()
    for key in ("device_id", "safety_class", "proposed_action", "approved_action", "requires_human_approval",
                "decision", "reason", "next_wake_time"):
        assert key in row
    assert row["safety_class"] == "B" and row["decision"] == "ALLOW" and isinstance(row["next_wake_time"], str)
    assert d.reason.strip()


def test_decisions_cannot_be_modified_after_the_fact():
    d = review(make_pc(LAB), idle_state(), Action.SLEEP)
    with pytest.raises(FrozenInstanceError):
        d.approved_action = Action.SHUTDOWN


# ======================================================= revalidation before execution ====
def _allowed_class_b():
    pc = make_pc(LAB, wol=True)
    decision = review(pc, idle_state(), Action.SHUTDOWN)
    assert can_execute(decision)
    return pc, decision


def test_revalidation_passes_when_nothing_has_changed():
    pc, decision = _allowed_class_b()
    later = NOW + timedelta(minutes=2)
    again = revalidate_before_execution(decision, make_report(pc, idle_state(), later), later, SCHEDULE)
    assert can_execute(again) and again.approved_action == Action.SHUTDOWN
    assert again.reason.startswith("Revalidated")


def test_revalidation_cancels_when_a_user_logged_in_meanwhile():
    pc, decision = _allowed_class_b()
    later = NOW + timedelta(minutes=2)
    again = revalidate_before_execution(decision, make_report(pc, in_use_state(), later), later, SCHEDULE)
    assert not can_execute(again) and again.decision == Verdict.NO_ACTION and again.reason_code == Reason.IN_USE
    assert again.approved_action is None and "Revalidation failed" in again.reason


def test_revalidation_cancels_when_a_task_started_meanwhile():
    pc, decision = _allowed_class_b()
    later = NOW + timedelta(minutes=2)
    again = revalidate_before_execution(decision, make_report(pc, idle_state(task=True, long_task=True), later),
                                        later, SCHEDULE)
    assert not can_execute(again)


def test_revalidation_cancels_when_the_status_became_stale():
    pc, decision = _allowed_class_b()
    later = NOW + timedelta(minutes=2)
    again = revalidate_before_execution(decision, make_report(pc, idle_state(), later, heartbeat_age=45),
                                        later, SCHEDULE)
    assert not can_execute(again) and again.reason_code == Reason.STALE_STATUS


def test_revalidation_cancels_when_a_class_has_started_meanwhile():
    pc = make_pc(SOON_LAB, wol=True)
    earlier = SOON_CLASS - timedelta(minutes=30)                         # plenty of time: sleep is allowed
    decision = review_proposal(make_report(pc, idle_state(), earlier), earlier, SCHEDULE, Action.SLEEP)
    assert can_execute(decision)
    now = SOON_CLASS + timedelta(minutes=1)                              # the class has begun
    again = revalidate_before_execution(decision, make_report(pc, idle_state(), now), now, SCHEDULE)
    assert not can_execute(again) and again.reason_code == Reason.IN_LECTURE


def test_revalidation_uses_the_current_timetable_not_the_old_one():
    # Timetable A is what the first decision used. By execution time the timetable has changed to B.
    changed_df = generate_weekly_timetable().copy()
    lab, when, before = None, None, None
    for candidate_lab in config.LAB_IDS:
        for d in range(6, 13):
            for minute in range(8 * 60, 16 * 60 - 15, 15):
                candidate = at(date(2026, 9, d), minute)
                prior = candidate - timedelta(minutes=15)
                if (not SCHEDULE.session_active(candidate_lab, candidate)
                        and not SCHEDULE.session_active(candidate_lab, prior)):
                    lab, when, before = candidate_lab, candidate, prior
                    break
            if lab: break
        if lab: break
    assert lab is not None
    start_min = when.hour * 60 + when.minute
    extra = changed_df.iloc[0].copy()
    extra.update({"lab_id":lab,"day":when.strftime("%A"),"start":"%02d:%02d"%(start_min//60,start_min%60),
                  "end":"%02d:%02d"%((start_min+15)//60,(start_min+15)%60),"start_minute":start_min,
                  "end_minute":start_min+15,"registered_students":1,"course_code":"TEST"})
    changed_df = pd.concat([changed_df,pd.DataFrame([extra])],ignore_index=True)
    changed = LabSchedule(changed_df)
    pc = make_pc(lab, wol=True)
    first = review_proposal(make_report(pc, idle_state(), before), before, SCHEDULE, Action.SLEEP)

    same_timetable = revalidate_before_execution(first, make_report(pc, idle_state(), when), when, SCHEDULE)
    new_timetable = revalidate_before_execution(first, make_report(pc, idle_state(), when), when, changed)
    assert can_execute(same_timetable) or same_timetable.reason_code == Reason.NO_SAFE_WAKE_TIME
    assert not can_execute(new_timetable) and new_timetable.reason_code == Reason.IN_LECTURE


def test_revalidation_cancels_when_the_approval_expired_before_execution():
    pc = make_pc(LAB, wol=False)
    ap = make_approval(pc, NOW - timedelta(minutes=30), "approved", NOW - timedelta(minutes=25))
    decision = review(pc, idle_state(), Action.SHUTDOWN, approval=ap)
    assert can_execute(decision)
    later = NOW + timedelta(minutes=40)                                   # 70 minutes after the request
    again = revalidate_before_execution(decision, make_report(pc, idle_state(), later), later, SCHEDULE, ap)
    assert not can_execute(again) and again.reason_code == Reason.APPROVAL_EXPIRED


def test_revalidation_of_a_class_c_decision_needs_the_approval_again():
    pc = make_pc(LAB, wol=False)
    ap = make_approval(pc, NOW - timedelta(minutes=30), "approved", NOW - timedelta(minutes=25))
    decision = review(pc, idle_state(), Action.SHUTDOWN, approval=ap)
    later = NOW + timedelta(minutes=2)
    assert can_execute(revalidate_before_execution(decision, make_report(pc, idle_state(), later), later, SCHEDULE, ap))
    assert not can_execute(revalidate_before_execution(decision, make_report(pc, idle_state(), later), later, SCHEDULE))


def test_revalidation_refuses_a_status_of_another_pc():
    pc, decision = _allowed_class_b()
    other = make_pc(LAB, number=9, wol=True)
    again = revalidate_before_execution(decision, make_report(other, idle_state(), NOW), NOW, SCHEDULE)
    assert not can_execute(again) and again.reason_code == Reason.DEVICE_MISMATCH


def test_revalidation_refuses_when_time_went_backwards():
    pc, decision = _allowed_class_b()
    earlier = NOW - timedelta(minutes=5)
    again = revalidate_before_execution(decision, make_report(pc, idle_state(), earlier), earlier, SCHEDULE)
    assert not can_execute(again) and again.reason_code == Reason.CLOCK_ERROR


def test_a_blocked_decision_can_never_be_revalidated_into_an_action():
    pc = make_pc(LAB)
    blocked = review(pc, in_use_state(), Action.SHUTDOWN)
    again = revalidate_before_execution(blocked, make_report(pc, idle_state(), NOW), NOW, SCHEDULE)
    assert not can_execute(again) and again.reason_code == Reason.NOTHING_TO_EXECUTE


# ========================================== the policy against the 72,000 simulated records ====
@pytest.fixture(scope="module")
def simulated():
    result = run_simulation(n_days=60, schedule=SCHEDULE)
    pcs = {pc.pc_id: pc for lab in build_virtual_labs().values() for pc in lab}
    return result.hourly, pcs


def test_policy_on_all_simulated_records_never_breaks_a_safety_rule(simulated):
    hourly, pcs = simulated
    allowed = 0
    for rec in hourly.to_dict("records"):
        pc, now = pcs[rec["pc_id"]], rec["timestamp"].to_pydatetime()
        report = report_from_record(pc, rec)
        for action in (Action.SLEEP, Action.SHUTDOWN):
            d = review_proposal(report, now, SCHEDULE, action)
            assert d.reason.strip() and d.device_id == pc.pc_id
            if d.decision == Verdict.ALLOW:
                allowed += 1
                assert rec["data_quality"] == "ok" and rec["power_state"] == "on" and rec["status"] == "idle"
                assert not rec["user_logged_in"] and not rec["task_running"]
                assert not rec["session_active"] and not pc.is_protected
                assert d.requires_human_approval is False and d.approved_action == action
                if action == Action.SHUTDOWN:
                    assert pc.wol_verified                            # Class B only
            else:
                assert d.approved_action is None
            if d.decision == Verdict.REQUIRE_APPROVAL:
                assert action == Action.SHUTDOWN and rec["status"] == "idle" and not pc.wol_verified
    assert allowed > 0                                               # the policy does allow safe cases


def test_policy_catches_every_unknown_stale_and_conflicting_record_by_itself(simulated):
    hourly, pcs = simulated
    bad = hourly[hourly["data_quality"] != "ok"]
    assert len(bad) > 600
    for rec in bad.to_dict("records"):
        rec["data_quality"] = "ok"                                    # pretend the monitor did not label it
        report = report_from_record(pcs[rec["pc_id"]], rec)
        d = review_proposal(report, rec["timestamp"].to_pydatetime(), SCHEDULE, Action.SHUTDOWN)
        assert d.decision == Verdict.NO_ACTION and d.flag_for_morning_report, rec["data_quality"]


def test_policy_does_not_flag_healthy_records(simulated):
    hourly, pcs = simulated
    for rec in hourly[hourly["data_quality"] == "ok"].sample(5000, random_state=7).to_dict("records"):
        d = review_proposal(report_from_record(pcs[rec["pc_id"]], rec), rec["timestamp"].to_pydatetime(),
                            SCHEDULE, Action.SLEEP)
        assert d.flag_for_morning_report is False


def test_policy_never_allows_power_actions_in_class_d_situations(simulated):
    hourly, pcs = simulated
    d_rows = hourly[(hourly["data_quality"] == "ok")
                    & (hourly["session_active"] | hourly["status"].isin(["in_use", "locked", "updating"]))]
    assert len(d_rows) > 10_000
    for rec in d_rows.sample(5000, random_state=3).to_dict("records"):
        for action in (Action.SLEEP, Action.SHUTDOWN, Action.WAKE):
            d = review_proposal(report_from_record(pcs[rec["pc_id"]], rec), rec["timestamp"].to_pydatetime(),
                                SCHEDULE, action)
            assert d.decision == Verdict.NO_ACTION and d.safety_class == SafetyClass.D
