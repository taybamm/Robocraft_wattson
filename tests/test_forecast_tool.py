import json
from datetime import date, timedelta

import pandas as pd
import pytest

from wattson import config
from wattson.forecast_tool import (ForecastUnavailable, MIN_HISTORY_DAYS, forecast_lab_demand,
                                   lab_hourly_demand, validate_on_simulation)
from wattson.simulator import run_simulation

N_DAYS = MIN_HISTORY_DAYS + 3          # enough history for a forecast plus a few scored days


@pytest.fixture(scope="module")
def demand():
    result = run_simulation(n_days=N_DAYS)          # in memory, nothing is written to data/
    return lab_hourly_demand(result.hourly)


def _start(demand):
    return demand.index[0].date()


def test_demand_table_has_every_lab_and_hour(demand):
    assert sorted(demand.columns) == sorted(config.LAB_IDS)
    assert len(demand) == N_DAYS * 24
    assert demand.index.freq is None or demand.index.freqstr == "h"
    assert (demand >= 0).all().all()
    assert not demand.isna().any().any()


def test_forecast_shape_and_labels(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS + 2)
    out = forecast_lab_demand("7419", day, demand)
    json.dumps(out, allow_nan=False)                  # strict JSON for the LLM
    assert out["lab_id"] == "7419" and out["date"] == day.isoformat()
    assert out["label"] == "simulated"
    assert len(out["hourly_kwh"]) == len(out["naive_hourly_kwh"]) == 24
    assert out["hours"][0] == "00:00" and out["hours"][-1] == "23:00"
    assert min(out["hourly_kwh"]) >= 0
    v = out["validation"]
    assert v["days_scored"] == 2
    assert v["model_nmae"] >= 0 and v["naive_nmae"] >= 0
    assert v["lower_error"] in ("model", "naive")


def test_forecast_never_uses_the_forecast_day_or_later(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS + 1)
    before = forecast_lab_demand("7420", day, demand)
    changed = demand.copy()
    changed.loc[str(day):, "7420"] = 999.0           # corrupt the target day and everything after
    after = forecast_lab_demand("7420", day, changed)
    assert before["hourly_kwh"] == after["hourly_kwh"]
    assert before["validation"] == after["validation"]


def test_naive_is_same_hour_last_week(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS)
    out = forecast_lab_demand("7422", day, demand)
    week_ago = demand["7422"].loc[str(day - timedelta(days=7))].round(4).tolist()
    assert out["naive_hourly_kwh"] == week_ago


def test_insufficient_history_is_a_clear_error(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS - 1)
    with pytest.raises(ForecastUnavailable, match="at least 14 days"):
        forecast_lab_demand("7419", day, demand)


def test_gappy_history_is_a_clear_error(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS + 1)
    gappy = demand.drop(demand.index[30])
    with pytest.raises(ForecastUnavailable, match="gaps"):
        forecast_lab_demand("7419", day, gappy)


def test_day_beyond_history_is_a_clear_error(demand):
    day = demand.index[-1].date() + timedelta(days=2)
    with pytest.raises(ForecastUnavailable, match="must end at 23:00"):
        forecast_lab_demand("7419", day, demand)


def test_unknown_lab_is_a_clear_error(demand):
    with pytest.raises(ForecastUnavailable, match="Unknown lab_id"):
        forecast_lab_demand("9999", _start(demand) + timedelta(days=MIN_HISTORY_DAYS), demand)


def test_date_can_be_given_as_text(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS)
    assert forecast_lab_demand("7424", day.isoformat(), demand)["date"] == day.isoformat()


def test_closed_days_have_no_load_and_are_never_scored(demand):
    fridays = demand[demand.index.day_name().isin(["Friday", "Saturday"])]
    assert (fridays == 0).all().all()
    scores = validate_on_simulation(demand)
    assert not set(pd.to_datetime(scores["date"]).dt.day_name()) & {"Friday", "Saturday"}
    assert scores[["model_nmae", "naive_nmae"]].notna().all().all()


def test_forecast_for_a_closed_day_is_valid_json_without_nan():
    result = run_simulation(n_days=MIN_HISTORY_DAYS + 7)
    d = lab_hourly_demand(result.hourly)
    friday = next(x.date() for x in d.index[MIN_HISTORY_DAYS * 24::24] if x.day_name() == "Friday")
    out = forecast_lab_demand("7426", friday, d)
    json.dumps(out, allow_nan=False)


def test_backtest_scores_only_days_with_full_history(demand):
    scores = validate_on_simulation(demand)
    assert len(scores) == len(config.LAB_IDS) * (N_DAYS - MIN_HISTORY_DAYS)
    first_scored = min(pd.to_datetime(scores["date"])).date()
    assert first_scored == _start(demand) + timedelta(days=MIN_HISTORY_DAYS)


def test_profile_is_the_mean_of_past_weeks_and_selection_uses_the_backtest(demand):
    day = _start(demand) + timedelta(days=MIN_HISTORY_DAYS + 2)
    out = forecast_lab_demand("7426", day, demand)
    s = demand["7426"]
    hours = pd.date_range(s.index[0] + pd.Timedelta(days=MIN_HISTORY_DAYS + 2), periods=24, freq="h")
    lags = [s.reindex(hours - pd.Timedelta(days=7 * k)).to_numpy() for k in (1, 2, 3, 4)]
    expected = pd.DataFrame(lags).mean(axis=0)              # only weeks that exist (2 here)
    assert out["profile_hourly_kwh"] == [round(float(v), 4) for v in expected]
    v = out["validation"]
    errors = {"model": v["model_nmae"], "naive": v["naive_nmae"], "profile": v["profile_nmae"]}
    assert out["selected_method"] == min(errors, key=errors.get)
    assert out["selected_hourly_kwh"] == out[{"model": "hourly_kwh", "naive": "naive_hourly_kwh",
                                              "profile": "profile_hourly_kwh"}[out["selected_method"]]]
    json.dumps(out, allow_nan=False)
