"""Full-week, 24/7 software-only Virtual Environment simulator.
All devices and actions in this module are virtual records; no host or physical PC commands exist.
"""
from __future__ import annotations
import argparse, hashlib, json, random
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import pandas as pd
from wattson import config, sim_config as sc
from wattson.models import ENERGY_SOURCE_SIMULATED, PCState
from wattson.policy import (Action, ApprovalInfo, PCReport, Verdict, can_execute,
                            review_proposal, revalidate_before_execution)
from wattson.virtual_workflow import VirtualActionWorkflow
from wattson.schedule import LabSchedule
from wattson.timetable import load_and_process_timetables
from wattson.virtual_lab import VirtualPC, build_virtual_labs

COLUMNS=["timestamp","weekday","lab_id","pc_id","pc_role","is_admin_pc","is_instructor_pc",
 "lab_open","class_scheduled","course_code","section","activity","registered_students",
 "required_student_pcs","power_state","status","user_logged_in","task_running",
 "long_task_running","windows_update_running","locked_or_protected","wol_verified",
 "last_heartbeat","heartbeat_age_min","session_active","data_quality","interval_minutes",
 "baseline_power_state","baseline_status","baseline_energy_kwh","managed_energy_kwh",
 "energy_kwh","energy_source"]
@dataclass
class SimulationResult:
    hourly:pd.DataFrame
    steps:pd.DataFrame
    metadata:dict
    audit:list|None=None
    plans:list|None=None

def _state(power,status,user=False,task=False,long_task=False,update=False,locked=False):
    return dict(power_state=power,status=status,user_logged_in=user,task_running=task,
                long_task_running=long_task,windows_update_running=update,locked_or_protected=locked)
def _power(state):
    if isinstance(state, dict):
        power_state, status = state.get("power_state"), state.get("status")
        task_running = bool(state.get("task_running", False))
    else:
        power_state, status, task_running = state, state, False
    if power_state == "shutdown": return sc.SHUTDOWN_POWER_W
    if power_state == "sleep": return sc.SLEEP_POWER_W
    if status in ("in_use", "updating") or task_running: return sc.ACTIVE_POWER_W
    return sc.IDLE_POWER_W
def _week_dates(start_date,n_days):
    start=date.fromisoformat(start_date)
    return [start+timedelta(days=i) for i in range(n_days)]
def _hourly_from_steps(steps):
    if steps.empty:return steps.copy()
    hour=steps.timestamp.dt.floor("h")
    cols=["energy_kwh","baseline_energy_kwh","managed_energy_kwh"]
    sums=steps.groupby(["pc_id",hour],sort=False)[cols].transform("sum")
    out=steps[steps.timestamp.dt.minute==0].copy()
    for c in cols: out[c]=sums.loc[out.index,c].round(6)
    out["interval_minutes"]=60
    return out.reset_index(drop=True)
def _next_required(schedule,lab_id,ts):
    """Student PCs needed by the next class that starts after ts (0 if none)."""
    for offset in range(8):
        day=ts.date()+timedelta(days=offset)
        midnight=datetime(day.year,day.month,day.day)
        starts=[x for x in schedule.session_details_on(lab_id,day) if midnight+timedelta(minutes=x[0])>ts]
        if starts:
            first=min(x[0] for x in starts)
            students=sum(max(0,x[2]) for x in starts if x[0]==first)
            return min(students,config.LABS[lab_id]["student_pcs"])
    return 0
