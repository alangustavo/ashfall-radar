"""Settings from environment / .env (never committed). The API key is read here and never printed or logged."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path=ROOT / '.env'):
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()

CG_KEY = os.getenv('COINGECKO_API_KEY', '')
CG_PLAN = os.getenv('COINGECKO_PLAN', 'demo')
CG_BASE, CG_HEADER = (('https://pro-api.coingecko.com/api/v3', 'x-cg-pro-api-key') if CG_PLAN == 'pro'
                      else ('https://api.coingecko.com/api/v3', 'x-cg-demo-api-key'))
FRED_KEY = os.getenv('FRED_API_KEY', '')
DATA = Path(os.getenv('RADAR_DATA_DIR', ROOT / 'data'))
HOURS_PER_YEAR = 24 * 365
# How much a pair can take (per side). A leg larger than this share of its market's open interest starts to
# move the funding it is there to collect; sizes are also capped where the measured cost no longer repays
# within the opportunity rule (analysis.OPP_MAX_PAYBACK_DAYS).
MAX_OI_SHARE = 0.05
SIZE_LADDER = (1000, 2500, 5000, 10000, 25000, 50000, 100000)
