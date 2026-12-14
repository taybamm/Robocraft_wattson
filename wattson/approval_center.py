"""Approval center: a real person answers Class C requests (proposal step 4).

The simulated supervisor in the simulator answers at random. Here a technician decides instead,
through the dashboard (dashboard/app.py) or from code. Everything is stored in SQLite (data/approvals.db),
so decisions survive a restart.

Flow for one proposal:
  1. The policy reviews the proposal. ALLOW (Class A/B) -> executed at once (virtual).
     REQUIRE_APPROVAL (Class C) -> a request is stored with the PC ID, its state, the schedule context,
     the proposed action, the reason and the estimated energy impact. NO_ACTION -> refused, no request.
  2. The technician approves or rejects. A request expires one hour after it was made (proposal rule);
     rejection or no reply means no action.
  3. On approval the policy reviews again WITH the approval, then revalidates against the PC's latest
     state immediately before the (virtual) execution. A change, e.g. a student logging in, cancels it.

Time is a demo clock stored in the database, so expiry can be shown without waiting an hour.
Every PC, state and action here is virtual: no real computer is controlled.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from wattson import config, sim_config as sc
from wattson.models import PCState, power_watts
from wattson.policy import (DEFAULT_SETTINGS, Action, ApprovalInfo, PCReport, Verdict, can_execute,
                            review_proposal, revalidate_before_execution)
from wattson.schedule import LabSchedule
from wattson.virtual_lab import VirtualPC, build_virtual_labs

DB_PATH = config.DATA_DIR / "approvals.db"
DEMO_LAB = "7426"
DEMO_START = datetime(2026, 9, 6, 8, 30)          # Sunday; lab 7426 has a class 10:00-11:00
LABEL = "simulated (virtual PCs); decisions by a person"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS pcs (pc_id TEXT PRIMARY KEY, lab_id TEXT, state TEXT, task_interruptible INTEGER,
                                data_quality TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS requests (
    request_id TEXT PRIMARY KEY, pc_id TEXT, lab_id TEXT, action TEXT, safety_class TEXT,
    pc_state TEXT, schedule_context TEXT, reason TEXT, energy_kwh REAL, requested_at TEXT, expires_at TEXT,
    status TEXT, decided_at TEXT, decided_by TEXT, outcome TEXT);
CREATE TABLE IF NOT EXISTS audit (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, event TEXT, request_id TEXT,
                                  pc_id TEXT, detail TEXT);
"""


def _iso(t: datetime | None) -> str | None:
    return t.isoformat(timespec="minutes") if t else None


def _dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


