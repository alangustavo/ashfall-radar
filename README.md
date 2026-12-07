# Ashfall Funding Radar

**Funding, basis, liquidity and turbulence for every Phoenix perp on Solana, measured against the rest of the market.**
Built for the [Long Tail](https://superteam.fun/earn/hackathon/long-tail) hackathon (Coingecko API × Superteam), Trading & Financial Markets track.

**Live dashboard (updated hourly): https://alangustavo.github.io/ashfall-radar/**

> Work in progress (started 7 Dec 2026). Read-only: it never trades, holds no wallet and signs nothing.

### Funding in one paragraph

A perpetual contract never expires, so traders pay each other a small fee every hour (or every 8h) to keep its
price near the real price. When most traders are short, shorts pay longs (negative funding); when most are long,
longs pay shorts. Each exchange is its own crowd, so the same coin can have very different funding on two venues.
Long on one venue and short the same amount on another, price moves cancel out and the funding difference remains.

## The problem

Phoenix lists 115 perpetuals on Solana: crypto, and tokenized stocks, indices, gold, oil and FX. On small
markets, funding on Phoenix often drifts far from other venues. On 7 Dec 2026, shorts on JTO paid
**−56% a year** on Phoenix while Binance charged **+11%**. A trader long on Phoenix and short elsewhere
collects the difference, but only if it lasts longer than the costs take to repay, and only up to the size
the Phoenix order book can absorb. Nobody shows those three numbers side by side. The radar does.

## What it does (so far)

Every hour (a systemd timer on a small cloud VM), for each active Phoenix market:

- **Funding APR** on Phoenix, Binance and Hyperliquid, each converted from the venue's own interval;
- **Funding spread** = Phoenix − median of the reference venues;
- **Basis** (Phoenix price vs index), **open interest** and **24h volume** on Phoenix and Binance;
- **Turbulence alert** for liquid markets (hourly volume ≥ 3× its 7-day median, see below);
- **Global**: total market cap and BTC / ETH / SOL dominance;
- **Entry cost**, measured: for markets with a gap of 15%+ a year, the radar walks the live Phoenix order book
  for a $1k and a $5k round trip (spread + depth + taker fees on both venues);
- **Persistence and payback**: how many hours the gap has kept its direction, and how many days its 24h average
  takes to repay the entry cost. A market is flagged an *opportunity* after 6+ hours with payback within 5 days.

After each snapshot it rebuilds a static dashboard and pushes it to the `gh-pages` branch.

## How Coingecko API is used

- `/derivatives/exchanges/{id}?include_tickers=all`: every Phoenix and Binance perp ticker (price, index,
  basis, open interest, 24h volume), matched by **exact contract symbol**;
- `/global` and `/global/market_cap_chart`: market cap and BTC dominance (daily history since 2013);
- `/onchain/networks/solana/...` (pools, trades, OHLCV, top holders): the onchain research below.

## How Solana is used

Phoenix is a Solana perp exchange: every market the radar tracks settles on Solana. The onchain research
uses Solana DEX pools (Orca, Raydium, Meteora, HumidiFi) through Coingecko's onchain API.

## Getting the numbers right (what we found in the data)

- **Coingecko funding is rounded to 3 decimals** (in % per the venue's interval). For hourly venues
  (Phoenix, Hyperliquid) one step, 0.001%/h, is ~8.8% a year, the same size as the edge. So exact funding
  comes from each venue's own API, and Coingecko provides breadth (OI, volume, basis, coverage).
- **Funding intervals differ**: 471 of 968 Binance perps are not on 8h. Each rate is annualised with its
  contract's real interval.
- **Match the exact contract**: Binance lists SOLUSDT, SOLUSDC and the coin-margined SOLUSD_PERP. Mixing them
  flipped the sign of the funding in our first pass. Phoenix `kBONK` is Binance `1000BONKUSDT`.
- **Fake pools**: the "largest SOL pools by liquidity" were MONERO/SOL pools created the day before, with
  $1.9B of reported liquidity and little volume. Pools are ranked by real volume.
- **"Whale" trades include wash trades**: the same wallet buying and selling ~$24.5k seconds apart.
- **Onchain pool history starts in May 2026**, so onchain tests cover 7 months only.

## Research: can onchain "whale" volume anticipate big moves?

SOL, hourly, May–Dec 2026. Parameters chosen on May–Aug, validated untouched on Sep–Dec. Spike hours are
compared with non-spike hours that had the same last-hour move and the same 24h volatility.

| After hourly volume ≥ 3× its 7-day median | P(SOL moves ≥ 3% within 4h) | Matched hours |
|---|---|---|
| Choose (May–Aug) | 22.7% | 12.6% |
| Validate (Sep–Dec) | 31.8% | 14.6% |

- Volume spikes do anticipate **larger moves in the next 1–4 hours** (about 2× in validation). The effect fades by 12–24h.
- They do **not** tell the direction.
- **Onchain DEX volume adds nothing over Binance volume** (correlation 0.86, and onchain-only spikes showed no edge). The live alert therefore uses Binance volume, and says so.

## Run it

```bash
pip install -r requirements.txt
cp .env.example .env          # add your Coingecko API key; .env is git-ignored
python -m radar.collect       # one snapshot -> data/markets.csv, data/global.csv
python -m radar.report        # dashboard -> site/index.html
```

Research scripts are in `research/` (they cache raw data in `data/`, which is git-ignored).

## Built during the hackathon

Everything in this repository was written from 7 Dec 2026. The research script `research/explore2.py`
imports the Phoenix client of [Ashfall](https://github.com/alangustavo/ashfall) (MIT, same author) from a
sibling checkout. The order-book walk in `radar/venues.py` and the dashboard style follow the same approach as
Ashfall's, rewritten here. Nothing else is reused.

## License

MIT
