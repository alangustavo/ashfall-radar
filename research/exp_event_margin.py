"""Margin risk around Fed decisions: how far does price run against one leg of a hedged pair?

A hedged pair cancels in price, but its two legs sit on different venues with separate margin. A sharp rise can
liquidate the short before the long's profit can be moved over (a sharp fall does the same to the long). So the
number that matters is the largest excursion either way, from the last close before the release, using candle
highs and lows (wicks liquidate too), over the next 1h / 4h / 24h.

Compared with the same weekday and hour in up to 4 earlier weeks with no release within 2 days (as in
exp_macro.py). Then: at each leverage, how often would one leg have been liquidated, and what does it cost to
close the pair and reopen it after the decision instead of adding margin?

Data: Binance USDT-M perpetual 1h klines (high/low) since 2022 for BTC, ETH, SOL and the Phoenix-listed alts that
trade there; scheduled FOMC decisions from research/macro_events.csv.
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
MAJORS = ['BTC', 'ETH', 'SOL']
ALTS = ['AAVE', 'ADA', 'ARB', 'AVAX', 'BNB', 'CRV', 'DOGE', 'ENA', 'FET', 'FIL', 'JTO', 'JUP', 'LINK', 'LTC',
        'NEAR', 'ONDO', 'HYPE', 'PUMP', 'FARTCOIN', 'TIA', 'SUI', 'WIF', 'XRP', 'OP', 'TAO', 'PENGU', 'TRUMP']
START = pd.Timestamp('2022-01-01', tz='UTC')
WINDOWS = (1, 4, 24)
LEVERAGE = (2, 3, 5, 10)
MAINT = 0.5                                        # % maintenance margin, typical for alts on these venues
ROUND_TRIP = 0.35                                  # % of notional: close both legs and reopen (spreads + 4 taker fees)


def ohlc(coin):
    f = CACHE / f'{coin}USDT_perp_1h_hl.csv'
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True)
    out, start = [], int(START.timestamp() * 1000)
    while True:
        try:
            k = get_json('https://fapi.binance.com/fapi/v1/klines',
                         params=dict(symbol=f'{coin}USDT', interval='1h', startTime=start, limit=1500))
        except Exception:                          # noqa: BLE001 -- not listed
            return None
        if not k:
            break
        out += k
        start = k[-1][0] + 3600_000
        if len(k) < 1500:
            break
        time.sleep(0.12)
    if not out:
        return None
    d = pd.DataFrame([(pd.Timestamp(r[0], unit='ms', tz='UTC'), float(r[2]), float(r[3]), float(r[4])) for r in out],
                     columns=['t', 'high', 'low', 'close']).set_index('t')
    d.to_csv(f)
    return d


def excursion(d, t0, h):
    """Largest move either way (%) over candles [t0, t0+h), from the close of the candle before t0."""
    prev = t0 - pd.Timedelta(hours=1)
    if prev not in d.index:
        return None
    w = d.loc[t0: t0 + pd.Timedelta(hours=h - 1)]
    if len(w) < h:
        return None
    p0 = d.at[prev, 'close']
    return max(w.high.max() / p0 - 1, 1 - w.low.min() / p0) * 100


def controls(t0, all_hours, n=4):
    out = []
    for w in range(1, 9):
        c = t0 - pd.Timedelta(weeks=w)
        if all(abs((c - h).total_seconds()) > 2 * 86400 for h in all_hours):
            out.append(c)
        if len(out) == n:
            break
    return out


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float('nan')


def main():
    ev = pd.read_csv(HERE / 'macro_events.csv', comment='#', parse_dates=['time_utc'])
    all_hours = list(ev[ev.kind == 'scheduled'].time_utc.dt.floor('h'))
    fomc = [t for t in ev[(ev.event == 'FOMC') & (ev.kind == 'scheduled')].time_utc.dt.floor('h') if t >= START]
    print(f'{len(fomc)} scheduled Fed decisions since {START.date()}')
    res = {}                                        # (group, h) -> lists
    for coin in MAJORS + ALTS:
        d = ohlc(coin)
        if d is None:
            print(f'  {coin}: not on Binance perps, skipped')
            continue
        grp = coin if coin in MAJORS else 'alts'
        for t0 in fomc:
            for h in WINDOWS:
                e = excursion(d, t0, h)
                cs = [x for x in (excursion(d, c, h) for c in controls(t0, all_hours)) if x is not None]
                if e is None or len(cs) < 2:
                    continue
                r = res.setdefault((grp, h), dict(ev=[], ctrl=[], ratio=[], n_coin=set()))
                r['ev'].append(e)
                r['ctrl'] += cs
                r['ratio'].append(e / statistics.median(cs))
                r['n_coin'].add(coin)
    print('\nLargest move either way after a Fed decision (% from the last close, wicks included)')
    print(f'{"group":6} {"win":>4} {"n":>5} | {"median":>7} {"p90":>6} {"max":>6} | usual {"median":>6} {"p90":>6} | x usual (median) | larger')
    for (g, h), r in sorted(res.items(), key=lambda kv: (kv[0][0] != 'BTC', kv[0][0] != 'ETH', kv[0][0] != 'SOL', kv[0][1])):
        print(f'{g:6} {h:>3}h {len(r["ev"]):>5} | {statistics.median(r["ev"]):6.2f}% {pct(r["ev"], .9):5.2f}% {max(r["ev"]):5.1f}% |'
              f'       {statistics.median(r["ctrl"]):5.2f}% {pct(r["ctrl"], .9):5.2f}% | x{statistics.median(r["ratio"]):.2f}'
              f'            | {sum(x > 1 for x in r["ratio"]) / len(r["ratio"]):.0%}'
              + (f'  ({len(r["n_coin"])} coins)' if g == 'alts' else ''))
    print(f'\nWould one leg have been liquidated within 24h? (liquidation at 1/leverage - {MAINT}% maintenance, no top-up)')
    for g in ('BTC', 'ETH', 'SOL', 'alts'):
        r = res.get((g, 24))
        if not r:
            continue
        line = f'  {g:5}'
        for L in LEVERAGE:
            dist = 100 / L - MAINT
            a, b = sum(x >= dist for x in r['ev']) / len(r['ev']), sum(x >= dist for x in r['ctrl']) / len(r['ctrl'])
            line += f' | {L:>2}x (move {dist:4.1f}%): Fed {a:5.1%} usual {b:5.1%}'
        print(line)
    print(f'\nClosing both legs before and reopening after costs ~{ROUND_TRIP}% of notional every decision '
          f'(8 a year = {8 * ROUND_TRIP:.1f}%/yr). Adding margin to cut leverage costs nothing but idle cash.')


if __name__ == '__main__':
    main()
