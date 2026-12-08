"""What the market expects from the next US releases, from prediction markets (public APIs, no key).

Fed decision : Kalshi (KXFEDDECISION) and Polymarket ("Fed Decision in <Month>?"), probability of each outcome.
CPI, jobs    : Kalshi ladders ("above X") for monthly CPI, nonfarm payrolls and the unemployment rate; the
               market's median is where the chance of "above" crosses 50%.
A probability is the mid of the best bid and ask (last trade if one side is empty).

What this does NOT mean: research/exp_fed_surprise.py found that a decision priced at 90%+ still moved coins
about 2x their usual in the first hour (26 of 29 decisions since 2023). The rate is rarely the surprise; the
statement, the projections and the press conference are. So the odds say what is priced in, not that it is safe.
"""
import json
import logging
import time
from datetime import datetime, timezone

from .http import get_json

log = logging.getLogger('radar')
K = 'https://api.elections.kalshi.com/trade-api/v2'
PM = 'https://gamma-api.polymarket.com/events'
LADDERS = {'CPI': ('KXCPI', '%', 'CPI m/m'), 'Payrolls': ('KXPAYROLLS', 'k', 'jobs'), 'U3': ('KXU3', '%', 'unemployment')}
VALIDATED = dict(   # research/exp_fed_surprise.py, Kalshi Fed decisions May 2023 - Oct 2026
    n=29, n_expected=26, expected_x_1h=2.0, expected_x_4h=2.08, n_doubt=3, doubt_x_1h=1.93,
    worst_coin_24h_max=52.3, rank_corr_1h=-0.21)


def _p(m):
    b, a = m.get('yes_bid_dollars'), m.get('yes_ask_dollars')
    b, a = float(b or 0), float(a or 0)
    if b > 0 and 0 < a <= 1 and a - b <= 0.1:
        return (a + b) / 2
    return float(m.get('last_price_dollars') or 0)


def _kalshi_next(series):
    """Soonest open event of a Kalshi series, with its markets."""
    now = datetime.now(timezone.utc).isoformat()
    best = None
    for e in get_json(K + '/events', params=dict(series_ticker=series, status='open', with_nested_markets='true',
                                                 limit=20))['events']:
        ms = [m for m in e.get('markets', []) if m.get('close_time', '') > now]
        if not ms:
            continue
        close = min(m['close_time'] for m in ms)
        if best is None or close < best[0]:
            best = (close, e, ms)
    return best


def fed():
    best = _kalshi_next('KXFEDDECISION')
    if not best:
        return None
    close, e, ms = best
    out = dict(title=e['title'], close_utc=close, kalshi=sorted(
        [dict(label=m.get('yes_sub_title'), p=round(_p(m), 3)) for m in ms], key=lambda o: -o['p']))
    out['kalshi_volume'] = round(sum(float(m.get('volume_fp') or 0) for m in ms))
    month = datetime.fromisoformat(close.replace('Z', '+00:00')).strftime('%B')
    try:
        for ev in get_json(PM, params=dict(tag_slug='fed', closed='false', limit=50)):
            if ev.get('title', '').lower() == f'fed decision in {month.lower()}?':
                out['polymarket'] = sorted([dict(label=m.get('groupItemTitle'), p=round(float(json.loads(m['outcomePrices'])[0]), 3))
                                            for m in ev.get('markets', []) if m.get('active') and not m.get('closed')],
                                           key=lambda o: -o['p'])
                out['polymarket_volume'] = round(float(ev.get('volume') or 0))
                break
    except Exception as ex:                                      # noqa: BLE001 -- Kalshi alone is enough
        log.warning(f'Polymarket odds: {type(ex).__name__}')
    return out


def _strike(m):
    return float(m.get('floor_strike') if m.get('floor_strike') is not None else
                 m['yes_sub_title'].split()[-1].replace('%', '').replace(',', ''))


def ladder(series):
    """Median expectation from an 'above X' ladder: interpolate where P(above) crosses 0.5."""
    best = _kalshi_next(series)
    if not best:
        return None
    close, e, ms = best
    pts = sorted((_strike(m), _p(m)) for m in ms)
    for (x0, p0), (x1, p1) in zip(pts, pts[1:]):
        if p0 >= 0.5 > p1:
            med = x0 + (p0 - 0.5) / (p0 - p1) * (x1 - x0)
            return dict(title=e['title'], close_utc=close, median=med,
                        volume=round(sum(float(m.get('volume_fp') or 0) for m in ms)))
    return None


def expectations(data_dir):
    """Cached for 50 minutes (the radar runs hourly); the last good copy is kept when a source fails."""
    f = data_dir / 'odds.json'
    if f.exists() and time.time() - f.stat().st_mtime < 50 * 60:
        return json.loads(f.read_text(encoding='utf-8'))
    out = dict(fed=None, data={}, at=datetime.now(timezone.utc).isoformat())
    try:
        out['fed'] = fed()
    except Exception as ex:                                      # noqa: BLE001
        log.warning(f'Kalshi Fed odds: {type(ex).__name__}')
    for k, (series, unit, _) in LADDERS.items():
        try:
            r = ladder(series)
            if r:
                r['median'] = round(r['median'] / 1000 if unit == 'k' and abs(r['median']) >= 1000 else r['median'], 2)
                out['data'][k] = dict(r, unit=unit)
        except Exception as ex:                                  # noqa: BLE001
            log.warning(f'Kalshi {series}: {type(ex).__name__}')
    if out['fed'] is None and f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    f.write_text(json.dumps(out, indent=1), encoding='utf-8')
    return out
