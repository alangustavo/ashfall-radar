"""Scheduled turbulence: the next Fed (FOMC) decisions, from the Federal Reserve's own calendar page.

Decision = statement at 14:00 America/New_York on the last day of the meeting. '*' on the calendar marks
meetings with economic projections (dot plot). Refreshed at most once a day; the last good copy is kept.
What to expect comes from research/exp_macro.py (BTC/ETH hourly, 2022-2026).
"""
import json
import logging
import re
import time
from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

import requests

log = logging.getLogger('radar')
URL = 'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm'
ET = ZoneInfo('America/New_York')
MONTHS = {m: i for i, m in enumerate(['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                                      'September', 'October', 'November', 'December'], 1)}
VALIDATED = dict(   # research/exp_macro.py, scheduled FOMC decisions 2022-2026, BTCUSDT hourly
    sample='39 Fed decisions, 2022-2026', btc_4h_x=2.24, btc_4h_larger=0.92, btc_1h_x=2.96,
    eth_4h_x=2.11, eth_4h_larger=0.85, before_x=0.89, drift='no reliable direction before or after')


def parse(html):
    out = []
    heads = [(m.start(), int(m.group(1))) for m in re.finditer(r'(\d{4}) FOMC Meetings', html)]
    for i, (pos, year) in enumerate(heads):
        seg = html[pos: heads[i + 1][0] if i + 1 < len(heads) else len(html)]
        for mon, days in re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<', seg, re.S):
            mon, days = mon.strip(), days.strip()
            last_month = mon.split('/')[-1].strip()
            nums = re.findall(r'\d+', days)
            if last_month not in MONTHS or not nums or 'notation' in days.lower() or 'unscheduled' in days.lower():
                continue
            d = date(year, MONTHS[last_month], int(nums[-1]))
            t = datetime.combine(d, dtime(14, 0), ET).astimezone(timezone.utc)
            out.append(dict(time_utc=t.isoformat(), projections='*' in days))
    return sorted({o['time_utc']: o for o in out}.values(), key=lambda o: o['time_utc'])


def calendar(data_dir):
    f = data_dir / 'fomc_calendar.json'
    if not f.exists() or time.time() - f.stat().st_mtime > 20 * 3600:
        try:
            r = requests.get(URL, timeout=30, headers={'User-Agent': 'ashfall-radar (public dashboard)'})
            r.raise_for_status()
            meetings = parse(r.text)
            if meetings:
                f.write_text(json.dumps(meetings, indent=1), encoding='utf-8')
        except Exception as e:                       # noqa: BLE001 -- keep the last good copy
            log.warning(f'Fed calendar: {type(e).__name__}')
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else []


def upcoming(data_dir, n=3):
    now = datetime.now(timezone.utc).isoformat()
    return [m for m in calendar(data_dir) if m['time_utc'] > now][:n]


# research/exp_macro.py, 2022-2026: realised volatility in the FIRST HOUR after the release vs the same hour of
# the week without releases (median ratio, share of releases above usual). GDP showed no effect and is left out.
EVENT_STATS = {
    'FOMC': dict(label='Fed decision', btc_x=2.96, btc_share=0.74, eth_x=3.23, n=39, note='4h after: BTC 2.2x, above usual in 92%'),
    'CPI': dict(label='US inflation (CPI)', btc_x=2.05, btc_share=0.69, eth_x=2.71, n=58),
    'Payrolls': dict(label='US jobs report', btc_x=1.94, btc_share=0.70, eth_x=1.61, n=56),
    'PCE': dict(label='PCE inflation', btc_x=1.33, btc_share=0.63, eth_x=1.54, n=54),
}


# research/exp_event_margin.py: 39 Fed decisions 2022-2026, 27 alts on Binance perps (724 coin-decisions), candle
# highs and lows. Share of coin-decisions whose largest move either way in the 24h after the statement reached
# the liquidation distance (1/leverage - 0.5% maintenance) with no margin added, vs the same hour in quiet weeks.
MARGIN = dict(decisions=39, coins=27, n=724, alt_24h_median=7.4, alt_24h_p90=16.2,
              alt_24h_max=76.1, round_trip_pct=0.35,
              leverage=[dict(x=2, move=49.5, fed=0.3, usual=0.1), dict(x=3, move=32.8, fed=0.7, usual=0.3),
                        dict(x=5, move=19.5, fed=5.2, usual=2.0), dict(x=10, move=9.5, fed=32.7, usual=16.0)])


def schedule(data_dir, days=45):
    """Next releases that move crypto: Fed decisions (federalreserve.gov) + CPI, jobs, PCE (FRED, cached daily)."""
    now = datetime.now(timezone.utc)
    ev = [dict(time_utc=m['time_utc'], event='FOMC', projections=m['projections']) for m in upcoming(data_dir, 4)]
    f = data_dir / 'fred_upcoming.json'
    if not f.exists() or time.time() - f.stat().st_mtime > 20 * 3600:
        try:
            from . import fred
            f.write_text(json.dumps(fred.upcoming(days + 30)), encoding='utf-8')
        except Exception as e:                       # noqa: BLE001 -- keep the last good copy
            log.warning(f'FRED calendar: {type(e).__name__}')
    if f.exists():
        ev += [e for e in json.loads(f.read_text(encoding='utf-8')) if e['event'] in EVENT_STATS]
    horizon = now.timestamp() + days * 86400
    ev = [e for e in ev if now.isoformat() < e['time_utc'] and datetime.fromisoformat(e['time_utc']).timestamp() < horizon]
    return sorted(ev, key=lambda e: e['time_utc'])
