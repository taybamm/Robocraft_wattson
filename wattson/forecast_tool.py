"""forecast_lab_demand: the agent's forecasting tool (proposal step 1, "Collect context").

It runs the Robocraft forecasting model (src/forecast.py, validated on BDG2) on the history of
ONE simulated lab and returns tomorrow's 24 hourly values, together with the error the model
and a seasonal-naive baseline (same hour last week) made on that lab's recent days.

Demand signal: the lab's hourly *baseline* energy (kWh), i.e. what the lab draws with no
control (classes in use, PCs left on, admin/protected PCs). The managed energy is not used,
because it already contains Wattson's own shutdowns and would make the forecast circular.

All values are SIMULATED: the history comes from the virtual laboratory, not from metering.

The tool returns three candidates, each with its measured recent error on THIS lab (rolling origin,
no leakage), and selects the one with the lowest error:
  * model   - the BDG2-trained model (whole office/university buildings, Monday-Friday week);
  * naive   - same hour last week;
  * profile - mean of the same hour over the last 4 weeks.
The BDG2 model does not transfer to the labs (domain shift: a lab's load is driven by a Sunday-Thursday
timetable, not by building occupancy), so on the simulated labs the profile or naive forecast is selected.
Model selection by backtest is the safeguard: no forecaster is trusted on a new domain without evidence.

    python -m wattson.forecast_tool --days 35      # validation report, written to data/forecast/
"""
from __future__ import annotations
import argparse, json
from datetime import date, datetime, timedelta
import numpy as np
import pandas as pd
from wattson import config

MIN_HISTORY_DAYS = 14          # the model needs lag 168 h plus a week of rolling features
VALIDATION_DAYS = 7            # recent days scored for the returned error
DEMAND_COLUMN = "baseline_energy_kwh"
FORECAST_DIR = config.DATA_DIR / "forecast"
LABEL = "simulated"


class ForecastUnavailable(ValueError):
    """Raised when a forecast cannot be made (unknown lab, too little or gappy history)."""


def lab_hourly_demand(hourly: pd.DataFrame, column: str = DEMAND_COLUMN) -> pd.DataFrame:
    """Per-PC hourly simulator rows -> one column of hourly kWh per lab (DatetimeIndex)."""
    df = hourly[["timestamp", "lab_id", column]].copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.floor("h")
    df["lab_id"] = df["lab_id"].astype(str)
    table = df.pivot_table(index="timestamp", columns="lab_id", values=column, aggfunc="sum")
    table.columns.name = None
    return table.sort_index()


def _model_forecast(history: pd.Series) -> pd.Series:
    from src.forecast import forecast_next_day      # lazy: loads the joblib model on first use
    return forecast_next_day(history)


def _naive_forecast(history: pd.Series) -> pd.Series:
    """Seasonal-naive baseline: the same hour one week earlier."""
    last = history.index[-1]
    future = pd.date_range(last + pd.Timedelta(hours=1), periods=24, freq="h")
    return pd.Series(history.reindex(future - pd.Timedelta(hours=168)).to_numpy(), index=future)


PROFILE_WEEKS = 4


def _profile_forecast(history: pd.Series, weeks: int = PROFILE_WEEKS) -> pd.Series:
    """Multi-week seasonal profile: mean of the same hour over the last `weeks` weeks (as many as exist).
    Averaging cancels the day-to-day randomness of which PCs are left on, which one week cannot."""
    last = history.index[-1]
    future = pd.date_range(last + pd.Timedelta(hours=1), periods=24, freq="h")
    lags = [history.reindex(future - pd.Timedelta(hours=168 * k)).to_numpy() for k in range(1, weeks + 1)]
    return pd.Series(np.nanmean(np.vstack(lags), axis=0), index=future)


def _nmae(actual: pd.Series, pred: pd.Series) -> float:
    scale = actual.mean()
    return float((actual - pred).abs().mean() / scale) if scale else float("nan")


