"""Exact funding straight from each venue's public API (no keys). All rates returned as APR in %.

Phoenix     currentFundingRatePercentage per fundingIntervalSeconds (1h today)
Binance     lastFundingRate (fraction) per fundingIntervalHours (8h default; many contracts are 4h/1h)
Hyperliquid funding (fraction) per hour
Positive = longs pay shorts.
"""
import logging
import time

from .config import HOURS_PER_YEAR
from .http import get_json

log = logging.getLogger('radar')

PHOENIX = 'https://perp-api.phoenix.trade'


def phoenix_markets():
    """symbol -> static info for every active Phoenix market (asset class, Coingecko id, fees, OI in base units)."""
    out = {}
    for m in get_json(PHOENIX + '/v1/view/markets')['markets']:
        if m.get('marketStatus') != 'active':
            continue
        md = m.get('metadata') or {}
        oi = m.get('openInterest') or {}
        out[m['symbol']] = dict(asset_class=md.get('assetClass'), coingecko_id=md.get('coinGeckoId'),
                                taker_fee=m['fees']['takerFeeMicro'] / 1e6,
                                oi_base=float(oi.get('ui') or 0))
    return out


def phoenix_funding_apr(symbols, pause_s=0.35):
    """One request at a time with a pause: Phoenix rate-limits (429), and the Ashfall paper trader
    shares the same IP on the server, so the radar must stay gentle. A failed market is left empty."""
    out = {}
    for sym in symbols:
        try:
            j = get_json(f'{PHOENIX}/v1/market/{sym}/funding-rate', tries=3)
            interval_h = float(j.get('fundingIntervalSeconds', 3600)) / 3600
            out[sym] = float(j['currentFundingRatePercentage']) / interval_h * HOURS_PER_YEAR
        except Exception as e:                       # noqa: BLE001 -- keep the snapshot going
            log.warning(f'Phoenix funding {sym}: {type(e).__name__}')
        time.sleep(pause_s)
    return out


def binance_funding_apr():
    """'SOLUSDT' -> APR %, using each contract's real interval."""
    interval = {d['symbol']: float(d['fundingIntervalHours'])
                for d in get_json('https://fapi.binance.com/fapi/v1/fundingInfo')}
    out = {}
    for d in get_json('https://fapi.binance.com/fapi/v1/premiumIndex'):
        h = interval.get(d['symbol'], 8.0)
        out[d['symbol']] = float(d['lastFundingRate']) * 100 / h * HOURS_PER_YEAR
    return out


def hyperliquid_funding_apr():
    """'SOL' -> APR %."""
    meta, ctx = get_json('https://api.hyperliquid.xyz/info', method='POST', json={'type': 'metaAndAssetCtxs'})
    return {u['name']: float(c['funding']) * 100 * HOURS_PER_YEAR for u, c in zip(meta['universe'], ctx)}
