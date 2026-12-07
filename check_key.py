"""Check the Coingecko API key in .env without ever printing it."""
import os
from pathlib import Path

import requests

for line in (Path(__file__).parent / '.env').read_text(encoding='utf-8').splitlines():
    if '=' in line and not line.lstrip().startswith('#'):
        k, v = line.split('=', 1)
        os.environ.setdefault(k.strip(), v.strip())

key = os.getenv('COINGECKO_API_KEY', '')
plan = os.getenv('COINGECKO_PLAN', 'demo')
if not key:
    raise SystemExit('COINGECKO_API_KEY is empty in .env')
base, header = (('https://pro-api.coingecko.com/api/v3', 'x-cg-pro-api-key') if plan == 'pro'
                else ('https://api.coingecko.com/api/v3', 'x-cg-demo-api-key'))
r = requests.get(f'{base}/ping', headers={header: key}, timeout=20)
print(f'plan={plan} key_length={len(key)} status={r.status_code} body={r.text[:120]}')
