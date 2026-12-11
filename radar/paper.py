"""Paper carry book: a simulated hedged funding trade on every radar opportunity. No orders, no keys, no money.

Entry   when the radar flags an opportunity (gap held 6+ h, repays the $1k round trip within 5 days) AND the
        gap has kept its direction for ENTRY_MIN_HOURS (gaps that flip within a day never repay the costs),
        $1,000 on each leg: Phoenix and the best hedge venue chosen by Coingecko at that hour (kept until exit).
Costs   the measured round trip (Phoenix book walk + taker fees + hedge spread), half on entry, half on exit.
Funding accrues every hour at the CURRENT rates of Phoenix and of the entry hedge venue.
Prices  both legs are marked to market (Phoenix price vs hedge venue price): if they drift apart, it shows.
Size    only where $1,000 a side fits (analysis.capacity: 5% of the smaller leg's open interest, and a cost
        that still repays within 5 days at that size) to enter. Once in, only open interest can push it out:
        when $1,000 is more than 5% of the smaller leg's open interest for EXIT_HOURS hours in a row.
        (Before `rules_since` the cost rule also closed positions; a one-hour dip in carry then sent the capacity
        to $0 and closed pairs after a single hour, paying the whole round trip for nothing.)
Exit    when the pair earns less than EXIT_CARRY_APR, or $1,000 a side no longer fits the open interest, for
        EXIT_HOURS hours in a row IF the trade would close in profit (net of the exit cost), and for
        SLOW_EXIT_HOURS if it would not: a trade still paying off its entry cost gets a day for the gap to come
        back instead of locking in the loss on a 3-hour dip. Also when the data is gone, or after MAX_DAYS.
Fed     around each Fed decision the book stays open, and a shadow policy is scored next to it: close every pair
        in the last snapshot before the statement and reopen FED_WINDOW_H hours later. Holding books the funding
        and price change of that window; the shadow pays a full round trip instead (exit + re-entry) and skips them.
"""
import json
import logging
import math
from datetime import datetime, timezone

from . import analysis
from .config import DATA, HOURS_PER_YEAR

log = logging.getLogger('radar')
NOTIONAL = 1000.0
MAX_OPEN = 8
EXIT_CARRY_APR = 10.0
EXIT_HOURS = 3                 # early exits this fast only when the trade is already in profit
SLOW_EXIT_HOURS = 24           # otherwise the weak carry or the tight open interest must last this long
MAX_DAYS = 21
STATE = 'paper_book.json'
FED_WINDOW_H = 4               # hours after the statement before the shadow policy reopens
COOLDOWN_H = 24                # a closed market cannot reopen for this long (no churning the costs)
ENTRY_MIN_HOURS = 24           # the gap must have kept its direction this long before the book enters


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
    book.setdefault('rules_since', hour)              # first hour under the current entry/exit rules
    by_sym = {r['symbol']: r for r in rows}
    lf = data_dir / 'cost_ladder.json'
    ladder = json.loads(lf.read_text(encoding='utf-8')) if lf.exists() else {}
    fits = {}                                          # entry: capacity per side (USD), None when unknown
    room = {}                                          # exit: what the open interest allows, None when unknown
    if summary is not None and len(summary):
        for o in summary.to_dict('records'):
            fits[o['symbol']] = analysis.capacity(o, ladder)[0] if ladder else None
            room[o['symbol']] = analysis.oi_capacity(o)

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
        cap = room.get(sym)
        p['tight'] = p.get('tight', 0) + 1 if (cap is not None and cap < NOTIONAL) else 0
        # Fast exit only in profit: net of the exit cost, would closing now make money?
        in_profit = p['funding'] + p['price_pnl'] - p['entry_cost'] - p['exit_cost'] > 0
        need = EXIT_HOURS if in_profit else SLOW_EXIT_HOURS
        tag = 'in profit' if in_profit else 'not in profit'
        if p['tight'] >= need:
            _close(book, sym, hour, f'open interest fits only ${cap:,.0f} a side for {need}h ({tag})')
        elif p['weak'] >= need:
            _close(book, sym, hour, f'carry below {EXIT_CARRY_APR:.0f}%/yr for {need}h ({tag})')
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
            if (o.hours_open or 0) < ENTRY_MIN_HOURS:
                continue                               # too young: most gaps flip before they repay the costs
            if fits.get(o.symbol) is None or fits[o.symbol] < NOTIONAL:
                continue                               # $1,000 a side does not fit this market (or unknown)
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

    _fed_watch(book, hour, data_dir)
    realised = sum(c['pnl'] for c in book['closed'])
    unreal = sum(p['funding'] + p['price_pnl'] - p['entry_cost'] - p['exit_cost'] for p in book['open'].values())
    book['equity'].append([hour, round(realised, 2), round(unreal, 2), len(book['open'])])
    _save(data_dir, book)
    return book


def _fed_watch(book, hour, data_dir):
    """Hold vs close-and-reopen around each Fed decision, on the positions open at the last snapshot before it."""
    f = data_dir / 'fomc_calendar.json'
    if not f.exists():
        return
    t = datetime.fromisoformat(hour)
    fed = book.setdefault('fed', [])
    for m in json.loads(f.read_text(encoding='utf-8')):
        d = datetime.fromisoformat(m['time_utc'])
        rec = next((e for e in fed if e['time_utc'] == m['time_utc']), None)
        # the snapshot labelled one hour before the statement's hour is taken at :30, i.e. 30 min before it
        if 0 < (d - t).total_seconds() <= 3 * 3600 and book['open'] and (rec is None or rec['end'] is None):
            if rec:                                  # a later snapshot, still before the statement: use it
                fed.remove(rec)
            fed.append(dict(time_utc=m['time_utc'], start=hour, end=None, positions={
                s: dict(funding=p['funding'], price_pnl=p['price_pnl'], round_trip=NOTIONAL * p['cost_pct'] / 100)
                for s, p in book['open'].items()}))
        elif rec and rec['end'] is None and (t - d).total_seconds() >= FED_WINDOW_H * 3600:
            hold = flat = 0.0
            for s, a in rec['positions'].items():
                p = book['open'].get(s) or next((c for c in book['closed'][::-1] if c['symbol'] == s), None)
                if p is None:
                    continue
                a['hold'] = round((p['funding'] - a['funding']) + (p['price_pnl'] - a['price_pnl']), 2)
                a['close_reopen'] = round(-a['round_trip'], 2)
                hold += a['hold']
                flat += a['close_reopen']
            rec.update(end=hour, hold=round(hold, 2), close_reopen=round(flat, 2))
            log.info(f"paper: Fed {m['time_utc'][:16]} hold {hold:+.2f} vs close-and-reopen {flat:+.2f}")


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
