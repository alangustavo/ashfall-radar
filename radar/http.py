"""One retrying HTTP helper shared by every source."""
import time

import requests

_s = requests.Session()


def get_json(url, params=None, headers=None, method='GET', json=None, tries=4, timeout=30):
    for attempt in range(tries):
        try:
            r = _s.request(method, url, params=params, headers=headers, json=json, timeout=timeout)
            if r.status_code == 429 and attempt < tries - 1:          # rate limited: back off
                time.sleep(5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(2 * (attempt + 1))
