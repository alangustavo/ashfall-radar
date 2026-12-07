"""Exploration 2: full tickers for Phoenix / Binance / Hyperliquid, and funding units vs Phoenix's own API."""
import sys
from pathlib import Path

import requests

# sibling checkout of github.com/alangustavo/ashfall (reused, MIT): ../../ashfall
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'ashfall'))
from ashfall import phoenix  # noqa: E402
from explore import get  # noqa: E402

ASSETS = ['SOL', 'BTC', 'ETH', 'BNB', 'ADA', 'DOGE', 'AVAX', 'LINK', 'LTC', 'XRP']
venues = {}
for vid in ('phoenix', 'binance_futures', 'hyperliquid'):
    d = get(f'/derivatives/exchanges/{vid}', f'ex_{vid}', include_tickers='all')
    t = d.get('tickers') or []
    venues[vid] = t
    print(f'{vid}: {len(t)} tickers | keys {sorted(t[0]) if t else None}')

ph = venues['phoenix']
print('\nPhoenix sample:', {k: ph[0][k] for k in list(ph[0])[:20]})
fees = phoenix.markets()
print('\nasset | CG Phoenix funding | Phoenix API funding (%/h) | Binance | Hyperliquid | Phoenix spread | Phoenix OI $ | vol $')
for a in ASSETS:
    def pick(vid):
        for t in venues[vid]:
            if t.get('base') == a and t.get('target') in ('USD', 'USDT', 'USDC') and t.get('contract_type', 'perpetual') == 'perpetual':
                return t
    p, b, h = pick('phoenix'), pick('binance_futures'), pick('hyperliquid')
    api = phoenix.funding_rate_hourly(a) * 100 if a in fees else None
    f = lambda t, k: (t or {}).get(k)  # noqa: E731
    print(f"{a:5} | {f(p,'funding_rate')} | {api} | {f(b,'funding_rate')} | {f(h,'funding_rate')} | "
          f"{f(p,'bid_ask_spread')} | {f(p,'open_interest_usd')} | {f(p,'converted_volume') and f(p,'converted_volume').get('usd')}")
