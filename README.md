# Cross-venue quote propagation and the value of speed on IEX

**FIN 556 · University of Illinois Urbana-Champaign · Fall 2026 · Group 07**

Qunbo Zhou · Yiqi Xu · Aditi Bhatt

How much should a trading firm pay for faster execution? We replay SPY quotes on IEX and Nasdaq, vary the delay before each order, and measure what remains after hedging and fees. A faster strategy reaches more opportunities. Whether those opportunities make money depends on the minimum price gap required to trade.

## Findings

**Execution economics across three sessions.** The table compares two runs of the same strategy on February 20, March 5 and April 23, 2025. Each row changes the minimum gap. Shares count the IEX leg once. Net profit is in USD before connectivity costs.

| Minimum gap per share | Shares at 10 ms | Shares at 0 ms | Net at 10 ms | Net at 0 ms | Change |
|---|---:|---:|---:|---:|---:|
| 1¢ | 801 | 5,907 | $7.64 | −$61.29 | **−$68.93** |
| 2¢ | 568 | 2,513 | $15.47 | $29.35 | +$13.88 |
| 3¢ | 527 | 1,623 | $15.31 | $36.90 | **+$21.59** |
| 4¢ | 380 | 1,174 | $6.43 | $37.39 | +$30.96 |

At 3¢, removing 10 ms of reaction delay increased the number of filled orders from 6 to 26. The extra $21.59 is the break-even upgrade cost for this replay. March 5 contributed $21.20 of the change. At 1¢ with zero added delay, gross profit averaged 1.11¢ per share while fees averaged 2.15¢. More volume amplified the loss. The replay changes both trade selection and quantity, so the dollar difference cannot be scaled linearly to another order size.

[Daily execution results](results/execution/hedge_daily.csv) · [Pooled results](results/execution/hedge_pooled.csv). Select `wait_ms = 0` for the headline numbers. Differences use unrounded totals.

**Fill probability across six sessions.** A separate baseline includes February 12, April 7 and April 9. At a 3¢ gap, 189 of 225 signals filled at zero added delay (84%) versus 41 of 205 at 10 ms (20%). Partial fills count once. Outstanding orders can block new signals, so the denominators differ. We pool counts before dividing. The three additional dates have [baseline aggregates](results/baseline/) only and do not enter the depth-based profit calculation.

## Quick start without market data

Use Python 3.12 from the repository root. Activate a virtual environment first.

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell instead
# .\.venv\Scripts\Activate.ps1
# $env:PYTHONUTF8 = "1"

