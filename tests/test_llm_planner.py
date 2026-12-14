"""Planning layer: plan validation, rule planner, LLM planner (with a stub client, no network),
policy review of every proposal, and the independent safety-violation count."""
import json
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from wattson import sim_config as sc
from wattson.compare import _inventory, count_violations
from wattson.llm_planner import (LLMPlanner, PlanningContext, RulePlanner, estimate_energy_impact,
                                 llm_energy_kwh, validate_plan)
from wattson.schedule import LabSchedule
from wattson.simulator import run_simulation
from wattson.virtual_lab import build_virtual_labs

LAB = "7422"
PCS = build_virtual_labs()[LAB]
SUNDAY = date(2026, 9, 6)


def _ctx(day=SUNDAY):
    return PlanningContext(LAB, day, PCS, LabSchedule.from_csv())


# ---------------------------------------------------------------- validation ----
def test_validate_plan_drops_bad_entries_and_defaults_missing_pcs_to_leave_unchanged():
    raw = {"summary": "x", "pcs": [
        {"pc_id": "9999-01", "idle_action": "SHUTDOWN", "wake_before_use": True, "reason": "unknown pc"},
        {"pc_id": PCS[2].pc_id, "idle_action": "REBOOT", "wake_before_use": True, "reason": "bad action"},
        {"pc_id": PCS[3].pc_id, "idle_action": "SLEEP", "wake_before_use": True, "reason": "ok"},
        {"pc_id": PCS[3].pc_id, "idle_action": "SHUTDOWN", "wake_before_use": True, "reason": "duplicate"},
        "not an object"]}
    entries, issues = validate_plan(raw, PCS)
    assert set(entries) == {p.pc_id for p in PCS}
    assert entries[PCS[3].pc_id].idle_action == "SLEEP"
    assert entries[PCS[2].pc_id].idle_action == "LEAVE_UNCHANGED" and not entries[PCS[2].pc_id].wake_before_use
    assert any("unknown" in i for i in issues) and any("duplicate" in i for i in issues)


def test_validate_plan_survives_garbage():
    entries, issues = validate_plan("not json", PCS)
    assert all(e.idle_action == "LEAVE_UNCHANGED" for e in entries.values()) and issues


def test_rule_planner_follows_the_safety_classes():
    plan = RulePlanner().plan(_ctx())
    for pc in PCS:
        e = plan.entries[pc.pc_id]
        if pc.is_admin_pc or pc.is_protected:
            assert e.idle_action == "LEAVE_UNCHANGED"
        elif pc.wol_verified:
            assert e.idle_action == "SHUTDOWN" and e.wake_before_use
        else:
            assert e.idle_action == "SLEEP" and e.wake_before_use      # no approval needed, still wakeable


def test_energy_estimate_and_llm_energy():
    assert estimate_energy_impact("SLEEP", 2, 10)["kwh_saved_vs_idle"] == round((20 - 1) * 2 * 10 / 1000, 4)
    assert estimate_energy_impact("KEEP_ACTIVE", 5, 3)["kwh_saved_vs_idle"] == 0
    with pytest.raises(ValueError):
        estimate_energy_impact("REBOOT", 1, 1)
    assert llm_energy_kwh(10_000, wh_per_1k=0.5) == pytest.approx(0.005)


# ---------------------------------------------------------------- simulation ----
@pytest.fixture(scope="module")
def two_days():
    return run_simulation(n_days=2), run_simulation(n_days=2, planner=RulePlanner())


def test_legacy_run_is_unchanged_without_a_planner(two_days):
    legacy, planned = two_days
    assert "planner" not in legacy.metadata and legacy.plans is None
    assert legacy.steps.baseline_energy_kwh.equals(planned.steps.baseline_energy_kwh)   # same world


def test_rule_plans_need_no_human_approvals_and_save_at_least_as_much(two_days):
    legacy, planned = two_days
    assert planned.metadata["agent_actions"]["approval_requested"] == 0
    assert planned.metadata["net_savings_kwh"] >= legacy.metadata["net_savings_kwh"]
    assert planned.metadata["planner"]["plans"] == 12            # Sunday + Monday, 6 labs, 07:00 plan
    assert {e["event"] for e in planned.audit} >= {"plan_created", "virtual_action_executed"}


# ---------------------------------------------------------------- LLM planner, stub client ----
def _block(**kw):
    return SimpleNamespace(**kw)


