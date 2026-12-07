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
import logging
import statistics
from datetime import datetime, timezone

from . import coingecko, turbulence, venues
from .config import DATA

log = logging.getLogger('radar')
TURBULENCE_MIN_OI_USD = 100_000          # only markets with real Phoenix open interest get the volume check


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

    rows = []
    for sym, info in sorted(pmk.items()):
        t = cg_ph.get(sym) or {}
        bsym = binance_symbol(sym)
        ref = [x for x in (bf.get(bsym), hf.get(sym)) if x is not None]
        ph_apr = pf.get(sym)
        bt = cg_bn.get(bsym) or {}
        rows.append(dict(
            hour=ts, symbol=sym, asset_class=info['asset_class'], coingecko_id=info['coingecko_id'],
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

    liquid = [r for r in rows if r['asset_class'] == 'crypto' and (r['phoenix_oi_usd'] or 0) >= TURBULENCE_MIN_OI_USD
              and r['binance_funding_apr'] is not None]
    vr = turbulence.volume_ratios([binance_symbol(r['symbol']) for r in liquid])
    for r in liquid:
        v = vr.get(binance_symbol(r['symbol'])) or {}
        r.update(vol_ratio=v.get('vol_ratio'), ret_1h_pct=v.get('ret_1h_pct'),
                 turbulence=bool(v.get('vol_ratio') and v['vol_ratio'] >= turbulence.THRESHOLD))

    g = dict(hour=ts, **coingecko.global_market())
    return rows, g


def _append(path, rows):
    if not rows:
        return
    new = not path.exists()
    with open(path, 'a', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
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
    rows, g = snapshot()
    save(rows, g)
    print(f"{g['hour']}  markets={len(rows)}  BTC dom={g['btc_dominance']:.2f}%")
    top = sorted([r for r in rows if r['funding_spread_apr'] is not None], key=lambda r: -abs(r['funding_spread_apr']))[:12]
    print('symbol | Phoenix APR | Binance | Hyperliq | spread | Phoenix OI $ | basis % | vol ratio')
    for r in top:
        print(f"{r['symbol']:6} | {r['phoenix_funding_apr']:7.2f} | {r['binance_funding_apr'] if r['binance_funding_apr'] is None else round(r['binance_funding_apr'], 2)} | "
              f"{r['hyperliquid_funding_apr'] if r['hyperliquid_funding_apr'] is None else round(r['hyperliquid_funding_apr'], 2)} | "
              f"{r['funding_spread_apr']:7.2f} | {r['phoenix_oi_usd'] or 0:>12,.0f} | {r['phoenix_basis_pct']} | {r['vol_ratio']}")
    print('turbulence:', [r['symbol'] for r in rows if r['turbulence']] or 'none')
