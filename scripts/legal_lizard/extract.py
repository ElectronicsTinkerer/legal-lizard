"""Extract the main legal text from an HTML page, dropping site boilerplate.

Pipeline: per-org override (Python registry or TOML selectors) -> generic
boilerplate removal + container heuristic -> html_to_text fallback.
"""
from __future__ import annotations

import re
from typing import Callable

from bs4 import BeautifulSoup, Tag

from .parse import html_to_text

# Tags that never contain legal text.
BOILERPLATE_TAGS = [
    "script", "style", "noscript", "nav", "header", "footer", "aside",
    "form", "button", "svg", "iframe", "template", "dialog", "select",
]

# ARIA roles that mark non-content regions.
BOILERPLATE_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search"}

# Class/id substrings that usually mark chrome rather than content.
# "header" only counts as chrome as a standalone word: layout wrappers like
# Steam's "responsive_page_frame with_header" wrap the whole page body.
BOILERPLATE_CLASS_ID = re.compile(
    r"(nav|menu|footer|sidebar|consent|banner|breadcrumb|"
    r"skip[-_]?link|skip[-_]?to|modal|popup|advert|ads?\b|social|share|"
    r"related|recommended|promo|\bheader\b)",
    re.IGNORECASE,
)

# "cookie" only marks chrome as a standalone word (cookie banner, consent
# popup), never when it names the content itself, e.g. itch.io's
# class "name_cookie-policy" on the cookie policy article page.
COOKIE_CHROME = re.compile(
    r"\bcookie\b(?![-_ ]?(policy|statement|declaration))",
    re.IGNORECASE,
)

# Hidden elements (nav toggles like "Main navigation menu closed", sr-only labels).
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|aria-hidden\s*=\s*[\"']true", re.IGNORECASE)

# Containers likely to hold the article body, most preferred first.
MAIN_CANDIDATES = ["article", "main", '[role="main"]', "#content", ".content", "#main", ".main"]


def _is_boilerplate(tag: Tag) -> bool:
    if tag.name in ("html", "body", "[document]"):
        # Never flag the root elements: their class lists describe the whole
        # page (e.g. Steam's body "v6 ... v7menu responsive_page") and would
        # decompose everything, including the real article.
        return False
    if tag.get("role") in BOILERPLATE_ROLES:
        return True
    if tag.get("aria-hidden") == "true":
        return True
    style = tag.get("style", "")
    if isinstance(style, list):
        style = " ".join(style)
    if HIDDEN_STYLE.search(style or ""):
        return True
    classes = " ".join(tag.get("class", []))
    ident = tag.get("id", "") or ""
    haystack = f"{classes} {ident}"
    if BOILERPLATE_CLASS_ID.search(haystack) or COOKIE_CHROME.search(haystack):
        return True
    return False


def _link_density(tag: Tag) -> float:
    text_len = len(tag.get_text(strip=True))
    if text_len == 0:
        return 1.0
    link_len = sum(len(a.get_text(strip=True)) for a in tag.find_all("a"))
    return link_len / text_len


def _score(tag: Tag) -> float:
    """Higher = more likely to be the main content: long text, low link density."""
    text_len = len(tag.get_text(" ", strip=True))
    if text_len < 200:
        return 0.0
    return text_len * (1.0 - _link_density(tag))


def _pick_main_container(soup: BeautifulSoup) -> Tag:
    for selector in MAIN_CANDIDATES:
        for el in soup.select(selector):
            if not _is_boilerplate(el) and _score(el) > 0:
                return el
    # Heuristic fallback: highest-scoring div among all divs.
    best, best_score = None, 0.0
    for div in soup.find_all("div"):
        if _is_boilerplate(div):
            continue
        s = _score(div)
        if s > best_score:
            best, best_score = div, s
    return best if best is not None else soup.body or soup


def strip_boilerplate(soup: BeautifulSoup) -> BeautifulSoup:
    """Remove nav/header/footer/scripts and hidden or chrome-marked elements in place."""
    for tag in soup(BOILERPLATE_TAGS):
        tag.decompose()
    for tag in soup.find_all(_is_boilerplate):
        tag.decompose()
    return soup


# ---------------------------------------------------------------------------
# Per-org Python overrides: org key -> callable(raw_text) -> soup/Tag/str
# ---------------------------------------------------------------------------
# Extractors receive the RAW response text (not a parsed soup) because some
# bodies (e.g. JSON API responses) are mangled by HTML parsing before a soup
# could be built. Returning a str means "render this as HTML/markdown".
Extractor = Callable[[str], object]
_REGISTRY: dict[str, Extractor] = {}


def register_extractor(org_key: str) -> Callable[[Extractor], Extractor]:
    """Decorator: @register_extractor('com.avigilon') on a function taking raw text."""
    def deco(fn: Extractor) -> Extractor:
        _REGISTRY[org_key] = fn
        return fn
    return deco


def get_extractor(org_key: str) -> Extractor | None:
    return _REGISTRY.get(org_key)


def _apply_extractor(fn: Extractor, raw: str) -> object:
    """Run an extractor; soup results are returned as-is, strings re-parsed."""
    result = fn(raw)
    if isinstance(result, str):
        return BeautifulSoup(result, "html.parser")
    return result


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def extract_main_soup(
    html: str,
    org_key: str | None = None,
    keep: str | None = None,
    drop: str | None = None,
) -> BeautifulSoup:
    """Like extract_main_content, but returns the cleaned soup (or a soup of
    the selected element) so callers can convert the DOM to markdown."""
    if org_key:
        fn = get_extractor(org_key)
        if fn is not None:
            result = _apply_extractor(fn, html)
            if isinstance(result, (Tag, BeautifulSoup)):
                return result if isinstance(result, BeautifulSoup) else BeautifulSoup(str(result), "html.parser")
    soup = BeautifulSoup(html, "html.parser")
    if drop:
        for el in soup.select(drop):
            el.decompose()
    if keep:
        el = soup.select_one(keep)
        if el is not None:
            return BeautifulSoup(str(el), "html.parser")
    strip_boilerplate(soup)
    main = _pick_main_container(soup)
    if _score(main) >= 200:
        return main if isinstance(main, BeautifulSoup) else BeautifulSoup(str(main), "html.parser")
    return soup


def extract_main_content(
    html: str,
    org_key: str | None = None,
    keep: str | None = None,
    drop: str | None = None,
) -> str:
    """Extract main text from an HTML page.

    Order of preference:
    1. Python override registered for org_key (extractors registry).
    2. TOML `keep` selector: use only that element's text.
    3. Generic: strip boilerplate, then keep the best-scoring container.
    4. `drop` selector elements are removed before step 3.
    Always ends with html_to_text-style cleanup; falls back to plain
    html_to_text(html) when nothing better is found.
    """
    soup = extract_main_soup(html, org_key=org_key, keep=keep, drop=drop)
    text = html_to_text(str(soup))
    if len(text.strip()) < 200 and soup is not None:
        # Heuristic picked something too small; fall back to the whole cleaned page.
        full = BeautifulSoup(html, "html.parser")
        strip_boilerplate(full)
        text = html_to_text(str(full))
    return text
