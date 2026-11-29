"""HTTP that behaves like one person in one browser (see docs/fetch-policy.md)."""

import math
import random
import time

import requests

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate",
}


class SourceRefused(Exception):
    """The site answered with anything but a normal page: stop this source for now."""


def reading_pause(lo: float, hi: float, rng=random) -> float:
    """Random 'reading time' in [lo, hi] seconds, log-normal around the geometric middle."""
    median = math.sqrt(lo * hi)
    return min(hi, max(lo, rng.lognormvariate(math.log(median), 0.5)))


class PoliteSession:
    def __init__(self, pause: tuple[float, float], sleep=time.sleep, timeout: float = 20):
        self.session = requests.Session()
        self.session.headers.update(BROWSER_HEADERS)
        self.pause = pause
        self.sleep = sleep
        self.timeout = timeout
        self.requests_made = 0

    def get(self, url: str, referer: str | None = None) -> requests.Response:
        if self.requests_made:  # no pause before the very first page
            self.sleep(reading_pause(*self.pause))
        self.requests_made += 1
        headers = {"Referer": referer} if referer else {}
        try:
            response = self.session.get(url, headers=headers, timeout=self.timeout)
        except requests.RequestException as e:
            raise SourceRefused(f"{type(e).__name__} on {url}") from e
        if response.status_code != 200:
            raise SourceRefused(f"HTTP {response.status_code} on {url}")
        return response
