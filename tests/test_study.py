import gzip
import subprocess
import sys

import pandas as pd
import pytest

from scripts.compare_cohorts import baseline, fill_rates
from study import PLAN, REFERENCE, ROOT, summarize, validate_inputs
from scripts.book_walk import reprice
from deep_plus.scripts.make_sample import capture, order, packet, system
from deep_plus.scripts.to_parquet import convert_run


def test_presentation_numbers():
    totals = summarize(REFERENCE, PLAN)
    assert totals.net_change_usd.round(2).tolist() == [-68.93, 13.88, 21.59, 30.96]
    assert totals.shares_10ms.tolist() == [801, 568, 527, 380]
    assert totals.shares_0ms.tolist() == [5907, 2513, 1623, 1174]
    rates = fill_rates(baseline(REFERENCE)).loc[3]
    assert rates.loc[[0, 10000], ["fills", "signals"]].values.tolist() == [
        [189, 225],
        [41, 205],
    ]
    assert rates.loc[[0, 10000], "fill_rate"].tolist() == pytest.approx([0.84, 0.20])


@pytest.mark.parametrize("error", ["duplicate", "missing", "cost"])
def test_reject_inconsistent_results(tmp_path, error):
    df = pd.read_csv(REFERENCE / "hedge_daily.csv")
    if error == "duplicate":
        df = pd.concat([df, df.iloc[:1]])
    elif error == "missing":
        df = df.iloc[1:]
    else:
        df.loc[0, "fees"] += 1
    df.to_csv(tmp_path / "hedge_daily.csv", index=False)
    with pytest.raises((ValueError, AssertionError)):
        summarize(tmp_path, PLAN)


def test_missing_book_cannot_be_counted_as_zero(tmp_path):
    with pytest.raises(FileNotFoundError):
        validate_inputs(tmp_path, PLAN[0])


def test_deep_plus_to_execution(tmp_path):
    """Artificial IEX orders and Nasdaq BBO, no historical input."""
    parser = ROOT / "deep_plus/build/iex_parser"
    if sys.platform == "win32":
        parser = parser.with_suffix(".exe")
    if not parser.is_file():
        pytest.skip("Build the optional DEEP+ parser first")
    day = PLAN[0]
    t = pd.Timestamp("2025-02-20 10:00", tz="America/New_York").value
    messages = [
        system("O", t - 3),
        order("a", 1, 100, 4999900, ord("8"), t - 2),
        order("a", 2, 100, 5000000, ord("5"), t - 1),
        system("C", t + 1000000000),
    ]
    source = tmp_path / "synthetic.pcap.gz"
    source.write_bytes(gzip.compress(capture([packet(messages, 1)])))
    subprocess.run([str(parser), str(source), str(tmp_path / "csv")], check=True)
    convert_run(tmp_path / "csv", tmp_path / "iex" / day)
    dest = tmp_path / "nasdaq" / day
    dest.mkdir(parents=True)
    pd.DataFrame(
        [
            dict(
                ts_exch_ns=t,
                ts_capture_ns=t,
                venue="NASDAQ",
                symbol="SPY",
                bid_px=5000300,
                bid_sz=30,
                ask_px=5000400,
                ask_sz=100,
                seq=1,
            )
        ]
    ).to_parquet(dest / "SPY_bbo.parquet", index=False)
    study = reprice(tmp_path, day)
    trade = study.query(
        "wait_ms == 0 and min_edge_ticks == 3 and latency_us == 0"
    ).iloc[0]
    assert trade.shares == 30
    assert trade.gross == pytest.approx(0.90)
    assert trade.net == pytest.approx(0.90 - 0.18 - 30 * 500.03 * 27.8e-6)
