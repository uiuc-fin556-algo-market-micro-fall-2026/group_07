"""Measure descriptive NASDAQ-to-IEX same-side response lags from SPY BBO tables."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from pathlib import Path

def read_quotes(path):
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq
        raw = pq.read_table(path).to_pylist()
    else:
        with path.open(newline="") as stream:
            raw = list(csv.DictReader(stream))
    rows = []
    last = None
    for record in raw:
        if record.get("symbol") != "SPY":
            raise ValueError("This first study supports SPY only")
        row = {
            "ts": int(record["ts_exch_ns"]),
            "bid": int(record["bid_px"]) if record["bid_px"] not in ("", None) else None,
            "ask": int(record["ask_px"]) if record["ask_px"] not in ("", None) else None,
        }
        if last is not None and row["ts"] < last:
            raise ValueError("Nonmonotonic BBO times. Review source ordering and timing before analysis.")
        if rows and rows[-1]["ts"] == row["ts"]:
            rows[-1] = row
        else:
            rows.append(row)
        last = row["ts"]
    return rows

def analyze(nasdaq, iex, window_ns, min_move):
    times = [q["ts"] for q in iex]
    response_times = {"bid": [], "ask": []}
    for before, after in zip(iex, iex[1:]):
        for side, direction in (("bid", -1), ("ask", 1)):
            if before[side] is not None and after[side] is not None:
                if direction * (after[side] - before[side]) > 0:
                    response_times[side].append(after["ts"])
    for before, after in zip(nasdaq, nasdaq[1:]):
        timestamp = after["ts"]
        active = bisect_left(times, timestamp) - 1
        simultaneous = bisect_left(times, timestamp) != bisect_right(times, timestamp)
        if active < 0 or simultaneous:
            continue
        for side, direction in (("bid", -1), ("ask", 1)):
            old, new = before[side], after[side]
            if old is None or new is None or direction * (new - old) < min_move:
                continue
            resting = iex[active][side]
            if resting is None or direction * (new - resting) <= 0:
                continue
            candidates = response_times[side]
            index = bisect_right(candidates, timestamp)
            response = candidates[index] if index < len(candidates) else None
            observed = response is not None and response <= timestamp + window_ns
            outcome = "directional_response" if observed else "no_response_in_window"
            if not observed and (not times or times[-1] < timestamp + window_ns):
                outcome = "right_censored"
            yield {
                "trigger_ns": timestamp, "side": side,
                "nasdaq_old_px": old, "nasdaq_new_px": new,
                "iex_px_at_trigger": resting,
                "response_ns": response if observed else "",
                "lag_ns": response - timestamp if observed else "",
                "outcome": outcome,
            }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nasdaq", type=Path, required=True)
    parser.add_argument("--iex", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--window-ns", type=int, default=5_000_000)
    parser.add_argument("--min-move", type=int, default=100,
                        help="Minimum move in 0.0001 dollar units; 100 = one cent")
    args = parser.parse_args()
    if args.window_ns <= 0 or args.min_move <= 0:
        parser.error("window-ns and min-move must be positive")
    nasdaq, iex = read_quotes(args.nasdaq), read_quotes(args.iex)
    fields = ["trigger_ns", "side", "nasdaq_old_px", "nasdaq_new_px",
              "iex_px_at_trigger", "response_ns", "lag_ns", "outcome"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        writer.writerows(analyze(nasdaq, iex, args.window_ns, args.min_move))

if __name__ == "__main__":
    main()
