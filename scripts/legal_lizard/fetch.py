"""Polite HTTP fetching: robots.txt compliance, identifying UA, rate limiting."""
from __future__ import annotations

import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "LegalLizard/1.0 (+https://github.com/ElectronicsTinkerer/legal-lizard; "
    "tracks changes to public legal documents)"
)
DEFAULT_DELAY = 1.0  # seconds between requests
TIMEOUT = 30


class FetchError(Exception):
    """Raised when a document cannot be fetched or is disallowed."""


class PoliteFetcher:
    def __init__(self, delay: float = DEFAULT_DELAY, session: requests.Session | None = None):
        self.delay = delay
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last_request = 0.0

    def _robots_for(self, domain: str):
        if domain not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            rp.set_url(f"https://{domain}/robots.txt")
            try:
                rp.read()
            except Exception:
                rp = None  # unreachable robots.txt -> allow
            self._robots[domain] = rp
        return self._robots[domain]

    def allowed(self, url: str) -> bool:
        rp = self._robots_for(urlparse(url).netloc)
        if rp is None:
            return True
        return rp.can_fetch(USER_AGENT, url)

    def fetch(self, url: str) -> str:
        if not self.allowed(url):
            raise FetchError(f"robots.txt disallows fetching {url}")
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()
        try:
            resp = self.session.get(url, timeout=TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise FetchError(f"failed to fetch {url}: {e}") from e
        return resp.text