def _agent_decide(pc,cur,ts,step,schedule,workflow,pending,srng,dq,hb,wake_needed,stats,plan_entry=None,wrng=None):
    """Virtual executor for ONE PC at ONE step. It proposes an action; the Safety Policy decides;
    the workflow executes it on the virtual state only. Returns the PC's new power state.
    plan_entry None = legacy per-step rule agent (always proposes shutdown, always wakes);
    otherwise the day plan (rule or LLM) chooses the idle action and whether to wake."""
    def report(power):
        state=PCState("on","idle") if power=="on" else PCState(power,power)
        return PCReport(pc=pc,state=state,data_quality=dq,last_heartbeat=hb)
    def execute(decision,rep,request_id=None,approval=None):
        return workflow.execute_virtual_action(decision,pc.pc_id,ts,
            revalidate=lambda: can_execute(revalidate_before_execution(decision,rep,ts,schedule,approval)),
            request_id=request_id)
    if wake_needed and plan_entry is not None and not plan_entry.wake_before_use:
        return cur                                    # the plan did not ask for a wake-up (shows as not ready)
    if wake_needed:                                   # the next class needs this PC
        pending.pop(pc.pc_id,None)
        if cur!="on":
            rep=report(cur); decision=review_proposal(rep,ts,schedule,Action.WAKE)
            if not can_execute(decision): return cur
            # Send the Wake-on-LAN command and verify the resulting state. A wake can fail (assumption:
            # WAKE_FAILURE_PROBABILITY per attempt); it is retried up to MAX_WAKE_ATTEMPTS, then an alert is raised.
            for attempt in range(1,sc.MAX_WAKE_ATTEMPTS+1):
                if wrng is None or wrng.random()>=sc.WAKE_FAILURE_PROBABILITY:
                    if execute(decision,rep):
                        stats["wake"]+=1; return "on"
                    return cur                                # blocked by the revalidation
                stats["wake_retry"]+=1
                workflow.audit_log.append({"timestamp":ts.isoformat(),"event":"wake_verify_failed","pc_id":pc.pc_id,
                    "lab_id":pc.lab_id,"attempt":attempt,"resulting_state":cur})
            stats["wake_alert"]+=1
            workflow.audit_log.append({"timestamp":ts.isoformat(),"event":"alert_wake_failed","pc_id":pc.pc_id,
                "lab_id":pc.lab_id,"reason":f"PC did not wake after {sc.MAX_WAKE_ATTEMPTS} attempts; the technician is alerted"})
            return cur
        return "on"
    if cur!="on": return cur                          # already asleep or off
    rep=report("on")
    if plan_entry is not None and plan_entry.idle_action!="SHUTDOWN":
        if plan_entry.idle_action=="SLEEP":           # Class A proposal; the policy still decides
            decision=review_proposal(rep,ts,schedule,Action.SLEEP)
            if can_execute(decision) and execute(decision,rep):
                stats["sleep"]+=1; return "sleep"
        return cur                                    # KEEP_ACTIVE / LEAVE_UNCHANGED / blocked
    req=pending.get(pc.pc_id)
    if req is None:
        decision=review_proposal(rep,ts,schedule,Action.SHUTDOWN)   # propose the biggest saving
        if can_execute(decision):                     # Class B: allowed without approval
            if execute(decision,rep):
                stats["shutdown"]+=1; return "shutdown"
        elif decision.decision==Verdict.REQUIRE_APPROVAL:           # Class C: ask the supervisor
            rid=f"{ts:%Y%m%d%H%M}-{pc.pc_id}"
            workflow.create_request(rid,pc.pc_id,pc.lab_id,Action.SHUTDOWN.value,decision.reason,ts)
            pending[pc.pc_id]={"id":rid,"answer":step+srng.randint(1,sc.SUPERVISOR_MAX_DELAY_STEPS),
                               "approve":srng.random()<sc.SUPERVISOR_APPROVE_PROBABILITY}
            stats["approval_requested"]+=1
        return cur                                    # blocked (class running, too close to a class...) or waiting
    if step<req["answer"]: return cur                 # supervisor has not answered yet
    pending.pop(pc.pc_id,None)
    answered=workflow.respond(req["id"],req["approve"],ts)
    stats["approval_"+answered.status.value]+=1
    approval=ApprovalInfo(device_id=pc.pc_id,action=Action.SHUTDOWN,requested_at=answered.requested_at,
        response={"approved":"approved","rejected":"rejected"}.get(answered.status.value),
        responded_at=answered.responded_at)
    decision=review_proposal(rep,ts,schedule,Action.SHUTDOWN,approval)
    if can_execute(decision) and execute(decision,rep,req["id"],approval):
        stats["shutdown"]+=1; return "shutdown"
    decision=review_proposal(rep,ts,schedule,Action.SLEEP)         # rejected / expired: safe Class A fallback
    if can_execute(decision) and execute(decision,rep):
        stats["sleep"]+=1; return "sleep"
    return cur

