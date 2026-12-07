"""Turbulence alert: last closed hour's volume vs its trailing 7-day median.

Tested on SOL (May–Dec 2026, chosen on May–Aug, validated on Sep–Dec, matched against hours with the same
last-hour move and 24h volatility): volume >= 3x was followed by a >=3% move within 4h in 32% of cases vs
15% for matched hours (validation). It says a big move is likely, NOT its direction. Onchain DEX volume
gave the same information as Binance volume (corr 0.86), so the live alert uses Binance hourly volume.
"""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from .http import get_json

THRESHOLD = 3.0
VALIDATED = dict(threshold=THRESHOLD, move_pct=3, horizon_h=4, hit_after_spike=0.318, hit_matched=0.146,
                 sample='SOL, Sep–Dec 2026 (validation)', n_spikes=148)


def _ratio(symbol):
    k = get_json('https://fapi.binance.com/fapi/v1/klines', params=dict(symbol=symbol, interval='1h', limit=171))
    df = pd.DataFrame([[r[0], float(r[4]), float(r[7])] for r in k], columns=['t', 'close', 'qvol'])
    df = df.iloc[:-1]                                   # drop the still-open hour
    last = df.iloc[-1]
    med = df.qvol.iloc[-169:-1].median()
    return symbol, dict(hour=pd.Timestamp(int(last.t), unit='ms'), vol_ratio=float(last.qvol / med) if med else None,
                        ret_1h_pct=float((last.close / df.close.iloc[-2] - 1) * 100))


def volume_ratios(symbols, workers=6):
    with ThreadPoolExecutor(workers) as ex:
        return dict(ex.map(_ratio, symbols))
