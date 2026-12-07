"""Does a rising BTC dominance anticipate weak altcoins?

Data (Coingecko): daily total crypto market cap since 2013 (/global/market_cap_chart) and BTC market cap
(/coins/bitcoin/market_chart). Alt market = total - BTC.

Signal (known at day t): dominance trend over the last L days, two flavours
    'change': dominance(t) - dominance(t-L) > 0        (rising)
    'ma'    : dominance(t) > mean(dominance[t-L+1..t])  (above its own average)
Outcomes over the NEXT H days:
    rel : alt market return minus BTC return (log, %)  -> do alts lose ground to BTC?
    alt : alt market return (log, %)                   -> do alts fall?
Non-overlapping samples: one observation every H days (otherwise 30-day windows repeat each day 30 times).
Choose (flavour, L) on 2013-2021, then look ONCE at 2022-2026 with the chosen rule.
"""
import json
import math
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar import coingecko                       # noqa: E402
from radar.config import DATA                     # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
CACHE = DATA / 'cache'
CACHE.mkdir(parents=True, exist_ok=True)


def series():
    f = CACHE / 'mcap_daily.csv'
    if f.exists():
        return pd.read_csv(f, index_col=0, parse_dates=True)
    tot = coingecko._get('/global/market_cap_chart', days='max')['market_cap_chart']['market_cap']
    btc = coingecko._get('/coins/bitcoin/market_chart', vs_currency='usd', days='max', interval='daily')['market_caps']
    t = pd.Series({pd.Timestamp(ms, unit='ms').normalize(): v for ms, v in tot})
    b = pd.Series({pd.Timestamp(ms, unit='ms').normalize(): v for ms, v in btc})
    d = pd.DataFrame({'total': t, 'btc': b}).dropna()
    d = d[~d.index.duplicated(keep='last')].sort_index()
    d.to_csv(f)
    return d


def clean(d):
    d = d.copy()
    d['alt'] = d.total - d.btc
    d['dom'] = d.btc / d.total * 100
    # data glitches: one-day dominance jumps that revert the next day
    jump = d.dom.diff().abs()
    back = d.dom.diff(-1).abs()
    bad = (jump > 4) & (back > 4)
    d = d[~bad & (d.alt > 0)]
    return d, int(bad.sum())


def frame(d, flavour, L, H):
    x = pd.DataFrame(index=d.index)
    sig = (d.dom - d.dom.shift(L)) if flavour == 'change' else (d.dom - d.dom.rolling(L).mean())
    x['on'] = sig > 0
    x['valid'] = sig.notna()
    fa = (d.alt.shift(-H) / d.alt).apply(math.log) * 100
    fb = (d.btc.shift(-H) / d.btc).apply(math.log) * 100
    x['alt'] = fa
    x['rel'] = fa - fb
    x = x[x.valid & x.alt.notna()]
    return x.iloc[::H]                              # non-overlapping


def stats(x, col):
    on, off = x[x.on][col], x[~x.on][col]
    if len(on) < 5 or len(off) < 5:
        return None
    diff = on.mean() - off.mean()
    se = math.sqrt(on.var() / len(on) + off.var() / len(off))
    return dict(n_on=len(on), n_off=len(off), on=on.mean(), off=off.mean(), diff=diff, t=diff / se if se else 0,
                hit_on=(on < 0).mean(), hit_off=(off < 0).mean())


def main():
    d, nbad = clean(series())
    print(f'{d.index[0].date()} .. {d.index[-1].date()}  days={len(d)}  glitch days removed={nbad}')
    train = d[d.index < '2022-01-01']
    test = d[d.index >= '2021-09-01']                # 120-day warm-up for the longest lookback, outcomes from 2022
    out = {}
    for H in (7, 30):
        print(f'\n=== horizon {H} days: CHOOSE on 2013-2021 (outcome rel = alts minus BTC, %) ===')
        print('flavour  L   | n_on n_off | alts-BTC when rising | when not | diff | t')
        best = None
        for flavour in ('change', 'ma'):
            for L in (7, 14, 30, 60, 90):
                s = stats(frame(train, flavour, L, H), 'rel')
                if not s:
                    continue
                print(f'{flavour:7} {L:3}  | {s["n_on"]:4} {s["n_off"]:5} | {s["on"]:+8.2f} | {s["off"]:+8.2f} | {s["diff"]:+6.2f} | {s["t"]:+5.2f}')
                if best is None or s['t'] < best[2]['t']:
                    best = (flavour, L, s)
        flavour, L, s = best
        x = frame(test, flavour, L, H)
        x = x[x.index >= '2022-01-01']
        v_rel, v_alt = stats(x, 'rel'), stats(x, 'alt')
        print(f'CHOSEN: {flavour} L={L} (train diff {s["diff"]:+.2f}%, t {s["t"]:+.2f})')
        print(f'VALIDATE 2022-2026 alts-BTC: rising {v_rel["on"]:+.2f}% (n={v_rel["n_on"]}) vs not {v_rel["off"]:+.2f}% '
              f'(n={v_rel["n_off"]}), diff {v_rel["diff"]:+.2f}, t {v_rel["t"]:+.2f}')
        print(f'VALIDATE 2022-2026 alts alone: rising {v_alt["on"]:+.2f}% vs not {v_alt["off"]:+.2f}%, diff {v_alt["diff"]:+.2f}, '
              f't {v_alt["t"]:+.2f}; alts fell {v_alt["hit_on"]:.0%} vs {v_alt["hit_off"]:.0%} of windows')
        out[H] = dict(flavour=flavour, L=L, train=s, validate_rel=v_rel, validate_alt=v_alt)
    (CACHE / 'exp_dominance.json').write_text(json.dumps(out, indent=1, default=float))


if __name__ == '__main__':
    main()
