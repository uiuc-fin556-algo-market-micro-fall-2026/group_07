"""Independent SPY v2 replay from BBO. No shared strategy functions."""

from pathlib import Path
import numpy as np
import pandas as pd
from bisect import bisect_right
import argparse

PLAN = ["20250220", "20250305", "20250423"]
GRID = pd.MultiIndex.from_product(
    [range(1, 5), [0, 25, 50, 100, 200, 350, 500, 1000, 2000, 5000, 10000]],
    names=["min_edge_ticks", "latency_us"],
)


def order_size(shown, hedge_size, mode):
    if not np.isfinite(shown) or shown <= 0:
        return 0
    if mode != "base" and (not np.isfinite(hedge_size) or hedge_size <= 0):
        return 0
    return int(min(100, shown, hedge_size if mode != "base" else 100))


def eligible(sign, price, reference, size, qty, mode):
    return sign * (price - reference) >= -100 and (mode != "depth" or size >= qty)


def pnl(sign, price, hedge, fill):
    gross = sign * (hedge - price) * fill / 10000
    fee = fill * (0.006 + 27.8e-6 * (hedge if sign == 1 else price) / 10000)
    return gross, fee


def book(P, v, d):
    a = pd.read_parquet(
        P / v / d / "SPY_bbo.parquet",
        columns=["ts_exch_ns", "seq", "bid_px", "bid_sz", "ask_px", "ask_sz"],
    )
    assert a.ts_exch_ns.is_monotonic_increasing
    b = (
        a.sort_values(["ts_exch_ns", "seq"])
        .drop_duplicates("ts_exch_ns", keep="last")
        .set_index("ts_exch_ns")
    )
    return b.drop(columns="seq").astype(float)


def review(d, i, n, mode):
    t = i.index.values
    u = n.index.values
    start, end = [
        pd.Timestamp(d + " " + h, tz="America/New_York").value
        for h in ["09:30:30", "15:59:00"]
    ]
    # Compute states once, then walk candidate events separately by side.
    times = u[(u >= start) & (u < end)]
    nas = n.loc[times]
    iex = i.reindex(times, method="ffill")

    rows = []
    for sign, side, ip, np_, iq, nq in [
        (1, "B", "ask_px", "bid_px", "ask_sz", "bid_sz"),
        (-1, "S", "bid_px", "ask_px", "bid_sz", "ask_sz"),
    ]:
        spread = sign * (nas[np_] - iex[ip])
        events = spread[(spread >= 100) & (nas.bid_px < nas.ask_px)]
        spells = i[ip].ne(i[ip].shift()).cumsum().values
        for edge, L in GRID:
            locked = -1
            used = set()
            for ts in events.index[events >= edge * 100]:
                j = bisect_right(t, ts) - 1
                if ts < locked or spells[j] in used:
                    continue
                limit = i[ip].iat[j]
                qty = order_size(i[iq].iat[j], n.at[ts, nq], mode)
                if not qty:
                    continue
                h = n.at[ts, np_]
                ta = ts + (L + 350) * 1000
                k = bisect_right(t, ta) - 1
                price = i[ip].iat[k]
                locked = ta
                fill = 0
                how = "iex_gone"
                gross = fee = extra = 0
                if sign * (limit - price) >= 0:
                    assert spells[k] not in used
                    used.add(spells[k])
                    fill = min(qty, i[iq].iat[k])
                    assert fill > 0
                    for r in range(101):
                        locked = ta + L * 1000 + r * 1000000
                        b = bisect_right(u, locked) - 1
                        hedge = n[np_].iat[b]
                        if eligible(sign, hedge, h, n[nq].iat[b], fill, mode):
                            how = "hedged_retry" if r else "hedged"
                            break
                    else:
                        how = "flattened"
                    extra = max(0, fill - n[nq].iat[b])
                    if not np.isfinite(hedge) or not np.isfinite(n[nq].iat[b]):
                        raise ValueError("missing hedge quote")
                    gross, fee = pnl(sign, price, hedge, fill)
                quiet = all(
                    a.searchsorted(ts) == 0 or ts - a[a.searchsorted(ts) - 1] >= 1000000
                    for a in [t, u]
                )
                rows.append(
                    [
                        edge,
                        L,
                        ts,
                        side,
                        fill,
                        how,
                        gross,
                        gross - fee,
                        quiet,
                        extra,
                        locked if fill else 0,
                        qty,
                    ]
                )
    keys = ["min_edge_ticks", "latency_us", "t0_ns", "side"]
    a = pd.DataFrame(
        rows,
        columns=keys
        + [
            "filled",
            "outcome",
            "gross_pnl",
            "net_base",
            "quiet",
            "excess",
            "end",
            "qty_sent",
        ],
    ).sort_values(keys)
    return a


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
    return g.reset_index()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("parsed", type=Path)
    p.add_argument("--out", type=Path, default=Path("results"))
    args = p.parse_args()
    tables = []
    for d in PLAN:
        i, n = book(args.parsed, "iex", d), book(args.parsed, "nasdaq", d)
        for mode in ["base", "cap", "depth"]:
            a = review(d, i, n, mode)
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
    pd.concat(
        [
            daily[daily.day != d]
            .groupby(groups)
            .sum(numeric_only=True)
            .reset_index()
            .assign(omitted=d)
            for d in PLAN
        ]
    ).to_csv(args.out / "leave_one_out.csv", index=False)


if __name__ == "__main__":
    main()
