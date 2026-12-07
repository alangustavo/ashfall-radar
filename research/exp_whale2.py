"""Stricter controls: match on |last-hour return| AND trailing 24h realized vol; and onchain spikes when Binance is calm."""
import sys
import numpy as np
import pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
from exp_whale import POOLS, pool_hourly, binance_hourly, ratio

pools = {n: pool_hourly(n, a) for n, a in POOLS.items()}
onchain = pd.concat([p.vol for p in pools.values()], axis=1, sort=True).sum(axis=1, min_count=1)
bn = binance_hourly()
idx = bn.index.intersection(onchain.index)
px, ro, rb = bn.loc[idx], ratio(onchain.loc[idx]), ratio(bn.vol.loc[idx])
ret = px.c.pct_change()
b1 = pd.qcut(ret.abs().rank(method='first'), 4, labels=False)
b2 = pd.qcut(ret.rolling(24).std().rank(method='first'), 4, labels=False)
bucket = (b1 * 4 + b2)

def test(name, spike, H, move=0.03):
    hi = px.h[::-1].rolling(H).max()[::-1].shift(-1); lo = px.l[::-1].rolling(H).min()[::-1].shift(-1)
    big = np.maximum(hi / px.c - 1, 1 - lo / px.c) >= move
    d = pd.DataFrame({'s': spike, 'big': big, 'b': bucket}).dropna()
    for per, sl in (('choose', slice('2026-05-01', '2026-08-31')), ('validate', slice('2026-09-01', None))):
        x = d.loc[sl]; n = int(x.s.sum())
        if n < 10: print(f'{name:28} H={H:2} {per:8} n={n} (too few)'); continue
        w = x[x.s].b.value_counts(normalize=True)
        base = sum(w[b] * x[(~x.s) & (x.b == b)].big.mean() for b in w.index if ((~x.s) & (x.b == b)).any())
        print(f'{name:28} H={H:2} {per:8} n={n:4} hit={x[x.s].big.mean():.3f} matched={base:.3f} lift={x[x.s].big.mean()/base:.2f}')

for H in (1, 4, 12):
    test('onchain >=3x', ro >= 3, H)
    test('binance >=3x', rb >= 3, H)
    test('onchain >=3x & binance <2x', (ro >= 3) & (rb < 2), H)
    test('binance >=3x & onchain <2x', (rb >= 3) & (ro < 2), H)
    print()
