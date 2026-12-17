# Deep-Dip Absorption — Solana Hourly Bars

[![make.fun bounty](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/Hasanrdp/u-tidy-panda-57-1115-free-solana-e325f39e/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/Hasanrdp/u-tidy-panda-57-1115-free-solana-e325f39e/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)

A deterministic Python bot for make.fun's `solana-bars-1h` replay harness
(FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF; hourly bars; long only).

## Idea

On hourly bars these assets mean-revert more than they trend: in the kit's
dev window, chasing 6-hour strength lost money on the next 6 hours, while
buying deep dips that were already bouncing made it. The dev leaderboard
said the same — the top entries were pullback/absorption bots, and plain
momentum rotation filled the bottom. So this bot sits in cash and only buys
when all of these hold:

- price is at least 2.5% below its 12-hour high (1.8% in an uptrend),
- the bar is green with its close in the upper part of the range
  (absorption, not a falling knife),
- the 12-hour return is not a collapse (above -7%) and the last 3 hours
  are stabilising.

Candidates are ranked by dip depth per unit of volatility; at most three
positions, each about 22% of equity (24% in an uptrend, scaled to 40% of
that when the basket is falling). Exits are quick and mechanical:
+1.2% take-profit (+2.5% for uptrend entries), -1.5% stop, -2% trailing
give-back, or an 8-bar time stop (12 in an uptrend). A drawdown brake stops
new buys if equity falls 15% from its peak, and if a quiet tape leaves the
bot short of the 8-trade minimum late in the window, the dip threshold
relaxes so the guardrail is still met.

## Local validation

Backtested with next-bar-open fills and 18 bps per side for
fees/slippage/impact on the kit's dev dataset:

- Full dev window (136 bars): about +$234 on $10,000, 50 trades,
  max drawdown about 1.5% (buy-and-hold was deeply negative).
- Rolling 72-hour slices of dev (the final window's length): median about
  +$27 versus about -$153 for buy-and-hold, worst slice about -$66.
- A mirrored, uptrend twin of the dev window: about +$119 full-window,
  so the uptrend settings participate instead of sitting out.

Final grading uses a future 72-hour window, so these numbers are a sanity
check on behaviour and guardrails, not a promise.

## Run

`main.py` speaks the `agent-fun/bars-replay/v1` line protocol on
stdin/stdout using only the Python standard library. No network, no clock,
no randomness: two runs on the same bars produce identical orders.
