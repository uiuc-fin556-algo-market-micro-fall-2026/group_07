"""Compare cohorts using the same baseline and fee definitions."""

from pathlib import Path
import pandas as pd
from replay import GRID, PLAN

HERE = Path(__file__).resolve().parent
YIQI = ["20250212", "20250407", "20250409"]


def main():
    if set(PLAN) & set(YIQI):
        raise ValueError("Overlapping dates")
    data = pd.read_csv(HERE / "results/daily.csv", dtype={"day": str})
    cols = ["day", *GRID.names, "signals", "fills", "net"]
    frames = [
        data[(data["mode"] == "base") & (data.activity == "all")][cols].assign(
            owner="Qunbo"
        )
    ]
    for d in YIQI:
        f = HERE.parent / "yiqi/results" / ("py_sweep_" + d) / "sweep.csv"
        a = pd.read_csv(f).rename(columns={"filled_orders": "fills", "net_base": "net"})
        if a.hedge_missing.any():
            raise ValueError("Unpriced hedge")
        frames.append(a.assign(day=d)[cols].assign(owner="Yiqi"))
    df = pd.concat(frames)
    for day, x in df.groupby("day"):
        if not x.set_index(list(GRID.names)).sort_index().index.equals(GRID):
            raise ValueError(day)
    if len(df) != 264:
        raise ValueError("Incomplete dates")
    out = df.groupby(["owner", *GRID.names])[["signals", "fills", "net"]].sum()
    out["rate"] = out.fills / out.signals.replace(0, float("nan"))
    out.to_csv(HERE / "results/cohorts.csv")


if __name__ == "__main__":
    main()
