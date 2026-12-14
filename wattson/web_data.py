"""Read-only data for the web interface (web/). Everything here is SIMULATED and comes from files the
simulator and the report already wrote; nothing is recomputed and no PC is controlled.

    overview(date)   every PC of the six labs, hour by hour, plus classes and Wattson's actions that day
    summary(date)    the daily report as numbers (per lab and totals), with the alerts
    comparison()     the 12-week three-way comparison and the seed check
    plans()          the recorded Claude day plans (data/llm_plans)
"""
from __future__ import annotations

import json
from datetime import date as Date
from functools import lru_cache

import pandas as pd

from wattson import config, sim_config as sc
from wattson.llm_planner import LLM_WH_PER_1K_TOKENS, PLAN_CACHE_DIR
from wattson.report import REPORT_DIR
from wattson.schedule import LabSchedule

HOURLY_CSV = config.SIM_DATA_DIR / "pc_status_hourly.csv"
AUDIT_CSV = config.SIM_DATA_DIR / "agent_audit_log.csv"
SUMMARY_CSV = REPORT_DIR / "daily_summary.csv"
ALERTS_CSV = REPORT_DIR / "alerts.csv"
COMPARISON_12W = config.SIM_DATA_DIR / "three_way_comparison_12weeks.json"
SEEDS_CSV = config.SIM_DATA_DIR / "seed_robustness_12weeks.csv"
FIRST_HOUR, LAST_HOUR = 7, 17
LABEL = "simulated"

# one letter per PC and hour, so a whole day fits in a small response
#   r off · s asleep · u in use · i on and idle · p protected (admin / instructor / locked) · x status unknown
STATE_CODES = {"r": "off", "s": "asleep", "u": "in use", "i": "on, idle", "p": "protected", "x": "unknown"}
ACTION_WORDS = {"SHUTDOWN": "Shut down", "SLEEP": "Put to sleep", "WAKE_BEFORE_SCHEDULED_USE": "Woke before class"}


@lru_cache(maxsize=1)
def _hourly() -> pd.DataFrame:
    d = pd.read_csv(HOURLY_CSV, parse_dates=["timestamp"], dtype={"lab_id": str})
    d["date"] = d.timestamp.dt.date.astype(str)
    d["hour"] = d.timestamp.dt.hour
    return d


@lru_cache(maxsize=1)
def _schedule() -> LabSchedule:
    return LabSchedule.from_csv()


def _code(r) -> str:
    if r.power_state == "unknown" or r.status == "unknown":
        return "x"
    if r.is_instructor_pc or r.is_admin_pc or r.locked_or_protected:
        return "u" if r.status == "in_use" else "p"
    if r.power_state == "shutdown":
        return "r"
    if r.power_state == "sleep":
        return "s"
    return "u" if r.status == "in_use" else "i"


def dates() -> list[str]:
    """Days with hourly PC data (open days only)."""
    d = _hourly()
    open_days = d[d.lab_open.astype(bool)].date.unique()
    return sorted(open_days)


