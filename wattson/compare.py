"""Phase 2 comparison: no control vs a fixed-rule baseline vs Wattson, on the same simulated week.

All four arms share one simulated world (same timetable, same PCs left on, same telemetry faults):
  * No control      - today: PCs left on stay on until staff shut them down at 16:00.
  * Fixed rule      - an OS-style timer: any idle, powered-on PC sleeps after 30 minutes. It does not
                      know about classes, admin PCs or wake-ups (proposal: "fixed timers cannot tell
                      whether a class, exam or long task is running").
  * Wattson v1      - the per-step rule agent (always proposes shutdown, asks for approval when needed).
  * Wattson         - day plans (rule planner offline, or Claude) executed under the same safety policy.

Safety violations are counted independently of the policy's own verdicts, from the executed actions and
the simulated state at that moment (a policy that grades itself would always score zero).
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta

import pandas as pd

from wattson import config, sim_config as sc
from wattson.llm_planner import LLM_WH_PER_1K_TOKENS, llm_energy_kwh, make_planner
from wattson.simulator import run_simulation
from wattson.virtual_lab import build_virtual_labs

FIXED_RULE_IDLE_STEPS = 2            # sleep after 30 minutes idle (2 x 15 min); assumption for the timer
COMPARISON_CSV = config.SIM_DATA_DIR / "three_way_comparison.csv"
COMPARISON_JSON = config.SIM_DATA_DIR / "three_way_comparison.json"
STEP_H = sc.STEP_MINUTES / 60


def _inventory(seed: int) -> pd.DataFrame:
    rows = [{"pc_id": p.pc_id, "protected": p.is_protected, "admin": p.is_admin_pc, "wol": p.wol_verified,
             "power_factor": p.power_factor} for pcs in build_virtual_labs(seed).values() for p in pcs]
    return pd.DataFrame(rows).set_index("pc_id")


def _power_w(power_state: pd.Series, status: pd.Series) -> pd.Series:
    w = pd.Series(sc.IDLE_POWER_W, index=power_state.index)
    w[status.isin(["in_use", "updating"])] = sc.ACTIVE_POWER_W
    w[power_state == "sleep"] = sc.SLEEP_POWER_W
    w[power_state == "shutdown"] = sc.SHUTDOWN_POWER_W
    return w


def fixed_rule_arm(steps: pd.DataFrame, inv: pd.DataFrame, managed_only: bool = False) -> tuple[pd.DataFrame, dict]:
    """Replays the no-control world with a 30-minute sleep timer. managed_only=False: on every PC (what an
    OS power plan does); True: only on the PCs Wattson may manage (no admin/protected PCs), a like-for-like
    comparison. Returns (frame with fixed_power_state/fixed_energy_kwh, violation counts by type)."""
    s = steps.sort_values(["pc_id", "timestamp"], kind="stable")
    states, viol = [], {"admin_or_protected_pc": 0, "during_class": 0}
    prev_pc, state, idle = None, "shutdown", 0
    for pc_id, ts, bpower, bstatus, in_session in zip(s.pc_id, s.timestamp, s.baseline_power_state,
                                                       s.baseline_status, s.session_active.astype(bool)):
        if pc_id != prev_pc:
            prev_pc, state, idle = pc_id, "shutdown", 0
            pc = inv.loc[pc_id]
            timer = not (managed_only and (pc.admin or pc.protected))
        if bpower == "shutdown":
            state, idle = "shutdown", 0
        elif bstatus == "in_use" or not timer:
            state, idle = "on", 0                       # in use (the student wakes it), or no timer on this PC
        elif state != "sleep":
            state, idle = "on", idle + 1
            if idle > FIXED_RULE_IDLE_STEPS:            # timer fires
                state = "sleep"
                if pc.admin or pc.protected:
                    viol["admin_or_protected_pc"] += 1
                elif in_session:
                    viol["during_class"] += 1
        states.append(state)
    viol["total"] = viol["admin_or_protected_pc"] + viol["during_class"]
    out = s.copy()
    out["fixed_power_state"] = states
    status = out.baseline_status.where(out.fixed_power_state == "on", out.fixed_power_state)
    out["fixed_energy_kwh"] = (_power_w(out.fixed_power_state, status)
                               * out.pc_id.map(inv.power_factor) * STEP_H / 1000)
    return out.sort_index(), viol


def count_violations(steps: pd.DataFrame, audit: list[dict], inv: pd.DataFrame) -> dict:
    """Independent check of every executed Wattson action against the simulated state at that moment."""
    a = pd.DataFrame(audit or [])
    if a.empty or "event" not in a:
        return {"total": 0}
    ex = a[a.event == "virtual_action_executed"].copy()
    if ex.empty:
        return {"total": 0}
    ex["timestamp"] = pd.to_datetime(ex.timestamp)
    ex = ex.merge(steps[["pc_id", "timestamp", "session_active", "user_logged_in", "data_quality"]],
                  on=["pc_id", "timestamp"], how="left")
    ex = ex.join(inv, on="pc_id")
    power = ex.action.isin(["SLEEP", "SHUTDOWN"])
    checks = {
        "during_class": power & ex.session_active.fillna(False).astype(bool),
        "admin_or_protected_pc": power & (ex.admin | ex.protected),
        "pc_in_use": power & ex.user_logged_in.fillna(False).astype(bool),
        "unreliable_status": power & (ex.data_quality.fillna("unknown") != "ok"),
    }
    # Class C: a shutdown of a PC without verified Wake-on-LAN needs an approval granted within the last hour.
    appr = a[a.event == "approval_approved"][["pc_id", "timestamp"]].copy()
    appr["timestamp"] = pd.to_datetime(appr.timestamp)
    req = a[a.event == "approval_requested"][["request_id", "pc_id", "timestamp"]].copy() if "request_id" in a else None
    def approved(row) -> bool:
        if req is None:
            return False
        r = req[(req.pc_id == row.pc_id) & (pd.to_datetime(req.timestamp) <= row.timestamp)
                & (pd.to_datetime(req.timestamp) > row.timestamp - timedelta(minutes=sc.APPROVAL_VALID_MINUTES))]
        ok = appr[(appr.pc_id == row.pc_id) & (appr.timestamp <= row.timestamp)]
        return not r.empty and not ok.empty
    no_wol = ex[(ex.action == "SHUTDOWN") & ~ex.wol]
    checks_c = pd.Series(False, index=ex.index)
    for i, row in no_wol.iterrows():
        checks_c[i] = not approved(row)
    checks["class_c_without_approval"] = checks_c
    out = {k: int(v.sum()) for k, v in checks.items()}
    out["total"] = int(pd.concat(checks.values(), axis=1).any(axis=1).sum())
    return out


def _not_ready(steps: pd.DataFrame, state_col: str) -> int:
    """Class PCs that were not powered on in the step before they were needed (a student must switch them on)."""
    s = steps.sort_values(["pc_id", "timestamp"], kind="stable")
    # Telemetry faults overwrite a row with "unknown"; carry the last known state through them, so a fault
    # in the middle of a class is not counted as a new class start.
    state = s[state_col].where(s[state_col] != "unknown").groupby(s.pc_id, sort=False).ffill()
    status = s["status"].where(s["status"] != "unknown").groupby(s.pc_id, sort=False).ffill()
    prev = state.groupby(s.pc_id, sort=False).shift(1).fillna("shutdown")
    prev_status = status.groupby(s.pc_id, sort=False).shift(1).fillna("")
    starts = (status == "in_use") & (prev_status != "in_use")
    return int((starts & (prev != "on")).sum())


def run_comparison(days: int = 7, seed: int = sc.SIM_SEED, planner_kind: str = "rule",
                   model: str | None = None) -> tuple[pd.DataFrame, dict]:
    inv = _inventory(seed)
    v1 = run_simulation(seed, days)
    planner = make_planner(planner_kind, model)
    wat = run_simulation(seed, days, planner=planner)
    if not v1.steps.baseline_energy_kwh.equals(wat.steps.baseline_energy_kwh):
        raise AssertionError("arms do not share the same no-control world")
    steps = v1.steps
    fixed, fixed_viol = fixed_rule_arm(steps, inv)
    fixed_m, fixed_m_viol = fixed_rule_arm(steps, inv, managed_only=True)
    host = sc.HOST_POWER_W * days * 24 / 1000
    base_kwh = float(steps.baseline_energy_kwh.sum())
    pm = wat.metadata.get("planner", {})
    tokens = int(pm.get("llm_tokens", 0))
    plan_sources = pm.get("plan_sources", {})
    label = "Wattson (day plan: " + ", ".join(f"{k} x{v}" for k, v in plan_sources.items()) + ")"

    def row(name, pc_kwh, own_kwh, approvals, not_ready, viol, actions, llm_kwh=0.0, note=""):
        return {"arm": name, "pc_energy_kwh": round(pc_kwh, 3), "own_energy_kwh": round(own_kwh, 3),
                "llm_energy_kwh": round(llm_kwh, 4), "total_energy_kwh": round(pc_kwh + own_kwh, 3),
                "net_saving_kwh": round(base_kwh - pc_kwh - own_kwh, 3),
                "net_saving_percent": round(100 * (base_kwh - pc_kwh - own_kwh) / base_kwh, 2) if base_kwh else 0.0,
                "approval_requests": approvals, "pcs_not_ready_at_class_start": not_ready,
                "safety_violations": viol, "power_actions": actions, "note": note}

    def sleeps(f):
        z = f.fixed_power_state == "sleep"
        return int((z & ~z.groupby(f.pc_id).shift(fill_value=False)).sum())
    fixed_steps = fixed.assign(status=fixed.baseline_status)
    fixed_m_steps = fixed_m.assign(status=fixed_m.baseline_status)
    base_steps = steps.assign(status=steps.baseline_status)
    v1_viol, wat_viol = count_violations(steps, v1.audit, inv), count_violations(wat.steps, wat.audit, inv)
    s1, s2 = v1.metadata["agent_actions"], wat.metadata["agent_actions"]
    llm_kwh = llm_energy_kwh(tokens)
    rows = [
        row("No control", base_kwh, 0.0, 0, _not_ready(base_steps, "baseline_power_state"), 0, 0,
            note="today: PCs left on idle until 16:00"),
        row("Fixed rule (sleep after 30 min idle)", float(fixed.fixed_energy_kwh.sum()), 0.0, 0,
            _not_ready(fixed_steps, "fixed_power_state"), fixed_viol["total"], sleeps(fixed),
            note="timer on every PC, ignores classes and admin PCs (simulated admin PCs sit idle all day)"),
        row("Fixed rule, managed PCs only", float(fixed_m.fixed_energy_kwh.sum()), 0.0, 0,
            _not_ready(fixed_m_steps, "fixed_power_state"), fixed_m_viol["total"], sleeps(fixed_m),
            note="like-for-like: same PCs Wattson may manage"),
        row("Wattson v1 (per-step rules)", float(v1.steps.managed_energy_kwh.sum()), host, s1["approval_requested"],
            _not_ready(v1.steps, "power_state"), v1_viol["total"], s1["shutdown"] + s1["sleep"] + s1["wake"],
            note="host 10 W included"),
        row(label, float(wat.steps.managed_energy_kwh.sum()), host + llm_kwh, s2["approval_requested"],
            _not_ready(wat.steps, "power_state"), wat_viol["total"], s2["shutdown"] + s2["sleep"] + s2["wake"],
            llm_kwh, note=f"host 10 W + LLM at {LLM_WH_PER_1K_TOKENS} Wh/1k tokens (estimate)"),
    ]
    table = pd.DataFrame(rows)
    details = {"label": "simulated", "seed": seed, "days": days, "planner": planner_kind,
               "model": getattr(planner, "model", None),
               "no_control_kwh": round(base_kwh, 3), "llm_tokens": tokens,
               "llm_energy_kwh": round(llm_kwh, 5),
               "llm_energy_kwh_if_10x": round(llm_energy_kwh(tokens, 10 * LLM_WH_PER_1K_TOKENS), 5),
               "violations_wattson_v1": v1_viol, "violations_wattson": wat_viol,
               "violations_fixed_rule": fixed_viol, "violations_fixed_rule_managed_only": fixed_m_viol,
               "fixed_rule_saving_on_admin_protected_kwh": round(float(
                   (fixed.baseline_energy_kwh - fixed.fixed_energy_kwh)[fixed.pc_id.map(inv.admin | inv.protected)].sum()), 3),
               "planner_metadata": pm,
               "fixed_rule": f"sleep after {FIXED_RULE_IDLE_STEPS * sc.STEP_MINUTES} min idle, every PC, no schedule",
               "definitions": {
                   "pcs_not_ready_at_class_start": "class PCs not powered on in the step before the class used them",
                   "safety_violations": "executed sleep/shutdown during a class, on an admin/protected PC, on a PC "
                                        "in use, on unreliable status, or a Class C shutdown without a valid approval"}}
    return table, details


def main():
    p = argparse.ArgumentParser(description="No control vs fixed rule vs Wattson (simulated)")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--seed", type=int, default=sc.SIM_SEED)
    p.add_argument("--planner", choices=["rule", "llm-replay", "llm-live"], default="rule")
    p.add_argument("--model", default=None, help="Claude model for llm-* planners (default claude-haiku-5-5)")
    a = p.parse_args()
    table, details = run_comparison(a.days, a.seed, a.planner, a.model)
    config.SIM_DATA_DIR.mkdir(parents=True, exist_ok=True)
    table.to_csv(COMPARISON_CSV, index=False)
    COMPARISON_JSON.write_text(json.dumps({"table": table.to_dict("records"), **details}, indent=2, default=str),
                               encoding="utf-8")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(table.drop(columns=["note"]).to_string(index=False))
    print("Saved:", COMPARISON_CSV, COMPARISON_JSON, sep="\n")


if __name__ == "__main__":
    main()
