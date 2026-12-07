"""Does Coingecko funding (rounded, per unstated interval) + the venue's interval match the venue's own exact rate?
For every coin listed on Phoenix, on every hedge venue: APR from Coingecko vs APR from the venue API."""
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from radar import hedge, venues                       # noqa: E402
from radar.config import HOURS_PER_YEAR               # noqa: E402
from radar.http import get_json                       # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
native = {   # venue -> {native symbol: rate as a fraction per interval}
    'Binance': {d['symbol']: float(d['lastFundingRate']) for d in get_json('https://fapi.binance.com/fapi/v1/premiumIndex')},
    'Bybit': {x['symbol']: float(x['fundingRate'] or 0) for x in get_json('https://api.bybit.com/v5/market/tickers', params={'category': 'linear'})['result']['list']},
    'OKX': {x['instId']: float(x['fundingRate']) for x in get_json('https://www.okx.com/api/v5/public/funding-rate', params={'instId': 'ANY'})['data']},
    'Bitget': {x['symbol']: float(x['fundingRate'] or 0) for x in get_json('https://api.bitget.com/api/v2/mix/market/tickers', params={'productType': 'USDT-FUTURES'})['data']},
    'Gate': {x['name']: float(x['funding_rate']) for x in get_json('https://api.gateio.ws/api/v4/futures/usdt/contracts')},
    'MEXC': {x['symbol']: float(x['fundingRate']) for x in get_json('https://contract.mexc.com/api/v1/contract/funding_rate')['data']},
    'KuCoin': {x['symbol']: float(x.get('fundingFeeRate') or 0) for x in get_json('https://api-futures.kucoin.com/api/v1/contracts/active')['data']},
}
hl = venues.hyperliquid_funding_apr()
coins = {i['coingecko_id'] for i in venues.phoenix_markets().values() if i['coingecko_id']}
quotes = hedge.venue_quotes()
err = {}
for cid in coins:
    for q in quotes.get(cid, []):
        v = q['venue']
        if v == 'Hyperliquid':
            exact = hl.get(q['symbol'].split('-')[0])
        else:
            r = native.get(v, {}).get(hedge._native_symbol({'Bitget': 'bitget_futures'}.get(v, ''), q['symbol']))
            exact = None if r is None else r * 100 / q['interval_h'] * HOURS_PER_YEAR
        if exact is not None:
            err.setdefault(v, []).append((abs(q['apr'] - exact), q['apr_step'], cid, q['apr'], exact))
print(f'{len(coins)} Phoenix coins; quotes for {sum(1 for c in coins if c in quotes)}')
print('venue | pairs | median |err| APR | p90 | rounding step | worst')
for v, e in sorted(err.items()):
    a = sorted(x[0] for x in e)
    w = max(e)
    print(f'{v:11} | {len(e):3} | {statistics.median(a):6.2f} | {a[int(len(a) * .9)]:6.2f} | {statistics.median(x[1] for x in e):5.2f} | '
          f'{w[2]} cg={w[3]:.1f} native={w[4]:.1f}')
