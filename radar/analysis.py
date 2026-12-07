"""Turn the hourly snapshots into what a trader needs: how big is the funding gap, how long has it lasted,
what does it cost to enter and exit on the real Phoenix book, and how many days until it pays that back."""
import pandas as pd

from .config import DATA

MIN_GAP_APR = 15.0            # |gap| that counts as "open" for persistence
OPP_MIN_HOURS = 6             # an opportunity has lasted at least this many hours ...
OPP_MAX_PAYBACK_DAYS = 5      # ... and repays the $1k round-trip cost within this many days at its 24h average
OPP_MIN_OI_USD = 5_000


def load(data_dir=None):
    d = data_dir or DATA
    m = pd.read_csv(d / 'markets.csv', parse_dates=['hour']) if (d / 'markets.csv').exists() else pd.DataFrame()
    g = pd.read_csv(d / 'global.csv', parse_dates=['hour']) if (d / 'global.csv').exists() else pd.DataFrame()
    if len(m):
        m = m.drop_duplicates(['hour', 'symbol'], keep='last').sort_values(['symbol', 'hour'])
    if len(g):
        g = g.drop_duplicates('hour', keep='last').sort_values('hour')
    return m, g


def _persistence(gaps):
    """Consecutive most-recent hours with the same sign as the latest gap and |gap| >= MIN_GAP_APR."""
    gaps = list(gaps.dropna())
    if not gaps or abs(gaps[-1]) < MIN_GAP_APR:
        return 0
    sign, n = gaps[-1] > 0, 0
    for x in reversed(gaps):
        if abs(x) >= MIN_GAP_APR and (x > 0) == sign:
            n += 1
        else:
            break
    return n


def summary(m):
    """One row per Phoenix market (latest hour), sorted by attractiveness."""
    if not len(m):
        return pd.DataFrame()
    last_hour = m.hour.max()
    out = []
    for sym, h in m.groupby('symbol'):
        last = h.iloc[-1]
        if last.hour != last_hour:
            continue                                   # delisted / not in the latest snapshot
        recent = h[h.hour > last_hour - pd.Timedelta(hours=24)]
        avg24 = recent.funding_spread_apr.mean()
        cost1k = last.get('cost_1k_pct')
        payback = (cost1k / (abs(avg24) / 365)) if (pd.notna(cost1k) and pd.notna(avg24) and abs(avg24) > 0) else None
        persist = _persistence(h.funding_spread_apr)
        side = None
        if pd.notna(last.funding_spread_apr):
            side = 'Long Phoenix · short hedge' if last.funding_spread_apr < 0 else 'Short Phoenix · long hedge'
        opp = bool(persist >= OPP_MIN_HOURS and payback is not None and payback <= OPP_MAX_PAYBACK_DAYS
                   and (last.phoenix_oi_usd or 0) >= OPP_MIN_OI_USD)
        out.append(dict(symbol=sym, asset_class=last.asset_class, side=side,
                        gap_now=last.funding_spread_apr, gap_avg24=avg24, hours_open=persist,
                        hours_seen=int(h.hour.nunique()),
                        phoenix_apr=last.phoenix_funding_apr, binance_apr=last.binance_funding_apr,
                        hyperliquid_apr=last.hyperliquid_funding_apr,
                        cost_1k=cost1k, cost_5k=last.get('cost_5k_pct'), payback_days=payback,
                        oi_usd=last.phoenix_oi_usd, vol24_usd=last.phoenix_vol24_usd, basis_pct=last.phoenix_basis_pct,
                        vol_ratio=last.get('vol_ratio'), turbulence=bool(last.get('turbulence') is True or last.get('turbulence') == 'True'),
                        opportunity=opp))
    s = pd.DataFrame(out)
    s['rank'] = s.opportunity.astype(int) * 1e6 + s.gap_avg24.abs().fillna(0)
    return s.sort_values('rank', ascending=False).drop(columns='rank')


def gap_history(m, symbols):
    return {s: [[t.strftime('%Y-%m-%d %H:%M'), round(float(v), 2)]
                for t, v in m[m.symbol == s][['hour', 'funding_spread_apr']].dropna().itertuples(index=False)]
            for s in symbols}
