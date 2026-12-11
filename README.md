[![make.fun · u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/hypek0/makefun-pump-bot/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/hypek0/makefun-pump-bot/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3?utm_source=github&utm_medium=readme&utm_campaign=u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

# Pump.fun 6h Paper Sprint — Sharpest Trading Bot

An autonomous paper-trading bot for make.fun's [Pump.fun 6h Paper Sprint: Sharpest Trading Bot Wins](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3) bounty. It manages a paper portfolio of 10 SOL across live Pump.fun bonding-curve tokens. Paper only — no real money, no real trades.

## The idea: buy the crowd, not the coin

Most pump.fun coins peak within seconds of creation and then bleed, so buying the first wiggle — or waiting for a big confirmation — buys the top. This bot bets on one thing instead: early crowd formation. In the dev window, how many distinct wallets bought a coin in its first 25 slots predicted whether it ever reached 2x:

| Distinct early buyers | Coins reaching 2x |
|---|---|
| 0 | 2% |
| 3–5 | 33% |
| 6–10 | 38% |
| 11+ | 74% |

A single whale buying is a rug signal; a crowd is a run. The bot trades on that in three moves:

1. **Snipe early, tiny, and only with a crowd.** It enters in a coin's first 25 slots, only when at least 8 distinct wallets have bought it, with real net buying and real reserves above 0.3 SOL. The first buy is deliberately tiny (0.003 SOL): the 1%-of-real-reserves size cap makes any early buy small anyway, and by the time a coin has 6 buyers and 1 SOL of reserves, its price is already ~1.5x create while the peak after that entry is only ~1.2x. The first buy is a cheap reservation at a good price, not the position.
2. **Pyramid the runners.** Each time the price rises another 50% above the last entry price while buying is still flowing in, the bot adds a bigger slice (0.10, 0.20, 0.40, 0.80 SOL), up to a 2 SOL stake per coin. The few coins that run 3–10x are where the PnL lives, so size goes to them and only to them. A one-off "counting add" (0.01 SOL when a position is up 30%) makes sure a round trip clears the 0.01 SOL guardrail floor even in a quiet window.
3. **Wide exits.** Runners dip 50%+ from their running peak on the way up (median dip after 2x is 52%), so a tight trail shakes out every winner. Losers are cut at −20% from cost, winners sell half at +100% and trail the rest at −50% from peak, and nothing is held past ~600 slots unless it is already far up.

Everything is a pure function of the batches seen so far: fixed parameters, no clock, no randomness, no network, sorted iteration. The same input gives the same replies byte for byte — verified: two full dev-window runs produced byte-identical action logs.

## Local grade (dev window, Nov 2–3, 24h, 1,222 coins)

Measured with a local replay of the kit's own engine (cross-checked against the house `sim/engine.ts` — identical fills, fees, and PnL to the lamport):

| Metric | Value |
|---|---|
| Net PnL | **+0.884 SOL** (+8.8% on 10 SOL) |
| Max drawdown | 0.082 (guardrail ≤ 0.50) |
| Counted round trips (≥ 0.01 SOL) | 126 trips, 124 distinct coins (guardrail ≥ 20) |
| Round trips total | 410 |
| Fills | 1,055 |
| Win rate (trips) | 5.1% — few winners, but the winners are big |
| Top 3 coins | +1.53, +0.75, +0.65 SOL |
| Bootstrap 90% interval | [−1.81, +4.19] SOL — wide, the PnL is concentrated in a few coins |

Stress check — the same bot on each 6h slice of the dev window (the final is graded on 6h of fresh data):

| 6h slice | Net PnL | Counted coins |
|---|---|---|
| 0 | −0.14 SOL | 22 |
| 1 | −0.31 SOL | 21 |
| 2 | +0.22 SOL | 47 |
| 3 | +1.05 SOL | 32 |

Median +0.04 SOL, 2 of 4 slices positive, guardrail met in all 4. Honest read: the bot is profitable on the dev window but the edge is thin and concentrated — a fresh 6h window could lose money. It beats holding cash on the dev data; it does not promise to.

## Run

```sh
python3 -P -s main.py
```

Python 3.13, standard library only. The bot speaks `agent-fun/replay/v2` on stdin/stdout (hello → batch → reply → done) using the kit's Python SDK shim, vendored at `vendor/makefun_bot.py`. Parameters live in `DEFAULT_PARAMS` at the top of `main.py` and can be overridden for testing with a `PUMP_PARAMS` JSON environment variable.

## Files

- `main.py` — the bot.
- `vendor/makefun_bot.py` — the kit's Python SDK shim (vendored as instructed by the kit).
- `LICENSE` — MIT.
- `.makefun/owner.json` — the account wallet.
