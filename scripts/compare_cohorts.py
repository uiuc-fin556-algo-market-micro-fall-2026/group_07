"""Compare cohorts using the same baseline and fee definitions."""

from pathlib import Path
import pandas as pd
import argparse

if __package__:
    from .replay import GRID, PLAN
else:
    from replay import GRID, PLAN

HERE = Path(__file__).resolve().parent
YIQI = ["20250212", "20250407", "20250409"]


def baseline(folder):
    if set(PLAN) & set(YIQI):
        raise ValueError("Overlapping dates")
    data = pd.read_csv(folder / "daily.csv", dtype={"day": str})
    cols = ["day", *GRID.names, "signals", "fills", "net"]
    frames = [
        data[(data["mode"] == "base") & (data.activity == "all")][cols].assign(
            owner="Qunbo"
        )
    ]
    for d in YIQI:
        f = HERE.parent / "results" / ("py_sweep_" + d) / "sweep.csv"
        a = pd.read_csv(f).rename(columns={"filled_orders": "fills", "net_base": "net"})
        if a.hedge_missing.any():
            raise ValueError("Unpriced hedge")
        frames.append(a.assign(day=d)[cols].assign(owner="Yiqi"))
    df = pd.concat(frames)
    for day, x in df.groupby("day"):
        if not x.set_index(list(GRID.names)).sort_index().index.equals(GRID):
            raise ValueError(day)
    if set(df.day) != set(PLAN + YIQI) or len(df) != len(GRID) * len(PLAN + YIQI):
        raise ValueError("Incomplete dates")
    out = df.groupby(["owner", *GRID.names])[["signals", "fills", "net"]].sum()
    out["rate"] = out.fills / out.signals.replace(0, float("nan"))
    return out


def fill_rates(cohorts):
    counts = cohorts.groupby(level=list(GRID.names))[["fills", "signals"]].sum()
    counts["fill_rate"] = counts.fills / counts.signals.replace(0, float("nan"))
    return counts


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--input", type=Path, default=HERE.parent / "results/execution")
    cli.add_argument("--out", type=Path, default=HERE.parent / "local-output")
    args = cli.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    baseline(args.input).to_csv(args.out / "cohorts.csv")


if __name__ == "__main__":
    main()