class StubClient:
    """Mimics client.beta.messages.create: first asks for the PC inventory, then returns a plan
    built from that tool result. `plan_fn(pcs)` decides the plan; `stop` can force a refusal."""

    def __init__(self, plan_fn, stop="end_turn"):
        self.plan_fn, self.stop, self.calls = plan_fn, stop, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)
        msgs = kw["messages"]
        if len(msgs) == 1:
            return SimpleNamespace(stop_reason="tool_use", usage=usage, model="stub",
                                   content=[_block(type="tool_use", id="t1", name="get_pc_status", input={})])
        if self.stop != "end_turn":
            return SimpleNamespace(stop_reason=self.stop, usage=usage, model="stub", content=[])
        pcs = json.loads(msgs[-1]["content"][0]["content"])["pcs"]
        plan = {"summary": "stub plan", "pcs": [self.plan_fn(p) for p in pcs]}
        return SimpleNamespace(stop_reason="end_turn", usage=usage, model="stub",
                               content=[_block(type="text", text=json.dumps(plan))])


def _greedy(pc):          # an over-eager LLM: shut down everything, including admin PCs, never wake
    return {"pc_id": pc["pc_id"], "idle_action": "SHUTDOWN", "wake_before_use": False, "reason": "save energy"}


def test_llm_live_runs_tools_records_the_plan_and_counts_tokens(tmp_path):
    client = StubClient(_greedy)
    planner = LLMPlanner(mode="live", model="claude-opus-5-5", client=client, cache_dir=tmp_path)
    plan = planner.plan(_ctx())
    assert plan.source == "llm" and plan.tool_calls == ["get_pc_status"]
    assert plan.total_tokens == 2400 and plan.usage["calls"] == 2
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["thinking"] == {"type": "adaptive"}
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert all(t["strict"] for t in kw["tools"]) and "tool_choice" not in kw
    assert len(list(tmp_path.glob("*.json"))) == 1                     # recorded
    replay = LLMPlanner(mode="replay", model="claude-opus-5-5", cache_dir=tmp_path).plan(_ctx())   # no network
    assert replay.source == "llm_replay" and replay.entries == plan.entries


def test_llm_refusal_or_missing_recording_falls_back_to_rule_plan(tmp_path):
    refused = LLMPlanner(mode="live", client=StubClient(_greedy, stop="refusal"), cache_dir=tmp_path).plan(_ctx())
    assert refused.source == "rule_fallback" and "refusal" in refused.issues[0]
    missing = LLMPlanner(mode="replay", cache_dir=tmp_path).plan(_ctx())
    assert missing.source == "rule_fallback"
    assert missing.entries == RulePlanner().plan(_ctx()).entries


def test_policy_blocks_unsafe_llm_proposals_and_no_violation_is_executed(tmp_path):
    planner = LLMPlanner(mode="live", client=StubClient(_greedy), cache_dir=tmp_path)
    result = run_simulation(n_days=2, planner=planner)
    pm = result.metadata["planner"]
    assert pm["plan_sources"] == {"llm": 12}
    assert pm["blocked"] >= 12 * 2                       # admin + protected PC in every lab, every plan
    blocked = [e for e in result.audit if e["event"] == "plan_action_blocked"]
    assert any(e["pc_id"].endswith("ADMIN") for e in blocked)
    assert pm["needs_approval"] > 0                     # non-WoL shutdowns go to a human, not straight through
    assert count_violations(result.steps, result.audit, _inventory(sc.SIM_SEED))["total"] == 0
    assert result.metadata["llm_energy_kwh"] > 0        # Wattson pays for its own LLM calls
    assert result.metadata["agent_actions"]["wake"] == 0   # the plan never asked for wake-ups


def test_violation_counter_is_not_trivially_zero():
    result = run_simulation(n_days=1)
    s = result.steps
    in_class = s[s.session_active.astype(bool) & (s.pc_role == "Student")].iloc[0]
    fake = {"timestamp": in_class.timestamp.isoformat(), "event": "virtual_action_executed",
            "pc_id": in_class.pc_id, "action": "SLEEP", "resulting_state": "sleep"}
    counts = count_violations(s, list(result.audit) + [fake], _inventory(sc.SIM_SEED))
    assert counts["during_class"] == 1 and counts["total"] == 1


def test_three_way_comparison_shares_one_world_and_wattson_has_no_violations():
    from wattson.compare import run_comparison
    table, details = run_comparison(days=2, planner_kind="rule")
    t = table.set_index("arm")
    assert list(t.index[:4]) == ["No control", "Fixed rule (sleep after 30 min idle)",
                                 "Fixed rule, managed PCs only", "Wattson v1 (per-step rules)"]
    assert t.iloc[0].net_saving_kwh == 0
    assert t.iloc[1].safety_violations > 0                  # the timer sleeps admin PCs and PCs during classes
    assert details["violations_fixed_rule"]["admin_or_protected_pc"] > 0
    assert t.iloc[1].net_saving_kwh > t.iloc[2].net_saving_kwh   # part of the timer's "saving" is admin PCs
    assert (t.iloc[3:].safety_violations == 0).all()
    assert t.iloc[4].approval_requests == 0
    assert t.iloc[4].pcs_not_ready_at_class_start < t.iloc[0].pcs_not_ready_at_class_start


