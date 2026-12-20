"""Single entry point for SPY execution, controls and presentation metrics."""

import argparse
import json
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from src import config
from scripts.replay import GRID, PLAN
from scripts.verify import verify
from scripts.compare_cohorts import baseline, fill_rates

ROOT = Path(__file__).resolve().parent
REFERENCE = ROOT / "results/execution"


def run(script, *args):
    subprocess.run([sys.executable, str(ROOT / script), *map(str, args)], check=True)


def validate_inputs(parsed, day):
    folder = parsed / "nasdaq" / day
    for venue in ("iex", "nasdaq"):
        path = parsed / venue / day / "SPY_bbo.parquet"
        count = pq.read_metadata(path).num_rows
        if count == 0:
            raise ValueError(f"Empty book: {path}")
    # Even sessions without a hedge shortfall need a completed ITCH build.
    manifest = json.loads((folder / "manifest_v3.json").read_text())
    count = pq.read_metadata(folder / "SPY_bbo.parquet").num_rows
    stats = manifest["book"]
    if stats["bbo_rows"] != count or not manifest["files"]:
        raise ValueError(f"Incomplete Nasdaq build for {day}")
    if any(stats[k] for k in ("unknown_ref", "duplicate_add", "over_execution")):
        raise ValueError(f"Unresolved order book errors for {day}")
    for name in manifest["files"]:
        if len(list((folder / "_events_v3").glob(name + ".*.npz"))) != 1:
            raise ValueError(f"Missing or ambiguous ITCH cache for {name}")


def prepare(day, parsed, plus):
    """Keep the two mutually exclusive IEX feed formats separate."""
    target = parsed / "iex" / day
    if plus:
        if target.exists():
            raise FileExistsError(f"Use a fresh DEEP+ destination: {target}")
        with tempfile.TemporaryDirectory() as tmp:
            csv_dir = Path(tmp) / "csv"
            subprocess.run(
                [
                    str(ROOT / "deep_plus/build/iex_parser"),
                    str(plus / f"{day}.pcap.gz"),
                    str(csv_dir),
                ],
                check=True,
            )
            run("deep_plus/scripts/to_parquet.py", csv_dir, target)
    else:
        run("scripts/iex_deep_extract.py", "--date", day, "--resumable-above", "1e12")
    run("scripts/nasdaq_itch_extract.py", "--date", day, "--max-seconds", 86400)


def summarize(folder, dates):
    """Reconcile the immediate strategy independently of the delayed control."""
    daily = pd.read_csv(folder / "hedge_daily.csv", dtype={"day": str})
    daily = daily.loc[daily.wait_ms == 0]
    keys = list(GRID.names)
    if daily.isna().any().any():
        raise ValueError("Missing daily metric")
    if set(daily.day) != set(dates):
        raise ValueError("Execution dates differ from requested sessions")
    for day, rows in daily.groupby("day"):
        if not rows.set_index(keys).sort_index().index.equals(GRID):
            raise ValueError(f"Incomplete or duplicate grid on {day}")
    if not (
        (daily.delayed == 0)
        & (daily.fills <= daily.signals)
        & (daily.shares >= daily.fills)
        & (daily.shares <= 100 * daily.fills)
        & (daily.fills >= 0)
        & (daily.fees >= 0)
        & (daily.walk_cost >= 0)
    ).all():
        raise ValueError("Invalid timing, volume or costs")
    np.testing.assert_allclose(daily.net, daily.gross - daily.fees, atol=1e-8)
    np.testing.assert_allclose(daily.net, daily.net_at_top - daily.walk_cost, atol=1e-8)
    sums = daily.groupby(keys).sum(numeric_only=True)
    pooled = pd.read_csv(folder / "hedge_pooled.csv")
    actual = pooled.loc[pooled.wait_ms == 0].set_index(keys).sort_index()
    pd.testing.assert_frame_equal(
        sums, actual[sums.columns], check_dtype=False, atol=1e-8
    )
    cols = ["fills", "shares", "gross", "fees", "net"]
    fast, slow = [sums.xs(delay, level="latency_us")[cols] for delay in (0, 10000)]
    result = slow.add_suffix("_10ms").join(fast.add_suffix("_0ms"))
    result["net_change_usd"] = fast.net - slow.net
    result["sessions"] = len(dates)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument(
        "--parsed", type=Path, help="existing paired SPY books and ITCH cache"
    )
    inputs.add_argument(
        "--extract", action="store_true", help="use raw data from local config"
    )
    parser.add_argument(
        "--deep-plus", type=Path, help="with --extract, use YYYYMMDD.pcap.gz files"
    )
    parser.add_argument("--dates", nargs="+", default=PLAN)
    parser.add_argument("--out", type=Path, default=ROOT / "local-output/study")
    parser.add_argument(
        "--controls", action="store_true", help="reproduce all published controls"
    )
    args = parser.parse_args()
    dates, out = args.dates, args.out.resolve()
    try:
        normalized = [datetime.strptime(d, "%Y%m%d").strftime("%Y%m%d") for d in dates]
    except ValueError as exc:
        parser.error(str(exc))
    if len(set(dates)) != len(dates) or normalized != dates:
        parser.error("Use distinct YYYYMMDD dates")
    if args.deep_plus and not args.extract:
        parser.error("--deep-plus requires --extract")
    rebuild = args.extract or args.parsed is not None
    if (args.controls or not rebuild) and (set(dates) != set(PLAN) or args.deep_plus):
        parser.error("Published references require the original three DEEP sessions")
    if args.controls and not rebuild:
        parser.error("--controls requires --parsed or --extract")
    if out.is_relative_to(ROOT / "results") or out.is_relative_to(
        config.raw_data_dir().resolve()
    ):
        parser.error("Choose an output outside the reference and raw data directories")
    source = REFERENCE
    if rebuild:
        parsed = args.parsed or config.parsed_data_dir()
        if args.extract:
            if parsed.resolve().is_relative_to(config.raw_data_dir().resolve()):
                parser.error("Keep parsed output outside raw_data_dir")
            if args.deep_plus and parsed.resolve().is_relative_to(
                args.deep_plus.resolve()
            ):
                parser.error("Keep parsed output outside the DEEP+ source")
            for day in dates:
                for venue in ("iex", "nasdaq"):
                    if (parsed / venue / day / "SPY_bbo.parquet").exists():
                        parser.error(
                            "Use --parsed for existing books or extract in a fresh directory"
                        )
        for day in dates:
            if args.extract:
                prepare(day, parsed, args.deep_plus)
            validate_inputs(parsed, day)
        run("scripts/book_walk.py", parsed, "--dates", *dates, "--out", out)
        source = out
        if args.controls:
            run(
                "scripts/replay.py",
                parsed,
                "--modes",
                "base",
                "cap",
                "depth",
                "--out",
                out,
            )
            run("scripts/compare_cohorts.py", "--input", out, "--out", out)
            verify(out)
    summary = summarize(source, dates)
    out.mkdir(exist_ok=True, parents=True)
    if not rebuild or args.controls:
        rates = fill_rates(baseline(source))
        rates.to_csv(out / "baseline_fills.csv")
        print("Six-session baseline at 3 cents")
        print(rates.loc[3].loc[[0, 10000]].to_string())
    summary.to_csv(out / "speed_value.csv", float_format="%.8f")
    print(
        "Immediate hedge |",
        ", ".join(dates),
        "|",
        "replay" if rebuild else "published tables",
    )
    print(summary.round(2).to_string())


if __name__ == "__main__":
    main()