def _end_of_day_pc(pc,state,ts,schedule,workflow,dq,hb,eod):
    """16:00 end-of-day plan for ONE PC that is still on or asleep. Today staff shut every such PC down by
    hand. Wattson proposes SHUTDOWN with the PC's real reported status; the policy decides and the action is
    executed (virtual) only if allowed and revalidated. What the policy refuses (admin/protected = Class D,
    no verified Wake-on-LAN = Class C, asleep, unreliable status) stays with the technician."""
    if pc.is_admin_pc or pc.is_protected:
        eod["left"].append(pc.pc_id); return
    rep=PCReport(pc=pc,state=PCState("on","idle") if state=="on" else PCState("sleep","sleep"),
                 data_quality=dq,last_heartbeat=hb)
    d=review_proposal(rep,ts,schedule,Action.SHUTDOWN)
    if can_execute(d) and workflow.execute_virtual_action(d,pc.pc_id,ts,
            revalidate=lambda: can_execute(revalidate_before_execution(d,rep,ts,schedule,None))):
        eod["by_wattson"]+=1
    else:
        eod["left"].append(pc.pc_id)

def _end_of_day_summary(lab_id,ts,workflow,stats,eod):
    stats["eod_manual_baseline"]+=eod["manual"]; stats["eod_shutdown_by_wattson"]+=eod["by_wattson"]
    stats["eod_left_for_technician"]+=len(eod["left"])
    workflow.audit_log.append({"timestamp":ts.isoformat(),"event":"end_of_day_plan","lab_id":lab_id,
        "manual_shutdowns_without_wattson":eod["manual"],"shutdowns_by_wattson":eod["by_wattson"],
        "left_for_technician":len(eod["left"]),"left_pcs":", ".join(eod["left"])})

def _make_plan(planner,lab_id,day,pcs,schedule,hist,workflow,plan_log):
    """07:00 day-plan trigger for one lab (open days only). The plan is reviewed by the policy at plan time
    (for the audit log: proposed / allowed / needs approval / blocked) and again before every execution.
    Returns {pc_id: PlanEntry}, or None on a closed day (nothing to plan)."""
    if day.strftime("%A") not in config.OPEN_DAYS: return None
    from wattson.llm_planner import PlanningContext
    def history():
        h=hist[lab_id]
        return pd.Series(h,dtype=float).sort_index() if h else pd.Series(dtype=float)
    ctx=PlanningContext(lab_id,day,pcs,schedule,history)
    plan=planner.plan(ctx); now=ctx.plan_time
    counts={"proposed":0,"allowed":0,"needs_approval":0,"blocked":0}
    for pc in pcs:
        e=plan.entries[pc.pc_id]
        if e.idle_action not in ("SHUTDOWN","SLEEP"): continue
        counts["proposed"]+=1
        rep=PCReport(pc=pc,state=PCState("on","idle"),data_quality="ok",last_heartbeat=now)
        d=review_proposal(rep,now,schedule,Action(e.idle_action))
        if can_execute(d): counts["allowed"]+=1
        elif d.decision==Verdict.REQUIRE_APPROVAL: counts["needs_approval"]+=1
        else:
            counts["blocked"]+=1
            workflow.audit_log.append({"timestamp":now.isoformat(),"event":"plan_action_blocked","pc_id":pc.pc_id,
                                       "lab_id":lab_id,"action":e.idle_action,"reason":d.reason,"plan_reason":e.reason})
    workflow.audit_log.append({"timestamp":now.isoformat(),"event":"plan_created","lab_id":lab_id,"planner":plan.source,
        "tokens":plan.total_tokens,"summary":plan.summary,"issues":"; ".join(plan.issues[:5]),**counts})
    plan_log.append({"lab_id":lab_id,"date":day.isoformat(),"source":plan.source,"tokens":plan.total_tokens,
                     "calls":plan.usage.get("calls",0),"issues":len(plan.issues),"tool_calls":plan.tool_calls,
                     "summary":plan.summary,"first_issue":plan.issues[0] if plan.issues else "",**counts})
    return plan.entries