python -m pip install -r requirements.txt
python study.py
python -m pytest -q tests
```

[study.py](study.py) reconciles the committed daily and pooled tables and regenerates two summaries under `local-output/study/`. This mode requires no licensed feeds. It checks published arithmetic. A fresh order replay requires the inputs described below.

| Generated file | Contents |
|---|---|
| `speed_value.csv` | Filled orders, shares, gross profit, fees, net profit and the 10 ms to 0 ms difference for each threshold |
| `baseline_fills.csv` | Pooled six-session signals, fills and fill rates for all 44 threshold and delay combinations |

The optional DEEP+ integration test skips when its C++ parser has not been built.

## How the study works

1. **Reconstruct quotes.** [IEX DEEP](src/research/iex_deep.py) provides displayed size by price. [Nasdaq ITCH](src/research/nasdaq_itch.py) supplies order events. Both produce the [same best bid and offer schema](docs/data_format.md). Prices use integer units of $0.0001 and exchange timestamps use nanoseconds.
2. **Measure propagation.** [Quote lags](src/research/quote_lags.py) measure how long an exposed IEX price persists around a Nasdaq move. This diagnostic is separate from the order decision. See the summaries for [February 12](results/quote_lags_20250212_min1/summary.md), [April 7](results/quote_lags_20250407_min1/summary.md) and [April 9](results/quote_lags_20250409_min1/summary.md).
3. **Select orders.** At each Nasdaq best-quote update from 09:30:30 inclusive to 15:59:00 exclusive, New York time, the [shared engine](src/research/backtest.py) uses the latest IEX quote at or before the update. Either direction can qualify. Size is capped at 100 shares and the smaller displayed quantity across the two legs.
4. **Execute and hedge.** With added delay `L`, an immediate-or-cancel order reaches IEX at `t + L + 350 µs`. Fill only at the limit or better, up to displayed size. Allow one outstanding order per direction and one fill per uninterrupted IEX price. Hedge only filled shares on Nasdaq at `t + 2L + 350 µs`. At zero added delay, IEX still imposes 350 µs.
5. **Price the hedge.** [Book walking](scripts/book_walk.py) prices any excess quantity against successively worse displayed levels at hedge arrival. The reconstructed top of book must match the saved quotes. At 3¢ and zero added delay, 50 shares required deeper levels, reducing simulated profit by $10.
6. **Deduct costs.** Each leg costs $0.003 per share. Sales also incur $27.80 per million dollars under the [historical fee schedule](docs/fees.md). Net profit equals gross profit after walking the book less fees. The [parameter grid](scripts/replay.py) covers four entry gaps and eleven delays.

The simulation assumes comparable clocks, no market impact, no competing consumption of displayed liquidity and no hidden liquidity. A separate 100 ms retry policy permits directional exposure. The [historical controls](docs/execution.md) use distinct execution assumptions. Never add results across policies, delays or thresholds.

## Replay with authorized data

Keep licensed captures, parsed data, caches, order ledgers and local configuration outside version control. Use fresh input caches for each data revision. The reference dates are `20250220`, `20250305` and `20250423`.

### From parsed data

Replace `PARSED` with a directory containing the following for each date.

```text
PARSED/
  iex/YYYYMMDD/SPY_bbo.parquet
  nasdaq/YYYYMMDD/SPY_bbo.parquet
  nasdaq/YYYYMMDD/manifest_v3.json
  nasdaq/YYYYMMDD/_events_v3/*.npz
```

```bash
python study.py --parsed PARSED --controls
```

This runs immediate and delayed hedges, rebuilds the baseline controls, incorporates the three archived sweeps, and compares all six tables with [the reference outputs](results/execution/) by parameter key. The [verification script](scripts/verify.py) checks daily, pooled, leave-one-out, cohort and both hedge tables. Missing or ambiguous Nasdaq caches fail validation.

For another paired sample, omit `--controls` and use a separate destination. For example, to replay one day:

```bash
python study.py --parsed PARSED --dates 20250305 --out local-output/march5
```

### From raw DEEP and ITCH captures

Copy [config.example.yaml](config/config.example.yaml) to `config/config.local.yaml`. Set `raw_data_dir` and a fresh `parsed_data_dir`. Under the raw root, place IEX DEEP files in `iexdownloaderparser/data/iex_downloads/DEEP/` and Nasdaq shards in `data/xnas/YYYYMMDD/`. Include the corresponding server size lists to check completeness. See [data acquisition](docs/data_download.md). Set `results_dir` to an untracked directory for diagnostic plots.

```bash
python study.py --extract --controls
python scripts/quote_lags.py --date 20250220
```

### Optional DEEP+ adapter

The historical study uses IEX DEEP price levels. The [DEEP+ adapter](deep_plus/README.md) provides an alternative order-level path. Its integration test passes a synthetic compressed capture through decoding, Parquet conversion and the same execution engine. Historical DEEP+ coverage has not been validated.

Build with C++17, Make and zlib development headers. Run from the repository root.

```bash
make -C deep_plus
python -m pytest -q tests deep_plus/tests
```

For authorized paired inputs, use a separate clean parsed directory. Replace `PLUS` with the directory containing `YYYYMMDD.pcap.gz` and supply matching Nasdaq data.

```bash
python study.py --extract --deep-plus PLUS --dates YYYYMMDD --out local-output/plus
```

## Contributions

| Contributor | Work |
|---|---|
| Aditi Bhatt | [DEEP+ parser and conversion](deep_plus/), order book reconstruction, synthetic fixtures and lag diagnostics adapted from [the original repository](https://github.com/AditiB12/Cross-Venue-Quote-Propagation-and-the-Value-of-Speed-on-IEX/tree/6449946cefb6a000cd9d0e7868f29e711d95d8f7) |
| Yiqi Xu | DEEP and ITCH processing, quote propagation, reference execution, fee model and [baseline research](https://github.com/uiuc-fin556-algo-market-micro-fall-2026/group_07/commit/271fa40) |
| Qunbo Zhou | Liquidity-aware execution, Nasdaq depth pricing, sensitivity analysis, team integration and reproducibility checks |