def _history_before(series: pd.Series, day: date) -> pd.Series:
    """Hourly history strictly before `day` 00:00 (ends at 23:00 of the day before). No leakage."""
    start = datetime(day.year, day.month, day.day)
    hist = series.loc[: start - timedelta(hours=1)].dropna()
    if hist.empty or hist.index[-1] != start - timedelta(hours=1):
        raise ForecastUnavailable(f"History must end at 23:00 on {day - timedelta(days=1)}")
    expected = pd.date_range(hist.index[0], hist.index[-1], freq="h")
    if len(expected) != len(hist):
        raise ForecastUnavailable("History has gaps; an hourly series without gaps is required")
    if len(hist) < MIN_HISTORY_DAYS * 24:
        raise ForecastUnavailable(
            f"Need at least {MIN_HISTORY_DAYS} days of history, got {len(hist) / 24:.1f}")
    return hist


def evaluate_day(series: pd.Series, day: date) -> dict:
    """Forecast `day` from the history before it, and score model and naive against the actual."""
    hist = _history_before(series, day)
    actual = series.loc[str(day)]
    if len(actual) != 24:
        raise ForecastUnavailable(f"No complete actual day for {day}")
    if not actual.sum() > 0:
        # Closed day (Friday, Saturday): every PC is off, so a relative error is undefined. Not scored.
        raise ForecastUnavailable(f"{day} has no load (lab closed); it is not scored")
    model, naive, profile = _model_forecast(hist), _naive_forecast(hist), _profile_forecast(hist)
    return {"date": day.isoformat(), "model_nmae": _nmae(actual, model.reindex(actual.index)),
            "naive_nmae": _nmae(actual, naive.reindex(actual.index)),
            "profile_nmae": _nmae(actual, profile.reindex(actual.index))}


def forecast_lab_demand(lab_id: str, day: date | str, demand: pd.DataFrame,
                        validation_days: int = VALIDATION_DAYS) -> dict:
    """Agent tool. Predict lab `lab_id`'s hourly demand (kWh) for `day`.

    demand: output of lab_hourly_demand(); only rows before `day` are used.
    Returns a JSON-serialisable dict. Raises ForecastUnavailable with a clear message otherwise.
    The validation error is measured on up to `validation_days` days before `day` that themselves
    have enough history (rolling origin, so it never uses data from `day` or later).
    """
    lab_id = str(lab_id)
    if lab_id not in config.LABS:
        raise ForecastUnavailable(f"Unknown lab_id {lab_id!r}; known labs: {', '.join(config.LAB_IDS)}")
    if lab_id not in demand.columns:
        raise ForecastUnavailable(f"No history for lab {lab_id}")
    day = date.fromisoformat(day) if isinstance(day, str) else day
    series = demand[lab_id]
    hist = _history_before(series, day)
    pred = _model_forecast(hist)

    scored = []
    for back in range(validation_days, 0, -1):
        d = day - timedelta(days=back)
        try:
            scored.append(evaluate_day(series.loc[: hist.index[-1]], d))
        except ForecastUnavailable:
            continue
    val = pd.DataFrame(scored)
    naive, profile = _naive_forecast(hist), _profile_forecast(hist)
    model_err = round(float(val.model_nmae.mean()), 4) if len(val) else None
    naive_err = round(float(val.naive_nmae.mean()), 4) if len(val) else None
    profile_err = round(float(val.profile_nmae.mean()), 4) if len(val) else None
    lower = None if model_err is None else ("model" if model_err <= naive_err else "naive")
    # Model selection by the no-leakage backtest: the agent uses whichever candidate erred least on this lab.
    candidates = {"model": (model_err, pred), "naive": (naive_err, naive), "profile": (profile_err, profile)}
    selected = "profile" if profile_err is None else min(candidates, key=lambda k: candidates[k][0])
    chosen = candidates[selected][1]
    return {
        "tool": "forecast_lab_demand",
        "lab_id": lab_id,
        "date": day.isoformat(),
        "unit": "kWh per hour",
        "signal": "baseline lab demand (no control)",
        "label": LABEL,
        "hours": [ts.strftime("%H:%M") for ts in pred.index],
        "hourly_kwh": [round(float(v), 4) for v in pred.to_numpy()],
        "total_kwh": round(float(pred.sum()), 3),
        "naive_hourly_kwh": [round(float(v), 4) for v in naive.to_numpy()],
        "naive_total_kwh": round(float(naive.sum()), 3),
        "profile_hourly_kwh": [round(float(v), 4) for v in profile.to_numpy()],
        "profile_total_kwh": round(float(profile.sum()), 3),
        "selected_method": selected,
        "selected_hourly_kwh": [round(float(v), 4) for v in chosen.to_numpy()],
        "selected_total_kwh": round(float(chosen.sum()), 3),
        "history_days": round(len(hist) / 24, 2),
        "validation": {
            "profile_nmae": profile_err,
            "profile": f"mean of the same hour over the last {PROFILE_WEEKS} weeks",
            "selection": "lowest backtest nMAE among model, naive and profile",
            "days_scored": len(val),
            "metric": "nMAE (MAE / mean actual load), lower is better",
            "scored_days": "days with load only; closed days (no load) are not scored",
            "model_nmae": model_err,
            "naive_nmae": naive_err,
            "naive": "same hour one week earlier",
            "lower_error": lower,
        },
    }


