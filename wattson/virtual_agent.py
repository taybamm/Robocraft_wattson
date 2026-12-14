"""English-only decision interface for Wattson's software-only virtual agent."""
from dataclasses import dataclass
from datetime import datetime
from wattson.policy import Action, PolicyDecision, review_proposal
from wattson.schedule import LabSchedule
from wattson.policy import PCReport

@dataclass(frozen=True)
class VirtualAgentResponse:
    pc_id: str
    proposed_action: Action
    decision: PolicyDecision
    message: str

class VirtualEnergyAgent:
    """Produces recommendations; the Safety Policy remains the final authority."""
    def evaluate(self, report: PCReport, now: datetime, schedule: LabSchedule,
                 proposed_action: Action | None = None) -> VirtualAgentResponse:
        decision = review_proposal(report, now, schedule, proposed_action)
        if decision.decision.value == "ALLOW":
            message = f"Recommendation approved for virtual PC {report.pc.pc_id}: {decision.approved_action.value}. {decision.reason}"
        elif decision.decision.value == "REQUIRE_APPROVAL":
            message = f"Human approval required for virtual PC {report.pc.pc_id}. {decision.reason}"
        else:
            message = f"No action will be taken for virtual PC {report.pc.pc_id}. {decision.reason}"
        return VirtualAgentResponse(report.pc.pc_id, decision.proposed_action, decision, message)