def test_api_failure_is_not_retried_for_every_lab_and_tool_errors_do_not_crash(tmp_path):
    class FailingClient:
        def __init__(self):
            self.n = 0
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

        def _create(self, **kw):
            self.n += 1
            raise RuntimeError("bad request")

    import wattson.llm_planner as lp
    planner = LLMPlanner(mode="live", client=FailingClient(), cache_dir=tmp_path)
    # outside the SDK a RuntimeError is not an API error: emulate the fatal path directly
    planner._call = lambda ctx: (_ for _ in ()).throw(lp.PlannerError("API error: BadRequestError", fatal=True))
    first, second = planner.plan(_ctx()), planner.plan(_ctx(date(2026, 9, 7)))
    assert first.source == second.source == "rule_fallback"
    assert "not called again" in second.issues[0]

    class ToolBreaker(StubClient):
        def _create(self, **kw):
            if len(kw["messages"]) == 1:
                usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                                        cache_creation_input_tokens=0)
                return SimpleNamespace(stop_reason="tool_use", usage=usage, model="stub",
                                       content=[_block(type="tool_use", id="t9", name="no_such_tool", input={})])
            assert kw["messages"][-1]["content"][0]["is_error"] is True
            return super()._create(messages=[kw["messages"][0], {"role": "user", "content": [
                {"content": json.dumps({"pcs": get_pcs()})}]}])

    def get_pcs():
        return [{"pc_id": p.pc_id} for p in PCS]
    plan = LLMPlanner(mode="live", client=ToolBreaker(_greedy), cache_dir=tmp_path / "b").plan(_ctx())
    assert plan.source == "llm"


def test_forecast_tool_works_inside_the_planner_with_enough_history():
    from wattson.forecast_tool import lab_hourly_demand
    from wattson.llm_planner import forecast_demand
    demand = lab_hourly_demand(run_simulation(n_days=16).hourly)[LAB]
    day = demand.index[-1].date()                       # forecast the last day from the 15 days before it
    hist = demand[demand.index < pd.Timestamp(day)]
    out = forecast_demand(PlanningContext(LAB, day, PCS, LabSchedule.from_csv(), lambda: hist))
    assert out["available"] is True and len(out["selected_hourly_kwh"]) == 24
    assert out["selected_method"] in ("model", "naive", "profile")
    json.dumps(out, allow_nan=False)


def test_model_choice_and_fallback_setting():
    from wattson.llm_planner import make_planner
    haiku = make_planner("llm-replay")                              # default: Haiku (fits the $0-10/month budget)
    assert haiku.model == "claude-haiku-5-5" and haiku.use_fallbacks is False   # no server-side fallback on Haiku
    opus = make_planner("llm-replay", "claude-opus-5-5")
    assert opus.model == "claude-opus-5-5" and opus.use_fallbacks is True


def test_recorded_claude_week_replays_without_network():
    from wattson.llm_planner import PLAN_CACHE_DIR, make_planner
    if not any(PLAN_CACHE_DIR.glob("*.json")):
        pytest.skip("no recorded plans")
    result = run_simulation(n_days=7, planner=make_planner("llm-replay", "claude-haiku-5-5"))
    pm = result.metadata["planner"]
    assert pm["plan_sources"] == {"llm_replay": 30} and pm["blocked"] == 0
    assert count_violations(result.steps, result.audit, _inventory(sc.SIM_SEED))["total"] == 0


def test_timetable_change_gives_a_new_plan(tmp_path):
    """A changed timetable changes the plan's cache key: a live planner calls the LLM again,
    a replay planner has no recording for it and falls back to the rule planner (marked)."""
    base = LabSchedule.from_csv()
    tt = base.timetable
    row = tt[tt.lab_id.astype(str) == LAB].iloc[0]
    day = SUNDAY + pd.Timedelta(days=["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"].index(row.day))
    changed = LabSchedule(tt.drop(index=row.name))                   # one session of this lab cancelled
    client = StubClient(_greedy)
    live = LLMPlanner(mode="live", model="claude-opus-5-5", client=client, cache_dir=tmp_path)
    ctx_a, ctx_b = _ctx(day), PlanningContext(LAB, day, PCS, changed)
    assert live.cache_key(ctx_a) != live.cache_key(ctx_b)
    live.plan(ctx_a)
    calls = len(client.calls)
    live.plan(ctx_b)
    assert len(client.calls) > calls                                 # re-planned for the new timetable
    replay = LLMPlanner(mode="replay", model="claude-opus-5-5", cache_dir=tmp_path / "empty")
    assert replay.plan(ctx_b).source == "rule_fallback"
