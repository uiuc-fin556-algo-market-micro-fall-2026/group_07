from pathlib import Path
import pandas as pd
import sys


def verify(src):
    root = Path(__file__).resolve().parents[1] / "results/execution"
    for name in [
        "daily",
        "pooled",
        "leave_one_out",
        "cohorts",
        "hedge_daily",
        "hedge_pooled",
    ]:
        a = pd.read_csv(root / (name + ".csv"))
        b = pd.read_csv(Path(src) / (name + ".csv"))
        keys = [
            k
            for k in [
                "day",
                "omitted",
                "wait_ms",
                "mode",
                "owner",
                "activity",
                "min_edge_ticks",
                "latency_us",
            ]
            if k in a
        ]
        if a.duplicated(keys).any() or b.duplicated(keys).any():
            raise ValueError("Duplicate parameters")
        pd.testing.assert_frame_equal(
            a.set_index(keys).sort_index(),
            b.set_index(keys).sort_index(),
            check_dtype=False,
            atol=1e-8,
            rtol=1e-10,
        )
        print(name, len(a), "rows matched")


if __name__ == "__main__":
    verify(sys.argv[1])
