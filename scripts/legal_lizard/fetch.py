"""Polite HTTP fetching: robots.txt compliance, identifying UA, rate limiting."""
from __future__ import annotations

import re
import time
import urllib.robotparser
from urllib.parse import unquote, urlparse, urlunparse

import requests

# Permissive Accept header used for the single 406 retry: ask for anything
# reasonable instead of whatever the session default happens to send.
BROAD_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

USER_AGENT = (
    "LegalLizard/1.0 (+https://github.com/ElectronicsTinkerer/legal-lizard; "
    "tracks changes to public legal documents)"
)
DEFAULT_DELAY = 1.0  # seconds between requests
TIMEOUT = 30


class FetchError(Exception):
    """Raised when a document cannot be fetched or is disallowed."""


class FetchHTTPError(FetchError):
    """An HTTP response carried an error status (4xx/5xx).

    Carries the status code and the Retry-After hint (seconds, or None) so the
    caller can decide whether to requeue the request.
    """

    def __init__(self, url: str, status_code: int, retry_after: float | None = None):
        self.url = url
        self.status_code = status_code
        self.retry_after = retry_after
        hint = f" (Retry-After: {retry_after:g}s)" if retry_after is not None else ""
        super().__init__(f"HTTP {status_code} for {url}{hint}")


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a Retry-After header value into seconds (delta-seconds form only)."""
    if value is None:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form: not worth parsing; caller uses the default wait


_CHARSET_RE = re.compile(rb'charset\s*=\s*["\']?\s*([a-zA-Z0-9_.:-]+)', re.IGNORECASE)


def _detect_charset(content: bytes, content_type: str | None) -> str | None:
    """Pick the real character encoding for a response body.

    Servers without a charset parameter (or with a wrong one) make ``requests``
    guess, and ``resp.text`` then mojibakes UTF-8 pages into latin-1 (e.g.
    Avigilon serves ``text/html`` with no charset). Prefer, in order:
    the HTTP header charset, a BOM, a ``<meta charset>``/``<meta
    http-equiv="Content-Type">`` declaration in the body, then fall back to
    requests' own guess.
    """
    header = _CHARSET_RE.search((content_type or "").encode("latin-1", "ignore"))
    if header:
        return header.group(1).decode("ascii", "ignore")
    if content.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if content.startswith(b"\xff\xfe") or content.startswith(b"\xfe\xff"):
        return "utf-16"
    meta = _CHARSET_RE.search(content[:4096])
    if meta:
        return meta.group(1).decode("ascii", "ignore")
    return None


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

    @staticmethod
    def _find_robots_entry(rp, useragent: str):
        """Pick the robots.txt entry that applies to ``useragent``.

        Portable reimplementation of RobotFileParser._find_entry (Python 3.14+):
        exact group match on the lowercased UA token, then substring match via
        Entry.applies_to, then the ``*`` group. Avoids the private attribute,
        which does not exist on older interpreters.
        """
        groups = getattr(rp, "groups", None)
        if groups:
            entry = groups.get(useragent.split("/")[0].lower())
            if entry is not None:
                return entry
        for entry in rp.entries:
            if entry.applies_to(useragent):
                return entry
        if groups:
            return groups.get("*")
        return None

    def disallow_reason(self, url: str) -> str | None:
        """Return the robots.txt rule that blocks ``url`` for our User-Agent.

        Returns None when the URL is allowed (or robots.txt is unreadable).
        Entry selection mirrors RobotFileParser.can_fetch: a group whose
        name matches our UA token first, then any entry whose user-agent
        substring-matches, then the ``*`` entry. Within the entry the longest
        matching rule line decides, with a disallow winning ties (RFC 9309).
        """
        rp = self._robots_for(urlparse(url).netloc)
        if rp is None:
            return None
        if rp.disallow_all:
            # robots.txt returned 401/403: every path is disallowed.
            return "robots.txt fetch returned 401/403 (disallow-all)"
        if rp.allow_all or not rp.last_checked:
            return None
        parsed = urlparse(unquote(url))
        norm_url = urlunparse(("", "", *parsed[2:]))
        if norm_url == "/robots.txt":
            return None  # implicitly allowed
        entry = self._find_robots_entry(rp, USER_AGENT)
        if entry is None:
            return None
        best_match = -1
        reason: str | None = None
        agents = "/".join(entry.useragents)
        for line in entry.rulelines:
            m = line.applies_to(norm_url)
            if m and m > best_match:
                best_match = m
                reason = (None if line.allowance
                          else f"Disallow: {line.path} (User-agent: {agents})")
            elif m and m == best_match and not line.allowance:
                reason = f"Disallow: {line.path} (User-agent: {agents})"
        return reason

    def _request(self, url: str, headers: dict | None = None) -> str:
        """Rate-limited GET; raises FetchHTTPError on 4xx/5xx, FetchError otherwise."""
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()
        try:
            resp = self.session.get(url, timeout=TIMEOUT, headers=headers)
        except requests.RequestException as e:
            raise FetchError(f"failed to fetch {url}: {e}") from e
        if resp.status_code >= 400:
            raise FetchHTTPError(url, resp.status_code,
                                 _parse_retry_after(resp.headers.get("Retry-After")))
        charset = _detect_charset(resp.content, resp.headers.get("Content-Type"))
        if charset:
            try:
                return resp.content.decode(charset)
            except (LookupError, UnicodeDecodeError):
                pass  # unknown/invalid charset name or mismatch -> fall back
        return resp.text

    def fetch(self, url: str, ignore_robots: bool = False) -> str:
        if not ignore_robots:
            reason = self.disallow_reason(url)
            if reason is not None:
                raise FetchError(f"robots.txt disallows fetching {url}: {reason}")
        return self._request(url)

    def fetch_with_accept_fallback(self, url: str, ignore_robots: bool = False) -> str:
        """Fetch, retrying once on 406 with a permissive Accept header.

        Some servers (e.g. uber.com) answer 406 Not Acceptable to our default
        headers; a single retry asking for any reasonable type usually succeeds.
        The attempt and its outcome are logged so the run output shows the
        fallback happened.
        """
        try:
            return self.fetch(url, ignore_robots=ignore_robots)
        except FetchHTTPError as e:
            if e.status_code != 406:
                raise
        print(f"[406] {url}: retrying once with broad Accept header")
        try:
            text = self._request(url, headers={"Accept": BROAD_ACCEPT})
        except FetchError as e:
            print(f"[406] {url}: Accept fallback failed: {e}")
            raise
        print(f"[406] {url}: Accept fallback succeeded")
        return text
