"""Exploration: what Coingecko derivatives data covers (venues, Phoenix, funding, OI). Caches raw JSON in data/raw."""
import json
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / 'data' / 'raw'
RAW.mkdir(parents=True, exist_ok=True)
for line in (ROOT / '.env').read_text(encoding='utf-8').splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        k, v = line.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip())
BASE = 'https://pro-api.coingecko.com/api/v3'
HDR = {'x-cg-pro-api-key': os.environ['COINGECKO_API_KEY']}
sys.stdout.reconfigure(encoding='utf-8')


def get(path, name, **params):
    f = RAW / f'{name}.json'
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    r = requests.get(BASE + path, headers=HDR, params=params, timeout=60)
    r.raise_for_status()
    f.write_text(r.text, encoding='utf-8')
    time.sleep(0.2)
    return r.json()


ex = get('/derivatives/exchanges', 'deriv_exchanges', per_page=250)
print('derivative venues:', len(ex))
for e in ex:
    if any(s in (e['id'] + e['name']).lower() for s in ('phoenix', 'drift', 'jupiter', 'zeta', 'solana', 'hyperliquid')):
        print('  ', e['id'], '|', e['name'], '| OI btc', e.get('open_interest_btc'), '| vol24 btc', e.get('trade_volume_24h_btc'),
              '| perps', e.get('number_of_perpetual_pairs'))
print('top 8 by OI:', [(e['id'], round(e.get('open_interest_btc') or 0)) for e in ex[:8]])

tick = get('/derivatives', 'deriv_tickers')
print('\n/derivatives rows:', len(tick), '| keys:', sorted(tick[0]))
markets = {t['market'] for t in tick}
print('markets in tickers:', len(markets), [m for m in markets if 'hoenix' in m or 'Drift' in m or 'Jupiter' in m])
sol = [t for t in tick if t.get('index_id') == 'SOL' and t.get('contract_type') == 'perpetual']
print(f'\nSOL perps across venues: {len(sol)}')
for t in sorted(sol, key=lambda t: -(t.get('open_interest') or 0))[:12]:
    print(f"  {t['market'][:24]:24} price {t['price']:>10} basis {t.get('basis'):>9.4f} spread {t.get('spread')} "
          f"funding {t.get('funding_rate')} OI ${t.get('open_interest') or 0:,.0f} vol ${t.get('volume_24h') or 0:,.0f}")
