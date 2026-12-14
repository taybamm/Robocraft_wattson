"""Endpoints of the Run agent page. They reuse instruction.py, plan_check.py and the approval center."""
from __future__ import annotations

from datetime import date, time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from wattson import config, sim_config
from wattson.approval_center import ApprovalCenter
from wattson.instruction import check as check_times, read_instruction
from wattson.plan_check import RUN_DB, check_lab, schedule_with, start_run
from wattson.schedule import LabSchedule

router = APIRouter(prefix="/agent", tags=["run agent"])
_run: dict | None = None            # the run that was started: lab, day and extra sessions


class Goal(BaseModel):
    goal: str


class Session(BaseModel):
    start: str
    end: str
    type: str = "exam"


class Plan(BaseModel):
    lab: str
    date: date
    time: time
    extra_sessions: list[Session] = []


class Decide(BaseModel):
    request_id: str
    approved: bool
    decided_by: str


class Login(BaseModel):
    pc_id: str


def _extra(plan: Plan) -> list[dict]:
    """Times sent by the browser are checked again here."""
    if plan.lab not in config.LAB_IDS:
        raise HTTPException(404, f"unknown lab {plan.lab}")
    try:
        return check_times([s.model_dump() for s in plan.extra_sessions])
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/options")
def options(lab: str | None = None, day: date | None = None):
    day = day or date.fromisoformat(sim_config.SIM_START_DATE)
    sessions = LabSchedule.from_csv().sessions_on(lab or config.LAB_IDS[0], day)
    return {"labs": list(config.LAB_IDS), "date": day.isoformat(),
            "classes": [f"{s // 60:02d}:{s % 60:02d} to {e // 60:02d}:{e % 60:02d}" for s, e in sessions]}


@router.post("/read")
def read(body: Goal):
    if not body.goal.strip():
        raise HTTPException(422, "Type an instruction first.")
    try:
        return {"extra_sessions": read_instruction(body.goal.strip())}
    except Exception as e:          # no key, no credit, no internet or unclear times: do nothing
        raise HTTPException(422, f"Could not read the instruction, so nothing was planned. {type(e).__name__}: {e}")


@router.post("/check")
def check(plan: Plan):
    return check_lab(plan.lab, plan.date, plan.time, _extra(plan))


def _state(center: ApprovalCenter) -> dict:
    audit = center.audit()
    done = {a["pc_id"] for a in audit if a["event"] == "virtual_action_executed"}
    return {"executed": len(done), "requests": center.requests(), "audit": audit}


def _center() -> ApprovalCenter:
    if _run is None:
        raise HTTPException(409, "Nothing has been started yet.")
    return ApprovalCenter(db_path=RUN_DB, schedule=schedule_with(_run["lab"], _run["day"], _run["extra"]))


@router.post("/start")
def start(plan: Plan):
    global _run
    extra = _extra(plan)
    center = start_run(plan.lab, plan.date, plan.time, extra)
    _run = {"lab": plan.lab, "day": plan.date, "extra": extra}
    return _state(center)


@router.post("/decide")
def decide(body: Decide):
    if not body.decided_by.strip():
        raise HTTPException(422, "Write your name: every decision is signed.")
    center = _center()
    try:
        center.decide(body.request_id, body.approved, body.decided_by.strip())
    except KeyError:
        raise HTTPException(404, f"unknown request {body.request_id}")
    except ValueError as e:
        raise HTTPException(422, str(e))
    return _state(center)


@router.post("/student-logs-in")
def student_logs_in(body: Login):
    center = _center()
    center.student_logs_in(body.pc_id)
    return _state(center)
