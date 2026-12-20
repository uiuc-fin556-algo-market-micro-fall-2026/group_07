"""Run a reproducible multi-session sweep using the common execution engine."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.research.backtest import Params, _Book, run_books, signal_indices, add_fees
from src.research.schema import load_table, validate_bbo
import numpy as np
import pandas as pd

import argparse

PLAN = ["20250220", "20250305", "20250423"]
GRID = pd.MultiIndex.from_product(
    [range(1, 5), [0, 25, 50, 100, 200, 350, 500, 1000, 2000, 5000, 10000]],
    names=["min_edge_ticks", "latency_us"],
)


def book(P, v, d):
    frame = load_table(P / v / d / "SPY_bbo.parquet", "bbo")
    report = validate_bbo(frame)
    if (
        not report.ok
        or frame.empty
        or not frame.venue.eq(v.upper()).all()
        or not frame.symbol.eq("SPY").all()
    ):
        raise ValueError(f"{v} {d}: invalid SPY BBO: {report}")
    start = pd.Timestamp(d, tz="America/New_York")
    if not frame.ts_exch_ns.between(
        start.value, (start + pd.DateOffset(days=1)).value - 1
    ).any():
        raise ValueError(f"{v}: date mismatch {d}")
    return _Book.from_bbo(frame)


def review(d, i, n, mode, candidates, max_retry_ms=100):
    date = pd.Timestamp(d).date()
    rows = []
    for edge, delay in GRID:
        params = Params(
            latency_us=delay, min_edge_ticks=edge, mode=mode, max_retry_ms=max_retry_ms
        )
        t = add_fees(run_books(i, n, date, params, candidates), date)
        if (t.filled.gt(0) & (t.hedge_px.isna() | t.hedge_top_sz.isna())).any():
            raise ValueError(f"Unpriced hedge on {d}")
        t0 = t.t0_ns.to_numpy(dtype="int64")
        quiet = np.ones(len(t), dtype=bool)
        for ts in (i.ts, n.ts):
            j = ts.searchsorted(t0) - 1
            quiet &= (j < 0) | (t0 - ts[np.maximum(j, 0)] >= 1000000)
        rows.append(
            t.assign(
                quiet=quiet,
                excess=(t.filled - t.hedge_top_sz).clip(lower=0).fillna(0),
                min_edge_ticks=edge,
                latency_us=delay,
            )
        )
    return pd.concat(rows, ignore_index=True)


def aggregate(a):
    x = a.assign(short=a.excess > 0, flat=a.outcome == "flattened")
    g = (
        x.groupby(list(GRID.names))
        .agg(
            signals=("side", "size"),
            fills=("filled", lambda q: (q > 0).sum()),
            shares=("filled", "sum"),
            gross=("gross_pnl", "sum"),
            net=("net_base", "sum"),
            short=("short", "sum"),
            excess=("excess", "sum"),
            forced=("flat", "sum"),
        )
        .reindex(GRID, fill_value=0)
    )
    for c in [1, 3, 5, 10]:
        g[f"net_{c}c"] = g.net - g.excess * c * 0.01
    return g.apply(pd.to_numeric).reset_index()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("parsed", type=Path)
    p.add_argument("--out", type=Path, default=Path("local-output"))
    p.add_argument("--dates", nargs="+", default=PLAN)
    p.add_argument(
        "--modes", nargs="+", choices=["depth", "base", "cap"], default=["depth"]
    )
    args = p.parse_args()
    if len(set(args.dates)) != len(args.dates) or len(set(args.modes)) != len(
        args.modes
    ):
        p.error("duplicate date or model")
    for d in args.dates:
        if not d.isdigit() or len(d) != 8:
            p.error("use YYYYMMDD dates")
    tables = []
    for d in args.dates:
        i, n = book(args.parsed, "iex", d), book(args.parsed, "nasdaq", d)
        candidates = signal_indices(i, n)
        for mode in args.modes:
            a = review(d, i, n, mode, candidates)
            for activity, x in [
                ("all", a),
                ("quiet", a[a.quiet]),
                ("busy", a[~a.quiet]),
            ]:
                tables.append(aggregate(x).assign(day=d, mode=mode, activity=activity))
            print(d, mode, len(a), flush=True)
    daily = pd.concat(tables, ignore_index=True)
    args.out.mkdir(exist_ok=True, parents=True)
    daily.to_csv(args.out / "daily.csv", index=False)
    groups = ["mode", "activity", *GRID.names]
    pooled = daily.groupby(groups).sum(numeric_only=True)
    pooled["fill_rate"] = pooled.fills / pooled.signals.replace(0, np.nan)
    pooled.to_csv(args.out / "pooled.csv")
    if len(args.dates) < 2:
        pd.DataFrame(columns=[*groups, "omitted"]).to_csv(
            args.out / "leave_one_out.csv", index=False
        )
        return
    pd.concat(
        [
            daily[daily.day != d]
            .groupby(groups)
            .sum(numeric_only=True)
            .reset_index()
            .assign(omitted=d)
            for d in args.dates
        ]
    ).to_csv(args.out / "leave_one_out.csv", index=False)


if __name__ == "__main__":
    main()
