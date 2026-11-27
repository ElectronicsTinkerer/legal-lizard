"""Parse fetched documents: HTML -> plain text, legal.txt -> per-section docs."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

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


@dataclass
class LegalTxtDoc:
    key: str                       # e.g. "tos", "pp", "tos-corporate"
    metadata: dict[str, str] = field(default_factory=dict)  # title, covers, updated, ...
    body: str = ""


@dataclass
class LegalTxt:
    version: str                   # standard semver, e.g. "1.0.0"
    standard_date: str             # YYYYMMDD
    docs: dict[str, LegalTxtDoc]


_DOC_HEADER = re.compile(r"^==\s*doc:\s*([A-Za-z0-9-]+)\s*==\s*$", re.MULTILINE)
_META = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$")


def detect_legaltxt_version(text: str) -> int:
    """Return 2 if text uses the '== doc: ... ==' v2 format, else 1."""
    return 2 if _DOC_HEADER.search(text) else 1


def parse_legaltxt_v2(text: str) -> LegalTxt:
    """Parse a v2 legal.txt (CRLF normalized; see README spec).

    Sections: '== doc: <key> ==', then 'key: value' metadata lines, then a
    '--' separator line, then the body. The 'legal-txt' doc carries the
    standard revision in its 'standard:' metadata as '<semver> (<YYYYMMDD>)'.
    Doc keys may carry a variant suffix, e.g. 'tos-corporate'.
    """
    text = text.replace("\r\n", "\n")
    docs: dict[str, LegalTxtDoc] = {}
    version, standard_date = "", ""
    current: LegalTxtDoc | None = None
    in_body = False
    for line in text.split("\n"):
        m = _DOC_HEADER.match(line.strip())
        if m:
            current = LegalTxtDoc(key=m.group(1))
            docs[current.key] = current
            in_body = False
            continue
        if current is None:
            continue
        if not in_body:
            if line.strip() == "--":
                in_body = True
                continue
            mm = _META.match(line.strip())
            if mm:
                current.metadata[mm.group(1).lower()] = mm.group(2).strip()
                continue
        current.body += line + "\n"
    lt = docs.pop("legal-txt", None)
    if lt:
        std = lt.metadata.get("standard", "")
        m = re.match(r"([0-9]+\.[0-9]+\.[0-9]+)\s*\((\d{8})\)", std)
        if m:
            version, standard_date = m.group(1), m.group(2)
    for doc in docs.values():
        doc.body = doc.body.strip() + "\n"
    return LegalTxt(version=version, standard_date=standard_date, docs=docs)


def split_legaltxt_v1(text: str) -> dict[str, str]:
    """Split a v1 legal.txt ('#'-header) into {doc_key: section_text}.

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


def split_legaltxt(text: str) -> dict[str, str]:
    """Split a legal.txt (v2 preferred, v1 fallback) into {doc_key: body}."""
    if detect_legaltxt_version(text) == 2:
        return {k: d.body for k, d in parse_legaltxt_v2(text).docs.items()}
    return split_legaltxt_v1(text)
