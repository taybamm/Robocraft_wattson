"""Backend service (FastAPI) over the approval center and the reports. Virtual PCs only.

    .venv\\Scripts\\python.exe -m uvicorn wattson.api:app --port 8000      # docs at http://localhost:8000/docs

The administrator (or the dashboard, or a phone) can list Class C requests and approve or reject them;
every decision still goes through the safety policy and a revalidation before any (virtual) action.
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from wattson import web_data
from wattson.agent_api import router as agent_router

from wattson.approval_center import DB_PATH, ApprovalCenter
from wattson.report import REPORT_DIR

app = FastAPI(title="Wattson", description="Energy agent for computer labs. SIMULATED: virtual PCs only.",
              version="0.2")
_center: ApprovalCenter | None = None


def center() -> ApprovalCenter:
    global _center
    if _center is None:
        _center = ApprovalCenter(Path(os.environ.get("WATTSON_APPROVALS_DB", DB_PATH)))
        if not _center.pcs():
            _center.reset_demo()
    return _center


class Decision(BaseModel):
    decided_by: str


@app.get("/health")
def health():
    return {"status": "ok", "label": "simulated", "demo_clock": center().now().isoformat()}


@app.get("/requests")
def list_requests(status: str | None = None):
    return center().requests(status)


@app.post("/requests/{request_id}/approve")
def approve(request_id: str, body: Decision):
    return _decide(request_id, True, body.decided_by)


@app.post("/requests/{request_id}/reject")
def reject(request_id: str, body: Decision):
    return _decide(request_id, False, body.decided_by)


def _decide(request_id: str, approved: bool, by: str):
    try:
        return center().decide(request_id, approved, by)
    except KeyError:
        raise HTTPException(404, f"unknown request {request_id}")
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/pcs")
def pcs():
    return center().pcs()


@app.get("/audit")
def audit():
    return center().audit()


@app.get("/reports")
def reports():
    return sorted(p.stem.replace("daily_report_", "") for p in REPORT_DIR.glob("daily_report_*.md"))


@app.get("/reports/{date}")
def report(date: str):
    p = REPORT_DIR / f"daily_report_{date}.md"
    if not p.exists():
        raise HTTPException(404, f"no report for {date}; run python -m wattson.report")
    return {"date": date, "markdown": p.read_text(encoding="utf-8")}


@app.get("/alerts")
def alerts(date: str | None = None):
    p = REPORT_DIR / "alerts.csv"
    if not p.exists():
        return []
    a = pd.read_csv(p)
    if date:
        a = a[a.date == date]
    return a.fillna("").to_dict("records")


# ---------------------------------------------------------------- demo controls (web interface) ----
class Advance(BaseModel):
    minutes: int = 15


@app.post("/demo/reset")
def demo_reset():
    """Clear the approval demo and play the scripted scenario again (4 Class C requests in lab 7426)."""
    return center().reset_demo()


@app.post("/demo/advance")
def demo_advance(body: Advance):
    if not 1 <= body.minutes <= 240:
        raise HTTPException(422, "minutes must be between 1 and 240")
    return {"demo_clock": center().advance(body.minutes).isoformat(), "expired": center().expire_overdue()}


@app.post("/pcs/{pc_id}/student-logs-in")
def student_logs_in(pc_id: str):
    """Demo event: someone starts using the PC, so an approved action on it must be cancelled."""
    try:
        center().pc_report(pc_id)
    except KeyError:
        raise HTTPException(404, f"{pc_id} is not part of the demo")
    center().student_logs_in(pc_id)
    return {"pc_id": pc_id, "state": "in use"}


# ---------------------------------------------------------------- read-only data (web interface) ----
def _or_404(fn, *args):
    try:
        return fn(*args)
    except KeyError:
        raise HTTPException(404, f"no simulated data for {args[0]}")


@app.get("/days")
def days():
    return {"overview": web_data.dates(), "reports": web_data.summary_dates()}


@app.get("/overview/{date}")
def overview(date: str):
    return _or_404(web_data.overview, date)


@app.get("/summary/{date}")
def summary(date: str):
    return _or_404(web_data.summary, date)


@app.get("/comparison")
def comparison():
    return web_data.comparison()


@app.get("/plans")
def plans(date: str | None = None, lab: str | None = None):
    return web_data.plans(date, lab)


# ---------------------------------------------------------------- the web interface itself ----
app.include_router(agent_router)

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
if WEB_DIR.exists():
    app.mount("/ui", StaticFiles(directory=WEB_DIR, html=True), name="ui")

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/ui/")
