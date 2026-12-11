"""Turn the hourly snapshots into what a trader needs: how big is the funding gap, how long has it lasted,
what does it cost to enter and exit on the real Phoenix book, and how many days until it pays that back."""
import pandas as pd

from .config import DATA, MAX_OI_SHARE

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


def capacity(row, ladder):
    """Largest size per side (USD) a Phoenix pair can take: at most MAX_OI_SHARE of the smaller leg's open
    interest, and no larger than the biggest measured size whose round trip still repays within
    OPP_MAX_PAYBACK_DAYS at the 24h average carry. Returns (usd, what limits it)."""
    carry = row.get('carry_avg24')
    costs = ladder.get(row['symbol'])
    if not costs or not carry or carry <= 0:
        return None, None
    hs = row.get('hedge_spread_pct') or 0.0
    ok = [int(s) for s, c in costs.items() if c is not None and (c + hs) / (carry / 365) <= OPP_MAX_PAYBACK_DAYS]
    by_cost = max(ok) if ok else 0
    ois = [x for x in (row.get('oi_usd'), row.get('hedge_oi_usd')) if x]
    by_oi = MAX_OI_SHARE * min(ois) if ois else None
    if by_oi is not None and by_oi < by_cost:
        return round(by_oi, -1), 'oi'
    return by_cost, 'cost' if by_cost < max(int(s) for s in costs) else 'ladder'


def oi_capacity(row):
    """Largest size per side the open interest allows (MAX_OI_SHARE of the smaller leg), None when unknown.
    The exit rule of the paper book uses only this: the cost ladder decides whether to ENTER (the entry cost
    is paid once); once in, what matters is whether the position still fits the market."""
    ois = [x for x in (row.get('oi_usd'), row.get('hedge_oi_usd')) if x and x == x]
    return MAX_OI_SHARE * min(ois) if ois else None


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
        # what the pair earns a year at the best hedge venue (Coingecko), else vs the reference median
        carry = recent.carry_apr if 'carry_apr' in recent else pd.Series(dtype=float)
        carry24 = carry.mean() if carry.notna().any() else (abs(avg24) if pd.notna(avg24) else None)
        hspread = last.get('hedge_spread_pct')
        hspread = hspread if pd.notna(hspread) else 0.0
        c1, c5 = last.get('cost_1k_pct'), last.get('cost_5k_pct')
        cost1k = c1 + hspread if pd.notna(c1) else None
        cost5k = c5 + hspread if pd.notna(c5) else None
        payback = (cost1k / (carry24 / 365)) if (cost1k is not None and carry24 and carry24 > 0) else None
        # same with the other leg on a DEX (no account): average onchain carry over 24h, cost with that venue's spread
        dcarry = recent.dex_carry_apr if 'dex_carry_apr' in recent else pd.Series(dtype=float)
        dcarry24 = dcarry.mean() if dcarry.notna().any() else None
        dspread = last.get('dex_spread_pct')
        dcost1k = c1 + (dspread if pd.notna(dspread) else 0.0) if pd.notna(c1) else None
        dpayback = (dcost1k / (dcarry24 / 365)) if (dcost1k is not None and dcarry24 and dcarry24 > 0) else None
        persist = _persistence(h.funding_spread_apr)
        side = None
        if pd.notna(last.funding_spread_apr):
            side = 'Long Phoenix' if last.funding_spread_apr < 0 else 'Short Phoenix'
        opp = bool(persist >= OPP_MIN_HOURS and payback is not None and payback <= OPP_MAX_PAYBACK_DAYS
                   and (last.phoenix_oi_usd or 0) >= OPP_MIN_OI_USD)
        out.append(dict(symbol=sym, asset_class=last.asset_class, side=side,
                        gap_now=last.funding_spread_apr, gap_avg24=avg24, hours_open=persist,
                        hours_seen=int(h.hour.nunique()),
                        phoenix_apr=last.phoenix_funding_apr, binance_apr=last.binance_funding_apr,
                        hyperliquid_apr=last.hyperliquid_funding_apr,
                        cost_1k=cost1k, cost_5k=cost5k, payback_days=payback, carry_avg24=carry24,
                        hedge_venue=last.get('hedge_venue'), hedge_symbol=last.get('hedge_symbol'),
                        dex_symbol=last.get('dex_symbol'), hedge_apr=last.get('hedge_apr'),
                        hedge_interval_h=last.get('hedge_interval_h'), hedge_oi_usd=last.get('hedge_oi_usd'),
                        hedge_vol24_usd=last.get('hedge_vol24_usd'), hedge_spread_pct=last.get('hedge_spread_pct'),
                        hedge_venues_n=last.get('hedge_venues_n'),
                        dex_venue=last.get('dex_venue'), dex_apr=last.get('dex_apr'), dex_carry_avg24=dcarry24,
                        dex_cost_1k=dcost1k, dex_payback_days=dpayback, dex_oi_usd=last.get('dex_oi_usd'),
                        spot_up_usd=last.get('spot_depth_up_usd'), spot_down_usd=last.get('spot_depth_down_usd'),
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
