import unittest
from pathlib import Path
import pandas as pd
import numpy as np
from replay import order_size, eligible, pnl, review, PLAN


class Checks(unittest.TestCase):
    def test_caps(self):
        self.assertEqual(order_size(200, 25, "depth"), 25)
        self.assertEqual(order_size(200, 25, "base"), 100)
        self.assertEqual(order_size(200, np.nan, "cap"), 0)

    def test_direction_and_fees(self):
        for s in [-1, 1]:
            h = 5000300 if s == 1 else 5000000
            p = 5000000 if s == 1 else 5000300
            self.assertTrue(eligible(s, h - 100 * s, h, 50, 50, "depth"))
            self.assertFalse(eligible(s, h - 101 * s, h, 50, 50, "depth"))
            self.assertFalse(eligible(s, h, h, 49, 50, "depth"))
            gross, fee = pnl(s, p, h, 100)
            self.assertEqual(gross, 3)
            self.assertAlmostEqual(fee, 0.60 + 50003 * 27.8e-6)

    def test_causal_retry(self):
        t = pd.Timestamp("2025-02-20 10:00", tz="America/New_York").value
        cols = ["bid_px", "bid_sz", "ask_px", "ask_sz"]
        i = pd.DataFrame([[4999900, 100, 5000000, 100]], index=[t - 1], columns=cols)
        n = pd.DataFrame(
            [[5000300, q, 5000400, 100] for q in [80, 20, 85]],
            index=[t, t + 350000, t + 1350000],
            columns=cols,
        )
        a = review(PLAN[0], i, n, "depth").query("latency_us==0 and min_edge_ticks==3")
        self.assertEqual(len(a), 1)
        x = a.iloc[0]
        self.assertEqual(
            (x.qty_sent, x.filled, x.outcome, x.end),
            (80, 80, "hedged_retry", t + 1350000),
        )
        b = review(PLAN[0], i, n.iloc[:2], "depth").iloc[0]
        self.assertEqual((b.qty_sent, b.excess, b.outcome), (80, 60, "flattened"))

    def test_output(self):
        a = pd.read_csv(Path(__file__).parent / "results/daily.csv")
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
