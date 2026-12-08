"""Where to hedge a Phoenix position, and whether the hedge leg can take the size.

Coingecko does the heavy lifting: one call per venue returns every perp with its coin id, funding rate,
open interest, 24h volume and bid-ask spread, so the same coin is matched across venues by Coingecko
coin id (no symbol tables: Phoenix kBONK, Binance 1000BONKUSDT and OKX BONK-USDT-SWAP are all 'bonk').
Coingecko reports funding in % per the venue's own interval, which it does not state; that interval
comes from one bulk call per venue. Rounding (3 decimals) costs ~1.1%/yr at 8h, ~2.2% at 4h, ~8.8% at 1h.

Spot depth (Coingecko /coins/{id}/tickers?depth=true): dollars needed to move the price 2% on the
largest spot markets, for the hedge-with-spot or "I already hold the coin" route.
"""
import logging
import time

from . import coingecko, dex
from .config import HOURS_PER_YEAR
from .http import get_json

log = logging.getLogger('radar')

# Coingecko derivatives id -> display name. Large, well-known venues only.
VENUES = {
    'binance_futures': 'Binance', 'bybit': 'Bybit', 'okex_swap': 'OKX', 'bitget_futures': 'Bitget',
    'gate_futures': 'Gate', 'hyperliquid': 'Hyperliquid', 'mxc_futures': 'MEXC', 'kumex': 'KuCoin',
}
# Coingecko gives some venues' 1,000-unit contracts their own id; funding is per dollar, so they are the same trade
ALIASES = {'1000bonk': 'bonk', '1000shib': 'shiba-inu'}
MIN_HEDGE_OI_USD = 250_000      # a hedge venue must have real depth in that contract
TAKER = 0.0005


def _native_symbol(venue, cg_symbol):
    return cg_symbol.removesuffix('_UMCBL') if venue == 'bitget_futures' else cg_symbol


def funding_intervals_h():
    """venue -> {native symbol: funding interval in hours}. One public bulk call per venue."""
    out = {}
    calls = {
        'binance_futures': lambda: {d['symbol']: float(d['fundingIntervalHours'])
                                    for d in get_json('https://fapi.binance.com/fapi/v1/fundingInfo')},
        'bybit': lambda: {x['symbol']: float(x['fundingInterval']) / 60 for x in get_json(
            'https://api.bybit.com/v5/market/instruments-info', params={'category': 'linear', 'limit': 1000})['result']['list']},
        'okex_swap': lambda: {x['instId']: (int(x['nextFundingTime']) - int(x['fundingTime'])) / 3.6e6 for x in get_json(
            'https://www.okx.com/api/v5/public/funding-rate', params={'instId': 'ANY'})['data']},
        'bitget_futures': lambda: {x['symbol']: float(x['fundInterval']) for x in get_json(
            'https://api.bitget.com/api/v2/mix/market/contracts', params={'productType': 'USDT-FUTURES'})['data']
            if x.get('fundInterval')},
        'gate_futures': lambda: {x['name']: float(x['funding_interval']) / 3600
                                 for x in get_json('https://api.gateio.ws/api/v4/futures/usdt/contracts')},
        'mxc_futures': lambda: {x['symbol']: float(x['collectCycle'])
                                for x in get_json('https://contract.mexc.com/api/v1/contract/funding_rate')['data']},
        'kumex': lambda: {x['symbol']: float(x['fundingRateGranularity']) / 3.6e6
                          for x in get_json('https://api-futures.kucoin.com/api/v1/contracts/active')['data']
                          if x.get('fundingRateGranularity')},
    }
    for v, f in calls.items():
        try:
            out[v] = f()
        except Exception as e:                       # noqa: BLE001 -- a venue without intervals is skipped
            log.warning(f'funding intervals {v}: {type(e).__name__}')
    out['hyperliquid'] = {}                          # always hourly
    return out


