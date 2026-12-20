# Group 07 | Cross-venue quote propagation and the value of speed on IEX

What is a faster execution worth after hedging? We replay SPY quotes, cap the initial order using both venues, and price an immediate Nasdaq hedge across displayed price levels. Run **[study.py](study.py)** from the repository root. It connects the input adapters to the shared signal, sizing, execution and fee code in [backtest.py](src/research/backtest.py), then prices residual hedges with [book_walk.py](scripts/book_walk.py). The waiting policy and the older best-price estimates are controls.

## Reproduce the presentation

With Python 3.12, run these commands in a virtual environment. No licensed files or compiler are needed to reconcile the published tables.

    python -m pip install -r requirements.txt
    python study.py
    python -m pytest -q tests

The default run checks the daily and pooled execution tables against each other. It writes two small CSVs to local-output/study/. It does not replay raw quotes.

| Minimum gap | IEX shares at 10 ms | Net at 10 ms | IEX shares at 0 ms | Net at 0 ms | Net change |
|---|---:|---:|---:|---:|---:|
| 3 cents | 527 | $15.31 | 1,623 | $36.90 | +$21.59 |
| 1 cent | 801 | $7.64 | 5,907 | -$61.29 | -$68.93 |

* **speed_value.csv** compares the same immediate-hedge strategy at two delays. The difference is total simulated USD over three sessions. Order selection and volume change with latency. Count each filled share once on IEX. Both legs incur costs. The connection fee is excluded.
* **baseline_fills.csv** pools counts across the six historical baseline days. At 3 cents, 189 of 225 signals fill at zero added delay (84%) versus 41 of 205 at 10 ms (20%). An order with a partial fill counts once. The two thresholds above are presentation examples. The output covers all four.
* **[Integration test](tests/test_study.py)** checks the quoted results and, with the optional parser built, passes synthetic DEEP+ orders and a Nasdaq quote through the same replay.

## Results and provenance

* [Execution results](results/execution/hedge_pooled.csv) cover February 20, March 5 and April 23, 2025. [Daily detail](results/execution/hedge_daily.csv) separates the dates. At a three-cent entry threshold, cutting added reaction delay from 10 ms to zero changes simulated net from $15.31 to $36.90. The difference is $21.59. March 5 accounts for about $21.20 of that change. February 20 has no qualifying signals.
* [Six-session baseline](results/execution/cohorts.csv) adds February 12, April 7 and April 9 using the original rules. Sum fills and signals before dividing. The three additional dates have published aggregate sweeps only here. They are excluded from the new ITCH pricing experiment.
* [Design and controls](docs/execution.md) and [fees](docs/fees.md). The historical baseline specification and planning documents describe earlier experiments. Use this runbook for the current pipeline.

## Execution sequence

1. At each Nasdaq best-quote update from 09:30:30 to 15:59 Eastern (exclusive), compare the prevailing IEX quote to the opposite Nasdaq price. Cap at 100 shares and the displayed quantity on both sides of the intended trade. No future size enters this decision.
2. The IEX IOC limit arrives after L + 350 µs. Only the best displayed IEX level at that time can fill, up to the quantity sent. Each IEX price spell can be taken once. One outstanding order per direction.
3. For wait_ms = 0, send a marketable hedge for the filled quantity at fill time + L, accepting adverse price movement. If the best level is insufficient, replay the cached Nasdaq ITCH events through the hedge timestamp and consume bids descending for sales or asks ascending for purchases. Match the reconstructed BBO against the original series. Stop if depth is missing. Repricing does not change order timing.
4. For wait_ms = 100, require full displayed size and at most one cent of adverse movement. Retry every millisecond and force an exit at 100 ms, walking the book as needed. This policy bears additional directional exposure. Its returns cannot isolate speed alone.
5. In both cases, net_at_top assumes all shares get the prevailing best price at the selected hedge time. walk_cost is the incremental cost net of any change to regulatory fees. residual_shares counts shares requiring deeper levels. net is after book walking and fees. delayed counts hedges waiting beyond their first attempt. Each parameter row is a different run.

Historical displayed levels are a simulation. The model assumes comparable exchange clocks, no impact, no competing consumption, and no hidden liquidity. It does not model routing outside Nasdaq or estimate live fill probabilities.

## Rebuild from licensed data

Use a separate parsed directory for each feed or data revision. Do not commit raw files, event caches, credentials, ledgers or local configuration. On Windows set PYTHONUTF8=1. Choose one route.

1. **Existing parsed inputs.** Replace PARSED with the folder containing iex/YYYYMMDD/SPY_bbo.parquet, nasdaq/YYYYMMDD/SPY_bbo.parquet and the matching Nasdaq manifest_v3.json and _events_v3 cache. Run the command below to reprice both immediate and delayed hedges, rebuild the historical controls and check all six reference tables.

       python study.py --parsed PARSED --controls

2. **Raw historical inputs.** Copy config/config.example.yaml to config/config.local.yaml. Set raw_data_dir and a fresh parsed_data_dir. Under the raw root, place the IEX DEEP files in iexdownloaderparser/data/iex_downloads/DEEP and Nasdaq PCAP shards in data/xnas/YYYYMMDD. See [data acquisition](docs/data_download.md). Run the following instead.

       python study.py --extract --controls

3. **Optional order-level input.** With a C++17 compiler, make and zlib development headers, build the [DEEP+ adapter](deep_plus/README.md). Use a fresh configured parsed root, a folder PLUS containing YYYYMMDD.pcap.gz files, and matching Nasdaq ITCH data. Replace YYYYMMDD with an actual paired date. Keep outputs separate from the historical comparison.

       make -C deep_plus
       python -m pytest -q tests deep_plus/tests
       python study.py --extract --deep-plus PLUS --dates YYYYMMDD --out local-output/plus

For new dates, use the same engine for any team member. For example, with paired data for all six days:

    python study.py --parsed PARSED --dates 20250212 20250220 20250305 20250407 20250409 20250423 --out local-output/six

This requires the actual books and event caches for every requested day. The three additional published sweeps cannot supply depth. Without --controls the replay writes hedge_daily.csv, hedge_pooled.csv and speed_value.csv. Only --controls checks the original reference dates. Use a separate output directory for each experiment.

For quote propagation, run python scripts/quote_lags.py --date 20250220 against the configured parsed directory. This diagnostic measures quote responses independently of trading P&L. The older plotting and planning files are retained for provenance.

## Team integration

* Aditi Bhatt: [DEEP+ decoder and conversion](deep_plus/) adapted from [6449946](https://github.com/AditiB12/Cross-Venue-Quote-Propagation-and-the-Value-of-Speed-on-IEX/tree/6449946cefb6a000cd9d0e7868f29e711d95d8f7), including synthetic packet tests. The optional directional lag diagnostic has its own event definition. The empirical IEX input is DEEP price-level data. The DEEP+ path is tested on synthetic events only.
* Yiqi Xu: DEEP and ITCH processing, reference strategy, fees, quote propagation and research diagnostics from course commit 271fa40. Use scripts/quote_lags.py for the empirical lag analysis. The single-day plotting CLI scripts/py_latency_sweep.py keeps separate mode-specific caches for BBO controls.
* Qunbo Zhou: liquidity-aware sizing, execution rules, ITCH hedge repricing, parameter sweeps, sensitivity checks and integration. All execution policies use src/research/backtest.py. No member-specific copy of the engine is needed.
