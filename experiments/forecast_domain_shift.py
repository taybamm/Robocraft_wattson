"""Domain-shift fix experiment: one pooled model for all labs, normalised per PC, with the timetable
(known in advance) as a feature. Rolling origin: for each scored day, train only on days before it."""
import sys, warnings
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
warnings.filterwarnings("ignore")
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
from wattson import config
from wattson.simulator import run_simulation
from wattson.forecast_tool import lab_hourly_demand

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 35
res = run_simulation(seed=2026, n_days=DAYS)
demand = lab_hourly_demand(res.hourly)
st = res.steps
one = st.drop_duplicates(["lab_id", "timestamp"])[["lab_id", "timestamp", "required_student_pcs", "lab_open"]]
one = one.assign(hour=one.timestamp.dt.floor("h"))
sched = one.groupby(["lab_id", "hour"]).agg(sched=("required_student_pcs", "mean"), open=("lab_open", "mean"))

frames = []
for lab in demand.columns:
    pcs = config.LABS[lab]["student_pcs"] + config.LABS[lab]["admin_pcs"]
    s = demand[lab].asfreq("h") / pcs                       # kWh per PC: comparable across labs
    sc_ = sched.loc[lab].reindex(s.index)
    f = pd.DataFrame({"y": s, "lag168": s.shift(168), "lag336": s.shift(336),
                      "hour": s.index.hour, "dow": s.index.day_of_week,
                      "sched_frac": sc_["sched"] / config.LABS[lab]["student_pcs"], "open": sc_["open"],
                      "sched_lag168": (sc_["sched"] / config.LABS[lab]["student_pcs"]).shift(168),
                      "lab": lab, "pcs": pcs})
    frames.append(f)
data = pd.concat(frames)
data["day"] = data.index.normalize()
feats = ["lag168", "lag336", "hour", "dow", "sched_frac", "open", "sched_lag168"]

ys = data.set_index("lab", append=True).y.swaplevel()
profile = pd.concat([ys.groupby(level=0).shift(168 * k) for k in (1, 2, 3, 4)], axis=1).mean(axis=1)
rows = []
days = sorted(data.day.unique())
for day in days[15:]:
    train = data[(data.day < day)].dropna(subset=feats + ["y"])
    test = data[data.day == day]
    m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, random_state=0).fit(train[feats], train.y)
    test = test.assign(pred=np.clip(m.predict(test[feats]), 0, None))
    for lab, g in test.groupby("lab"):
        act = g.y * g.pcs
        if act.sum() == 0 or g.lag168.isna().any():
            continue
        mean = act.mean()
        rows.append({"lab": lab, "day": day,
                     "pooled_sched_model": (g.pred * g.pcs - act).abs().mean() / mean,
                     "naive": (g.lag168 * g.pcs - act).abs().mean() / mean, "four_week_mean": (profile.loc[lab].reindex(g.index) * g.pcs - act).abs().mean() / mean})
df = pd.DataFrame(rows)
print(len(df), "lab-days scored")
print(df[["pooled_sched_model", "naive", "four_week_mean"]].mean().round(4)); late=df[df.day>=days[35]] if len(days)>35 else df; print("from day 36:", late[["pooled_sched_model","naive","four_week_mean"]].mean().round(4).to_dict(), "wins", (late.pooled_sched_model<late.naive).sum(), "of", len(late))
print("model wins:", (df.pooled_sched_model < df.naive).sum(), "of", len(df))
print(df.groupby("lab")[["pooled_sched_model", "naive"]].mean().round(3))


