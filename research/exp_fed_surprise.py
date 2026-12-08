"""Does crypto only move hard on Fed decisions the market did not expect?

The idea: the market prices a decision before it happens, so only a surprise should move it. Kalshi's Fed
decision markets (since May 2023) give the market's own odds. For each decision:
  expected   probability the market gave to the outcome that actually happened, 2 hours before the statement
             (last traded price of that outcome's contract in the hour, Kalshi public candlesticks)
  surprise   1 - expected
and the largest move either way (wicks included) over 1h / 4h / 24h, from exp_event_margin.py, for BTC, ETH, SOL
and the alts there, each divided by its own usual move for that hour of the week.

Caveat: the rate decision is not the only news. The statement, the projections and the press conference 30
minutes later can surprise even when the rate does not, so a low "surprise" here does not mean a quiet hour.
"""
import statistics
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar.http import get_json                      # noqa: E402

import exp_event_margin as em                         # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
K = 'https://api.elections.kalshi.com/trade-api/v2'


def _px(c):
    """last traded price of the hour (new feed: *_dollars fields; historical feed: plain fields)."""
    p = c.get('price') or {}
    v = p.get('close_dollars') or p.get('close') or p.get('previous_dollars') or p.get('previous')
    return float(v) if v else None


def kalshi_decisions():
    out = []
    for e in get_json(K + '/events', params=dict(series_ticker='KXFEDDECISION', status='settled', limit=200))['events']:
        ms = get_json(f'{K}/events/{e["event_ticker"]}')['markets'] or             get_json(K + '/historical/markets', params=dict(event_ticker=e['event_ticker'], limit=50))['markets']
        won = [m for m in ms if m.get('result') == 'yes']
        if len(won) != 1:
            continue
        m = won[0]
        t_close = pd.Timestamp(m['close_time'])                     # trading stops minutes before the statement
        end = int((t_close - pd.Timedelta(hours=2)).timestamp())
        q = dict(start_ts=end - 86400, end_ts=end, period_interval=60)
        try:
            c = get_json(f'{K}/series/{e["series_ticker"]}/markets/{m["ticker"]}/candlesticks', params=q)['candlesticks']
        except Exception:                                           # noqa: BLE001 -- older markets live in the archive
            c = get_json(f'{K}/historical/markets/{m["ticker"]}/candlesticks', params=q)['candlesticks']
        px = [x for x in map(_px, c) if x is not None]
        time.sleep(0.1)
        if px:
            out.append(dict(event=e['event_ticker'], outcome=m.get('yes_sub_title'), t=t_close, expected=px[-1]))
    return sorted(out, key=lambda d: d['t'])


def main():
    dec = kalshi_decisions()
    ev = pd.read_csv(em.HERE / 'macro_events.csv', comment='#', parse_dates=['time_utc'])
    all_hours = list(ev[ev.kind == 'scheduled'].time_utc.dt.floor('h'))
    fomc = {t.normalize(): t for t in ev[(ev.event == 'FOMC') & (ev.kind == 'scheduled')].time_utc.dt.floor('h')}
    coins = {c: em.ohlc(c) for c in em.MAJORS + em.ALTS}
    coins = {c: d for c, d in coins.items() if d is not None}
    rows = []
    for d in dec:
        t0 = fomc.get(d['t'].normalize())
        if t0 is None:
            continue
        r = dict(date=str(t0.date()), outcome=d['outcome'], expected=d['expected'])
        for h in (1, 4, 24):
            xs, ratios = {}, []
            for c, k in coins.items():
                e = em.excursion(k, t0, h)
                cs = [x for x in (em.excursion(k, c0, h) for c0 in em.controls(t0, all_hours)) if x is not None]
                if e is None or len(cs) < 2:
                    continue
                xs[c] = e
                ratios.append(e / statistics.median(cs))
            r[f'btc_{h}h'] = xs.get('BTC')
            r[f'x_{h}h'] = statistics.median(ratios) if ratios else None
            r[f'worst_{h}h'] = max(xs.values()) if xs else None
        rows.append(r)
    t = pd.DataFrame(rows)
    pd.set_option('display.width', 200)
    print(t.round(2).to_string(index=False))
    for lab, sub in (('expected (>= 90%)', t[t.expected >= .9]), ('some doubt (< 90%)', t[t.expected < .9])):
        if len(sub):
            print(f'\n{lab}: n={len(sub)}  BTC 1h {sub.btc_1h.median():.2f}% | coins vs usual 1h x{sub.x_1h.median():.2f} '
                  f'4h x{sub.x_4h.median():.2f} 24h x{sub.x_24h.median():.2f} | worst coin 24h median {sub.worst_24h.median():.1f}% '
                  f'max {sub.worst_24h.max():.1f}%')
    print(f'\nSpearman(surprise, coins x usual): 1h {(1 - t.expected).rank().corr(t.x_1h.rank()):+.2f}, '
          f'24h {(1 - t.expected).rank().corr(t.x_24h.rank()):+.2f}')


if __name__ == '__main__':
    main()
