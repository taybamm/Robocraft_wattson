"""The endpoints the web interface (web/) uses, and the interface files themselves."""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

import wattson.api as api  # noqa: E402
from wattson import web_data  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WATTSON_APPROVALS_DB", str(tmp_path / "a.db"))
    monkeypatch.setattr(api, "_center", None)
    return TestClient(api.app)


def test_demo_flow_through_the_api(client):
    assert len(client.post("/demo/reset").json()) == 8
    pending = client.get("/requests", params={"status": "pending"}).json()
    assert len(pending) == 4
    # a student logs in before the decision: the approval is cancelled by the revalidation
    pc = pending[1]["pc_id"]
    assert client.post(f"/pcs/{pc}/student-logs-in").status_code == 200
    r = client.post(f"/requests/{pending[1]['request_id']}/approve", json={"decided_by": "Technician"}).json()
    assert r["status"] == "approved_not_executed" and r["executed"] is False
    assert any(a["event"] == "execution_cancelled" and a["pc_id"] == pc for a in client.get("/audit").json())
    # no reply within one hour: expired, no action
    client.post("/demo/advance", json={"minutes": 60})
    assert {q["status"] for q in client.get("/requests").json()} >= {"expired"}
    assert client.post("/demo/advance", json={"minutes": 0}).status_code == 422
    assert client.post("/pcs/NOPE/student-logs-in").status_code == 404


def test_overview_matches_the_hourly_data(client):
    days = client.get("/days").json()
    assert days["overview"] and set(days["overview"]) <= set(days["reports"])
    o = client.get(f"/overview/{days['overview'][0]}").json()
    assert o["label"] == "simulated" and o["pcs_total"] == 166 and len(o["labs"]) == 6
    hours = web_data.LAST_HOUR - web_data.FIRST_HOUR + 1
    for lab in o["labs"]:
        assert len(lab["hours"]) == hours
        assert all(len(h) == len(lab["pcs"]) and set(h) <= set(web_data.STATE_CODES) for h in lab["hours"])
        assert lab["pcs"][-1]["instructor"]                       # the instructor PC is always last
    assert len(o["without_wattson_on"]) == hours
    assert client.get("/overview/1999-01-01").status_code == 404


def test_summary_net_saving_matches_the_report(client):
    s = client.get("/summary/2026-09-06").json()
    md = client.get("/reports/2026-09-06").json()["markdown"]
    assert f"**Net saving: {s['net_saving_kwh']:.2f} kWh**" in md
    assert sum(l["saving_kwh"] for l in s["labs"]) == pytest.approx(s["baseline_kwh"] - s["managed_kwh"], abs=0.01)


def test_comparison_and_plans(client):
    c = client.get("/comparison").json()
    w = next(r for r in c["table"] if r["arm"].startswith("Wattson (day plan"))
    assert w["safety_violations"] == 0 and c["seeds"]
    plans = client.get("/plans", params={"date": "2026-09-06", "lab": "7419"}).json()
    assert plans and all(p["lab_id"] == "7419" and p["pcs"] for p in plans)


def test_interface_is_served(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/ui/"
    for page in ("", "overview.html", "approvals.html", "plans.html", "report.html", "audit.html", "js/api.js"):
        assert client.get(f"/ui/{page}").status_code == 200, page