def venue_quotes():
    """coin_id -> list of hedge quotes, one per venue (the largest USD(T) perp of that coin there).
    Centralised venues: Coingecko funding / the venue's interval. DEXes: the venue's own exact rate (dex.py)."""
    intervals = funding_intervals_h()
    rates = dex.native_rates()
    by_coin = {}
    for v, name in {**VENUES, **{k: n for k, (n, _) in dex.DEXES.items()}}.items():
        onchain = v in dex.DEXES
        if v not in intervals and v not in rates:
            continue
        try:
            tickers = coingecko.perp_tickers(v)
        except Exception as e:                       # noqa: BLE001
            log.warning(f'Coingecko {v}: {type(e).__name__}')
            continue
        best = {}
        for sym, t in tickers.items():
            cid = ALIASES.get(t.get('coin_id'), t.get('coin_id'))
            if not cid or t.get('funding_rate') is None or t.get('target') not in ('USDT', 'USD', 'USDC'):
                continue
            if t.get('expired_at'):
                continue
            if v in rates:                           # DEX: exact rate and interval from the venue itself
                ex = dex.exact_apr(v, sym, rates)
                if ex is None:
                    continue
                apr, ih, step = ex[0], ex[1], 0.0
            else:
                ih = 1.0 if v == 'hyperliquid' else intervals[v].get(_native_symbol(v, sym))
                if not ih:
                    continue
                apr, step = float(t['funding_rate']) / ih * HOURS_PER_YEAR, 0.001 / ih * HOURS_PER_YEAR
            oi = float(t.get('open_interest_usd') or 0)
            if cid in best and best[cid]['oi_usd'] >= oi:
                continue
            best[cid] = dict(venue=name, symbol=sym, interval_h=ih, apr=apr, apr_step=step,
                             onchain=onchain, chain=dex.DEXES[v][1] if onchain else None,
                             oi_usd=oi, vol24_usd=float((t.get('converted_volume') or {}).get('usd') or 0),
                             spread_pct=float(t.get('bid_ask_spread') or 0) * 100,
                             last=float(t.get('last') or 0) or None)
        for cid, q in best.items():
            by_coin.setdefault(cid, []).append(q)
        time.sleep(0.2)
    return by_coin


def best_hedge(quotes, phoenix_apr, long_phoenix, onchain_only=False):
    """Best venue for the other leg. Long Phoenix -> short hedge: earn phoenix receipts + hedge funding.
    Returns (quote, carry_apr) where carry_apr is the gross funding the pair earns a year (%)."""
    ok = [q for q in quotes if q['oi_usd'] >= MIN_HEDGE_OI_USD and (q.get('onchain') or not onchain_only)]
    if not ok or phoenix_apr is None:
        return None, None
    if long_phoenix:                                  # short the hedge: want its funding as HIGH as possible
        q = max(ok, key=lambda q: q['apr'])
        return q, q['apr'] - phoenix_apr
    q = min(ok, key=lambda q: q['apr'])              # long the hedge: want it as LOW as possible
    return q, phoenix_apr - q['apr']


def hedge_cost_pct(q):
    """Round trip on the hedge leg: cross the spread in and out (~1 spread) + taker fee both ways."""
    return q['spread_pct'] + 2 * TAKER * 100


def spot_depth_2pct_usd(coin_id, top=5):
    """Sum over the `top` deepest spot markets of the USD needed to move price +2% / -2% (Coingecko)."""
    t = coingecko._get(f'/coins/{coin_id}/tickers', depth='true', order='volume_desc').get('tickers') or []
    t = [x for x in t if not x.get('is_anomaly') and not x.get('is_stale')]
    up = sorted((float(x.get('cost_to_move_up_usd') or 0) for x in t), reverse=True)[:top]
    down = sorted((float(x.get('cost_to_move_down_usd') or 0) for x in t), reverse=True)[:top]
    return sum(up), sum(down)
