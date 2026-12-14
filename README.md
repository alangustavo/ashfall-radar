# Ashfall Funding Radar

**Funding-rate carry trades across 16 perp venues (Phoenix and 8 more DEXes, Binance and 6 more centralised exchanges): which pair pays, for how long, what it costs to enter, and how to do it.**
Built for the [Long Tail](https://superteam.fun/earn/hackathon/long-tail) hackathon (CoinGecko API × Superteam), Trading & Financial Markets track.

**Live dashboard (updated hourly): https://radar.jornadio.com/** (English; Portuguese at `?lang=pt`).
[![Builds from the offline sample](https://github.com/alangustavo/ashfall-radar/actions/workflows/sample.yml/badge.svg)](https://github.com/alangustavo/ashfall-radar/actions/workflows/sample.yml) (a clean GitHub machine builds the dashboard from `sample/`, no API key)
**Demo video (2:19): https://youtu.be/qXaQ4kecHVw**
Market data provided by [CoinGecko](https://www.coingecko.com/en/api); on-chain Solana data provided by [GeckoTerminal](https://www.geckoterminal.com).

| | |
|---|---|
| ![Best pair right now](docs/screenshots/1-best-pair.jpg) | ![What the CoinGecko API does here](docs/screenshots/2-coingecko.jpg) |
| ![Best pairs now](docs/screenshots/3-best-pairs.jpg) | ![No account needed: pairs across 9 DEXes](docs/screenshots/4-dex-pairs.jpg) |

*Screenshots from the live dashboard, 12 Dec 2026, 18:00 UTC. The numbers change every hour.*

> **Live and updated hourly since 7 Dec 2026. Read-only by design:** the Radar never trades, holds no keys and opens no
> position. The only transaction it can prepare is buying the staking leg through Jupiter: it is simulated first and
> signed by you, in your own wallet. The short leg is always opened by you, on the venue's own site.

### What to see in 2 minutes

1. **Best pair right now** (top of the dashboard): which coin to buy on one venue and sell on another, what it earns
   per $1,000 a day, what the round trip costs on the live Phoenix order book, and how many days until it pays back.
2. **Best pairs now**: every pair ranked; *✓ opportunity* means the gap has held 6+ hours and repays its cost within 5 days.
3. **What the CoinGecko API does here**: 4,558 perp contracts on 15 venues compared every hour, and what each endpoint answers.
4. **No account needed**: the same trade across 9 DEXes, with a filter for pairs fully on Solana.
5. **Paper carry book**: simulated trades opened by those rules and marked every hour. It is a live test, not proof.

To run it yourself without an API key or any waiting: `RADAR_DATA_DIR=sample python -m radar.report` builds the
full dashboard from a real 48-hour snapshot (see [Run it](#run-it)).

### Funding in one paragraph

A perpetual contract never expires, so traders pay each other a small fee every hour (or every 8h) to keep its
price near the real price. When most traders are short, shorts pay longs (negative funding); when most are long,
longs pay shorts. Each exchange is its own crowd, so the same coin can have very different funding on two venues.
Long on one venue and short the same amount on another, price moves cancel out and the funding difference remains.

![A distant volcano, ash drifting over a crowded waterhole, ash layers underground, and a radar watching both](docs/ashfall-story.svg)

**Why "Ashfall"?** Twelve million years ago, ash from a volcano 1,600 km away buried a crowded waterhole in
Nebraska and kept every animal in its layers. Crypto has the same two dangers: shocks from far away (since 2022
a Fed decision moves bitcoin 2–3× its usual, see the research below) and crowds on one side of a small market.
The Radar watches the volcano and the crowd, so you can be paid by the crowd instead of standing in it.
[Ashfall](https://ashfall.jornadio.com) ([repo](https://github.com/alangustavo/ashfall)), our paper trader, keeps every hour as a layer you can dig into.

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

- **Paper carry book** (simulated, no orders, no keys): every opportunity opens $1,000 on each leg, pays the
  measured round-trip cost, collects funding hourly at the live rates of Phoenix and the hedge venue chosen at
  entry, marks both legs to market, and exits when the pair earns under 10%/yr for 3 hours if the trade is
  already in profit, or for 24 hours if it is not (or after 21 days).
  It enters only when the gap has kept its direction for 24+ hours and $1,000 a side fits (see "How much fits"
  below), and leaves when $1,000 is more than 5% of the open interest, with the same 3h / 24h rule. A trade
  still paying off its entry cost gets a day for the gap to come back instead of locking in a loss on a dip.
  It answers the open question: do the gaps last long enough to pay? Around every Fed decision it also scores
  a shadow policy next to the real one: hold through the statement, or close every pair just before it and
  reopen 4 hours later (paying the round trip again).

- **Stake + short**: hold a Solana liquid staking token (JitoSOL, mSOL, JupSOL, BNSOL) or wstETH and short
  the same amount of SOL / ETH where the funding paid to shorts is highest. Staking yield comes from CoinGecko
  prices alone (the slope of the token's value in SOL or ETH over 60 days); on 8 Dec 2026 that gave JitoSOL
  4.89% vs 5.00% from Jito's API and mSOL 5.42% vs 5.21% from Marinade's. With the short on Phoenix the whole
  trade stays on Solana.
- **Buy the staking leg from your wallet (manual, you sign)**: pick an amount of USDC and a token; the dashboard
  asks Jupiter for a route and the swap transaction for the connected wallet, **simulates it on Solana**
  (`simulateTransaction`, no signature needed) and shows what you get and the minimum with 0.5% slippage. Only
  if the simulation passes does a "Review and sign" button appear, which hands the transaction to the wallet
  (Wallet Standard `solana:signAndSendTransaction`). The Radar holds no keys, sends nothing on its own and
  never opens the short leg: execution is manual for now. Jupiter runs on mainnet only (there is no testnet),
  so the safety check is the simulation; an empty wallet is stopped there and never sees a signing prompt.
- **What the market expects from the Fed, CPI and jobs**: prediction-market odds from Kalshi and Polymarket
  (public APIs), next to each release, and the margin a hedged pair needs to sit through it (see research below).
- **No account needed: pairs across 9 DEXes.** Not only Phoenix: for every coin listed on two or more of
  Hyperliquid, Aster, Lighter, Pacifica, Extended, Paradex, dYdX, Orderly and Phoenix (each leg with $100k+ open
  interest), the radar goes long where funding is lowest and short where it is highest. CoinGecko matches the
  coin across venues and gives open interest and spread; the funding is each DEX's own exact rate. Every hour the
  best pair per coin is saved, so the dashboard shows how long each pair has stayed open. Pairs fully on Solana
  (Phoenix + Pacifica) are marked. Phoenix pairs also show their best DEX-only hedge.
- **Connect a wallet (read-only) and open each leg**: Phantom, MetaMask, Solflare or any Wallet Standard wallet. The button reads the wallet's
  public address, its SOL balance and its USDC balance straight from the Solana network (the USDC account is found
  by deriving its associated token address in the browser), and turns the best Solana pair into an example with
  that balance (plus, for MetaMask, its USDC on Arbitrum, where Hyperliquid deposits come from): how much to put on
  each venue, the position size at 2× (capped at 2% of the smaller leg's open interest) and what it earns a day. Every pair has
  buy / sell buttons that open the market on each venue's own site. The Radar never asks for a signature, stores
  nothing and sends nothing. On a phone, the button opens the page inside the Phantom app.
- **How much fits**: every pair shows the largest amount per side it can take, and the dashboard adds them up.
  Two limits: at most 5% of the smaller leg's open interest (a bigger position moves the very funding it is
  there to collect), and, for Phoenix pairs, only sizes whose cost (walked on the live order book at $1k, $2.5k,
  $5k, $10k, $25k, $50k and $100k) still repays within 5 days. On 8 Dec 2026 most Phoenix opportunities fit only
  $400 to $7,000 per side (about $39k in total), the DEX-only pairs about $216k: a carry trade has a capacity,
  and money beyond it closes the gap it came to earn.
- **How to do it**: each trade has a step-by-step guide with today's numbers, for $100 and for $1,000
  (fixed transfer fees matter at $100).

After each snapshot it rebuilds a static dashboard and pushes it to the `gh-pages` branch, served at
**https://radar.jornadio.com** (`RADAR_PAGES_CNAME`). The old `alangustavo.github.io/ashfall-radar` address redirects
there. A custom domain matters here: MetaMask flags every `*.github.io` site, so wallet users would see a warning.

## How CoinGecko API is used

- **Best hedge venue (the core of the trade):** for every Phoenix market, CoinGecko's derivatives tickers of
  Binance, Bybit, OKX, Bitget, Gate, MEXC, KuCoin and 8 DEXes (Hyperliquid, Aster, Lighter, Pacifica, Extended,
  Paradex, dYdX, Orderly) are matched to the Phoenix market by
  **CoinGecko coin id** (no symbol tables: Phoenix `kBONK`, Binance `1000BONKUSDT` and OKX `BONK-USDT-SWAP`
  are all `bonk`). The radar picks the venue that pays the hedge leg the most. Example on 7 Dec: to hedge a
  long JUP on Phoenix, Binance *charged* shorts 16.6%/yr while Bybit *paid* them 10.9%, so the pair earned
  ~58%/yr instead of ~37%.
- **Can the hedge take the size:** open interest, 24h volume and bid-ask spread of the chosen contract
  (the spread enters the measured cost), and **spot depth** from `/coins/{id}/tickers?depth=true`
  (dollars needed to move the price ±2% on the five deepest spot markets).

- `/derivatives/exchanges/{id}?include_tickers=all`: every Phoenix and Binance perp ticker (price, index,
  basis, open interest, 24h volume), matched by **exact contract symbol**;
- **Staking yield without any protocol API:** `/coins/{id}/market_chart` for JitoSOL, mSOL, JupSOL, BNSOL and
  wstETH against SOL / ETH; the 60-day slope of the price ratio is the staking yield.
- **Where to swap on Solana:** each token's Solana mint from `/coins/{id}`, then
  `/onchain/networks/solana/tokens/{mint}/pools` (GeckoTerminal data) for its deepest DEX pools.
- `/global` and `/global/market_cap_chart`: market cap and BTC dominance (daily history since 2013);
- `/onchain/networks/solana/...` (pools, trades, OHLCV, top holders): the onchain research below.

## How Solana is used

- **Wallet**: users connect Phantom, MetaMask (Solana account) or any Wallet Standard wallet; the dashboard reads their SOL and USDC balances from a Solana RPC
  (`getBalance`, and `getAccountInfo` on the wallet's USDC associated token account, derived client-side) and sizes
  the trade guide to what they hold.
- **Transactions, signed by the user**: the staking leg (USDC → JitoSOL, mSOL, JupSOL or BNSOL) is built by
  Jupiter for the connected wallet, simulated with `simulateTransaction` on a public Solana RPC, and only then
  offered to the wallet to sign and send. The token mints come from CoinGecko (`/coins/{id}` platforms).

- Two of the DEXes in the onchain-only scanner are Solana perp venues (Phoenix and Pacifica); pairs with both
  legs on them are flagged "100% Solana".

- Every market the radar prices is a **Phoenix perpetual on Solana**; its order book is walked live to measure entry cost.
- **Stake + short** runs entirely on Solana when the short is on Phoenix: a Solana liquid staking token
  (JitoSOL, mSOL, JupSOL, BNSOL) plus a SOL short on Phoenix. The radar shows the deepest Solana DEX pools
  (Orca, Raydium, Meteora…) to swap in and out, from CoinGecko's onchain data.

Phoenix is a Solana perp exchange: every market the radar tracks settles on Solana. The onchain research
uses Solana DEX pools (Orca, Raydium, Meteora, HumidiFi) through CoinGecko's onchain API.

## Getting the numbers right (what we found in the data)

- **CoinGecko funding is rounded to 3 decimals** (in % per the venue's interval). For hourly venues
  (Phoenix, Hyperliquid) one step, 0.001%/h, is ~8.8% a year, the same size as the edge. So exact funding
  comes from each venue's own API, and CoinGecko provides breadth (OI, volume, basis, coverage).
- **Funding intervals differ**: 471 of 968 Binance perps are not on 8h. Each rate is annualised with its
  contract's real interval.
- **Match the exact contract**: Binance lists SOLUSDT, SOLUSDC and the coin-margined SOLUSD_PERP. Mixing them
  flipped the sign of the funding in our first pass. Phoenix `kBONK` is Binance `1000BONKUSDT`.
- **Fake pools**: the "largest SOL pools by liquidity" were MONERO/SOL pools created the day before, with
  $1.9B of reported liquidity and little volume. Pools are ranked by real volume.
- **"Whale" trades include wash trades**: the same wallet buying and selling ~$24.5k seconds apart.
- **Onchain pool history starts in May 2026**, so onchain tests cover 7 months only.

### CoinGecko funding across venues, checked against each venue's own API

CoinGecko gives funding in % per the venue's interval, rounded to 3 decimals, and does not state the interval
(the same JTO pays every 4h on Bybit and every 8h on Gate). The radar takes the interval from one public bulk
call per venue, then checks the result against the venue's exact rate (`research/validate_hedge.py`, 7 Dec 2026,
coins listed on Phoenix):

| Venue | Pairs | Median error, % a year | Rounding step, % a year |
|---|---|---|---|
| Binance | 46 | 0.33 | 1.64 |
| Bybit | 48 | 0.28 | 1.64 |
| OKX | 45 | 0.34 | 1.09 |
| Bitget | 47 | 0.22 | 1.09 |
| Gate | 51 | 0.44 | 1.09 |
| MEXC | 52 | 0.44 | 2.19 |
| KuCoin | 48 | 0.60 | 1.64 |
| Hyperliquid | 42 | 2.19 | 8.76 |

Good enough to choose a venue everywhere except Hyperliquid (hourly funding makes the rounding step 8.8%/yr), so
Binance and Hyperliquid use their exact rates, which the radar already fetches.

### The DEXes: chosen, checked, and left out

A DEX is used as a leg when it has an order book, a public API with the exact funding rate and interval, and open
interest on CoinGecko. `research/validate_dex.py` (7 Dec 2026) maps each CoinGecko contract to the venue's own
symbol and checks that the venue's rate rounds to CoinGecko's value:

| DEX | Chain | CoinGecko perps | Matched to venue API | Same as CoinGecko | Interval |
|---|---|---|---|---|---|
| Aster | BNB Chain | 602 | 602 | 488 | 4h (most) |
| Lighter | Ethereum zk rollup | 200 | 198 | 158 | 1h |
| Pacifica | Solana | 80 | 77 | 77 | 1h |
| Extended | Starknet | 325 | 324 | 316 | 1h |
| Paradex | Starknet | 67 | 60 | 54 | 8h |
| dYdX | dYdX Chain | 57 | 47 | 46 | 1h |
| Orderly | EVM chains | 137 | 128 | 95 | 8h (some 4h) |

The rest differ by a few hundredths of a percent: the rates move between CoinGecko's snapshot and ours. Because
CoinGecko rounds to 3 decimals (8.8%/yr on an hourly venue), the radar uses each DEX's own rate.
For dYdX that is the mean of its last 8 settled hourly rates: dYdX settles 0 in many hours and its predicted
rate restarts every hour, so a single reading is noisy.
Left out on purpose: GMX (pool-based, borrow fee on top of funding), Variational (request-for-quote), edgeX
(its public API answers with the web site), ApeX (no bulk market data).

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

## Research: does a rising BTC dominance anticipate weak altcoins?

`research/exp_dominance.py`, CoinGecko daily market caps since 28 Apr 2013 (alt market = total − BTC).
Signal: dominance above its own L-day average, or up over L days. Outcome: alts minus BTC over the next H days,
one sample every H days (no overlapping windows). Rule chosen on 2013–2021, checked once on 2022–2026.

| Horizon | Rule chosen (2013–2021) | Alts − BTC after the signal vs without (2013–2021) | Same rule, 2022–2026 |
|---|---|---|---|
| 7 days | dominance above its 30-day average | −0.80% vs +2.44% (t −3.1) | −0.30% vs −0.14% (t −0.4) |
| 30 days | dominance above its 14-day average | −3.50% vs +9.58% (t −2.6) | −0.94% vs −1.48% (t +0.3) |

**It does not hold.** The effect is strong in the 2013–2021 cycles and gone since 2022, and the best of ten
rules always looks better in-sample than it is. The dashboard keeps the dominance chart as market context only,
not as a signal.

## Research: what happens around Fed decisions and CPI releases?

`research/exp_macro.py`: 78 scheduled FOMC decisions (14:00 ET) and 118 CPI releases (08:30 ET), 2017–2026
(dates in `research/macro_events.csv`, from federalreserve.gov and ALFRED), against Binance BTC and ETH hourly.
Each event is compared with the same weekday and hour in the four weeks before it, with no other release nearby.

- **Direction before the release: no reliable drift.** BTC tends to drift up in the 24h before a Fed decision
  (+0.95% vs +0.23% usually in 2017–2021, +0.37% vs +0.08% since 2022), but it never reaches significance (t below 1).
- **Calm before:** volatility in the hours before is ~10–15% below the usual for that hour, in both periods.
- **Storm after, since 2022:** realised volatility in the 4 hours after a Fed decision:

| BTC, 4h after FOMC | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|---|---|
| × usual (median) | 0.78 | 0.60 | 2.87 | 2.06 | 2.72 | 2.51 | 2.41 | 1.45 | 1.77 |
| larger than usual | 38% | 25% | 57% | 88% | 100% | 100% | 88% | 88% | 86% |

  CPI: the first hour after the release is ~2× the usual for BTC and ~2.7× for ETH since 2022 (69% and 83% of releases).
  Before 2020 macro releases did not move crypto; now they reliably do.
- **Other releases** (FRED release calendar, 2022–2026, first hour after vs usual): jobs report BTC 1.9× (above
  usual in 70%), PCE inflation 1.3× (63%), GDP no effect.
- **Funding:** traders do not visibly change sides on Binance before the releases (no change in BTC funding).

Use: the dashboard's **scheduled turbulence** card lists the next Fed decision (federalreserve.gov calendar) and
the next CPI, jobs and PCE releases (FRED API, optional `FRED_API_KEY`) with what to expect. A warning known days in advance. It does not say which way, so it is about risk (margin on each
leg of a carry trade, stop distances), not direction.

## Research: does a Fed decision the market expected still move crypto?

`research/exp_fed_surprise.py`: Kalshi's Fed decision markets (public API, 29 settled decisions since May 2023)
give the probability the market put on the outcome that happened, 2 hours before the statement. Against the
largest move either way (candle highs and lows) of BTC, ETH, SOL and 27 altcoins on Binance perps:

- **26 of 29 decisions were priced at 90% or more, and they still moved coins 2.0× their usual in the first
  hour** (2.1× over 4 hours). The biggest 24-hour moves (March 2024, January 2025) followed decisions priced at 99%.
- More surprise on the rate did not mean a bigger move (rank correlation −0.21 in the first hour; only 3
  decisions had real doubt, so this part is weak).
- Reading: the rate is priced in, but the statement, the projections and the press conference are not.

## Research: how much margin does a hedged pair need through a Fed decision?

`research/exp_event_margin.py`: the two legs of a hedged pair sit on different venues with separate margin, so
a sharp move can liquidate one leg before the other's profit can be moved over. Largest move either way in the
24 hours after 39 Fed decisions (2022–2026), 27 altcoins (724 coin-decisions), with no margin added:

| Leverage | Move that liquidates | Liquidated after the Fed | In a usual week |
|---|---|---|---|
| 2× | 49.5% | 0.3% | 0.1% |
| 3× | 32.8% | 0.7% | 0.3% |
| 5× | 19.5% | 5.2% | 2.0% |
| 10× | 9.5% | 32.7% | 16.0% |

Closing both legs before and reopening after costs about 0.35% of the position every time (8 decisions a year:
~2.8% a year); adding margin costs nothing but idle cash. Cutting only one leg (for example keeping the staked
token and closing the short) removes the hedge and leaves the full price risk. The dashboard shows this table
under the Fed card as historical data, not advice; the paper book scores hold vs close-and-reopen live.

## Run it

**See the full dashboard in one minute, offline and without any key.** `sample/` holds a real 48-hour snapshot
from the production VM (11–13 Dec 2026), so persistence, the *✓ opportunity* flags and the paper book are all there:

```bash
pip install -r requirements.txt
RADAR_DATA_DIR=sample python -m radar.report    # -> site/index.html, open it in a browser
```

On Windows PowerShell: `$env:RADAR_DATA_DIR="sample"; python -m radar.report`. Because the snapshot holds 48 hours,
"Open for" stops at 48 h, where the live site counts from 7 Dec.

**Collect your own data:** Python 3.12 (what production runs). A free CoinGecko Demo key is enough (`COINGECKO_PLAN=demo`); `FRED_API_KEY` (free) is only needed
for the Fed card.

```bash
pip install -r requirements.txt
cp .env.example .env          # add your CoinGecko API key; .env is git-ignored
python -m radar.collect       # one hourly snapshot: about 3 minutes
python -m radar.report        # dashboard -> site/index.html (open it in a browser)
```

`radar.collect` logs each step and ends with a table of the widest funding gaps (symbol, Phoenix APR, Binance,
Hyperliquid, spread, open interest, basis). It appends to `data/markets.csv` and `data/global.csv` and writes the
DEX pairs, stake + short and paper book files next to them. One run already gives the funding gaps, costs and DEX
pairs; *persistence*, the *✓ opportunity* flag and the paper book need 6+ hourly runs, so in production a systemd
timer runs it every hour (`RADAR_PAGES_*` in `.env` then publishes the page to GitHub Pages, optional).

Research scripts are in `research/` (they cache raw data in `data/`, which is git-ignored). They are optional and
not needed by the dashboard. `research/explore2.py` also reuses code from a sibling checkout of
[ashfall](https://github.com/alangustavo/ashfall) at `../../ashfall`; the others run from this repo alone.

## Built during the hackathon

Everything in this repository was written from 7 Dec 2026. The research script `research/explore2.py`
imports the Phoenix client of [Ashfall](https://github.com/alangustavo/ashfall) (MIT, same author) from a
sibling checkout. The order-book walk in `radar/venues.py` and the dashboard style follow the same approach as
Ashfall's, rewritten here. Nothing else is reused.

## Contact

Questions, ideas or a bug: **radar [at] jornadio.com**, or open an issue on this repository.

## License

MIT
