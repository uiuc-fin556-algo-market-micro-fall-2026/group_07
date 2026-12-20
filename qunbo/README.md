# SPY | Can the hedge actually trade?
Qunbo Zhou, Group 07. Extension of Yiqi Xu's shared v2 specification in ../yiqi/docs/strategy_spec.md. All P&L is simulated USD. Dates are 2025-02-20, 03-05 and 04-23. No raw or trade-level files are included.

## Reproduction
Install numpy, pandas and pyarrow in Python 3.11+. From this directory run:

    python replay.py PATH_TO_PARSED
    python test_replay.py
    python compare.py

Use the team's IEX DEEP and NASDAQ ITCH SPY best-quote tables at PATH_TO_PARSED/{iex,nasdaq}/YYYYMMDD/SPY_bbo.parquet. Exchange time is Unix nanoseconds, prices are USD times 10,000. The tests and comparison can run on the committed aggregates without local market data. compare.py reads Yiqi's sibling directory. Only base is comparable across all six dates.

## Three executions of the same strategy
At each NASDAQ update from 09:30:30 inclusive to 15:59 Eastern exclusive, compare the prevailing IEX quote to the opposite NASDAQ price. Same-stamp updates use the final sequence. Buy the stale ask or sell the stale bid at an edge of at least N cents. One order per side may be outstanding. Never take the same IEX price spell twice. Order arrival is t0 + L + 350 microseconds. An IOC fills up to displayed IEX quantity at the limit or better. First hedge attempt is arrival + L. Allow one cent of adverse movement from the NASDAQ signal price. Retry every millisecond for up to 100 ms.

* base follows v2. Size is at most 100 shares and the IEX quantity at signal. Assume a full hedge at best price.
* cap also sizes against NASDAQ liquidity visible at signal time. Future book states never determine the initial quantity.
* depth adds an all-or-none size check at each hedge attempt. Insufficient displayed size delays the entire hedge. This is a scenario, not actual queue simulation. At timeout, mark the forced exit at the current best price even if insufficient. Report uncovered shares explicitly.

Each leg costs 0.003 USD per share plus 27.80 USD per million of sale notional on the sell side only, using the team's historical schedule. net_1c through net_10c deduct hypothetical extra cost only on shares above available hedge size. These are sensitivity assumptions. Quiet means no best-quote update on either venue in the preceding millisecond, filtered after replay. Busy is its complement. Never sum across alternative settings. Blank rates have no signals.

## Interpretation
At 3 cents and zero added latency, excess shares fall from 285 to 65 to 15 across base, cap and depth. The depth model earns 45.14 vs 27.65 USD at 10 ms. After charging 3 cents per excess share, the fast result is 44.69 USD. The fast advantage ranges from 1.24 to 17.49 USD when leaving one day out. Only two dates produce signals at this threshold. At 1 cent the faster version loses money. A higher fill rate does not ensure a higher profit.

The model assumes comparable clocks, instantaneous observation at signal time and no market impact. Latency affects both legs, and different orders in flight change signal counts. Displayed size may vanish before execution. No full-depth or queue reconstruction is implied. The three thresholds above 1 cent are sensitivity checks, not independently selected holdout strategies.
