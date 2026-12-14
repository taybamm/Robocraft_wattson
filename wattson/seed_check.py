"""Seed robustness check: the 12-week, five-arm comparison repeated with different random seeds.

The seed changes the simulated world (which PCs are left on, telemetry faults, Wake-on-LAN
verification, wake failures). The planner is the offline rule planner, so no API call is made.

    python -m wattson.seed_check                     # seeds 2026 1 2 3 4, 12 weeks each
    python -m wattson.seed_check --seeds 7 8 --weeks 4
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from wattson.compare import run_comparison

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "sim" / "seed_robustness_12weeks.csv"


def _one(args: tuple[int, int]) -> pd.DataFrame:
    seed, days = args
    table, _ = run_comparison(days, seed, "rule")
    table = table.copy()
    table.insert(0, "seed", seed)
    return table


def run(seeds: list[int], weeks: int = 12, out: Path = OUT) -> pd.DataFrame:
    days = weeks * 7
    with ProcessPoolExecutor(max_workers=min(len(seeds), 5)) as ex:
        frames = list(ex.map(_one, [(s, days) for s in seeds]))
    df = pd.concat(frames, ignore_index=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out, index=False)
    return df


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[2026, 1, 2, 3, 4])
    ap.add_argument("--weeks", type=int, default=12)
    a = ap.parse_args()
    df = run(a.seeds, a.weeks)
    cols = ["seed", "arm", "net_saving_kwh", "net_saving_percent", "safety_violations",
            "pcs_not_ready_at_class_start", "approval_requests"]
    with pd.option_context("display.width", 200, "display.max_colwidth", 45):
        print(df[cols].to_string(index=False))
    print(f"\nwritten: {OUT}")
