"""Onchain-only carry pairs across every DEX the Radar follows, Phoenix included.

For each coin listed on 2+ DEXes, long it where funding is lowest and short it where it is highest: price moves
cancel and the pair earns the difference. No account anywhere, a wallet per chain is enough. Coingecko matches
the coin across venues (coin id) and gives open interest and spread; the funding rates are each venue's exact rate.

Each hour the best pair per coin is appended to data/dex_pairs.csv, so the dashboard can show how long a pair has
stayed open (a gap that lasts one hour is noise; one that lasts days is a trade).
"""
import csv

from . import dex

MIN_OI_USD = 100_000          # each leg needs real open interest on its venue
MIN_CARRY_APR = 15.0          # kept in the hourly file only above this
TAKER_PCT = 0.05              # per side, per leg (conservative: most DEXes charge 0.02-0.05%)


def pairs(rows, quotes):
    """Best long/short DEX pair per coin. rows: Phoenix snapshot (adds Phoenix as a venue)."""
    by_coin = {c: [q for q in qs if q.get('onchain')] for c, qs in quotes.items()}
    for r in rows:
        if r.get('coingecko_id') and r.get('phoenix_funding_apr') is not None and r.get('phoenix_price'):
            by_coin.setdefault(r['coingecko_id'], []).append(dict(
                venue='Phoenix', symbol=r['symbol'], apr=r['phoenix_funding_apr'], oi_usd=r.get('phoenix_oi_usd') or 0,
                spread_pct=0.05, chain='Solana', onchain=True))
    out = []
    for cid, qs in by_coin.items():
        qs = [q for q in qs if q['oi_usd'] >= MIN_OI_USD]
        if len(qs) < 2:
            continue
        lo, hi = min(qs, key=lambda q: q['apr']), max(qs, key=lambda q: q['apr'])
        carry = hi['apr'] - lo['apr']
        cost = lo['spread_pct'] + hi['spread_pct'] + 4 * TAKER_PCT     # cross both books in and out, both legs
        out.append(dict(coin_id=cid, symbol=hi['symbol'], long_symbol=lo['symbol'], short_symbol=hi['symbol'],
                        long_venue=lo['venue'], long_apr=lo['apr'],
                        long_oi_usd=lo['oi_usd'], short_venue=hi['venue'], short_apr=hi['apr'], short_oi_usd=hi['oi_usd'],
                        carry_apr=carry, cost_pct=cost, venues_n=len(qs),
                        solana=lo['venue'] in dex.SOLANA and hi['venue'] in dex.SOLANA,
                        payback_days=cost / (carry / 365) if carry > 0 else None))
    return sorted(out, key=lambda p: -p['carry_apr'])


def save(data_dir, hour, ps):
    f = data_dir / 'dex_pairs.csv'
    keep = [dict(hour=hour, **{k: p[k] for k in ('coin_id', 'symbol', 'long_venue', 'short_venue', 'carry_apr', 'cost_pct',
                                                 'long_oi_usd', 'short_oi_usd', 'venues_n', 'solana')})
            for p in ps if p['carry_apr'] >= MIN_CARRY_APR]
    if not keep:
        return
    new = not f.exists()
    with open(f, 'a', newline='', encoding='utf-8') as fh:
        w = csv.DictWriter(fh, fieldnames=list(keep[0]))
        if new:
            w.writeheader()
        w.writerows(keep)
