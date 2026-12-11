"""
Static, self-contained dashboard (no external scripts, fonts or calls): out/index.html

    python -m radar.report [out_dir]
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import analysis, dex, dexscan, macro, odds, paper, turbulence
from .config import DATA, MAX_OI_SHARE, SIZE_LADDER


def _dominance_daily(data_dir):
    """Daily BTC dominance since 2013 (Coingecko), refreshed at most once a day."""
    f = data_dir / 'dominance_daily.csv'
    fresh = f.exists() and (datetime.now().timestamp() - f.stat().st_mtime) < 20 * 3600
    if not fresh:
        try:
            from . import coingecko
            coingecko.dominance_history().to_csv(f, index_label='date')
        except Exception:                               # noqa: BLE001 -- keep the old file if any
            pass
    if not f.exists():
        return []
    d = pd.read_csv(f)
    return [[r.date[:10], round(float(r.btc_dominance), 2)] for r in d.itertuples()]


def _clean(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (bool,)):
        return v
    if isinstance(v, float):
        return round(v, 3)
    return v


def _dex_pairs(data_dir, top=15):
    """Latest hour's onchain pairs, each with how many hours in a row the same long/short pair has been open
    and its average carry over those hours."""
    f = data_dir / 'dex_pairs.csv'
    if not f.exists():
        return []
    d = pd.read_csv(f, parse_dates=['hour'])
    if not len(d):
        return []
    hours = sorted(d.hour.unique())
    last = d[d.hour == hours[-1]].sort_values('carry_apr', ascending=False).head(top)
    keyed = {h: set(zip(g.coin_id, g.long_venue, g.short_venue)) for h, g in d.groupby('hour')}
    now = data_dir / 'dex_pairs_now.json'
    legs = {(p['coin_id'], p['long_venue'], p['short_venue']): p for p in json.loads(now.read_text(encoding='utf-8'))} if now.exists() else {}
    out = []
    for r in last.to_dict('records'):
        k, n = (r['coin_id'], r['long_venue'], r['short_venue']), 0
        for h in reversed(hours):
            if k not in keyed.get(h, ()):
                break
            n += 1
        hist = d[(d.coin_id == k[0]) & (d.long_venue == k[1]) & (d.short_venue == k[2])].tail(n)
        r.update(hours_open=n, carry_avg=float(hist.carry_apr.mean()))
        leg = legs.get(k) or {}
        r.update(long_symbol=leg.get('long_symbol'), short_symbol=leg.get('short_symbol'))
        r['payback_days'] = r['cost_pct'] / (r['carry_avg'] / 365) if r['carry_avg'] > 0 else None
        # DEX legs: cost is spread + fees (no book walked), so only the open-interest rule limits the size
        r['capacity_usd'] = round(MAX_OI_SHARE * min(r['long_oi_usd'], r['short_oi_usd']), -1)
        out.append({k2: _clean(v) for k2, v in r.items() if k2 != 'hour'})
    return out


def build(data_dir=None, out_dir='site'):
    data_dir = Path(data_dir or DATA)
    m, g = analysis.load(data_dir)
    s = analysis.summary(m)
    rows = [{k: _clean(v) for k, v in r.items()} for r in s.to_dict('records')] if len(s) else []
    top = [r['symbol'] for r in rows if r['gap_avg24'] is not None][:6]
    lf = data_dir / 'cost_ladder.json'
    ladder = json.loads(lf.read_text(encoding='utf-8')) if lf.exists() else {}
    for r in rows:
        r['capacity_usd'], r['capacity_by'] = analysis.capacity(r, ladder)
    payload = dict(
        generated=datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC'),
        first_hour=str(m.hour.min())[:16] if len(m) else None, last_hour=str(m.hour.max())[:16] if len(m) else None,
        hours=int(m.hour.nunique()) if len(m) else 0,
        markets=rows, history=analysis.gap_history(m, top) if len(m) else {},
        dominance=_dominance_daily(data_dir),
        global_now={k: _clean(v) for k, v in g.iloc[-1].to_dict().items()} if len(g) else {},
        turb=turbulence.VALIDATED,
        rules=dict(min_gap=analysis.MIN_GAP_APR, min_hours=analysis.OPP_MIN_HOURS,
                   max_payback=analysis.OPP_MAX_PAYBACK_DAYS, min_oi=analysis.OPP_MIN_OI_USD),
    )
    payload['global_now'].pop('hour', None)
    payload['macro'] = dict(next=macro.schedule(data_dir), stats=macro.EVENT_STATS, margin=macro.MARGIN,
                            odds=odds.expectations(data_dir), surprise=odds.VALIDATED)
    sf = data_dir / 'stake_short.json'
    payload['stake'] = json.loads(sf.read_text(encoding='utf-8')) if sf.exists() else []
    cf = data_dir / 'cg_stats.json'
    payload['cg'] = json.loads(cf.read_text(encoding='utf-8')) if cf.exists() else {}
    payload['cg']['dominance_days'] = len(payload['dominance'])
    payload['capacity'] = dict(oi_share=MAX_OI_SHARE, payback_days=analysis.OPP_MAX_PAYBACK_DAYS,
                               ladder_max=max(SIZE_LADDER))
    payload['dex'] = dict(pairs=_dex_pairs(data_dir), venues=[dict(name=n, chain=c) for n, c in dex.DEXES.values()] +
                          [dict(name='Phoenix', chain='Solana')], min_oi=dexscan.MIN_OI_USD, taker=dexscan.TAKER_PCT)
    book = paper.load(data_dir)
    payload['paper'] = dict(
        started=(book['started'] or '')[:16].replace('T', ' '), notional=paper.NOTIONAL,
        exit_apr=paper.EXIT_CARRY_APR, exit_h=paper.EXIT_HOURS, slow_h=paper.SLOW_EXIT_HOURS, max_days=paper.MAX_DAYS,
        entry_h=paper.ENTRY_MIN_HOURS, rules_since=(book.get('rules_since') or '')[:16].replace('T', ' '),
        open=[{k: _clean(v) for k, v in p.items()} for p in book['open'].values()],
        closed=book['closed'][::-1],
        fed=[e for e in book.get('fed', []) if e.get('end')], fed_pending=[e['time_utc'] for e in book.get('fed', []) if not e.get('end')],
        fed_window_h=paper.FED_WINDOW_H,
        equity=[[e[0][:16].replace('T', ' '), round(e[1] + e[2], 2)] for e in book['equity']])
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    html = TEMPLATE.replace('__DATA__', json.dumps(payload, default=str).replace('</', '<\\/'))
    (out / 'index.html').write_text(html, encoding='utf-8')
    for icon in ('favicon.svg', 'apple-touch-icon.png'):                   # tab and home-screen icons
        (out / icon).write_bytes((_HERE / icon).read_bytes())
    return out / 'index.html'


_HERE = Path(__file__).resolve().parent
TEMPLATE = (_HERE / 'dashboard.html').read_text(encoding='utf-8').replace(
    '__STORY__', (_HERE / 'story.svg').read_text(encoding='utf-8'))

if __name__ == '__main__':
    print('wrote', build(out_dir=sys.argv[1] if len(sys.argv) > 1 else 'site'))
