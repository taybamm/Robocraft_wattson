"""Simulated laboratory dataset (proposal Section 05): 60 working days, CSV loaded into SQLite.

Runs 12 weeks (84 calendar days = 60 working days, Sunday-Thursday) of the virtual labs with Wattson's
day plans (rule planner, offline and free), then writes data/sim/wattson_sim.db with these tables:
  pc_status_hourly   hourly state and energy of every PC (all 24 h, so closed hours are included)
  agent_audit_log    every plan, policy decision, approval, executed action, alert
  daily_summary      the daily report rows (wattson.report)
  alerts             wake failures, PCs not ready at class start, morning-report flags
  weekly_results     no control vs Wattson per week, with violations and PCs not ready
  timetable          the synthetic weekly timetable
  metadata           run parameters and assumptions (JSON text)
It also runs the three-way comparison over the same 12 weeks (data/sim/three_way_comparison_12weeks.json).

    python -m wattson.dataset            # about 5 minutes
Everything is SIMULATED; no real device is read or controlled.
"""
from __future__ import annotations

import argparse
import json
import sqlite3

import pandas as pd

from wattson import config, sim_config as sc
from wattson.compare import _inventory, _not_ready, count_violations, run_comparison
from wattson.llm_planner import RulePlanner
from wattson.report import build_daily_report
from wattson.simulator import run_simulation

DB_PATH = config.SIM_DATA_DIR / "wattson_sim.db"
WEEKS = 12


def weekly_results(result, seed: int) -> pd.DataFrame:
    steps = result.steps
    week = (pd.to_datetime(steps.timestamp) - pd.Timestamp(sc.SIM_START_DATE)).dt.days // 7 + 1
    audit = pd.DataFrame(result.audit)
    audit_week = (pd.to_datetime(audit.timestamp) - pd.Timestamp(sc.SIM_START_DATE)).dt.days // 7 + 1
    inv = _inventory(seed)
    host = sc.HOST_POWER_W * 24 * 7 / 1000
    rows = []
    for w, s in steps.groupby(week):
        base, managed = s.baseline_energy_kwh.sum(), s.managed_energy_kwh.sum()
        viol = count_violations(s, audit[audit_week == w].to_dict("records"), inv)["total"]
        rows.append({"week": int(w), "no_control_kwh": round(base, 3), "wattson_total_kwh": round(managed + host, 3),
                     "net_saving_kwh": round(base - managed - host, 3),
                     "net_saving_percent": round(100 * (base - managed - host) / base, 2),
                     "safety_violations": viol,
                     "pcs_not_ready_wattson": _not_ready(s, "power_state"),
                     "pcs_not_ready_no_control": _not_ready(s, "baseline_power_state"),
                     "energy_label": "simulated"})
    return pd.DataFrame(rows)


def build(weeks: int = WEEKS, seed: int = sc.SIM_SEED, with_comparison: bool = True) -> dict:
    days = weeks * 7
    result = run_simulation(seed, days, planner=RulePlanner())
    rep = build_daily_report(result)
    weekly = weekly_results(result, seed)
    hourly = result.hourly.copy()
    open_rows = int(hourly.lab_open.astype(bool).sum()) if "lab_open" in hourly else None
    meta = {**result.metadata, "weeks": weeks, "working_days": weeks * len(config.OPEN_DAYS),
            "hourly_records_all_hours": len(hourly), "hourly_records_opening_hours": open_rows,
            "planner_note": "Wattson day plans from the offline rule planner (no API calls)."}
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()                                       # generated file, rebuilt every run
    with sqlite3.connect(DB_PATH) as db:
        for name, frame in [("pc_status_hourly", hourly), ("agent_audit_log", pd.DataFrame(result.audit)),
                            ("daily_summary", rep["summary"]), ("alerts", rep["alerts"]),
                            ("weekly_results", weekly), ("timetable", pd.read_csv(config.TIMETABLE_CSV))]:
            frame = frame.copy()
            for c in frame.columns:
                if frame[c].dtype == object or str(frame[c].dtype).startswith(("datetime", "boolean")):
                    frame[c] = frame[c].astype(str)
            frame.to_sql(name, db, index=False)
        db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        db.executemany("INSERT INTO metadata VALUES (?, ?)",
                       [(k, json.dumps(v, default=str)) for k, v in meta.items()])
        db.execute("CREATE INDEX idx_hourly_pc ON pc_status_hourly(pc_id, timestamp)")
    weekly.to_csv(config.SIM_DATA_DIR / "weekly_results_12weeks.csv", index=False)
    out = {"db": str(DB_PATH), "weekly": weekly, "meta": meta}
    if with_comparison:
        table, details = run_comparison(days, seed, "rule")
        details["note"] = f"{weeks} weeks ({weeks * 5} working days), rule day plans (offline)."
        (config.SIM_DATA_DIR / "three_way_comparison_12weeks.json").write_text(
            json.dumps({**details, "table": table.to_dict("records")}, indent=2, default=str), encoding="utf-8")
        table.to_csv(config.SIM_DATA_DIR / "three_way_comparison_12weeks.csv", index=False)
        out["comparison"] = table
    return out


def main():
    ap = argparse.ArgumentParser(description="Build the 60-working-day simulated dataset (SQLite)")
    ap.add_argument("--weeks", type=int, default=WEEKS)
    ap.add_argument("--seed", type=int, default=sc.SIM_SEED)
    ap.add_argument("--no-comparison", action="store_true")
    a = ap.parse_args()
    out = build(a.weeks, a.seed, not a.no_comparison)
    print("Saved:", out["db"])
    m = out["meta"]
    print(f"{m['working_days']} working days | {m['pcs_total']} PCs | hourly records: {m['hourly_records_all_hours']:,} "
          f"(opening hours {m['hourly_records_opening_hours']:,})")
    w = out["weekly"]
    print(w.to_string(index=False))
    print(f"Net saving per week: mean {w.net_saving_kwh.mean():.2f} kWh, min {w.net_saving_kwh.min():.2f}, "
          f"max {w.net_saving_kwh.max():.2f}; violations total {int(w.safety_violations.sum())}")
    if "comparison" in out:
        print(out["comparison"][["arm", "net_saving_kwh", "net_saving_percent", "safety_violations",
                                 "pcs_not_ready_at_class_start", "approval_requests"]].to_string(index=False))


if __name__ == "__main__":
    main()
