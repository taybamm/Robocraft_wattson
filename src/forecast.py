import joblib
import numpy as np
import pandas as pd
from pathlib import Path


_bundle = joblib.load(Path(__file__).resolve().parent.parent / "models" / "forecast_model.joblib")
_model, _features = _bundle["model"], _bundle["features"]


def forecast_next_day(history: pd.Series) -> pd.Series:
    """
    history: hourly kWh for ONE lab, DatetimeIndex, no gaps,
             at least 14 days, last timestamp = 23:00 of today.
    returns: 24 predicted hourly kWh for tomorrow (00:00 to 23:00).
    """
    s = history.asfreq("h")                       # enforce a regular hourly index
    if len(s) < 14 * 24:
        raise ValueError("Need at least 14 days of hourly history")

    future = pd.date_range(s.index[-1] + pd.Timedelta(hours=1), periods=24, freq="h")
    s = pd.concat([s, pd.Series(np.nan, index=future)])   # empty future rows

    scale = history.mean()
    if not scale or np.isnan(scale):
        raise ValueError("History has no usable load values")
    s = s / scale

    prev_day  = s.shift(24).rolling(24, min_periods=12).mean()
    same_week = s.shift(24 + 168).rolling(24, min_periods=12).mean()

    X = pd.DataFrame({
        "lag24":  s.shift(24),
        "lag168": s.shift(168),
        "mean24": prev_day,
        "hour":   s.index.hour,
        "dow":    s.index.dayofweek,
        "ratio":  (prev_day / (same_week + 1e-3)).clip(0, 5),
    }, index=s.index)[_features].loc[future]

    pred = pd.Series(_model.predict(X), index=future) * scale
    return pred.clip(lower=0)