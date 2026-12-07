"""Exploration 3: Solana onchain data via Coingecko (top SOL pools, large trades, OHLCV history depth)."""
import json
import sys
import time

import requests

sys.stdout.reconfigure(encoding='utf-8')
from explore import BASE, HDR  # noqa: E402

SOL = 'So11111111111111111111111111111111111111112'


def g(path, **p):
    r = requests.get(BASE + path, headers=HDR, params=p, timeout=60)
    print(' ', r.status_code, path, p if p else '')
    r.raise_for_status()
    return r.json()


pools = g(f'/onchain/networks/solana/tokens/{SOL}/pools', page=1)['data']
print('top SOL pools:')
for p in pools[:8]:
    a = p['attributes']
    print(f"  {a['name'][:28]:28} dex={p['relationships']['dex']['data']['id']:18} liq=${float(a['reserve_in_usd'] or 0):>14,.0f} "
          f"vol24=${float(a['volume_usd']['h24'] or 0):>14,.0f} created={a['pool_created_at'][:10]} addr={a['address']}")
top = pools[0]['attributes']['address']

tr = g(f'/onchain/networks/solana/pools/{top}/trades', trade_volume_in_usd_greater_than=10000)['data']
print(f'\ntrades >= $10k in top pool: {len(tr)}')
if tr:
    print(' keys:', sorted(tr[0]['attributes']))
    for t in tr[:5]:
        a = t['attributes']
        print(f"  {a['block_timestamp']} {a['kind']:4} ${float(a['volume_in_usd']):>12,.0f} from={a['tx_from_address'][:10]}…")
    ts = [t['attributes']['block_timestamp'] for t in tr]
    print('  span:', min(ts), '→', max(ts))

o = g(f'/onchain/networks/solana/pools/{top}/ohlcv/hour', aggregate=1, limit=1000, before_timestamp=int(time.time()) - 86400 * 365 * 3)
rows = o['data']['attributes']['ohlcv_list']
print(f'\nhourly OHLCV 3 years ago: {len(rows)} rows', rows[:1], rows[-1:] if rows else '')

for ep in ('/onchain/networks/solana/tokens/{t}/top_holders', '/onchain/networks/solana/tokens/{t}/holders_chart'):
    try:
        d = g(ep.format(t=SOL))
        print(ep.split('/')[-1], json.dumps(d)[:400])
    except requests.HTTPError as e:
        print(ep.split('/')[-1], 'ERR', e)
