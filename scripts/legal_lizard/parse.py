"""Parse fetched documents: HTML -> plain text, legal.txt -> per-section docs."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

# Header text in legal.txt -> output doc key. Order matters (first match wins).
HEADER_TO_DOC = [
    ("terms of service", "tos"),
    ("terms and conditions", "tos"),
    ("acceptable use", "aup"),
    ("privacy", "pp"),
    ("cookie", "cp"),
    ("code of conduct", "coc"),
]


def html_to_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def looks_like_html(text: str, content_type: str = "") -> bool:
    ct = content_type.lower()
    if "html" in ct:
        return True
    if ct.startswith("text/plain"):
        return False
    sample = text[:500].lstrip().lower()
    return sample.startswith("<!doctype") or "<html" in sample or "<body" in sample


def _match_header(header: str) -> str | None:
    h = header.lower()
    for needle, key in HEADER_TO_DOC:
        if needle in h:
            return key
    return None


def split_legaltxt(text: str) -> dict[str, str]:
    """Split a legal.txt into {doc_key: section_text} for recognized sections.

    Sections whose header does not map to a known doc type are skipped here;
    they remain available in the whole legal.txt file.
    """
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            content = stripped.lstrip("#").strip()
            if not content:
                continue  # banner line of #'s: separator only, not a terminator
            key = _match_header(content)
            if key:
                current = key
                sections.setdefault(key, [])
            # Unrecognized '#' comment lines (e.g. '# Covers: *.x.org')
            # do not end the current section.
            continue
        if current:
            sections[current].append(line)
    return {
        k: "\n".join(v).strip() + "\n"
        for k, v in sections.items()
        if any(l.strip() for l in v)
    }
