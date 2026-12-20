# Group 07 | Cross-venue quote propagation and the value of speed on IEX

What is a faster execution worth after hedging? We replay SPY quotes, cap the initial order using both venues, and price an immediate Nasdaq hedge across displayed price levels. The default research entry point is **scripts/book_walk.py**. The waiting policy and the older best-price estimates are controls.

## Results and provenance

* [Execution results](results/execution/hedge_pooled.csv) cover February 20, March 5 and April 23, 2025. [Daily detail](results/execution/hedge_daily.csv) separates the dates. At a three-cent entry threshold, cutting added reaction delay from 10 ms to zero changes simulated net from $15.31 to $36.90. The difference is $21.59. March 5 accounts for about $21.20 of that change. February 20 has no qualifying signals.
* [Six-session baseline](results/execution/cohorts.csv) adds February 12, April 7 and April 9 using the original rules. Sum fills and signals before dividing. The three additional dates have published aggregate sweeps only here. They are excluded from the new ITCH pricing experiment.
* [Design and controls](docs/execution.md) and [fees](docs/fees.md). The historical baseline specification and planning documents describe earlier experiments. Use this runbook for the current pipeline.

## Execution sequence

1. At each Nasdaq best-quote update from 09:30:30 to 15:59 Eastern (exclusive), compare the prevailing IEX quote to the opposite Nasdaq price. Cap at 100 shares and the displayed quantity on both sides of the intended trade. No future size enters this decision.
2. The IEX IOC limit arrives after L + 350 µs. Only the best displayed IEX level at that time can fill, up to the quantity sent. Each IEX price spell can be taken once. One outstanding order per direction.
3. For wait_ms = 0, send a marketable hedge for the filled quantity at fill time + L, accepting adverse price movement. If the best level is insufficient, replay the cached Nasdaq ITCH events through the hedge timestamp and consume bids descending for sales or asks ascending for purchases. Match the reconstructed BBO against the original series. Stop if depth is missing. repricing does not change order timing.
4. For wait_ms = 100, require full displayed size and at most one cent of adverse movement. Retry every millisecond and force an exit at 100 ms, walking the book as needed. This policy bears additional directional exposure. Its returns cannot isolate speed alone.
5. In both cases, net_at_top assumes all shares get the prevailing best price at the selected hedge time. walk_cost is the incremental cost net of any change to regulatory fees. residual_shares counts shares requiring deeper levels. net is after book walking and fees. delayed counts hedges waiting beyond their first attempt. Each parameter row is a different run.

Historical displayed levels are a simulation. The model assumes comparable exchange clocks, no impact, no competing consumption, and no hidden liquidity. It does not model routing outside Nasdaq or estimate live fill probabilities.

## Run locally

Use Python 3.12 in a virtual environment from the repository root. On Windows enable UTF-8 with PYTHONUTF8=1. For the optional C++ parser use a C++17 compiler, make and zlib development headers.

    python -m pip install -r requirements.txt
    python -m pytest -q tests
    make -C deep_plus
    python -m pytest -q deep_plus/tests

No private inputs are needed for these tests. To recompute the six-session baseline comparison from tracked tables run python scripts/compare_cohorts.py. Outputs default to local-output/.

For full reproduction, supply authorized data externally. Configure config/config.local.yaml from config/config.example.yaml. Use a clean parsed directory. Raw IEX files go under iexdownloaderparser/data/iex_downloads/DEEP and Nasdaq files under data/xnas/YYYYMMDD relative to raw_data_dir. For each study date run both commands, replacing the date below.

    python scripts/iex_deep_extract.py --date 20250220 --resumable-above 1e12
    python scripts/nasdaq_itch_extract.py --date 20250220 --max-seconds 86400

Use the parsed directory in place of PARSED below. It must contain iex and nasdaq per-date SPY_bbo.parquet plus the Nasdaq manifest_v3.json and _events_v3 cache for the book walk. A clean extraction must be complete before proceeding.

    python scripts/book_walk.py PARSED
    python scripts/replay.py PARSED --modes base cap depth
    python scripts/compare_cohorts.py --input local-output
    python scripts/verify.py local-output

Verification compares all six regenerated tables with committed references by key. For additional dates pass --dates YYYYMMDD ... to the replay commands and use a separate --out folder. Rebuild caches after changing raw inputs. Never commit captures, event caches, order ledgers, credentials or local configuration.

## Team integration

* Aditi Bhatt: [DEEP+ decoder and conversion](deep_plus/) adapted from [6449946](https://github.com/AditiB12/Cross-Venue-Quote-Propagation-and-the-Value-of-Speed-on-IEX/tree/6449946cefb6a000cd9d0e7868f29e711d95d8f7), including synthetic packet tests. The optional directional lag diagnostic has its own event definition. The empirical IEX input is DEEP price-level data. The DEEP+ path is tested on synthetic events only.
* Yiqi Xu: DEEP and ITCH processing, reference strategy, fees, quote propagation and research diagnostics from course commit 271fa40. Use scripts/quote_lags.py for the empirical lag analysis. The single-day plotting CLI scripts/py_latency_sweep.py keeps separate mode-specific caches for BBO controls.
* Qunbo Zhou: liquidity-aware sizing, execution rules, ITCH hedge repricing, parameter sweeps, sensitivity checks and integration. All execution policies use src/research/backtest.py. No member-specific copy of the engine is needed.
