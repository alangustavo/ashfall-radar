"""DEX hedge venues: does each venue's own API agree with Coingecko on funding, and how many contracts match?
Coingecko funding is % per the venue's interval, rounded to 3 decimals. If the native rate (fraction per interval)
x 100 rounds to the Coingecko value, symbol mapping and interval are right."""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar import coingecko, dex, venues                # noqa: E402
from radar.config import HOURS_PER_YEAR                 # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
rates = dex.native_rates()
rates['hyperliquid'] = {}
hl = venues.hyperliquid_funding_apr()
print('venue | CG perps | matched native | same as CG (±0.0015 pp) | median |diff| %/yr | interval h | OI $M')
for v, (name, chain) in dex.DEXES.items():
    t = coingecko.perp_tickers(v)
    diffs, same, n, ivs, oi = [], 0, 0, [], 0.0
    for sym, x in t.items():
        if x.get('funding_rate') is None:
            continue
        oi += float(x.get('open_interest_usd') or 0)
        if v == 'hyperliquid':
            a = hl.get(sym.split('-')[0]); ih = 1.0
            if a is None:
                continue
            per = a / HOURS_PER_YEAR / 100 * ih
        else:
            r = rates.get(v, {}).get(dex.native_key(v, sym))
            if r is None:
                continue
            per, ih = r
        n += 1
        ivs.append(ih)
        cg = float(x['funding_rate'])
        same += abs(per * 100 - cg) <= 0.0015
        diffs.append(abs(per * 100 - cg) / ih * HOURS_PER_YEAR)
    print(f'{name:11} | {len(t):4} | {n:4} | {same}/{n} | {statistics.median(diffs) if diffs else float("nan"):6.2f} | '
          f'{statistics.mode(ivs) if ivs else "-"} | {oi / 1e6:8.1f}')
    time.sleep(0.3)
