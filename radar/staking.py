"""Stake + short: hold a liquid staking token (earns staking) and short the same amount of the base coin on a
perp (earns or pays funding). Price moves cancel; you keep staking + funding.

Staking yield from Coingecko alone: a liquid staking token is worth more and more of its base coin, so the
slope of log(LST price / base price) over 60 days IS the staking yield. Checked on 8 Dec 2026 against the
protocols' own figures: JitoSOL 4.89% (Jito API 5.00%), mSOL 5.42% (Marinade API 5.21%).
"""
import json
import math
import time

from . import coingecko
from .config import HOURS_PER_YEAR

# liquid staking token (Coingecko id) -> (label, base coin id, Phoenix symbol of the base)
LSTS = {
    'jito-staked-sol': ('JitoSOL', 'solana', 'SOL'),
    'msol': ('mSOL', 'solana', 'SOL'),
    'jupiter-staked-sol': ('JupSOL', 'solana', 'SOL'),
    'binance-staked-sol': ('BNSOL', 'solana', 'SOL'),
    'wrapped-steth': ('wstETH', 'ethereum', 'ETH'),
}
WINDOW_DAYS = 60
SWAP_COST_PCT = 0.10          # base -> LST and back on a DEX aggregator, round trip (estimate, deep pools)
MARGIN_SHARE = 0.40           # collateral kept on the short venue per $1 shorted (room for a ~+60% move)
TAKER = 0.05                  # % per side on the short venue
TRANSFER_FEE_USD = 1.0        # typical stablecoin withdrawal fee to move collateral to a centralised venue


def _ratio_apy(lst, base):
    a = coingecko._get(f'/coins/{lst}/market_chart', vs_currency='usd', days=WINDOW_DAYS, interval='daily')['prices']
    b = coingecko._get(f'/coins/{base}/market_chart', vs_currency='usd', days=WINDOW_DAYS, interval='daily')['prices']
    pa = {int(t // 86_400_000): v for t, v in a}
    pb = {int(t // 86_400_000): v for t, v in b}
    pts = sorted((d, math.log(pa[d] / pb[d])) for d in pa if d in pb and pb[d] > 0 and pa[d] > 0)
    n = len(pts)
    if n < 20:
        return None
    mx = sum(d for d, _ in pts) / n
    my = sum(y for _, y in pts) / n
    k = sum((d - mx) * (y - my) for d, y in pts) / sum((d - mx) ** 2 for d, _ in pts)
    return (math.exp(k * 365) - 1) * 100


def staking_apys(data_dir):
    """LST -> staking APY %, refreshed at most once a day (it moves slowly)."""
    f = data_dir / 'staking_apy.json'
    if f.exists() and time.time() - f.stat().st_mtime < 20 * 3600:
        return json.loads(f.read_text(encoding='utf-8'))
    out = {}
    for lst, (_, base, _) in LSTS.items():
        try:
            v = _ratio_apy(lst, base)
            if v is not None and 0 < v < 20:
                out[lst] = round(v, 2)
        except Exception:                            # noqa: BLE001 -- one token failing does not stop the rest
            pass
    if out:
        f.write_text(json.dumps(out), encoding='utf-8')
    elif f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    return out


def lst_pools(data_dir):
    """Where to swap into each Solana liquid staking token: its deepest Solana DEX pools (Coingecko onchain /
    GeckoTerminal). The token's Solana mint comes from Coingecko's coin data. Refreshed at most once a day."""
    f = data_dir / 'lst_pools.json'
    if f.exists() and time.time() - f.stat().st_mtime < 20 * 3600:
        return json.loads(f.read_text(encoding='utf-8'))
    out = {}
    for lst in LSTS:
        try:
            c = coingecko._get(f'/coins/{lst}', localization='false', tickers='false', market_data='false',
                               community_data='false', developer_data='false')
            mint = (c.get('platforms') or {}).get('solana')
            if not mint:
                continue
            p = coingecko._get(f'/onchain/networks/solana/tokens/{mint}/pools', include='dex', page=1)['data']
            pools = [dict(name=x['attributes']['name'], dex=x['relationships']['dex']['data']['id'],
                          liq_usd=float(x['attributes'].get('reserve_in_usd') or 0),
                          vol24_usd=float((x['attributes'].get('volume_usd') or {}).get('h24') or 0)) for x in p]
            pools.sort(key=lambda q: -q['liq_usd'])
            out[lst] = dict(mint=mint, top=pools[:3], n=len(pools), liq_usd=sum(q['liq_usd'] for q in pools))
        except Exception:                            # noqa: BLE001
            pass
    if out:
        f.write_text(json.dumps(out), encoding='utf-8')
    elif f.exists():
        return json.loads(f.read_text(encoding='utf-8'))
    return out


def stake_short(data_dir, rows, quotes):
    """One row per LST: best venue to short the base (highest funding: shorts receive it), the total carry,
    and what it means for $100 and $1,000."""
    apys = staking_apys(data_dir)
    pools = lst_pools(data_dir)
    by_sym = {r['symbol']: r for r in rows}
    out = []
    for lst, (label, base, psym) in LSTS.items():
        if lst not in apys:
            continue
        venues = [dict(venue=q['venue'], apr=q['apr'], spread_pct=q['spread_pct'], oi_usd=q['oi_usd'])
                  for q in quotes.get(base, []) if q['oi_usd'] >= 1_000_000]
        ph = by_sym.get(psym)
        if ph and ph.get('phoenix_funding_apr') is not None:
            venues.append(dict(venue='Phoenix', apr=ph['phoenix_funding_apr'], spread_pct=0.05, oi_usd=ph.get('phoenix_oi_usd') or 0))
        if not venues:
            continue
        best = max(venues, key=lambda v: v['apr'])
        total = apys[lst] + best['apr']                               # % a year on the staked amount
        cost_pct = SWAP_COST_PCT + best['spread_pct'] + 2 * TAKER    # in and out, both legs
        per_day = lambda usd: usd * total / 100 / 365                 # noqa: E731
        fixed = 0 if best['venue'] == 'Phoenix' else TRANSFER_FEE_USD # Phoenix is on Solana: no withdrawal fee
        out.append(dict(
            lst=lst, label=label, base=psym, staking_apy=apys[lst], short_venue=best['venue'], funding_apr=best['apr'],
            total_apr=total, on_capital_apr=total / (1 + MARGIN_SHARE), cost_pct=cost_pct,
            day_1000=per_day(1000), day_100=per_day(100),
            payback_days_1000=(1000 * cost_pct / 100 + fixed) / per_day(1000) if total > 0 else None,
            payback_days_100=(100 * cost_pct / 100 + fixed) / per_day(100) if total > 0 else None,
            venues=sorted(venues, key=lambda v: -v['apr']), pools=pools.get(lst)))
    return sorted(out, key=lambda r: -r['total_apr'])
