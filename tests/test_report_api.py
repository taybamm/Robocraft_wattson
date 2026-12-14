"""Daily report, end-of-day plan, wake retries, 12-week weekly results and the FastAPI service."""
import pandas as pd
import pytest

from wattson import sim_config as sc
from wattson.llm_planner import RulePlanner
from wattson.report import build_daily_report, generate_energy_report
from wattson.simulator import run_simulation


@pytest.fixture(scope="module")
def result():
    return run_simulation(n_days=7, planner=RulePlanner())


def test_report_separates_proposed_allowed_approved_executed(result, tmp_path):
    rep = build_daily_report(result)
    s = rep["summary"]
    for col in ("planner_proposed", "policy_allowed", "executed_shutdown", "executed_wake",
                "pcs_not_ready_at_class_start", "manual_shutdowns_without_wattson", "left_for_technician"):
        assert col in s
    assert (s.policy_allowed <= s.planner_proposed).all()
    assert s.pc_saving_kwh.sum() == pytest.approx(
        result.metadata["baseline_pc_energy_kwh"] - result.metadata["managed_pc_energy_kwh"], abs=0.01)
    assert set(s.energy_label) == {"simulated"}
    paths = generate_energy_report(result, tmp_path)
    md = [p for p in paths if p.suffix == ".md"]
    assert len(md) == 5                                           # one report per open day
    text = md[0].read_text(encoding="utf-8")
    assert "SIMULATED" in text and "Net saving" in text and "End of day" in text


def test_end_of_day_plan_reduces_manual_shutdowns(result):
    a = result.metadata["agent_actions"]
    assert a["eod_manual_baseline"] > 0
    assert a["eod_left_for_technician"] < a["eod_manual_baseline"]
    eod = [e for e in result.audit if e["event"] == "end_of_day_plan"]
    assert len(eod) == 5 * 6                                      # every open day, every lab
    shut = [e for e in result.audit if e["event"] == "end_of_day_shutdown"]
    assert all(not e["pc_id"].endswith("ADMIN") for e in shut)    # admin PCs stay with the technician


def test_failed_wake_is_retried_then_alerted(monkeypatch):
    monkeypatch.setattr(sc, "WAKE_FAILURE_PROBABILITY", 1.0)      # every attempt fails
    r = run_simulation(n_days=1, planner=RulePlanner())
    a = r.metadata["agent_actions"]
    assert a["wake"] == 0 and a["wake_alert"] > 0
    assert a["wake_retry"] == a["wake_alert"] * sc.MAX_WAKE_ATTEMPTS
    alerts = build_daily_report(r)["alerts"]
    assert (alerts.type == "wake_failed").sum() == a["wake_alert"]


def test_wake_failures_do_not_change_energy_when_retries_succeed():
    m = run_simulation(n_days=7).metadata
    assert m["net_savings_kwh"] == pytest.approx(27.977096, abs=1e-6)   # legacy result unchanged


def test_weekly_results_two_weeks():
    from wattson.dataset import weekly_results
    r = run_simulation(n_days=14, planner=RulePlanner())
    w = weekly_results(r, sc.SIM_SEED)
    assert list(w.week) == [1, 2] and (w.safety_violations == 0).all() and (w.net_saving_kwh > 0).all()


def test_api_approve_reject_and_reports(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    import wattson.api as api
    monkeypatch.setenv("WATTSON_APPROVALS_DB", str(tmp_path / "a.db"))
    monkeypatch.setattr(api, "_center", None)
    c = TestClient(api.app)
    assert c.get("/health").json()["label"] == "simulated"
    pending = c.get("/requests", params={"status": "pending"}).json()
    assert len(pending) == 4
    ok = c.post(f"/requests/{pending[0]['request_id']}/approve", json={"decided_by": "Technician"}).json()
    assert ok["executed"] is True
    no = c.post(f"/requests/{pending[1]['request_id']}/reject", json={"decided_by": "Technician"}).json()
    assert no["status"] == "rejected"
    assert c.post("/requests/nope/approve", json={"decided_by": "T"}).status_code == 404
    assert c.post(f"/requests/{pending[2]['request_id']}/approve", json={"decided_by": " "}).status_code == 422
    assert isinstance(c.get("/reports").json(), list)