def _hm(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def overview(day: str) -> dict:
    d = _hourly()
    d = d[(d.date == day) & d.hour.between(FIRST_HOUR, LAST_HOUR)]
    if d.empty:
        raise KeyError(day)
    d = d.assign(code=[_code(r) for r in d.itertuples()])
    labs = []
    for lab, g in d.groupby("lab_id"):
        g = g.sort_values(["is_instructor_pc", "pc_id"])
        pcs = g.drop_duplicates("pc_id")
        hours = ["".join(h.code) for _, h in g.groupby("hour")]
        classes = [{"start": _hm(s), "end": _hm(e), "students": n, "course": c}
                   for s, e, n, c, *_ in _schedule().session_details_on(lab, Date.fromisoformat(day))]
        labs.append({"lab_id": lab, "pcs": [{"pc_id": p.pc_id, "instructor": bool(p.is_instructor_pc),
                                              "admin": bool(p.is_admin_pc), "wake_on_lan": bool(p.wol_verified)}
                                             for p in pcs.itertuples()],
                     "hours": hours, "classes": classes})
    base = d.assign(on=d.baseline_power_state.eq("on")).groupby("hour").on.sum()
    return {"date": day, "label": LABEL, "first_hour": FIRST_HOUR, "codes": STATE_CODES, "labs": labs,
            "pcs_total": int(d.pc_id.nunique()),
            "without_wattson_on": [int(base.get(h, 0)) for h in range(FIRST_HOUR, LAST_HOUR + 1)],
            "actions": actions(day)}


def actions(day: str) -> list[dict]:
    """Wattson's executed (virtual) power actions that day, grouped by time, lab and action."""
    if not AUDIT_CSV.exists():
        return []
    a = pd.read_csv(AUDIT_CSV, dtype={"pc_id": str})
    a = a[a.timestamp.str.startswith(day) & a.event.eq("virtual_action_executed")]
    if a.empty:
        return []
    a = a.assign(lab_id=a.pc_id.str[:4], time=a.timestamp.str[11:16])
    g = a.groupby(["time", "lab_id", "action"]).size().reset_index(name="pcs")
    return [{"time": r.time, "lab_id": r.lab_id, "action": r.action, "pcs": int(r.pcs),
             "text": f"{ACTION_WORDS.get(r.action, r.action)} {r.pcs} PC{'s' if r.pcs > 1 else ''} in {r.lab_id}"}
            for r in g.itertuples()]


def summary(day: str) -> dict:
    s = pd.read_csv(SUMMARY_CSV, dtype={"lab_id": str})
    s = s[s.date == day]
    if s.empty:
        raise KeyError(day)
    al = pd.read_csv(ALERTS_CSV, dtype={"lab_id": str}) if ALERTS_CSV.exists() else pd.DataFrame(columns=["date", "type"])
    al = al[al.date == day]
    tokens = int(s.llm_tokens.sum())
    host = sc.HOST_POWER_W * 24 / 1000
    llm = tokens / 1000 * LLM_WH_PER_1K_TOKENS / 1000
    base, managed = float(s.baseline_kwh.sum()), float(s.managed_pc_kwh.sum())
    labs = [{"lab_id": r.lab_id, "baseline_kwh": r.baseline_kwh, "managed_kwh": r.managed_pc_kwh,
             "saving_kwh": r.pc_saving_kwh, "executed": int(r.executed_shutdown + r.executed_sleep + r.executed_wake),
             "not_ready": int(r.pcs_not_ready_at_class_start), "flagged": int(r.pcs_flagged_morning_report)}
            for r in s.itertuples()]
    return {"date": day, "label": LABEL, "planner": str(s.planner_source.iloc[0]),
            "baseline_kwh": round(base, 3), "managed_kwh": round(managed, 3),
            "host_kwh": round(host, 3), "llm_kwh": round(llm, 4), "llm_tokens": tokens,
            "net_saving_kwh": round(base - managed - host - llm, 3),
            "not_ready": int(s.pcs_not_ready_at_class_start.sum()), "flagged": int(s.pcs_flagged_morning_report.sum()),
            "left_for_technician": int(s.left_for_technician.sum()),
            "manual_shutdowns_without_wattson": int(s.manual_shutdowns_without_wattson.sum()),
            "wake_failed": int((al.type == "wake_failed").sum()),
            "executed": {"sleep": int(s.executed_sleep.sum()), "shutdown": int(s.executed_shutdown.sum()),
                         "wake": int(s.executed_wake.sum())},
            "labs": labs, "alerts": al.fillna("").to_dict("records")}


def summary_dates() -> list[str]:
    return sorted(pd.read_csv(SUMMARY_CSV).date.unique()) if SUMMARY_CSV.exists() else []


def comparison() -> dict:
    d = json.loads(COMPARISON_12W.read_text(encoding="utf-8"))
    seeds = pd.read_csv(SEEDS_CSV).to_dict("records") if SEEDS_CSV.exists() else []
    return {"label": LABEL, "days": d["days"], "seed": d["seed"], "planner": d["planner"],
            "no_control_kwh": d["no_control_kwh"], "table": d["table"], "seeds": seeds,
            "violations_fixed_rule": d["violations_fixed_rule_managed_only"],
            "violations_fixed_rule_every_pc": d["violations_fixed_rule"],
            "definitions": d.get("definitions", {})}


def plans(day: str | None = None, lab: str | None = None) -> list[dict]:
    out = []
    for f in sorted(PLAN_CACHE_DIR.glob("*.json")):
        r = json.loads(f.read_text(encoding="utf-8"))
        if (day and r.get("date") != day) or (lab and r.get("lab_id") != lab):
            continue
        u = r.get("usage", {})
        out.append({"file": f.name, "model": r.get("model"), "lab_id": r.get("lab_id"), "date": r.get("date"),
                    "summary": r.get("plan", {}).get("summary", ""), "pcs": r.get("plan", {}).get("pcs", []),
                    "tool_calls": r.get("tool_calls", []),
                    "tokens": sum(int(u.get(k, 0)) for k in ("input_tokens", "output_tokens",
                                                             "cache_read_input_tokens", "cache_creation_input_tokens"))})
    return out
