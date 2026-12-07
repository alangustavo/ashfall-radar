"""Paper carry book: a simulated hedged funding trade on every radar opportunity. No orders, no keys, no money.

Entry   when the radar flags an opportunity (gap held 6+ h, repays the $1k round trip within 5 days),
        $1,000 on each leg: Phoenix and the best hedge venue chosen by Coingecko at that hour (kept until exit).
Costs   the measured round trip (Phoenix book walk + taker fees + hedge spread), half on entry, half on exit.
Funding accrues every hour at the CURRENT rates of Phoenix and of the entry hedge venue.
Prices  both legs are marked to market (Phoenix price vs hedge venue price): if they drift apart, it shows.
Exit    when the pair earns less than EXIT_CARRY_APR for EXIT_HOURS hours in a row, when the hedge venue is
        gone, or after MAX_DAYS.
"""
import json
import logging
import math
from datetime import datetime, timezone

from .config import DATA, HOURS_PER_YEAR

log = logging.getLogger('radar')
NOTIONAL = 1000.0
MAX_OPEN = 8
EXIT_CARRY_APR = 10.0
EXIT_HOURS = 3
MAX_DAYS = 21
STATE = 'paper_book.json'
COOLDOWN_H = 24                # a closed market cannot reopen for this long (no churning the costs)


def _load(data_dir):
    f = data_dir / STATE
    if f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    return dict(started=None, open={}, closed=[], equity=[])


def _save(data_dir, book):
    tmp = data_dir / (STATE + '.tmp')
    tmp.write_text(json.dumps(book, indent=1), encoding='utf-8')
    tmp.replace(data_dir / STATE)


def _quote(quotes, coin_id, venue):
    return next((q for q in quotes.get(coin_id, []) if q['venue'] == venue), None)


def _mark(p, ph_price, h_price):
    """Price P&L of both legs since entry (USD). Long Phoenix = +1, short = -1; the hedge is the opposite."""
    if not (ph_price and h_price and p['ph_entry'] and p['h_entry']):
        return p.get('price_pnl', 0.0)
    d = 1 if p['long_phoenix'] else -1
    return NOTIONAL * d * ((ph_price / p['ph_entry'] - 1) - (h_price / p['h_entry'] - 1))


def step(rows, quotes, summary, data_dir=None):
    """One hour of the book. rows: this snapshot; quotes: hedge.venue_quotes(); summary: analysis.summary()."""
    data_dir = data_dir or DATA
    book = _load(data_dir)
    hour = rows[0]['hour'] if rows else datetime.now(timezone.utc).isoformat()
    if book['equity'] and book['equity'][-1][0] == hour:
        return book                                    # this hour was already booked (re-run)
    book['started'] = book['started'] or hour
    by_sym = {r['symbol']: r for r in rows}

    # 1) accrue and mark open positions, decide exits
    for sym, p in list(book['open'].items()):
        r = by_sym.get(sym)
        q = _quote(quotes, p['coin_id'], p['hedge_venue'])
        if r is None or q is None or r['phoenix_funding_apr'] is None:
            p['missing'] = p.get('missing', 0) + 1
            if p['missing'] >= EXIT_HOURS:
                _close(book, sym, hour, 'data missing')
            continue
        p['missing'] = 0
        carry = (q['apr'] - r['phoenix_funding_apr']) if p['long_phoenix'] else (r['phoenix_funding_apr'] - q['apr'])
        p['funding'] += NOTIONAL * carry / 100 / HOURS_PER_YEAR
        p['hours'] += 1
        p['carry_now'] = carry
        p['price_pnl'] = _mark(p, r['phoenix_price'], q.get('last'))
        p['weak'] = p.get('weak', 0) + 1 if carry < EXIT_CARRY_APR else 0
        p['exit_cost'] = NOTIONAL * (r.get('cost_1k_pct') or p['cost_pct']) / 100 / 2
        if p['weak'] >= EXIT_HOURS:
            _close(book, sym, hour, f'carry below {EXIT_CARRY_APR:.0f}%/yr for {EXIT_HOURS}h')
        elif p['hours'] >= MAX_DAYS * 24:
            _close(book, sym, hour, f'{MAX_DAYS} days')

    # 2) open new positions on fresh opportunities
    if summary is not None and len(summary):
        for o in summary[summary.opportunity].itertuples():
            if o.symbol in book['open'] or len(book['open']) >= MAX_OPEN:
                continue
            last_close = max((c['closed'] for c in book['closed'] if c['symbol'] == o.symbol), default=None)
            if last_close and (datetime.fromisoformat(hour) - datetime.fromisoformat(last_close)).total_seconds() < COOLDOWN_H * 3600:
                continue
            if not _num(o.cost_1k) or not _num(o.carry_avg24):
                continue
            r = by_sym.get(o.symbol)
            q = _quote(quotes, r and r.get('coingecko_id'), o.hedge_venue) if r else None
            if q is None:
                continue
            cost_pct = float(o.cost_1k)
            book['open'][o.symbol] = dict(
                symbol=o.symbol, coin_id=r['coingecko_id'], long_phoenix=o.side == 'Long Phoenix',
                hedge_venue=o.hedge_venue, hedge_symbol=q['symbol'], opened=hour, hours=0,
                ph_entry=r['phoenix_price'], h_entry=q.get('last'), cost_pct=cost_pct,
                entry_cost=NOTIONAL * cost_pct / 100 / 2, exit_cost=NOTIONAL * cost_pct / 100 / 2,
                funding=0.0, price_pnl=0.0, carry_entry=float(o.carry_avg24), carry_now=float(o.carry_avg24))
            log.info(f'paper: open {o.symbol} {o.side} hedge {o.hedge_venue} carry {o.carry_avg24:.1f}%/yr')

    realised = sum(c['pnl'] for c in book['closed'])
    unreal = sum(p['funding'] + p['price_pnl'] - p['entry_cost'] - p['exit_cost'] for p in book['open'].values())
    book['equity'].append([hour, round(realised, 2), round(unreal, 2), len(book['open'])])
    _save(data_dir, book)
    return book


def _num(x):
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def _close(book, sym, hour, reason):
    p = book['open'].pop(sym)
    pnl = p['funding'] + p['price_pnl'] - p['entry_cost'] - p['exit_cost']
    book['closed'].append(dict(symbol=sym, long_phoenix=p['long_phoenix'], hedge_venue=p['hedge_venue'],
                               opened=p['opened'], closed=hour, hours=p['hours'], funding=round(p['funding'], 2),
                               price_pnl=round(p['price_pnl'], 2), costs=round(p['entry_cost'] + p['exit_cost'], 2),
                               pnl=round(pnl, 2), reason=reason))
    log.info(f'paper: close {sym} pnl {pnl:+.2f} ({reason})')


def load(data_dir=None):
    return _load(data_dir or DATA)