def validate_on_simulation(demand: pd.DataFrame) -> pd.DataFrame:
    """Rolling-origin backtest: every lab, every day that has MIN_HISTORY_DAYS of history before it."""
    first = demand.index[0].normalize() + pd.Timedelta(days=MIN_HISTORY_DAYS)
    days = pd.date_range(first, demand.index[-1].normalize(), freq="D")
    rows = []
    for lab_id in demand.columns:
        for d in days:
            try:
                r = evaluate_day(demand[lab_id], d.date())
            except ForecastUnavailable:
                continue
            rows.append({"lab_id": lab_id, "weekday": d.day_name(), **r})
    return pd.DataFrame(rows)


def main():
    from wattson.simulator import run_simulation
    p = argparse.ArgumentParser(description="Validate forecast_lab_demand on the simulated labs")
    p.add_argument("--days", type=int, default=35, help="simulated days (>= 15; 28+ recommended)")
    p.add_argument("--seed", type=int, default=config.DEFAULT_SEED)
    a = p.parse_args()
    if a.days <= MIN_HISTORY_DAYS:
        p.error(f"--days must be more than {MIN_HISTORY_DAYS}")
    result = run_simulation(seed=a.seed, n_days=a.days)           # in memory; data/sim is not touched
    demand = lab_hourly_demand(result.hourly)
    scores = validate_on_simulation(demand)
    cols = ["model_nmae", "naive_nmae", "profile_nmae"]
    by_lab = scores.groupby("lab_id")[cols].mean()
    summary = {
        "label": LABEL, "seed": a.seed, "simulated_days": a.days,
        "days_scored_per_lab": int(scores.groupby("lab_id").size().min()),
        "metric": "nMAE (MAE / mean actual load), lower is better",
        "scored_days": "days with load only; closed days (Friday, Saturday) have no load and are not scored",
        "model_nmae_mean": round(float(scores.model_nmae.mean()), 4),
        "naive_nmae_mean": round(float(scores.naive_nmae.mean()), 4),
        "profile_nmae_mean": round(float(scores.profile_nmae.mean()), 4),
        "model_wins_days": int((scores.model_nmae < scores.naive_nmae).sum()),
        "profile_beats_naive_days": int((scores.profile_nmae < scores.naive_nmae).sum()),
        "days_total": len(scores),
        "by_lab": by_lab.round(4).to_dict(orient="index"),
        "by_weekday": scores.groupby("weekday")[cols].mean().round(4).to_dict(orient="index"),
    }
    FORECAST_DIR.mkdir(parents=True, exist_ok=True)
    demand.round(6).to_csv(FORECAST_DIR / "lab_hourly_demand.csv", index_label="timestamp")
    scores.to_csv(FORECAST_DIR / "forecast_validation.csv", index=False)
    (FORECAST_DIR / "forecast_validation_summary.json").write_text(
        json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")
    example = forecast_lab_demand(config.LAB_IDS[0], demand.index[-1].date(), demand)
    print(json.dumps({k: summary[k] for k in summary if k not in ("by_weekday",)}, indent=2))
    print("Example tool output:", json.dumps({k: example[k] for k in ("lab_id", "date", "total_kwh", "naive_total_kwh", "validation")}))
    print("Saved to", FORECAST_DIR)


if __name__ == "__main__":
    main()
