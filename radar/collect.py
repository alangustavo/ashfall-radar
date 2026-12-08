"""
One hourly snapshot of every active Phoenix market, compared with the rest of the market.

    python -m radar.collect            # one snapshot, appended to data/markets.csv and data/global.csv

Per Phoenix market:
  funding APR on Phoenix (exact, Phoenix API) vs Binance and Hyperliquid (exact, their APIs),
  spread = Phoenix - reference median (what a funding-carry trade would earn before costs),
  Phoenix price vs its index (basis), open interest and 24h volume on Phoenix vs Binance (Coingecko),
  turbulence (volume ratio) for the liquid crypto markets.
Global: total market cap, BTC/ETH/SOL dominance (Coingecko).
"""
import csv
import json
import logging
import statistics
import time
from datetime import datetime, timezone

from . import analysis, coingecko, dexscan, hedge, paper, site, staking, turbulence, venues
from .config import DATA, SIZE_LADDER

log = logging.getLogger('radar')
TURBULENCE_MIN_OI_USD = 100_000          # only markets with real Phoenix open interest get the volume check
CANDIDATE_SPREAD_APR = 15.0              # |Phoenix - reference| funding, % a year, worth pricing the entry
CANDIDATE_MIN_OI_USD = 5_000


def binance_symbol(phoenix_symbol):
    """Phoenix 'kBONK' (1,000 units) is Binance '1000BONKUSDT'; everything else is '<SYM>USDT'."""
    if phoenix_symbol.startswith('k') and phoenix_symbol[1:].isupper():
        return f'1000{phoenix_symbol[1:]}USDT'
    return f'{phoenix_symbol}USDT'


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def snapshot():
    ts = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0).isoformat()
    pmk = venues.phoenix_markets()
    pf = venues.phoenix_funding_apr(list(pmk))
    bf = venues.binance_funding_apr()
    hf = venues.hyperliquid_funding_apr()
    cg_ph = coingecko.perp_tickers('phoenix')
    cg_bn = coingecko.perp_tickers('binance_futures')
    quotes = hedge.venue_quotes()
    for qs in quotes.values():                         # exact rates where we already have them
        for q in qs:
            exact = bf.get(q['symbol']) if q['venue'] == 'Binance' else (
                hf.get(q['symbol'].split('-')[0]) if q['venue'] == 'Hyperliquid' else None)
            if exact is not None:
                q.update(apr=exact, apr_step=0)

    rows = []
    for sym, info in sorted(pmk.items()):
        t = cg_ph.get(sym) or {}
        cid = t.get('coin_id') or info['coingecko_id']   # Coingecko's own id wins (Phoenix says aerodrome-finance, Coingecko 'aero')
        bsym = binance_symbol(sym)
        ref = [x for x in (bf.get(bsym), hf.get(sym)) if x is not None]
        ph_apr = pf.get(sym)
        bt = cg_bn.get(bsym) or {}
        rows.append(dict(
            hour=ts, symbol=sym, asset_class=info['asset_class'], coingecko_id=cid,
            phoenix_price=_f(t.get('last')), phoenix_index=_f(t.get('index')),
            phoenix_basis_pct=_f(t.get('index_basis_percentage')),
            phoenix_funding_apr=ph_apr, binance_funding_apr=bf.get(bsym), hyperliquid_funding_apr=hf.get(sym),
            ref_funding_apr=statistics.median(ref) if ref else None,
            funding_spread_apr=(ph_apr - statistics.median(ref)) if (ref and ph_apr is not None) else None,
            phoenix_oi_usd=_f(t.get('open_interest_usd')),
            phoenix_vol24_usd=_f((t.get('converted_volume') or {}).get('usd')),
            binance_oi_usd=_f(bt.get('open_interest_usd')),
            binance_vol24_usd=_f((bt.get('converted_volume') or {}).get('usd')),
            taker_fee=info['taker_fee'],
            vol_ratio=None, ret_1h_pct=None, turbulence=None))
        r = rows[-1]
        hq, carry = (None, None)
        if r['funding_spread_apr'] is not None and cid:
            hq, carry = hedge.best_hedge(quotes.get(cid, []), ph_apr,
                                         long_phoenix=r['funding_spread_apr'] < 0)
        r.update(hedge_venue=hq and hq['venue'], hedge_symbol=hq and hq['symbol'], hedge_apr=hq and hq['apr'],
                 hedge_interval_h=hq and hq['interval_h'], carry_apr=carry,
                 hedge_oi_usd=hq and hq['oi_usd'], hedge_vol24_usd=hq and hq['vol24_usd'],
                 hedge_spread_pct=hq and hq['spread_pct'],
                 hedge_venues_n=len(quotes.get(cid or '', [])))
        dq, dcarry = (None, None)                    # same, but the other leg on a DEX only (no account anywhere)
        if r['funding_spread_apr'] is not None and cid:
            dq, dcarry = hedge.best_hedge(quotes.get(cid, []), ph_apr, long_phoenix=r['funding_spread_apr'] < 0,
                                          onchain_only=True)
        r.update(dex_venue=dq and dq['venue'], dex_symbol=dq and dq['symbol'], dex_apr=dq and dq['apr'],
                 dex_carry_apr=dcarry, dex_spread_pct=dq and dq['spread_pct'], dex_oi_usd=dq and dq['oi_usd'])

    liquid = [r for r in rows if r['asset_class'] == 'crypto' and (r['phoenix_oi_usd'] or 0) >= TURBULENCE_MIN_OI_USD
              and r['binance_funding_apr'] is not None]
    vr = turbulence.volume_ratios([binance_symbol(r['symbol']) for r in liquid])
    for r in liquid:
        v = vr.get(binance_symbol(r['symbol'])) or {}
        r.update(vol_ratio=v.get('vol_ratio'), ret_1h_pct=v.get('ret_1h_pct'),
                 turbulence=bool(v.get('vol_ratio') and v['vol_ratio'] >= turbulence.THRESHOLD))

    # measured entry+exit cost on the live Phoenix book, only where a carry trade is plausible
    ladder = {}
    for r in rows:
        r.update(cost_1k_pct=None, cost_5k_pct=None, spot_depth_up_usd=None, spot_depth_down_usd=None)
        edge = max(abs(r['funding_spread_apr'] or 0), r['carry_apr'] or 0)
        if edge >= CANDIDATE_SPREAD_APR and (r['phoenix_oi_usd'] or 0) >= CANDIDATE_MIN_OI_USD:
            if r['coingecko_id'] and r['asset_class'] == 'crypto':
                try:
                    r['spot_depth_up_usd'], r['spot_depth_down_usd'] = hedge.spot_depth_2pct_usd(r['coingecko_id'])
                except Exception as e:               # noqa: BLE001
                    log.warning(f"spot depth {r['symbol']}: {type(e).__name__}")
            try:
                c = venues.phoenix_round_trip_cost_pct(r['symbol'], r['taker_fee'], SIZE_LADDER)
                r.update(cost_1k_pct=c[1000], cost_5k_pct=c[5000])
                ladder[r['symbol']] = c
            except Exception as e:                   # noqa: BLE001
                log.warning(f"order book {r['symbol']}: {type(e).__name__}")
            time.sleep(0.35)

    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'cost_ladder.json').write_text(json.dumps(ladder), encoding='utf-8')   # cost by size, for capacity
    g = dict(hour=ts, **coingecko.global_market())
    return rows, g, quotes


