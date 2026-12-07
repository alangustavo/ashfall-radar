"""US macro release calendar from FRED (St. Louis Fed). Needs FRED_API_KEY in .env (free key).
All four releases come out at 08:30 New York time."""
from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

import requests

from .config import FRED_KEY

ET = ZoneInfo('America/New_York')
RELEASES = {10: 'CPI', 50: 'Payrolls', 53: 'GDP', 54: 'PCE'}   # FRED release id -> short name


def _get(path, **params):
    if not FRED_KEY:
        raise RuntimeError('FRED_API_KEY is not set (.env)')
    r = requests.get('https://api.stlouisfed.org/fred/' + path, timeout=30,
                     params=dict(api_key=FRED_KEY, file_type='json', **params))
    if r.status_code != 200:                         # never surface the URL: it carries the key
        raise RuntimeError(f'FRED HTTP {r.status_code}')
    return r.json()


def release_times(rid, start, end, future=False):
    """UTC datetimes of release `rid` between start and end (ISO dates). One per month: when FRED lists
    two dates in a month (annual revisions), the later one is the actual release."""
    d = _get('release/dates', release_id=rid, realtime_start=start, realtime_end=end, sort_order='asc',
             limit=10000, include_release_dates_with_no_data='true' if future else 'false')['release_dates']
    by_month = {}
    for x in d:
        by_month[(x['date'][:7], rid)] = x['date']
    if rid == 53:                                     # GDP: advance, second and third estimates are all releases
        by_month = {x['date']: x['date'] for x in d}
    return [datetime.combine(date.fromisoformat(v), dtime(8, 30), ET).astimezone(timezone.utc) for v in sorted(by_month.values())]


def upcoming(days=45):
    now = datetime.now(timezone.utc)
    end = date.fromordinal(now.date().toordinal() + days).isoformat()
    out = []
    for rid, name in RELEASES.items():
        for t in release_times(rid, now.date().isoformat(), end, future=True):
            if t > now:
                out.append(dict(time_utc=t.isoformat(), event=name))
    return sorted(out, key=lambda o: o['time_utc'])
