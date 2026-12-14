"""Human approval flow (Class C): approve, reject, expiry, revalidation, persistence."""
import pytest

from wattson.approval_center import ApprovalCenter


@pytest.fixture
def center(tmp_path):
    c = ApprovalCenter(tmp_path / "approvals.db")
    c.reset_demo()
    return c


def test_demo_covers_every_kind_of_case(center):
    verdicts = {}
    for r in center.reset_demo():
        verdicts.setdefault(r["verdict"], []).append(r)
    assert len(verdicts["REQUIRE_APPROVAL"]) == 4                 # Class C -> waits for a person
    assert all(r["executed"] for r in verdicts["ALLOW"])           # Class A/B -> executed without approval
    assert {r["safety_class"] for r in verdicts["NO_ACTION"]} == {"C", "D"}   # protected task, admin PC
    assert len(center.requests("pending")) == 4


def test_approve_executes_and_reject_does_nothing(center):
    a, b = center.requests("pending")[:2]
    ok = center.decide(a["request_id"], True, "Technician")
    assert ok["executed"] and ok["status"] == "executed"
    no = center.decide(b["request_id"], False, "Technician")
    assert not no["executed"] and no["status"] == "rejected"
    states = {p["pc_id"]: p["power_state"] for p in center.pcs()}
    assert states[a["pc_id"]] == "shutdown" and states[b["pc_id"]] == "on"
    again = center.decide(a["request_id"], False, "Technician")     # a decision cannot be changed
    assert again["status"] == "executed" and not again["executed"]


def test_no_reply_within_one_hour_expires(center):
    center.advance(59)
    assert len(center.requests("pending")) == 4
    center.advance(1)
    assert center.requests("pending") == []
    r = center.requests("expired")[0]
    assert center.decide(r["request_id"], True, "Technician")["executed"] is False
    assert {p["power_state"] for p in center.pcs() if p["pc_id"] == r["pc_id"]} == {"on"}


def test_approval_cancelled_when_pc_comes_into_use(center):
    r = center.requests("pending")[0]
    center.student_logs_in(r["pc_id"])
    out = center.decide(r["request_id"], True, "Technician")
    assert out["status"] == "approved_not_executed" and not out["executed"]
    assert {p["status"] for p in center.pcs() if p["pc_id"] == r["pc_id"]} == {"in_use"}
    assert any(e["event"] == "execution_cancelled" for e in center.audit())


def test_decider_must_be_named_and_everything_is_audited(center):
    r = center.requests("pending")[0]
    with pytest.raises(ValueError):
        center.decide(r["request_id"], True, "  ")
    center.decide(r["request_id"], True, "Technician")
    events = {e["event"] for e in center.audit()}
    assert {"proposal_reviewed", "approval_requested", "approval_approved", "virtual_action_executed"} <= events


def test_state_survives_restart(center, tmp_path):
    r = center.requests("pending")[0]
    center.decide(r["request_id"], False, "Technician")
    reopened = ApprovalCenter(tmp_path / "approvals.db")
    assert reopened.requests("rejected")[0]["request_id"] == r["request_id"]
    assert reopened.now() == center.now()
