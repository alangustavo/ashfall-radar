"""
Does onchain (Solana DEX) volume ANTICIPATE big SOL moves?

Signal: hourly volume summed over real SOL/USDC pools (Coingecko onchain OHLCV), as a ratio to its
trailing 7-day median. Outcome: SOL's largest absolute move over the NEXT N hours (Binance SOLUSDT,
strictly after the signal hour). Controls, because volume and volatility cluster:
  1. hours already moving (|return in the signal hour|) are bucketed, and spike hours are compared with
     non-spike hours in the same bucket;
  2. the same test with Binance volume, to see if onchain adds anything over the CEX volume we already have;
  3. choose on May–Aug 2026, validate untouched on Sep–Dec 2026.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.stdout.reconfigure(encoding='utf-8')
from explore import BASE, HDR  # noqa: E402

CACHE = Path(__file__).resolve().parent.parent / 'data' / 'cache'
CACHE.mkdir(parents=True, exist_ok=True)
POOLS = {  # real SOL/USDC pools, ranked by 24h volume (fake high-"liquidity" pools excluded)
    'orca': 'Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE',
    'raydium-clmm': '3ucNos4NbumPLZNWztqGHNFFgkHeRMBQAVemeeomsUxv',
    'meteora': '5rCf1DM8LjKTw4YqhnoLcngyZYeNnQqztScTogYHAS6',
    'humidifi': '8sKQHfjNhvmAw94PhfvfMcytmqW6jmxvwieYyzXCCPu',
    'raydium-v4': '58oQChx4yWmvKdwLLZzBi4ChoCc2fqCUWBkwMihLYQo2',
}
START = int(pd.Timestamp('2026-04-30', tz='UTC').timestamp())


def pool_hourly(name, addr):
    f = CACHE / f'pool_{name}.parquet'
    if f.exists():
        return pd.read_parquet(f)
    rows, before = [], int(time.time())
    while before > START:
        r = requests.get(f'{BASE}/onchain/networks/solana/pools/{addr}/ohlcv/hour', headers=HDR,
                         params={'aggregate': 1, 'limit': 1000, 'before_timestamp': before, 'currency': 'usd'}, timeout=60)
        r.raise_for_status()
        L = r.json()['data']['attributes']['ohlcv_list']
        if not L:
            break
        rows += L
        oldest = min(x[0] for x in L)
        if oldest >= before:          # start of history: the API keeps returning the same first candles
            break
        before = oldest
        time.sleep(0.15)
    df = pd.DataFrame(rows, columns=['t', 'o', 'h', 'l', 'c', 'vol']).drop_duplicates('t')
    df.index = pd.to_datetime(df.pop('t'), unit='s')
    df = df.sort_index()
    df.to_parquet(f)
    return df


def binance_hourly():
    f = CACHE / 'binance_SOLUSDT.parquet'
    if f.exists():
        return pd.read_parquet(f)
    rows, start = [], START * 1000
    while True:
        L = requests.get('https://fapi.binance.com/fapi/v1/klines', params=dict(symbol='SOLUSDT', interval='1h', startTime=start, limit=1500), timeout=30).json()
        if not L:
            break
        rows += L
        start = L[-1][0] + 3_600_000
        if len(L) < 1500:
            break
    df = pd.DataFrame([[r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7])] for r in rows],
                      columns=['t', 'o', 'h', 'l', 'c', 'vol'])
    df.index = pd.to_datetime(df.pop('t'), unit='ms')
    df.to_parquet(f)
    return df


def ratio(vol):
    return vol / vol.rolling(168, min_periods=100).median().shift(1)


def study(name, vr, px, horizons=(1, 4, 12, 24), thresholds=(2, 3, 5), move=0.03):
    """For each threshold, P(max |move| over next H hours >= move) after spike vs matched non-spike hours."""
    r0 = (px['c'] / px['c'].shift(1) - 1).abs()                      # what the signal hour already did
    bucket = pd.qcut(r0.rank(method='first'), 5, labels=False)          # 5 buckets of 'already moving'
    out = []
    for H in horizons:
        fut_hi = px['h'][::-1].rolling(H, min_periods=H).max()[::-1].shift(-1)
        fut_lo = px['l'][::-1].rolling(H, min_periods=H).min()[::-1].shift(-1)
        big = (np.maximum(fut_hi / px['c'] - 1, 1 - fut_lo / px['c']) >= move)
        for k in thresholds:
            spike = vr >= k
            d = pd.DataFrame({'spike': spike, 'big': big, 'b': bucket}).dropna()
            d = d[d.index.isin(vr.dropna().index)]
            for per, sl in (('choose May-Aug', slice('2026-05-01', '2026-08-31')), ('validate Sep-Dec', slice('2026-09-01', None))):
                x = d.loc[sl]
                if x['spike'].sum() < 10:
                    continue
                # bucket-matched baseline: weight non-spike hit rates by the spike hours' bucket mix
                w = x[x.spike].b.value_counts(normalize=True)
                base = sum(w[b] * x[(~x.spike) & (x.b == b)].big.mean() for b in w.index)
                out.append(dict(signal=name, H=H, k=k, period=per, n_spike=int(x.spike.sum()),
                                hit_spike=x[x.spike].big.mean(), hit_matched=base, hit_all=x.big.mean()))
    return pd.DataFrame(out)


if __name__ == '__main__':
    pools = {n: pool_hourly(n, a) for n, a in POOLS.items()}
    for n, p in pools.items():
        print(f'{n:13} {len(p):5} hours  {p.index[0]} → {p.index[-1]}  median vol ${p.vol.median():,.0f}/h')
    onchain = pd.concat([p.vol for p in pools.values()], axis=1).sum(axis=1, min_count=1)
    bn = binance_hourly()
    px = bn[['o', 'h', 'l', 'c']]
    idx = px.index.intersection(onchain.index)
    px, onchain, bvol = px.loc[idx], onchain.loc[idx], bn.vol.loc[idx]
    print(f'\naligned hours: {len(idx)} ({idx[0]} → {idx[-1]}); onchain/Binance volume ratio median {np.median(onchain / bvol):.3f}')
    print('corr(onchain ratio, Binance ratio):', round(ratio(onchain).corr(ratio(bvol)), 3))
    res = pd.concat([study('onchain', ratio(onchain), px), study('binance', ratio(bvol), px)])
    res['lift_vs_matched'] = res.hit_spike / res.hit_matched
    pd.set_option('display.width', 200)
    print(res.round(3).to_string(index=False))
    res.to_csv(CACHE / 'exp_whale_results.csv', index=False)
