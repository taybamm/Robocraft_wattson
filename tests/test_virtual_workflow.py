from datetime import datetime, timedelta
from wattson.virtual_workflow import VirtualActionWorkflow, ApprovalStatus

def test_approval_expires_after_one_hour():
    workflow=VirtualActionWorkflow()
    now=datetime(2026,12,6,10,0)
    req=workflow.create_request('R1','7419-02','7419','SHUTDOWN','WoL is not verified',now)
    workflow.respond('R1',True,now+timedelta(hours=1))
    assert req.status==ApprovalStatus.EXPIRED

def test_rejected_request_cannot_execute():
    workflow=VirtualActionWorkflow(); now=datetime(2026,12,6,10,0)
    req=workflow.create_request('R2','7419-02','7419','SHUTDOWN','Review required',now)
    workflow.respond('R2',False,now+timedelta(minutes=5))
    assert req.status==ApprovalStatus.REJECTED

def test_virtual_action_requires_successful_revalidation():
    workflow=VirtualActionWorkflow(); now=datetime(2026,12,6,10,0)
    req=workflow.create_request('R3','7419-02','7419','SHUTDOWN','Review required',now)
    workflow.respond('R3',True,now+timedelta(minutes=5))
    assert not workflow.execute_virtual_action(None,'7419-02',now+timedelta(minutes=6),lambda:True,'R3')
    assert workflow.virtual_states=={}

def test_workflow_logs_approval_lifecycle():
    workflow=VirtualActionWorkflow(); now=datetime(2026,12,6,10,0)
    workflow.create_request('R4','7419-02','7419','SHUTDOWN','Review required',now)
    workflow.respond('R4',True,now+timedelta(minutes=2))
    assert [x['event'] for x in workflow.audit_log]==['approval_requested','approval_approved']

def test_admin_virtual_pc_is_protected_by_policy():
    from wattson.virtual_lab import build_virtual_labs
    from wattson.models import idle_state
    from wattson.policy import Action, Reason, report_from_record, review_proposal
    from wattson.schedule import LabSchedule
    from wattson.timetable import load_and_process_timetables
    pc=next(p for p in build_virtual_labs()['7419'] if p.is_admin_pc)
    now=datetime(2026,12,6,3,0)
    record={"power_state":"on","status":"idle","user_logged_in":False,"task_running":False,
            "long_task_running":False,"windows_update_running":False,"locked_or_protected":True,
            "data_quality":"ok","last_heartbeat":now-timedelta(minutes=1)}
    report=report_from_record(pc,record)
    schedule=LabSchedule(load_and_process_timetables()[0])
    decision=review_proposal(report,now,schedule,Action.SHUTDOWN)
    assert decision.reason_code==Reason.ADMIN_PC_PROTECTED
    assert decision.approved_action is None

def test_virtual_agent_messages_are_english():
    from wattson.virtual_agent import VirtualEnergyAgent
    from wattson.virtual_lab import build_virtual_labs
    from wattson.policy import report_from_record, Action
    from wattson.schedule import LabSchedule
    from wattson.timetable import load_and_process_timetables
    now=datetime(2026,12,6,3,0)
    pc=next(p for p in build_virtual_labs()['7419'] if p.role=='Student' and not p.is_protected)
    record={"power_state":"on","status":"idle","user_logged_in":False,"task_running":False,
            "long_task_running":False,"windows_update_running":False,"locked_or_protected":False,
            "data_quality":"ok","last_heartbeat":now-timedelta(minutes=1)}
    response=VirtualEnergyAgent().evaluate(report_from_record(pc,record),now,
        LabSchedule(load_and_process_timetables()[0]),Action.SLEEP)
    assert response.message.isascii()

def test_approved_class_c_shutdown_changes_only_virtual_state():
    from wattson.virtual_lab import build_virtual_labs
    from wattson.models import idle_state
    from wattson.policy import Action, ApprovalInfo, review_proposal, report_from_record, Verdict
    from wattson.schedule import LabSchedule
    from wattson.timetable import load_and_process_timetables
    from datetime import datetime, timedelta
    now=datetime(2026,12,6,3,0)
    pc=next(p for p in build_virtual_labs()['7419'] if p.role=='Student' and not p.is_protected and not p.wol_verified)
    record={"power_state":"on","status":"idle","user_logged_in":False,"task_running":False,
            "long_task_running":False,"windows_update_running":False,"locked_or_protected":False,
            "data_quality":"ok","last_heartbeat":now-timedelta(minutes=1)}
    report=report_from_record(pc,record)
    schedule=LabSchedule(load_and_process_timetables()[0])
    pending=review_proposal(report,now,schedule,Action.SHUTDOWN)
    assert pending.decision==Verdict.REQUIRE_APPROVAL
    workflow=VirtualActionWorkflow()
    request=workflow.create_request('R5',pc.pc_id,pc.lab_id,'SHUTDOWN',pending.reason,now)
    workflow.respond('R5',True,now+timedelta(minutes=2))
    approval=ApprovalInfo(pc.pc_id,Action.SHUTDOWN,now,'approved',now+timedelta(minutes=2))
    approved=review_proposal(report,now+timedelta(minutes=3),schedule,Action.SHUTDOWN,approval)
    assert approved.decision==Verdict.ALLOW
    assert workflow.execute_virtual_action(approved,pc.pc_id,now+timedelta(minutes=3),lambda:True,'R5')
    assert workflow.virtual_states[pc.pc_id]=='shutdown'