class ApprovalCenter:
    def __init__(self, db_path: Path | str = DB_PATH, schedule: LabSchedule | None = None, seed: int = sc.SIM_SEED):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.schedule = schedule or LabSchedule.from_csv()
        self.inventory: dict[str, VirtualPC] = {p.pc_id: p for pcs in build_virtual_labs(seed).values() for p in pcs}
        with self._db() as db:
            db.executescript(SCHEMA)

    def _db(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    # ------------------------------------------------------------------ clock ----
    def now(self) -> datetime:
        with self._db() as db:
            row = db.execute("SELECT value FROM meta WHERE key='clock'").fetchone()
        return _dt(row["value"]) if row else DEMO_START

    def advance(self, minutes: int) -> datetime:
        t = self.now() + timedelta(minutes=int(minutes))
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('clock', ?)", (_iso(t),))
        self._log("clock_advanced", None, None, f"demo clock now {_iso(t)}")
        self.expire_overdue()
        return t

    # ------------------------------------------------------------------ PCs ----
    def set_pc(self, pc_id: str, state: PCState, task_interruptible: bool | None = None,
               data_quality: str = "ok", note: str = "") -> None:
        pc = self.inventory[pc_id]
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO pcs VALUES (?,?,?,?,?,?)",
                       (pc_id, pc.lab_id, json.dumps(asdict(state)),
                        None if task_interruptible is None else int(task_interruptible), data_quality, note))

    def pc_report(self, pc_id: str) -> PCReport:
        with self._db() as db:
            row = db.execute("SELECT * FROM pcs WHERE pc_id=?", (pc_id,)).fetchone()
        if row is None:
            raise KeyError(f"{pc_id} is not part of the demo")
        ti = row["task_interruptible"]
        return PCReport(pc=self.inventory[pc_id], state=PCState(**json.loads(row["state"])),
                        data_quality=row["data_quality"], last_heartbeat=self.now(),
                        task_interruptible=None if ti is None else bool(ti))

    def pcs(self) -> list[dict]:
        with self._db() as db:
            rows = db.execute("SELECT * FROM pcs ORDER BY pc_id").fetchall()
        out = []
        for r in rows:
            s = json.loads(r["state"])
            pc = self.inventory[r["pc_id"]]
            out.append({"pc_id": r["pc_id"], "power_state": s["power_state"], "status": s["status"],
                        "user_logged_in": s["user_logged_in"], "long_task": s["long_task_running"],
                        "task_interruptible": r["task_interruptible"], "wake_on_lan": pc.wol_verified,
                        "admin": pc.is_admin_pc, "protected": pc.is_protected, "note": r["note"]})
        return out

    def student_logs_in(self, pc_id: str) -> None:
        """Demo event: someone starts using the PC (an approved action on it must now be cancelled)."""
        self.set_pc(pc_id, PCState("on", "in_use", user_logged_in=True), note="a student logged in")
        self._log("pc_state_changed", None, pc_id, "a student logged in")

    # ------------------------------------------------------------------ proposals ----
    def _energy_estimate(self, report: PCReport, now: datetime) -> float:
        """kWh saved by switching the PC off from now until its next session (or closing time)."""
        nxt = self.schedule.next_session_start(report.pc.lab_id, now)
        close = now.replace(hour=config.CLOSE_HOUR, minute=0)
        later = [t for t in (nxt, close) if t is not None and t > now]
        until = min(later) if later else now
        hours = max(0.0, (until - now).total_seconds() / 3600)
        return round(power_watts(report.state) * hours / 1000, 4)

    def _context(self, lab_id: str, now: datetime) -> str:
        active = self.schedule.active_sessions(lab_id, now)
        nxt = self.schedule.next_session_start(lab_id, now)
        parts = ["a class is running now" if active else "no class now"]
        parts.append(f"next class {nxt:%a %H:%M}" if nxt else "no upcoming class")
        return f"Lab {lab_id}: " + "; ".join(parts)

    def propose(self, pc_id: str, action: Action, proposer: str = "Wattson planner") -> dict:
        """Run one proposal through the policy. Returns what happened."""
        now, report = self.now(), self.pc_report(pc_id)
        d = review_proposal(report, now, self.schedule, action)
        result = {"pc_id": pc_id, "action": action.value, "safety_class": d.safety_class.value,
                  "verdict": d.decision.value, "reason": d.reason, "request_id": None, "executed": False}
        self._log("proposal_reviewed", None, pc_id, f"{proposer}: {action.value} -> {d.decision.value} "
                                                    f"(Class {d.safety_class.value}): {d.reason}")
        if can_execute(d):                                            # Class A/B: no approval needed
            result["executed"] = self._execute(pc_id, d, report, now, None, None)
        elif d.decision == Verdict.REQUIRE_APPROVAL:                  # Class C: ask a person
            rid = f"REQ-{now:%Y%m%d-%H%M}-{pc_id}"
            with self._db() as db:
                db.execute("INSERT OR REPLACE INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (rid, pc_id, report.pc.lab_id, action.value, d.safety_class.value,
                            f"{report.state.power_state}/{report.state.status}"
                            + (", long task running" if report.state.long_task_running else "")
                            + ("" if report.pc.wol_verified else ", Wake-on-LAN not verified"),
                            self._context(report.pc.lab_id, now), d.reason, self._energy_estimate(report, now),
                            _iso(now), _iso(now + DEFAULT_SETTINGS.approval_valid_for), "pending",
                            None, None, None))
            self._log("approval_requested", rid, pc_id, d.reason)
            result["request_id"] = rid
        return result

    def _execute(self, pc_id, decision, report, now, approval, request_id) -> bool:
        latest = self.pc_report(pc_id)                                # re-read the PC just before acting
        check = revalidate_before_execution(decision, latest, now, self.schedule, approval)
        if not can_execute(check):
            self._log("execution_cancelled", request_id, pc_id, check.reason)
            return False
        new = {"SLEEP": PCState("sleep", "sleep"), "SHUTDOWN": PCState("shutdown", "shutdown"),
               "WAKE_BEFORE_SCHEDULED_USE": PCState("on", "idle")}[check.approved_action.value]
        self.set_pc(pc_id, new, note=f"{check.approved_action.value} executed (virtual)")
        self._log("virtual_action_executed", request_id, pc_id, check.reason)
        return True

    # ------------------------------------------------------------------ requests ----
    def expire_overdue(self) -> list[str]:
        now = self.now()
        with self._db() as db:
            rows = db.execute("SELECT request_id, pc_id FROM requests WHERE status='pending' AND expires_at<=?",
                              (_iso(now),)).fetchall()
            for r in rows:
                db.execute("UPDATE requests SET status='expired', outcome=? WHERE request_id=?",
                           ("no reply within one hour: no action", r["request_id"]))
        for r in rows:
            self._log("approval_expired", r["request_id"], r["pc_id"], "no reply within one hour: no action")
        return [r["request_id"] for r in rows]

    def requests(self, status: str | None = None) -> list[dict]:
        self.expire_overdue()
        q, args = "SELECT * FROM requests", ()
        if status:
            q, args = q + " WHERE status=?", (status,)
        with self._db() as db:
            return [dict(r) for r in db.execute(q + " ORDER BY requested_at, request_id", args).fetchall()]

    def decide(self, request_id: str, approved: bool, by: str) -> dict:
        """A person's answer. Approval still goes through the policy and a revalidation."""
        by = (by or "").strip()
        if not by:
            raise ValueError("the person deciding must be named (audit log)")
        self.expire_overdue()
        now = self.now()
        with self._db() as db:
            req = db.execute("SELECT * FROM requests WHERE request_id=?", (request_id,)).fetchone()
        if req is None:
            raise KeyError(request_id)
        if req["status"] != "pending":
            return {"request_id": request_id, "status": req["status"], "executed": False,
                    "outcome": f"not pending (already {req['status']})"}
        pc_id, action = req["pc_id"], Action(req["action"])
        if not approved:
            status, outcome, executed = "rejected", f"rejected by {by}: no action", False
            self._log("approval_rejected", request_id, pc_id, outcome)
        else:
            self._log("approval_approved", request_id, pc_id, f"approved by {by}")
            approval = ApprovalInfo(device_id=pc_id, action=action, requested_at=_dt(req["requested_at"]),
                                    response="approved", responded_at=now)
            report = self.pc_report(pc_id)
            d = review_proposal(report, now, self.schedule, action, approval)
            if can_execute(d):
                executed = self._execute(pc_id, d, report, now, approval, request_id)
            else:                                                    # the PC changed since the request
                self._log("execution_cancelled", request_id, pc_id, d.reason)
                executed = False
            status = "executed" if executed else "approved_not_executed"
            outcome = (f"approved by {by}; {action.value} executed (virtual)" if executed else
                       f"approved by {by}, but the policy cancelled it: {self._last_reason(pc_id) or d.reason}")
        with self._db() as db:
            db.execute("UPDATE requests SET status=?, decided_at=?, decided_by=?, outcome=? WHERE request_id=?",
                       (status, _iso(now), by, outcome, request_id))
        return {"request_id": request_id, "status": status, "executed": executed, "outcome": outcome}

    # ------------------------------------------------------------------ audit ----
    def _log(self, event, request_id, pc_id, detail) -> None:
        with self._db() as db:
            db.execute("INSERT INTO audit (ts, event, request_id, pc_id, detail) VALUES (?,?,?,?,?)",
                       (_iso(self.now()), event, request_id, pc_id, detail))

    def _last_reason(self, pc_id) -> str | None:
        with self._db() as db:
            r = db.execute("SELECT detail FROM audit WHERE pc_id=? AND event='execution_cancelled' "
                           "ORDER BY id DESC LIMIT 1", (pc_id,)).fetchone()
        return r["detail"] if r else None

    def audit(self) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM audit ORDER BY id").fetchall()]

    # ------------------------------------------------------------------ demo ----
    def reset_demo(self, lab_id: str = DEMO_LAB, start: datetime = DEMO_START) -> list[dict]:
        """Clear everything and play the demo scenario: one proposal per kind of case."""
        with self._db() as db:
            for t in ("meta", "pcs", "requests", "audit"):
                db.execute(f"DELETE FROM {t}")
            db.execute("INSERT INTO meta VALUES ('clock', ?)", (_iso(start),))
        lab = [p for p in self.inventory.values() if p.lab_id == lab_id]
        students = [p for p in lab if not p.is_admin_pc and not p.is_protected]
        no_wol = [p for p in students if not p.wol_verified]
        wol = [p for p in students if p.wol_verified]
        admin = next(p for p in lab if p.is_admin_pc)
        if len(no_wol) < 2 or len(wol) < 5:
            raise ValueError(f"lab {lab_id} cannot host the demo")
        long_ok = PCState("on", "idle", task_running=True, long_task_running=True)
        # Four Class C requests, so approve / reject / cancelled by revalidation / expired can all be shown.
        cases = [
            (no_wol[0], PCState("on", "idle"), None, "idle, no Wake-on-LAN", Action.SHUTDOWN),
            (no_wol[1], PCState("on", "idle"), None, "idle, no Wake-on-LAN", Action.SHUTDOWN),
            (wol[0], long_ok, True, "long task that may be interrupted", Action.SHUTDOWN),
            (wol[4], long_ok, True, "long task that may be interrupted", Action.SHUTDOWN),
            (wol[1], PCState("on", "idle", task_running=True, long_task_running=True), False,
             "long task that must not be interrupted", Action.SHUTDOWN),
            (wol[2], PCState("on", "idle"), None, "idle, Wake-on-LAN verified", Action.SHUTDOWN),
            (wol[3], PCState("on", "idle"), None, "idle", Action.SLEEP),
            (admin, PCState("on", "idle", locked_or_protected=True), None, "instructor PC", Action.SHUTDOWN),
        ]
        results = []
        for pc, state, interruptible, note, action in cases:
            self.set_pc(pc.pc_id, state, interruptible, note=note)
        for pc, _state, _i, note, action in cases:
            results.append({**self.propose(pc.pc_id, action, proposer="Demo scenario (scripted, not a planner output)"),
                            "case": note})
        return results


if __name__ == "__main__":
    center = ApprovalCenter()
    for r in center.reset_demo():
        print(f"{r['pc_id']:10} {r['case']:40} {r['action']:9} -> {r['verdict']:16} Class {r['safety_class']}"
              f"{'  executed' if r['executed'] else ''}{'  ' + r['request_id'] if r['request_id'] else ''}")
