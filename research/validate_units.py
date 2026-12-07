"""Are Coingecko funding numbers right? Compare with each venue's own public API (fresh pull, same minute)."""
import json
import os
import sys

import requests

sys.stdout.reconfigure(encoding='utf-8')
from explore import BASE, HDR  # noqa: E402

A = ['BTC', 'ETH', 'SOL', 'BNB', 'DOGE', 'LINK', 'LTC', 'ADA', 'AVAX', 'XRP']


def cg(vid):
    r = requests.get(f'{BASE}/derivatives/exchanges/{vid}', headers=HDR, params={'include_tickers': 'all'}, timeout=60)
    r.raise_for_status()
    return {t['base']: t for t in r.json()['tickers']
            if t.get('contract_type') == 'perpetual' and t.get('target') in ('USDT', 'USD', 'USDC')}


# Binance: premiumIndex lastFundingRate is the rate for the current interval (fraction); interval from fundingInfo
bpi = {d['symbol']: d for d in requests.get('https://fapi.binance.com/fapi/v1/premiumIndex', timeout=30).json()}
binfo = {d['symbol']: d['fundingIntervalHours'] for d in requests.get('https://fapi.binance.com/fapi/v1/fundingInfo', timeout=30).json()}
# Hyperliquid: metaAndAssetCtxs -> funding is the hourly rate (fraction)
meta, ctx = requests.post('https://api.hyperliquid.xyz/info', json={'type': 'metaAndAssetCtxs'}, timeout=30).json()
hl = {u['name']: c for u, c in zip(meta['universe'], ctx)}

cb, ch = cg('binance_futures'), cg('hyperliquid')
print('asset | Binance: CG % | native %/interval (interval h) | Hyperliquid: CG % | native %/h')
for a in A:
    s = a + 'USDT'
    nb = float(bpi[s]['lastFundingRate']) * 100 if s in bpi else None
    nh = float(hl[a]['funding']) * 100 if a in hl else None
    print(f"{a:5} | {cb.get(a, {}).get('funding_rate')} | {nb:.5f} ({binfo.get(s, 8)}h) | "
          f"{ch.get(a, {}).get('funding_rate')} | {nh if nh is None else round(nh, 5)}")
print('\nBinance symbols with non-8h interval:', len([v for v in binfo.values() if v != 8]), 'of', len(bpi))
