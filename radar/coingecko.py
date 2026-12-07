"""Coingecko API: cross-venue derivatives tickers (OI, volume, basis, index) and global market data.

Note on funding: Coingecko reports funding_rate in % per the venue's own interval, ROUNDED to 3
decimals. For hourly venues (Phoenix, Hyperliquid) 0.001%/h is ~8.8%/yr, so the radar takes exact
funding from each venue's own API and uses Coingecko for breadth (OI, volume, basis, coverage).
"""
from .config import CG_BASE, CG_HEADER, CG_KEY
from .http import get_json


def _get(path, **params):
    if not CG_KEY:
        raise RuntimeError('COINGECKO_API_KEY is not set (.env)')
    return get_json(CG_BASE + path, params=params, headers={CG_HEADER: CG_KEY}, timeout=60)


def perp_tickers(exchange_id):
    """Perpetual tickers of one derivatives venue, keyed by exact contract symbol (e.g. 'SOLUSDT', 'SOL')."""
    t = _get(f'/derivatives/exchanges/{exchange_id}', include_tickers='all').get('tickers') or []
    return {x['symbol']: x for x in t if x.get('contract_type') == 'perpetual'}


def global_market():
    """Total market cap and dominance (%), e.g. {'btc_dominance': 54.4, 'eth_dominance': 10.1, ...}."""
    d = _get('/global')['data']
    pct = d['market_cap_percentage']
    return dict(total_mcap_usd=d['total_market_cap']['usd'], total_volume_usd=d['total_volume']['usd'],
                btc_dominance=pct.get('btc'), eth_dominance=pct.get('eth'), sol_dominance=pct.get('sol'),
                mcap_change_24h_pct=d.get('market_cap_change_percentage_24h_usd'))


def dominance_history(days='max'):
    """Daily BTC dominance (%) since 2013: BTC market cap / total market cap."""
    import pandas as pd
    tot = _get('/global/market_cap_chart', days=days)['market_cap_chart']['market_cap']
    btc = _get('/coins/bitcoin/market_chart', vs_currency='usd', days=days, interval='daily')['market_caps']
    t = pd.Series({pd.Timestamp(ms, unit='ms').normalize(): v for ms, v in tot})
    b = pd.Series({pd.Timestamp(ms, unit='ms').normalize(): v for ms, v in btc})
    return (b / t * 100).dropna().rename('btc_dominance')
