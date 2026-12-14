"""Daily energy report and alerts for the IT administrator (proposal step 6: generate_energy_report).

For every simulated day and lab the report separates
  * what the planner (Claude or the rule planner) PROPOSED,
  * what the safety policy ALLOWED,
  * what a human APPROVED (Class C),
  * what was actually EXECUTED,
and lists the alerts (failed wake-ups, PCs not ready at class start), the PCs flagged for the morning report
(unknown, stale or conflicting status), the end-of-day work left for the technician, and the energy per lab
and per PC. Every energy value carries its label: simulated, or estimated for the LLM's own energy.

    python -m wattson.report --days 7 --planner llm-replay --model claude-haiku-5-5

Outputs in data/reports/: daily_report_<date>.md (one per day), daily_summary.csv (one row per lab and day),
pc_energy_daily.csv (one row per PC and day) and alerts.csv.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from wattson import config, sim_config as sc
from wattson.simulator import SimulationResult, run_simulation

REPORT_DIR = config.DATA_DIR / "reports"


def _not_ready_rows(steps: pd.DataFrame) -> pd.DataFrame:
    """Class starts where the PC was not on in the step before (same rule as compare._not_ready)."""
    s = steps.sort_values(["pc_id", "timestamp"], kind="stable")
    state = s["power_state"].where(s["power_state"] != "unknown").groupby(s.pc_id, sort=False).ffill()
    status = s["status"].where(s["status"] != "unknown").groupby(s.pc_id, sort=False).ffill()
    prev = state.groupby(s.pc_id, sort=False).shift(1).fillna("shutdown")
    prev_status = status.groupby(s.pc_id, sort=False).shift(1).fillna("")
    mask = (status == "in_use") & (prev_status != "in_use") & (prev != "on")
    return s.loc[mask, ["timestamp", "lab_id", "pc_id"]]


def _audit_frame(result: SimulationResult) -> pd.DataFrame:
    a = pd.DataFrame(result.audit or [])
    if a.empty:
        return pd.DataFrame(columns=["timestamp", "event", "pc_id", "lab_id", "date"])
    a["timestamp"] = pd.to_datetime(a.timestamp)
    a["date"] = a.timestamp.dt.date.astype(str)
    if "lab_id" not in a:
        a["lab_id"] = None
    a["lab_id"] = a.lab_id.where(a.lab_id.notna(), a.get("pc_id", pd.Series(dtype=str)).astype(str).str[:4])
    return a


def build_daily_report(result: SimulationResult) -> dict[str, pd.DataFrame]:
    steps = result.steps.copy()
    steps["date"] = pd.to_datetime(steps.timestamp).dt.date.astype(str)
    a = _audit_frame(result)
    keys = ["date", "lab_id"]

    energy = steps.groupby(keys).agg(baseline_kwh=("baseline_energy_kwh", "sum"),
                                     managed_pc_kwh=("managed_energy_kwh", "sum")).reset_index()
    energy["pc_saving_kwh"] = energy.baseline_kwh - energy.managed_pc_kwh

    def count(event, col="n", extra=None):
        sub = a[a.event == event] if "event" in a else a.iloc[0:0]
        if extra is not None and not sub.empty:
            sub = sub[extra(sub)]
        return sub.groupby(keys).size().rename(col)

    plans = pd.DataFrame(result.plans or [])
    if not plans.empty:
        plans = plans.rename(columns={"date": "date"})
        funnel = plans.groupby(keys)[["proposed", "allowed", "needs_approval", "blocked", "tokens"]].sum()
        funnel = funnel.rename(columns={"proposed": "planner_proposed", "allowed": "policy_allowed",
                                        "needs_approval": "policy_needs_approval", "blocked": "policy_blocked",
                                        "tokens": "llm_tokens"})
        funnel["planner_source"] = plans.groupby(keys)["source"].first()
    else:
        funnel = pd.DataFrame()

    executed = a[a.event == "virtual_action_executed"] if "event" in a else a
    exec_counts = executed.pivot_table(index=keys, columns="action", values="event", aggfunc="count",
                                       fill_value=0) if not executed.empty else pd.DataFrame()
    exec_counts = exec_counts.rename(columns={"SLEEP": "executed_sleep", "SHUTDOWN": "executed_shutdown",
                                              "WAKE_BEFORE_SCHEDULED_USE": "executed_wake"})

    eod = a[a.event == "end_of_day_plan"].set_index(keys)[
        ["manual_shutdowns_without_wattson", "shutdowns_by_wattson", "left_for_technician"]] \
        if "event" in a and (a.event == "end_of_day_plan").any() else pd.DataFrame()

    nr = _not_ready_rows(steps)
    nr["date"] = pd.to_datetime(nr.timestamp).dt.date.astype(str)
    opening = steps[steps.lab_open.astype(bool)]
    flagged = opening[opening.data_quality != "ok"]

    parts = [count("approval_requested", "approval_requests"), count("approval_approved", "human_approved"),
             count("approval_rejected", "human_rejected"), count("approval_expired", "approval_expired"),
             count("wake_verify_failed", "wake_retries"), count("alert_wake_failed", "alert_wake_failed"),
             nr.groupby(keys).size().rename("pcs_not_ready_at_class_start"),
             flagged.groupby(keys).pc_id.nunique().rename("pcs_flagged_morning_report")]
    summary = energy.set_index(keys)
    for extra in [funnel, exec_counts, eod, *parts]:
        if extra is not None and len(extra):
            summary = summary.join(extra, how="left")
    summary = summary.fillna(0).reset_index()
    for c in summary.columns:
        if c not in ("date", "lab_id", "planner_source") and c.endswith(("_kwh",)) is False:
            try:
                summary[c] = summary[c].astype(int)
            except (ValueError, TypeError):
                pass
    for c in ("baseline_kwh", "managed_pc_kwh", "pc_saving_kwh"):
        summary[c] = summary[c].round(3)
    summary["energy_label"] = "simulated"

    pc_energy = steps.groupby(["date", "lab_id", "pc_id"]).agg(
        baseline_kwh=("baseline_energy_kwh", "sum"), managed_kwh=("managed_energy_kwh", "sum")).reset_index()
    pc_energy["saving_kwh"] = (pc_energy.baseline_kwh - pc_energy.managed_kwh).round(4)
    pc_energy[["baseline_kwh", "managed_kwh"]] = pc_energy[["baseline_kwh", "managed_kwh"]].round(4)
    pc_energy["energy_label"] = "simulated"

    alert_rows = []
    for r in a[a.event == "alert_wake_failed"].itertuples() if "event" in a else []:
        alert_rows.append({"timestamp": r.timestamp, "date": r.date, "lab_id": r.lab_id, "pc_id": r.pc_id,
                           "type": "wake_failed", "detail": r.reason})
    for r in nr.itertuples():
        alert_rows.append({"timestamp": r.timestamp, "date": r.date, "lab_id": r.lab_id, "pc_id": r.pc_id,
                           "type": "pc_not_ready_at_class_start",
                           "detail": "class started and the PC was not on; a student has to switch it on"})
    for (date, lab, pc), g in flagged.groupby(["date", "lab_id", "pc_id"]):
        alert_rows.append({"timestamp": g.timestamp.min(), "date": date, "lab_id": lab, "pc_id": pc,
                           "type": "morning_report_flag",
                           "detail": f"status {', '.join(sorted(g.data_quality.unique()))}: no action taken"})
    alerts = pd.DataFrame(alert_rows, columns=["timestamp", "date", "lab_id", "pc_id", "type", "detail"])
    order = {"wake_failed": 0, "pc_not_ready_at_class_start": 1, "morning_report_flag": 2}
    alerts["_o"] = alerts.type.map(order)
    alerts = alerts.sort_values(["date", "_o", "timestamp", "pc_id"], kind="stable").drop(columns="_o")
    alerts = alerts.reset_index(drop=True)
    return {"summary": summary, "pc_energy": pc_energy, "alerts": alerts}


def _markdown(date: str, day: pd.DataFrame, alerts: pd.DataFrame, meta: dict) -> str:
    g = lambda c: int(day[c].sum()) if c in day else 0                       # noqa: E731
    host = sc.HOST_POWER_W * 24 / 1000
    llm = meta.get("llm_kwh_per_token", 0.0) * g("llm_tokens")
    saving = day.pc_saving_kwh.sum() - host - llm
    lines = [f"# Wattson daily report: {date}", "",
             "SIMULATED: virtual PCs only. Energy values are simulated; the LLM's own energy is estimated "
             "from token counts.", "",
             "## Energy", "",
             f"- No control: {day.baseline_kwh.sum():.2f} kWh (simulated)",
             f"- With Wattson (PCs): {day.managed_pc_kwh.sum():.2f} kWh (simulated)",
             f"- Wattson's own use: host {host:.2f} kWh (estimate)"
             + (f", LLM {llm:.4f} kWh for {g('llm_tokens'):,} tokens (estimate)" if g("llm_tokens") else ""),
             f"- **Net saving: {saving:.2f} kWh**", "",
             "## Decisions", "",
             "| Step | Count |", "|---|---:|",
             f"| Planner proposed a power action (sleep/shutdown) | {g('planner_proposed')} |",
             f"| Policy allowed without approval | {g('policy_allowed')} |",
             f"| Policy: needs human approval at plan time | {g('policy_needs_approval')} |",
             f"| Policy blocked | {g('policy_blocked')} |",
             f"| Approval requests sent | {g('approval_requests')} |",
             f"| Human approved / rejected / expired | {g('human_approved')} / {g('human_rejected')} / "
             f"{g('approval_expired')} |",
             f"| Executed: sleep / shutdown / wake | {g('executed_sleep')} / {g('executed_shutdown')} / "
             f"{g('executed_wake')} |", "",
             "## End of day (16:00)", "",
             f"- Without Wattson the technician shuts down {g('manual_shutdowns_without_wattson')} PCs by hand.",
             f"- Wattson shut down {g('shutdowns_by_wattson')}; "
             f"{g('left_for_technician')} are left for the technician (admin, protected, no verified "
             "Wake-on-LAN, or asleep).", "",
             "## Per lab", "",
             "| Lab | No control kWh | Wattson PCs kWh | Saving kWh | Executed | Not ready | Flagged |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for r in day.itertuples():
        ex = sum(int(getattr(r, c, 0)) for c in ("executed_sleep", "executed_shutdown", "executed_wake"))
        lines.append(f"| {r.lab_id} | {r.baseline_kwh:.2f} | {r.managed_pc_kwh:.2f} | {r.pc_saving_kwh:.2f} | {ex} | "
                     f"{int(getattr(r, 'pcs_not_ready_at_class_start', 0))} | "
                     f"{int(getattr(r, 'pcs_flagged_morning_report', 0))} |")
    lines += ["", "## Alerts", ""]
    if alerts.empty:
        lines.append("None.")
    for r in alerts.itertuples():
        lines.append(f"- {pd.Timestamp(r.timestamp):%H:%M} {r.pc_id} ({r.type}): {r.detail}")
    return "\n".join(lines) + "\n"


def generate_energy_report(result: SimulationResult, out_dir: Path = REPORT_DIR) -> list[Path]:
    from wattson.llm_planner import LLM_WH_PER_1K_TOKENS
    rep = build_daily_report(result)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("daily_report_*.md"):
        old.unlink()                                          # regenerated files only (no user data here)
    paths = []
    for name in ("summary", "pc_energy", "alerts"):
        p = out_dir / {"summary": "daily_summary.csv", "pc_energy": "pc_energy_daily.csv",
                       "alerts": "alerts.csv"}[name]
        rep[name].to_csv(p, index=False)
        paths.append(p)
    meta = {"llm_kwh_per_token": LLM_WH_PER_1K_TOKENS / 1000 / 1000}
    for date, day in rep["summary"].groupby("date"):
        if day.baseline_kwh.sum() == 0 and day.managed_pc_kwh.sum() == 0:
            continue                                          # closed day with nothing on
        p = out_dir / f"daily_report_{date}.md"
        p.write_text(_markdown(date, day, rep["alerts"][rep["alerts"].date == date], meta), encoding="utf-8")
        paths.append(p)
    return paths


def main():
    ap = argparse.ArgumentParser(description="Wattson daily energy report (simulated)")
    ap.add_argument("--days", type=int, default=sc.N_DAYS)
    ap.add_argument("--seed", type=int, default=sc.SIM_SEED)
    ap.add_argument("--planner", choices=["none", "rule", "llm-replay", "llm-live"], default="rule")
    ap.add_argument("--model", default=None)
    a = ap.parse_args()
    from wattson.llm_planner import make_planner
    result = run_simulation(a.seed, a.days, planner=make_planner(a.planner, a.model))
    for p in generate_energy_report(result):
        print("Saved:", p)


if __name__ == "__main__":
    main()
