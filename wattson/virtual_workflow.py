"""Human-approval and action lifecycle for simulated PCs only.

This module deliberately has no operating-system, socket, subprocess, or hardware APIs.
It mutates virtual state records and writes an in-memory audit trail only.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Callable

from wattson.policy import Action, PolicyDecision, Verdict, can_execute

class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"

@dataclass
class VirtualApprovalRequest:
    request_id: str
    pc_id: str
    lab_id: str
    action: str
    reason: str
    requested_at: datetime
    expires_at: datetime
    status: ApprovalStatus = ApprovalStatus.PENDING
    responded_at: datetime | None = None

@dataclass
class VirtualActionWorkflow:
    approval_validity: timedelta = timedelta(hours=1)
    requests: dict[str, VirtualApprovalRequest] = field(default_factory=dict)
    virtual_states: dict[str, str] = field(default_factory=dict)
    audit_log: list[dict] = field(default_factory=list)

    def create_request(self, request_id: str, pc_id: str, lab_id: str, action: str,
                       reason: str, now: datetime) -> VirtualApprovalRequest:
        req = VirtualApprovalRequest(request_id, pc_id, lab_id, action, reason,
                                     now, now + self.approval_validity)
        self.requests[request_id] = req
        self.audit_log.append({"timestamp": now.isoformat(), "event": "approval_requested",
                               "request_id": request_id, "pc_id": pc_id, "lab_id": lab_id,
                               "action": action, "reason": reason})
        return req

    def respond(self, request_id: str, approved: bool, now: datetime) -> VirtualApprovalRequest:
        req = self.requests[request_id]
        if req.status != ApprovalStatus.PENDING:
            return req
        if now >= req.expires_at:
            req.status = ApprovalStatus.EXPIRED
        else:
            req.status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
            req.responded_at = now
        self.audit_log.append({"timestamp": now.isoformat(), "event": "approval_" + req.status.value,
                               "request_id": request_id, "pc_id": req.pc_id})
        return req

    def execute_virtual_action(self, decision: PolicyDecision, pc_id: str, now: datetime,
                               revalidate: Callable[[], bool], request_id: str | None = None) -> bool:
        """Apply an approved action to a virtual state only; never controls a real PC."""
        if decision is None or not can_execute(decision):
            self.audit_log.append({"timestamp": now.isoformat(), "event": "blocked_no_policy_allow", "pc_id": pc_id})
            return False
        if request_id:
            req = self.requests.get(request_id)
            if req is None or req.pc_id != pc_id:
                return False
            if req.status == ApprovalStatus.PENDING and now >= req.expires_at:
                req.status = ApprovalStatus.EXPIRED
            if req.status != ApprovalStatus.APPROVED:
                self.audit_log.append({"timestamp": now.isoformat(), "event": "blocked_approval_not_valid",
                                       "request_id": request_id, "pc_id": pc_id})
                return False
        if not revalidate():
            self.audit_log.append({"timestamp": now.isoformat(), "event": "blocked_revalidation_failed", "pc_id": pc_id})
            return False
        action = decision.approved_action
        if action == Action.SLEEP:
            new_state = "sleep"
        elif action == Action.SHUTDOWN:
            new_state = "shutdown"
        elif action == Action.WAKE:
            new_state = "on"
        else:
            return False
        self.virtual_states[pc_id] = new_state
        self.audit_log.append({"timestamp": now.isoformat(), "event": "virtual_action_executed",
                               "pc_id": pc_id, "action": action.value, "resulting_state": new_state})
        self.audit_log.append({"timestamp": now.isoformat(), "event": "virtual_state_verified",
                               "pc_id": pc_id, "resulting_state": new_state})
        return True
