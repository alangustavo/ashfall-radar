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


HEDGE_TAKER = 0.0005      # taker fee on the hedge venue (Binance USDT-M VIP0 0.05%; Hyperliquid base 0.045%)


def phoenix_round_trip_cost_pct(symbol, taker_fee, usd_sizes=(1000, 5000)):
    """Measured cost (%) of opening AND closing a hedged position of each size:
    walking the live Phoenix book both ways (spread + depth) + Phoenix taker fee in and out
    + hedge-venue taker fee in and out. None when the book cannot fill the size."""
    book = get_json(f'{PHOENIX}/v1/view/orderbook/{symbol}', tries=3)
    bids = [(float(p), float(q)) for p, q in book.get('bids', [])]
    asks = [(float(p), float(q)) for p, q in book.get('asks', [])]
    if not bids or not asks:
        return {s: None for s in usd_sizes}
    mid = (bids[0][0] + asks[0][0]) / 2
    fee = taker_fee

    def avg_fill(levels, qty):
        got = cost = 0.0
        for p, q in levels:
            take = min(q, qty - got)
            got += take
            cost += take * p
            if got >= qty - 1e-12:
                return cost / got
        return None                                     # book too thin for this size

    out = {}
    for usd in usd_sizes:
        q = usd / mid
        buy, sell = avg_fill(asks, q), avg_fill(bids, q)
        out[usd] = None if buy is None or sell is None else ((buy - sell) / mid + 2 * fee + 2 * HEDGE_TAKER) * 100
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
