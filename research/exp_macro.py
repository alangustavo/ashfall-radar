"""Scheduled US macro releases (FOMC decisions 14:00 ET, CPI 08:30 ET) and crypto, hour by hour.

Questions
  1. Drift   : does BTC/ETH move in a consistent direction in the hours BEFORE the release?
  2. Calm    : is the market quieter than usual before it?
  3. Storm   : is the move AFTER the release larger than usual?
  4. Funding : do traders change sides (Binance BTC funding) before it?
Controls: the same weekday and hour in the 4 weeks before each event, skipping weeks with any event
within 2 days. So "usual" means "same time of the week", which removes the daily/weekly rhythm.
Window lengths are chosen on 2017-2021 and checked once on 2022-2026.
Data: Binance spot 1h klines (BTCUSDT, ETHUSDT since Aug 2017), Binance BTCUSDT funding (since Sep 2019);
event dates in research/macro_events.csv (Federal Reserve, ALFRED).
"""
import math
import statistics
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar.config import DATA                     # noqa: E402
from radar.http import get_json                   # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
HERE = Path(__file__).resolve().parent
CACHE = DATA / 'cache'
CACHE.mkdir(parents=True, exist_ok=True)
KINDS = sys.argv[1].split(',') if len(sys.argv) > 1 else ['FOMC', 'CPI', 'Payrolls', 'PCE', 'GDP']


def klines(sym):
    f = CACHE / f'{sym}_1h_all.csv'
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True).close
    out, start = [], int(pd.Timestamp('2017-08-01', tz='UTC').timestamp() * 1000)
    while True:
        k = get_json('https://api.binance.com/api/v3/klines',
                     params=dict(symbol=sym, interval='1h', startTime=start, limit=1000))
        if not k:
            break
        out += k
        start = k[-1][0] + 3600_000
        if len(k) < 1000:
            break
        time.sleep(0.15)
    s = pd.Series({pd.Timestamp(r[0], unit='ms', tz='UTC'): float(r[4]) for r in out}, name='close')
    s.to_frame().to_csv(f)
    return s


def funding():
    f = CACHE / 'BTCUSDT_funding_all.csv'
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True).rate
    out, start = [], int(pd.Timestamp('2019-09-01', tz='UTC').timestamp() * 1000)
    while True:
        k = get_json('https://fapi.binance.com/fapi/v1/fundingRate', params=dict(symbol='BTCUSDT', startTime=start, limit=1000))
        if not k:
            break
        out += k
        start = k[-1]['fundingTime'] + 1
        if len(k) < 1000:
            break
        time.sleep(0.2)
    s = pd.Series({pd.Timestamp(r['fundingTime'], unit='ms', tz='UTC').floor('h'): float(r['fundingRate']) * 100 for r in out}, name='rate')
    s = s[~s.index.duplicated()]
    s.to_frame().to_csv(f)
    return s


def events():
    e = pd.read_csv(HERE / 'macro_events.csv', comment='#', parse_dates=['time_utc'])
    e = e[e.kind == 'scheduled'].copy()
    e['hour'] = e.time_utc.dt.floor('h')          # the 1h candle that contains the release
    return e


def window_ret(lc, t0, a, b):
    """log return (%) from the close of candle t0+a-1h to the close of t0+b-1h, i.e. over candles [t0+a, t0+b)."""
    p0, p1 = lc.get(t0 + pd.Timedelta(hours=a - 1)), lc.get(t0 + pd.Timedelta(hours=b - 1))
    return None if p0 is None or p1 is None else (p1 - p0) * 100


def rv(r1, t0, a, b):
    """realised volatility (%) over candles [t0+a, t0+b): sqrt of the sum of squared hourly log returns."""
    x = r1.loc[t0 + pd.Timedelta(hours=a): t0 + pd.Timedelta(hours=b - 1)]
    return math.sqrt((x ** 2).sum()) if len(x) == b - a else None


def controls(t0, all_hours, n=4):
    out = []
    for w in range(1, 9):
        c = t0 - pd.Timedelta(weeks=w)
        if all(abs((c - h).total_seconds()) > 2 * 86400 for h in all_hours):
            out.append(c)
        if len(out) == n:
            break
    return out


