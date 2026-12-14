"""Decentralised perp venues (DEX) as hedge legs: no account, no KYC, a wallet is enough.

Chosen for carry trades: a real order book (so a hedge can be entered and exited at a known price), public
funding API with the exact rate and interval, and at least some open interest on Coingecko. Left out on purpose:
  GMX (Solana / Arbitrum)  pool-based: borrow fee on top of funding, no order book, so not comparable
  Variational              request-for-quote, not an order book
  edgeX                    public API answers with the web site, so the rate cannot be checked
  ApeX                     no bulk ticker: one slow call per market
Coingecko still does the matching (coin id), open interest, 24h volume and spread for every one of them; the
exact funding rate comes from the venue itself because Coingecko rounds to 3 decimals, which is ~8.8%/yr for an
hourly venue (checked in research/validate_dex.py).
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import HOURS_PER_YEAR
from .http import get_json

log = logging.getLogger('radar')

# Coingecko derivatives id -> (display name, chain)
DEXES = {
    'hyperliquid': ('Hyperliquid', 'Hyperliquid L1'),
    'aster': ('Aster', 'BNB Chain'),
    'lighter': ('Lighter', 'Ethereum (zk rollup)'),
    'pacifica': ('Pacifica', 'Solana'),
    'extended': ('Extended', 'Starknet'),
    'paradex': ('Paradex', 'Starknet'),
    'dydx_chain': ('dYdX', 'dYdX Chain'),
    'orderly_network_derivatives_evm': ('Orderly', 'EVM chains'),
}
SOLANA = {'Phoenix', 'Pacifica'}


def _aster():
    info = {x['symbol']: float(x['fundingIntervalHours']) for x in get_json('https://fapi.asterdex.com/fapi/v1/fundingInfo')}
    return {x['symbol']: (float(x['lastFundingRate']), info.get(x['symbol'], 8.0))
            for x in get_json('https://fapi.asterdex.com/fapi/v1/premiumIndex')}


def _lighter():
    # this feed quotes every venue as an 8-hour rate (Hyperliquid's hourly 0.00125% shows as 0.01%); Lighter pays hourly
    return {x['symbol']: (float(x['rate']) / 8, 1.0)
            for x in get_json('https://mainnet.zklighter.elliot.ai/api/v1/funding-rates')['funding_rates']
            if x['exchange'] == 'lighter'}


def _pacifica():
    return {x['symbol']: (float(x['funding_rate']), 1.0) for x in get_json('https://api.pacifica.fi/api/v1/info')['data']}


def _extended():
    return {x['name']: (float(x['marketStats']['fundingRate']), 1.0)
            for x in get_json('https://api.starknet.extended.exchange/api/v1/info/markets')['data']
            if x.get('active') and x.get('marketStats', {}).get('fundingRate') is not None}


def _paradex():
    return {x['symbol']: (float(x['funding_rate']), float(x.get('funding_interval_minutes') or 480) / 60)
            for x in get_json('https://api.prod.paradex.trade/v1/markets/summary', params={'market': 'ALL'})['results']
            if x.get('funding_rate') not in (None, '')}


def _dydx_settled(ticker, hours=8):
    """Mean of the last settled hourly rates. dYdX settles 0 in many hours (premium inside its band), and
    nextFundingRate is a running average that restarts every hour, so one reading of either is noisy."""
    rows = get_json(f'https://indexer.dydx.trade/v4/historicalFunding/{ticker}', params={'limit': hours},
                    tries=2, timeout=8)['historicalFunding']
    return sum(float(r['rate']) for r in rows) / len(rows) if rows else None


def _dydx():
    markets = {k: m for k, m in get_json('https://indexer.dydx.trade/v4/perpetualMarkets')['markets'].items()
               if m.get('status') == 'ACTIVE'}
    settled = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(_dydx_settled, k): k for k in markets}
        for f in as_completed(futures):
            try:
                settled[futures[f]] = f.result()
            except Exception as e:                               # noqa: BLE001 -- fall back to the predicted rate
                log.warning(f'dYdX funding {futures[f]}: {type(e).__name__}')
    return {k: (settled[k] if settled.get(k) is not None else float(m['nextFundingRate']), 1.0)
            for k, m in markets.items()}


def _orderly():
    out = {}
    for x in get_json('https://api.orderly.org/v1/public/funding_rates')['data']['rows']:
        ih = (x['next_funding_time'] - x['last_funding_rate_timestamp']) / 3.6e6
        key = '_'.join(x['symbol'].split('_')[:3])          # PERP_ADA_USDC_mythos (builder market) -> PERP_ADA_USDC
        if key == x['symbol'] or key not in out:
            out[key] = (float(x['est_funding_rate']), ih if 0.5 <= ih <= 8.5 else 8.0)
    return out


NATIVE = {'aster': _aster, 'lighter': _lighter, 'pacifica': _pacifica, 'extended': _extended,
          'paradex': _paradex, 'dydx_chain': _dydx, 'orderly_network_derivatives_evm': _orderly}


def native_key(venue, cg_symbol):
    """Coingecko contract symbol -> the venue's own symbol."""
    if venue == 'aster':
        return cg_symbol.replace('-', '')                       # 1000BONK-USDT -> 1000BONKUSDT
    if venue == 'lighter':
        return cg_symbol.split('_')[0]                          # 0G_USDC -> 0G
    if venue == 'pacifica':
        return cg_symbol.split('-PERP')[0]                      # 2Z-PERP_USDC -> 2Z
    if venue == 'orderly_network_derivatives_evm':
        return 'PERP_' + cg_symbol.removesuffix('-PERP') + '_USDC'   # 1000BONK-PERP -> PERP_1000BONK_USDC
    return cg_symbol                                            # Extended, Paradex, dYdX use the same symbol


def native_rates():
    """venue -> {native symbol: (rate as a fraction per interval, interval in hours)}."""
    out = {}
    for v, f in NATIVE.items():
        try:
            out[v] = f()
        except Exception as e:                                   # noqa: BLE001 -- one venue down does not stop the rest
            log.warning(f'DEX funding {v}: {type(e).__name__}')
    return out


def exact_apr(venue, cg_symbol, rates):
    r = rates.get(venue, {}).get(native_key(venue, cg_symbol))
    return None if r is None else (r[0] * 100 / r[1] * HOURS_PER_YEAR, r[1])
