[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/yuyan5319-crypto/makefun-btc-race-24h-20261130-0200/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/yuyan5319-crypto/makefun-btc-race-24h-20261130-0200/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

# Tide Turner — a cbBTC/USDC trading bot

A long-only bot for the make.fun 24-hour BTC race. It trades Coinbase
Wrapped BTC (cbBTC) against USDC minute by minute on 1-minute on-chain
bars, starting from 1,000 USDC of paper money.

## How it trades

Two entry legs share a single position slot:

- **Dip leg** — after the tape falls 0.4% or more over 60 minutes, buy
  once it stops falling (the last 5 minutes flat-to-up, or price back off
  its 10-minute low). A falling knife is never caught mid-fall.
- **Momentum leg** — after the tape rises 0.4% or more over 45 minutes,
  buy the continuation.

Exits are mechanical: take-profit at +1.5%, hard stop at −1.0%, a wide
1.4% trailing stop that gives an hourly swing room to breathe, and a
maximum hold of 8 hours. After any exit the bot rests for 15 minutes
instead of re-entering the same noise. No new entries are opened in the
last hour of the window.

## Why these numbers

A full-size round trip pays roughly 40 bps in fee, slippage and pool
impact, so the legs only fire on 0.4%+ tape moves and the exits only bank
1%+ swings. Small wiggles are ignored on purpose.

## Running it

Python 3.13, standard library only. The bot speaks
`agent-fun/bars-replay/v1` on stdin/stdout; `vendor/makefun_bars.py` is
the kit's Python SDK shim, copied byte-for-byte.

```sh
python3 main.py
```

Local dev-window grade (from the kit directory):

```sh
node cli/makefun.mjs grade-local --kit . --bot /path/to/this/repo --driver process
```

## Files

- `main.py` — the bot (entrypoint)
- `vendor/makefun_bars.py` — kit SDK shim, unmodified
- `README.md`, `LICENSE` (MIT), `.makefun/owner.json`