def study(lc, r1, ev, name, all_hours, pre_h, post_h):
    rows = []
    for t0 in ev.hour:
        cs = controls(t0, all_hours)
        pre, post = window_ret(lc, t0, -pre_h, 0), window_ret(lc, t0, 0, post_h)
        pre_rv, post_rv = rv(r1, t0, -pre_h, 0), rv(r1, t0, 0, post_h)
        c_pre = [x for x in (window_ret(lc, c, -pre_h, 0) for c in cs) if x is not None]
        c_pre_rv = [x for x in (rv(r1, c, -pre_h, 0) for c in cs) if x]
        c_post_rv = [x for x in (rv(r1, c, 0, post_h) for c in cs) if x]
        if None in (pre, post, pre_rv, post_rv) or len(c_pre_rv) < 2 or len(c_post_rv) < 2:
            continue
        rows.append(dict(t=t0, pre=pre, pre_ctrl=statistics.mean(c_pre),
                         calm=pre_rv / statistics.median(c_pre_rv), storm=post_rv / statistics.median(c_post_rv)))
    return pd.DataFrame(rows)


def tstat(x):
    x = list(x)
    return statistics.mean(x) / (statistics.stdev(x) / math.sqrt(len(x))) if len(x) > 2 and statistics.stdev(x) else 0


def report(d, label):
    if not len(d):
        return
    diff = d.pre - d.pre_ctrl
    print(f'  {label:10} n={len(d):3} | before: {d.pre.mean():+.2f}% (usual {d.pre_ctrl.mean():+.2f}%), diff t {tstat(diff):+.2f}, '
          f'up {(d.pre > 0).mean():.0%} | calm before x{d.calm.median():.2f} | after x{d.storm.median():.2f} '
          f'(larger than usual {(d.storm > 1).mean():.0%})')


def main():
    ev = events()
    all_hours = list(ev.hour)
    fund = funding()
    for sym in ('BTCUSDT', 'ETHUSDT'):
        c = klines(sym)
        lc = (c.apply(math.log) * 100 / 100)       # log price; differences * 100 = % log return
        lc = lc.to_dict()
        r1 = c.apply(math.log).diff() * 100
        for kind in KINDS:
            e = ev[ev.event == kind]
            print(f'\n=== {sym} around {kind} ({len(e)} scheduled releases) ===')
            best = None
            for pre_h in (6, 12, 24, 48):
                d = study(lc, r1, e[e.hour < '2022-01-01'], kind, all_hours, pre_h, 4)
                t = tstat(d.pre - d.pre_ctrl)
                print(f'  CHOOSE pre-window {pre_h:2}h on 2017-2021:', end='')
                report(d, '')
                if best is None or abs(t) > abs(best[1]):
                    best = (pre_h, t)
            pre_h = best[0]
            for post_h in (1, 4, 24):
                print(f'  -- pre {pre_h}h, after {post_h}h --')
                for lab, sub in (('2017-2021', e[e.hour < '2022-01-01']), ('2022-2026', e[e.hour >= '2022-01-01'])):
                    report(study(lc, r1, sub, kind, all_hours, pre_h, post_h), lab)
    # 4) funding: average BTC funding in the 24h before vs days -7..-2
    print('\n=== BTC funding before releases (Binance, % per 8h; 0.01 = neutral) ===')
    for kind in KINDS:
        ch = []
        for t0 in ev[ev.event == kind].hour:
            near = fund.loc[t0 - pd.Timedelta(hours=24): t0 - pd.Timedelta(hours=1)]
            far = fund.loc[t0 - pd.Timedelta(days=7): t0 - pd.Timedelta(days=2)]
            if len(near) and len(far):
                ch.append((t0, near.mean() - far.mean()))
        for lab, sub in (('2019-2021', [x for t, x in ch if t < pd.Timestamp('2022-01-01', tz='UTC')]),
                         ('2022-2026', [x for t, x in ch if t >= pd.Timestamp('2022-01-01', tz='UTC')])):
            if len(sub) > 2:
                print(f'  {kind:4} {lab}: n={len(sub)} change {statistics.mean(sub):+.4f} (t {tstat(sub):+.2f}), fell before {sum(x < 0 for x in sub) / len(sub):.0%}')


if __name__ == '__main__':
    main()
