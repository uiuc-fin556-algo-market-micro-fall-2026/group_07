import unittest
from pathlib import Path
import pandas as pd
import numpy as np
from src.research.backtest import Params, run, add_fees
import datetime as dt

DAY = dt.date(2025, 2, 20)


def sample(sizes, mode="depth", side=1, wait=100):
    t = pd.Timestamp("2025-02-20 10:00", tz="America/New_York").value

    def frame(times, prices, qty):
        return pd.DataFrame(
            dict(
                ts_exch_ns=times,
                seq=range(len(times)),
                bid_px=prices[0],
                ask_px=prices[1],
                bid_sz=qty,
                ask_sz=qty,
            )
        )

    iex = frame([t - 1], (4999900, 5000000) if side == 1 else (5000300, 5000400), [100])
    nas = frame(
        [t, t + 350000, t + 1350000][: len(sizes)],
        (5000300, 5000400) if side == 1 else (4999900, 5000000),
        sizes,
    )
    return add_fees(run(iex, nas, DAY, Params(mode=mode, max_retry_ms=wait)), DAY)


class Checks(unittest.TestCase):
    def test_caps(self):
        for mode, qty in [("base", 100), ("cap", 80), ("depth", 80)]:
            self.assertEqual(sample([80], mode).iloc[0].qty_sent, qty)
        with self.assertRaises(ValueError):
            Params(mode="bad")
        self.assertEqual(Params().mode, "depth")

    def test_direction_and_fees(self):
        for side in [-1, 1]:
            x = sample([100], side=side).iloc[0]
            self.assertEqual(x.gross_pnl, 3)
            self.assertAlmostEqual(x.fees_base, 0.60 + 50003 * 27.8e-6)

    def test_causal_retry(self):
        now = sample([80, 20, 85], wait=0).iloc[0]
        self.assertEqual(now.t_hedge_ns - now.t0_ns, 350000)
        self.assertEqual(now.filled - now.hedge_top_sz, 60)
        a = sample([80, 20, 85])
        self.assertEqual(len(a), 1)
        x = a.iloc[0]
        self.assertEqual(
            (x.qty_sent, x.filled, x.outcome, x.t_hedge_ns - x.t0_ns),
            (80, 80, "hedged_retry", 1350000),
        )
        b = sample([80, 20]).iloc[0]
        self.assertEqual(
            (b.qty_sent, b.filled - b.hedge_top_sz, b.outcome), (80, 60, "flattened")
        )

    def test_output(self):
        a = pd.read_csv(Path(__file__).parents[1] / "results/execution/daily.csv")
        keys = ["day", "mode", "min_edge_ticks", "latency_us"]
        self.assertEqual(len(a), 3 * 3 * 44 * 3)
        self.assertFalse(a.duplicated(keys + ["activity"]).any())
        groups = [
            a[a.activity == v].set_index(keys).sort_index().drop(columns="activity")
            for v in ["all", "busy", "quiet"]
        ]
        np.testing.assert_allclose(groups[0], groups[1] + groups[2], atol=1e-7)
        d = a[a["mode"] == "depth"]
        self.assertTrue((d.short <= d.forced).all())


if __name__ == "__main__":
    unittest.main()


def test_walk_prices_both_sides_and_fails_closed():
    from scripts.book_walk import walk
    import pytest

    assert (
        walk({5000000: 30, 4999900: 50, 4999500: 100}, True, 100, 5000000, 30) == 1.50
    )
    assert walk({5000000: 30, 5000100: 70}, False, 100, 5000000, 30) == 0.70
    with pytest.raises(ValueError):
        walk({5000000: 30}, False, 100, 5000000, 30)
    with pytest.raises(ValueError):
        walk({5000000: 30}, False, 10, 5000000, 40)


def test_published_hedges():
    root = Path(__file__).parents[1] / "results/execution"
    daily = pd.read_csv(root / "hedge_daily.csv")
    keys = ["wait_ms", "min_edge_ticks", "latency_us"]
    assert not daily.duplicated(keys + ["day"]).any()
    assert len(daily) == 264
    assert daily.loc[daily.wait_ms == 0, "delayed"].eq(0).all()
    assert (daily.fills <= daily.signals).all()
    assert (daily.walk_cost >= 0).all()
    np.testing.assert_allclose(daily.net, daily.net_at_top - daily.walk_cost, atol=1e-8)
    np.testing.assert_allclose(daily.net, daily.gross - daily.fees, atol=1e-8)
    pooled = pd.read_csv(root / "hedge_pooled.csv").set_index(keys).sort_index()
    sums = daily.drop(columns="day").groupby(keys).sum()
    assert pooled.index.equals(sums.index)
    np.testing.assert_allclose(pooled[sums.columns], sums, atol=1e-8)
    np.testing.assert_allclose(
        pooled.fill_rate, pooled.fills / pooled.signals.replace(0, np.nan)
    )