def run_simulation(seed:int=sc.SIM_SEED,n_days:int=sc.N_DAYS,start_date:str=sc.SIM_START_DATE,
                   schedule:LabSchedule|None=None,planner=None)->SimulationResult:
    """planner None keeps the legacy per-step rule agent (default; results unchanged).
    A planner (wattson.llm_planner.RulePlanner / LLMPlanner) makes one plan per lab per open day at 07:00."""
    if n_days<1: raise ValueError("n_days must be at least 1")
    if schedule is None:
        if not config.TIMETABLE_CSV.exists(): load_and_process_timetables()
        schedule=LabSchedule.from_csv()
    labs=build_virtual_labs(seed); dates=_week_dates(start_date,n_days); rows=[]
    step_hours=sc.STEP_MINUTES/60
    workflow=VirtualActionWorkflow()
    stats={k:0 for k in ("shutdown","sleep","wake","approval_requested","approval_approved","approval_rejected","approval_expired",
                         "wake_retry","wake_alert","eod_manual_baseline","eod_shutdown_by_wattson","eod_left_for_technician")}
    hist={lab_id:{} for lab_id in labs}; plan_log=[]               # planner inputs/outputs (only used with a planner)
    for day in dates:
        weekday=day.strftime("%A")
        for lab_id,pcs in labs.items():
            details=schedule.session_details_on(lab_id,day)
            rng=random.Random(f"{seed}-{day.isoformat()}-{lab_id}")
            brng=random.Random(f"{seed}-{day.isoformat()}-{lab_id}-baseline")
            left_on={pc.pc_id:(brng.random()<sc.BASELINE_IDLE_SHARE) for pc in pcs}
            mstate={}; pending={}                                   # agent state of each PC, open approval requests
            srng=random.Random(f"{seed}-{day.isoformat()}-{lab_id}-supervisor")
            wrng=random.Random(f"{seed}-{day.isoformat()}-{lab_id}-wake")      # wake failures (own stream)
            base_on={}; managed_on={}                               # power state at the previous step (end of day)
            entries=_make_plan(planner,lab_id,day,pcs,schedule,hist,workflow,plan_log) if planner is not None else None
            for step in range(sc.STEPS_PER_DAY):
                minute=step*sc.STEP_MINUTES
                ts=datetime(day.year,day.month,day.day)+timedelta(minutes=minute)
                active=[x for x in details if x[0]<=minute<x[1]]
                active.sort(key=lambda x:(x[0],x[3],x[4]))
                next_start = schedule.next_session_start(lab_id, ts)
                minutes_to_next = (next_start-ts).total_seconds()/60 if next_start else None
                wake_window = minutes_to_next is not None and 0 < minutes_to_next <= sc.WAKE_LEAD_MINUTES
                next_required=_next_required(schedule,lab_id,ts) if wake_window else 0
                students_needed=sum(max(0,x[2]) for x in active)
                required=min(students_needed,config.LABS[lab_id]["student_pcs"])
                # Stable PC assignment: the first N student PCs are occupied.
                student_pcs=[pc for pc in pcs if pc.role=="Student"]
                active_course="; ".join(sorted({x[3] for x in active if x[3]}))
                active_sections="; ".join(sorted({x[4] for x in active if x[4]}))
                activity="; ".join(sorted({x[5] for x in active if x[5]}))
                registered=students_needed
                # Interview (Phase 1): staff shut every PC down at the end of the working day, nobody uses the
                # labs after 16:00, and PCs start the day off. Outside opening hours every PC is therefore off in
                # BOTH worlds (baseline and Wattson), so closing time gives no saving; the only exception is a
                # Wattson wake-up ahead of a class, which is a real cost of the agent.
                lab_open=weekday in config.OPEN_DAYS and config.OPEN_HOUR*60<=minute<config.CLOSE_HOUR*60
                eod=None
                if weekday in config.OPEN_DAYS and minute==config.CLOSE_HOUR*60:     # 16:00 end-of-day plan
                    eod={"manual":sum(1 for pc in pcs if base_on.get(pc.pc_id)),"by_wattson":0,"left":[]}
                for pc in pcs:
                    last_hb=ts-timedelta(minutes=rng.randint(0,2))
                    fault=rng.random()
                    dq="unknown" if fault<0.0025 else "stale" if fault<0.005 else "conflicting" if fault<0.0075 else "ok"
                    hb=ts-timedelta(minutes=sc.STALE_AFTER_MIN+15) if dq=="stale" else last_hb
                    if eod is not None and managed_on.get(pc.pc_id) in ("on","sleep"):
                        _end_of_day_pc(pc,managed_on[pc.pc_id],ts,schedule,workflow,dq,hb,eod)
                    is_class_pc=(pc.role=="Student" and pc.number<=required and bool(active))
                    # Baseline models residual powered-on PCs during free/closed time.
                    if is_class_pc:
                        base=_state("on","in_use",user=True)
                        managed=_state("on","in_use",user=True)
                        mstate[pc.pc_id]="on"; pending.pop(pc.pc_id,None)
                    elif pc.is_admin_pc or pc.is_protected:
                        if lab_open:
                            base=_state("on","idle",locked=pc.is_protected)
                            managed=_state("on","idle",locked=True)
                        else:                                                   # shut down by staff at closing
                            base=_state("shutdown","shutdown",locked=pc.is_protected)
                            managed=_state("shutdown","shutdown",locked=True)
                    else:
                        rng.random()                                            # keeps the random stream unchanged
                        baseline_idle=left_on[pc.pc_id] and lab_open
                        base=_state("on","idle") if baseline_idle else _state("shutdown","shutdown")
                        wake_needed=wake_window and pc.number<=next_required
                        if baseline_idle or wake_needed:
                            cur=_agent_decide(pc,mstate.get(pc.pc_id,"on" if baseline_idle else "shutdown"),ts,step,
                                              schedule,workflow,pending,srng,dq,hb,wake_needed,stats,
                                              entries.get(pc.pc_id) if entries is not None else None,wrng)
                            mstate[pc.pc_id]=cur
                        elif not lab_open:
                            # Closed: off in both worlds. Forget the agent state, so that when the lab opens the
                            # Wattson side starts from the same state as the baseline and must earn every shutdown.
                            cur="shutdown"; pending.pop(pc.pc_id,None); mstate.pop(pc.pc_id,None)
                        else:
                            cur="shutdown"; pending.pop(pc.pc_id,None)          # baseline PC is already off
                            mstate[pc.pc_id]=cur
                        managed=_state("on","idle") if cur=="on" else _state(cur,cur)
                    base_on[pc.pc_id]=base["power_state"]=="on"; managed_on[pc.pc_id]=managed["power_state"]
                    b_energy=_power(base)*pc.power_factor*step_hours/1000
                    m_energy=_power(managed)*pc.power_factor*step_hours/1000
                    if planner is not None:                                     # history for the planner's tools
                        hour=ts.replace(minute=0); hist[lab_id][hour]=hist[lab_id].get(hour,0.0)+b_energy
                    # A virtual wake transition occurs automatically at the start of a scheduled class.
                    row={"timestamp":ts,"weekday":weekday,"lab_id":lab_id,"pc_id":pc.pc_id,
                         "pc_role":pc.role,"is_admin_pc":pc.is_admin_pc,"is_instructor_pc":pc.is_instructor_pc,
                         "lab_open":weekday in config.OPEN_DAYS and config.OPEN_HOUR*60<=minute<config.CLOSE_HOUR*60,
                         "class_scheduled":bool(active),"course_code":active_course,"section":active_sections,
                         "activity":activity,"registered_students":registered,"required_student_pcs":required,
                         **managed,"wol_verified":pc.wol_verified,"last_heartbeat":last_hb,
                         "heartbeat_age_min":int((ts-last_hb).total_seconds()//60),"session_active":bool(active),
                         "data_quality":"ok","interval_minutes":sc.STEP_MINUTES,
                         "baseline_power_state":base["power_state"],"baseline_status":base["status"],
                         "baseline_energy_kwh":b_energy,"managed_energy_kwh":m_energy,
                         "energy_kwh":m_energy,"energy_source":ENERGY_SOURCE_SIMULATED}
                    # Simulated telemetry faults exercise fail-safe policy handling.
                    if fault < 0.0025:
                        row["data_quality"] = "unknown"
                        row["power_state"] = "unknown"; row["status"] = "unknown"
                        for flag in ("user_logged_in","task_running","long_task_running","windows_update_running","locked_or_protected"):
                            row[flag] = None
                    elif fault < 0.005:
                        row["data_quality"] = "stale"
                        row["last_heartbeat"] = ts - timedelta(minutes=sc.STALE_AFTER_MIN + 15)
                        row["heartbeat_age_min"] = sc.STALE_AFTER_MIN + 15
                    elif fault < 0.0075 and row["status"] == "idle":
                        row["data_quality"] = "conflicting"
                        row["user_logged_in"] = True
                    rows.append(row)
                if eod is not None:
                    _end_of_day_summary(lab_id,ts,workflow,stats,eod)
    steps=pd.DataFrame(rows,columns=COLUMNS).sort_values(["timestamp","lab_id","pc_id"],kind="stable").reset_index(drop=True)
    for col in ["is_admin_pc","is_instructor_pc","lab_open","class_scheduled","user_logged_in","task_running","long_task_running","windows_update_running","locked_or_protected","wol_verified","session_active"]:
        steps[col]=steps[col].astype("boolean")
    for col in ["energy_kwh","baseline_energy_kwh","managed_energy_kwh"]: steps[col]=steps[col].round(8)
    hourly=_hourly_from_steps(steps)
    baseline_pc=float(steps.baseline_energy_kwh.sum()); managed_pc=float(steps.managed_energy_kwh.sum())
    host_energy=sc.HOST_POWER_W*(n_days*24)/1000
    baseline_total=baseline_pc
    llm_tokens=sum(p["tokens"] for p in plan_log); llm_energy=0.0
    if planner is not None:
        from wattson.llm_planner import llm_energy_kwh
        llm_energy=llm_energy_kwh(llm_tokens)
    managed_total=managed_pc+host_energy+llm_energy                 # Wattson's own use: host + LLM calls
    savings=baseline_total-managed_total
    metadata={"data_type":"SIMULATED ONLY. No physical computer or host device was accessed.",
      "energy_label":ENERGY_SOURCE_SIMULATED,"seed":seed,"start_date":dates[0].isoformat(),"end_date":dates[-1].isoformat(),
      "calendar_days":n_days,"simulation_hours_per_day":24,"simulation_days_per_week":7,"interval_minutes":sc.STEP_MINUTES,
      "labs":len(labs),"student_pcs":config.STUDENT_PCS_TOTAL,"admin_pcs":config.ADMIN_PCS_TOTAL,"pcs_total":config.TOTAL_PCS,
      "records_15min":len(steps),"records_hourly":len(hourly),"timetable_file":str(config.TIMETABLE_CSV.relative_to(config.PROJECT_ROOT)),
      "baseline_pc_energy_kwh":round(baseline_pc,6),"managed_pc_energy_kwh":round(managed_pc,6),
      "host_energy_kwh":round(host_energy,6),"managed_total_energy_kwh":round(managed_total,6),
      "net_savings_kwh":round(savings,6),"net_savings_percent":round(100*savings/baseline_total,2) if baseline_total else 0,
      "agent_actions":stats,"assumptions":{"active_w":sc.ACTIVE_POWER_W,"idle_w":sc.IDLE_POWER_W,"sleep_w":sc.SLEEP_POWER_W,
       "shutdown_w":sc.SHUTDOWN_POWER_W,"host_w":sc.HOST_POWER_W,"baseline_idle_share":sc.BASELINE_IDLE_SHARE,
       "note":"Illustrative simulation assumptions, not measured hardware values."}}
    if planner is not None:
        from wattson.llm_planner import LLM_WH_PER_1K_TOKENS
        metadata["llm_energy_kwh"]=round(llm_energy,6)
        metadata["planner"]={"planner":getattr(planner,"name",type(planner).__name__),"plans":len(plan_log),
            "plan_sources":dict(pd.Series([p["source"] for p in plan_log],dtype=object).value_counts()),
            "llm_calls":sum(p["calls"] for p in plan_log),"llm_tokens":llm_tokens,
            "llm_energy_kwh":round(llm_energy,6),"llm_wh_per_1k_tokens":LLM_WH_PER_1K_TOKENS,
            "llm_energy_label":"estimated (team assumption per 1,000 tokens)",
            **{k:sum(p[k] for p in plan_log) for k in ("proposed","allowed","needs_approval","blocked","issues")}}
        metadata["planner"]["plan_sources"]={str(k):int(v) for k,v in metadata["planner"]["plan_sources"].items()}
        metadata["planner"]["first_fallback_reason"]=next((p["first_issue"] for p in plan_log if p["source"]=="rule_fallback"),"")
    return SimulationResult(hourly,steps,metadata,workflow.audit_log,plan_log if planner is not None else None)

def save_simulation(result:SimulationResult,save_steps:bool=True):
    config.SIM_DATA_DIR.mkdir(parents=True,exist_ok=True)
    result.hourly.to_csv(sc.HOURLY_CSV,index=False)
    result.metadata and sc.METADATA_JSON.write_text(json.dumps(result.metadata,indent=2),encoding="utf-8")
    report=pd.DataFrame([{"metric":"Baseline PC energy","kwh":result.metadata["baseline_pc_energy_kwh"]},
      {"metric":"Wattson managed PC energy","kwh":result.metadata["managed_pc_energy_kwh"]},
      {"metric":"Wattson host energy","kwh":result.metadata["host_energy_kwh"]},
      *([{"metric":"Wattson LLM energy (estimated)","kwh":result.metadata["llm_energy_kwh"]}] if "llm_energy_kwh" in result.metadata else []),
      {"metric":"Wattson total energy","kwh":result.metadata["managed_total_energy_kwh"]},
      {"metric":"Net energy savings","kwh":result.metadata["net_savings_kwh"]}])
    report.to_csv(sc.ENERGY_REPORT_CSV,index=False)
    paths=[sc.HOURLY_CSV,sc.METADATA_JSON,sc.ENERGY_REPORT_CSV]
    if result.audit: pd.DataFrame(result.audit).to_csv(sc.AUDIT_CSV,index=False); paths.append(sc.AUDIT_CSV)
    if save_steps: result.steps.to_csv(sc.STEPS_CSV,index=False); paths.append(sc.STEPS_CSV)
    return paths
def print_summary(result):
    m=result.metadata
    print(f"SIMULATED ONLY | {m['labs']} labs | {m['student_pcs']} Student PCs | {m['admin_pcs']} Admin PCs")
    print(f"Duration: {m['calendar_days']} days x 24 hours | 15-minute intervals")
    print(f"Baseline: {m['baseline_pc_energy_kwh']:.3f} kWh | Wattson total incl. host: {m['managed_total_energy_kwh']:.3f} kWh")
    print(f"Net simulated savings: {m['net_savings_kwh']:.3f} kWh ({m['net_savings_percent']:.2f}%)")
    if "planner" in m:
        p=m["planner"]
        print(f"Planner: {p['planner']} | plans: {p['plan_sources']} | LLM calls {p['llm_calls']}, "
              f"tokens {p['llm_tokens']}, energy {p['llm_energy_kwh']} kWh (estimated)")
        if p["first_fallback_reason"]: print("WARNING: rule fallback used. First reason:",p["first_fallback_reason"])
def main():
    parser=argparse.ArgumentParser(description="Wattson software-only Virtual Environment simulator")
    parser.add_argument("--seed",type=int,default=sc.SIM_SEED); parser.add_argument("--days",type=int,default=sc.N_DAYS)
    parser.add_argument("--save-steps",action="store_true",default=False)
    parser.add_argument("--planner",choices=["none","rule","llm-replay","llm-live"],default="none",
                        help="none = legacy per-step agent; rule = offline day plans; llm-* = Claude day plans")
    parser.add_argument("--model",default=None,help="Claude model for llm-* planners (default claude-haiku-5-5)")
    args=parser.parse_args()
    if not config.TIMETABLE_CSV.exists():
        df,summary=load_and_process_timetables(); print("Processed timetable:",summary)
    from wattson.llm_planner import make_planner
    result=run_simulation(args.seed,args.days,planner=make_planner(args.planner,args.model)); print("Saved:",*save_simulation(result,args.save_steps),sep="\n"); print_summary(result)
if __name__=="__main__": main()
