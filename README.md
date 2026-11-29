# Ride the move, trail the stop

[![Rank](https://make.fun/badge/btc-race-24h-20261130-0200/emafajriana/btc-race-24h-20261130-0200-entry/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200)
[![Reward](https://make.fun/badge/btc-race-24h-20261130-0200/emafajriana/btc-race-24h-20261130-0200-entry/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200)
[![make.fun](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200)

A patient trailing-momentum bot for the make.fun competition
**[Race a BTC trading bot live for 24 hours](https://make.fun/bounty/btc-race-24h-20261130-0200)**.
It trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute on-chain
bars, with $1,000 of paper money, in a 24-hour race.

## Strategy

Long-only, one position at a time, few high-quality trades:

- **Entry (flat):** the close is up at least +0.50% over the last 60
  minutes AND above its 60-minute EMA — then buy with 95% of cash.
- **Exit (holding):** a 1.5% trailing stop under the best close since
  entry, a 3.0% hard stop under the average entry price, or a 10%
  equity drawdown halt that parks the bot in cash for the rest of the run.
- **Cooldown:** 20 bars flat after an exit before re-entering; no new
  entries after bar 1380.

A round trip costs about 26 bps in fees, slippage and price impact, so
the entry bar is set high enough that only moves worth catching trigger
a trade. Pure function of the bars the harness sends: no clock, no
environment, no randomness.

## Local grading (dev window)

Replayed with the exact harness fill math (next-open fills, 4 bps fee,
2 bps slippage, constant-product impact) against the kit's frozen dev
window of 1,440 one-minute bars:

- **Net PnL: +$14.53** (dev gate: > $0)
- **Trades: 2** (one round trip: buy seq 809, sell seq 1393)
- **Max drawdown: 1.77%** (guardrail: ≤ 25%)
- **Fees: $0.77**, zero rejected orders

Two NDJSON runs of the real entrypoint are byte-identical, including
one run as uid 65534 against a read-only repo copy (see BUILD-REPORT.md
in the build directory — this repository ships only the bot).

## Layout

- `main.py` — the strategy (Python 3.13, standard library only)
- `vendor/makefun_bars.py` — byte-for-byte copy of the kit's Python SDK
  shim (the rules leave a verbatim shim under `vendor/` out of the
  authorship counts)
- `.makefun/owner.json` — claim file naming the payout wallet
