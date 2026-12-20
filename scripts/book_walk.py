"""Primary execution study. Price each Nasdaq hedge against displayed liquidity at arrival."""

import sys
from pathlib import Path
import argparse
import pandas as pd
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.replay import PLAN, GRID, book, review, signal_indices
from src.research.nasdaq_itch import build_book, BookStats
from src.research.fees import sec_fee_rate
import json


def walk(levels, sell, shares, top, size):
    prices = sorted(levels, reverse=sell)
    if not prices or prices[0] != top or levels[top] != size:
        raise ValueError("Hedge BBO differs from ITCH reconstruction")
    cost = 0
    for price in prices:
        taken = min(shares, levels[price])
        cost += taken * abs(price - top)
        shares -= taken
        if shares == 0:
            return cost / 10000
    raise ValueError("Insufficient displayed depth")


def load(path):
    def read():
        with np.load(path) as z:
            return {k: z[k] for k in z.files}

    return read


def reprice(root, d):
    i, n = book(root, "iex", d), book(root, "nasdaq", d)
    candidates = signal_indices(i, n)
    # At zero wait, both price and size rejections immediately become marketable exits.
    # The fills and busy intervals of each policy are independently replayed.
    a = pd.concat(
        [
            review(d, i, n, "depth", candidates, max_retry_ms=w).assign(wait_ms=w)
            for w in [0, 100]
        ],
        ignore_index=True,
    )
    a["gross_cost"] = 0.0
    a["walk_cost"] = 0.0
    short = a[a.excess > 0]
    if not short.outcome.eq("flattened").all():
        raise ValueError("Non-forced short hedge")

    def observer(group):
        def take(levels):
            for idx, r in group.iterrows():
                sell = r.side == "B"
                cost = walk(
                    levels[sell], sell, int(r.filled), r.hedge_px, r.hedge_top_sz
                )
                # Price deterioration on a NASDAQ sale also lowers its regulatory fee.
                a.at[idx, "gross_cost"] = cost
                a.at[idx, "walk_cost"] = cost * (
                    1 - sec_fee_rate(pd.Timestamp(d).date()) if sell else 1
                )

        return take

    requests = {int(ts): observer(g) for ts, g in short.groupby("t_hedge_ns")}
    if requests:
        path = root / "nasdaq" / d
        names = json.loads((path / "manifest_v3.json").read_text())["files"]
        parts = []
        for name in sorted(names):
            (f,) = (path / "_events_v3").glob(name + ".*.npz")
            parts.append(load(f))
        stats = BookStats()
        bbo, _ = build_book(
            parts,
            pd.Timestamp(d, tz="America/New_York").value,
            stats=stats,
            snapshot_requests=requests,
        )
        if stats.unknown_ref or stats.duplicate_add or stats.over_execution:
            raise ValueError(stats)
        np.testing.assert_array_equal(bbo.ts_exch_ns, n.ts)
        for col, x in [
            ("bid_px", n.bid),
            ("ask_px", n.ask),
            ("bid_sz", n.bid_sz),
            ("ask_sz", n.ask_sz),
        ]:
            np.testing.assert_array_equal(
                bbo[col].to_numpy(dtype=float, na_value=np.nan), x
            )
        if not a.loc[short.index, "walk_cost"].gt(0).all():
            raise ValueError("Unpriced residual")
    grid = pd.MultiIndex.from_product(
        [[0, 100], *GRID.levels], names=["wait_ms", *GRID.names]
    )
    a["adjusted_gross"] = a.gross_pnl - a.gross_cost
    a["late_exit"] = a.t_hedge_ns.gt(a.t_iex_ns + a.latency_us * 1000).fillna(False)
    out = (
        a.groupby(list(grid.names))
        .agg(
            signals=("side", "size"),
            fills=("filled", lambda x: (x > 0).sum()),
            shares=("filled", "sum"),
            delayed=("late_exit", "sum"),
            net_at_top=("net_base", "sum"),
            residual_shares=("excess", "sum"),
            gross=("adjusted_gross", "sum"),
            walk_cost=("walk_cost", "sum"),
        )
        .reindex(grid, fill_value=0)
        .reset_index()
    )
    out["net"] = out.net_at_top - out.walk_cost
    out["fees"] = out.gross - out.net
    print(d, len(short), "multi-level hedges across alternative runs", flush=True)
    return out.apply(pd.to_numeric).assign(day=d)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("parsed", type=Path)
    p.add_argument("--out", type=Path, default=Path("local-output"))
    p.add_argument("--dates", nargs="+", default=PLAN)
    args = p.parse_args()
    if len(set(args.dates)) != len(args.dates) or not all(
        d.isdigit() and len(d) == 8 for d in args.dates
    ):
        p.error("use distinct YYYYMMDD dates")
    args.out.mkdir(exist_ok=True, parents=True)
    daily = pd.concat([reprice(args.parsed, d) for d in args.dates], ignore_index=True)
    daily.to_csv(args.out / "hedge_daily.csv", index=False)
    groups = ["wait_ms", *GRID.names]
    pooled = daily.drop(columns="day").groupby(groups).sum()
    pooled["fill_rate"] = pooled.fills / pooled.signals.replace(0, np.nan)
    pooled.to_csv(args.out / "hedge_pooled.csv")
