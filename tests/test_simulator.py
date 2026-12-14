from wattson import config, sim_config as sc
from wattson.simulator import run_simulation
from wattson.virtual_lab import build_virtual_labs

def test_virtual_inventory_has_correct_roles_and_counts():
    labs=build_virtual_labs()
    assert len(labs)==6
    assert sum(p.role=='Student' for pcs in labs.values() for p in pcs)==160
    assert sum(p.role=='Admin' for pcs in labs.values() for p in pcs)==6
    assert sum(len(pcs) for pcs in labs.values())==166
    assert all(any(p.pc_id==lab+'-ADMIN' and p.is_protected for p in pcs) for lab,pcs in labs.items())

def test_simulation_covers_full_day_and_week():
    result=run_simulation(n_days=7)
    assert len(result.steps)==166*96*7
    assert result.steps.timestamp.dt.hour.min()==0
    assert result.steps.timestamp.dt.hour.max()==23
    assert set(result.steps.weekday)=={'Sunday','Monday','Tuesday','Wednesday','Thursday','Friday','Saturday'}
    assert set(result.steps.interval_minutes)=={15}

def test_all_class_types_drive_virtual_occupancy():
    result=run_simulation(n_days=7)
    scheduled=result.steps[result.steps.class_scheduled]
    assert len(scheduled)>0
    assert set(scheduled.activity.dropna().unique()) <= {'Theoretical','Practical'}
    assert scheduled.required_student_pcs.max() <= 28

def test_energy_comparison_includes_host_energy_and_net_savings():
    result=run_simulation(n_days=7)
    m=result.metadata
    assert m['host_energy_kwh']==sc.HOST_POWER_W*7*24/1000
    assert m['managed_total_energy_kwh']==round(m['managed_pc_energy_kwh']+m['host_energy_kwh'],6)
    assert 'net_savings_kwh' in m and 'net_savings_percent' in m

import pandas as pd
import pytest


@pytest.fixture(scope="module")
def week():
    return run_simulation(n_days=7)


def _closed(steps):
    return ~steps.lab_open.astype(bool)


def test_baseline_is_off_outside_opening_hours_for_every_pc(week):
    # Interview: staff shut every PC down at the end of the day; nobody uses the labs after 16:00.
    s = week.steps
    assert s.loc[_closed(s), "baseline_energy_kwh"].sum() == 0
    assert set(s.loc[_closed(s), "baseline_power_state"]) == {"shutdown"}


def test_wattson_claims_no_saving_outside_opening_hours(week):
    s = week.steps
    closed = s[_closed(s)]
    assert (closed.managed_energy_kwh >= closed.baseline_energy_kwh).all()
    on = closed[closed.managed_energy_kwh > 0]
    # The only energy used while closed is a wake-up just before a class (a real cost of the agent).
    assert (on.timestamp.dt.hour == config.OPEN_HOUR - 1).all()


def test_every_saving_in_opening_hours_comes_from_an_executed_agent_action(week):
    s, audit = week.steps, pd.DataFrame(week.audit)
    executed = audit[audit.event == "virtual_action_executed"].copy()
    executed["day"] = pd.to_datetime(executed.timestamp).dt.date
    acted = set(zip(executed.pc_id, executed.day))
    saved = s[s.lab_open.astype(bool) & (s.baseline_status == "idle") & s.power_state.isin(["shutdown", "sleep"])]
    assert len(saved) > 0
    missing = {(p, d) for p, d in zip(saved.pc_id, saved.timestamp.dt.date)} - acted
    assert not missing, f"PC-days saved without an agent action: {sorted(missing)[:5]}"


def test_weekly_saving_stays_within_the_phase_1_upper_bound(week):
    # Phase 1, Section 07: the waste can be at most 94.25 kWh per week.
    assert 0 < week.metadata["net_savings_kwh"] < 94.25


def test_no_physical_device_control_is_performed():
    result=run_simulation(n_days=1)
    assert 'No physical computer' in result.metadata['data_type']
    assert set(result.steps.pc_role)=={'Student','Admin'}