def _append(path, rows):
    if not rows:
        return
    fields = list(rows[0])
    if path.exists():
        with open(path, encoding='utf-8') as f:
            old = next(csv.reader(f), [])
        if old != fields:                              # schema grew: rewrite once with the union of columns
            import pandas as pd
            merged = pd.concat([pd.read_csv(path), pd.DataFrame(rows)], ignore_index=True)
            merged.to_csv(path, index=False)
            return
    new = not path.exists()
    with open(path, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


def save(rows, g):
    DATA.mkdir(parents=True, exist_ok=True)
    _append(DATA / 'markets.csv', rows)
    _append(DATA / 'global.csv', [g])


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    logging.basicConfig(level=logging.INFO)
    rows, g, quotes = snapshot()
    save(rows, g)
    try:
        book = paper.step(rows, quotes, analysis.summary(analysis.load()[0]))
        print(f"paper book: {len(book['open'])} open, {len(book['closed'])} closed")
    except Exception:                                # noqa: BLE001 -- the simulation never blocks the data
        log.exception('paper book failed')
    try:
        import json
        ss = staking.stake_short(DATA, rows, quotes)
        (DATA / 'stake_short.json').write_text(json.dumps(ss), encoding='utf-8')
        multi = [c for c, qs in quotes.items() if len(qs) >= 2]
        phx = {r['coingecko_id'] for r in rows if r['coingecko_id']}
        cg = dict(venues=len({q['venue'] for qs in quotes.values() for q in qs}), quotes=sum(len(qs) for qs in quotes.values()),
                  coins_multi=len(multi), phoenix_matched=len(phx & set(quotes)), phoenix_coins=len(phx),
                  dexes=len({q['venue'] for qs in quotes.values() for q in qs if q.get('onchain')}) + 1,
                  hedged=sum(1 for r in rows if r.get('hedge_venue')),
                  spot_depth=sum(1 for r in rows if r.get('spot_depth_up_usd') is not None),
                  lsts=len(ss), lst_pools=sum((r.get('pools') or {}).get('n', 0) for r in ss))
        (DATA / 'cg_stats.json').write_text(json.dumps(cg), encoding='utf-8')
        print('stake+short:', [(r['label'], r['short_venue'], round(r['total_apr'], 1)) for r in ss])
    except Exception:                                # noqa: BLE001
        log.exception('stake+short failed')
    import json
    try:
        dp = dexscan.pairs(rows, quotes)
        dexscan.save(DATA, g['hour'], dp)
        (DATA / 'dex_pairs_now.json').write_text(json.dumps(dp), encoding='utf-8')   # per-leg symbols, for links
        print('DEX pairs:', [(p['symbol'], p['long_venue'], p['short_venue'], round(p['carry_apr'], 1)) for p in dp[:8]])
    except Exception:                                # noqa: BLE001
        log.exception('DEX scan failed')
    try:
        site.publish()
    except Exception:                                # noqa: BLE001 -- the dashboard never blocks the data
        log.exception('dashboard publish failed')
    print(f"{g['hour']}  markets={len(rows)}  BTC dom={g['btc_dominance']:.2f}%")
    top = sorted([r for r in rows if r['funding_spread_apr'] is not None], key=lambda r: -abs(r['funding_spread_apr']))[:12]
    print('symbol | Phoenix APR | Binance | Hyperliq | spread | Phoenix OI $ | basis % | vol ratio')
    for r in top:
        print(f"{r['symbol']:6} | {r['phoenix_funding_apr']:7.2f} | {r['binance_funding_apr'] if r['binance_funding_apr'] is None else round(r['binance_funding_apr'], 2)} | "
              f"{r['hyperliquid_funding_apr'] if r['hyperliquid_funding_apr'] is None else round(r['hyperliquid_funding_apr'], 2)} | "
              f"{r['funding_spread_apr']:7.2f} | {r['phoenix_oi_usd'] or 0:>12,.0f} | {r['phoenix_basis_pct']} | {r['vol_ratio']}")
    print('best hedge:', [(r['symbol'], r['hedge_venue'], round(r['carry_apr'], 1)) for r in top if r.get('carry_apr')])
    print('turbulence:', [r['symbol'] for r in rows if r['turbulence']] or 'none')
