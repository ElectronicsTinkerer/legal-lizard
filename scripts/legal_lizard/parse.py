"""Parse fetched documents: HTML -> plain text, legal.txt -> per-section docs."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, CData, Comment, Declaration, Doctype, NavigableString, ProcessingInstruction, Tag

# Only these elements start a new line; inline tags (<a>, <b>, <span>, ...) must
# NOT break the line, or a single paragraph gets shredded at every link.
BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
    "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section",
    "table", "td", "th", "tr", "ul",
}

_NON_TEXT_STRINGS = (CData, Comment, Declaration, Doctype, ProcessingInstruction)


def html_to_text(html: str) -> str:
    """Convert HTML to plain text, breaking lines only at block-level elements.

    Inline elements (links, emphasis, HTML comments like <!-- -->) stay on the
    same line so a paragraph remains a single line.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    parts: list[str] = []

    in_pre = False

    def walk(node) -> None:
        """Recursively collect text from `node` into `parts`.

        Emits "\n" only around block-level elements so inline markup (links,
        emphasis, <!-- --> comments) never breaks a paragraph into pieces;
        NavigableStrings are whitespace-collapsed like a browser would render
        them, except inside <pre> where whitespace is significant.
        """
        nonlocal in_pre
        if isinstance(node, _NON_TEXT_STRINGS):
            return
        if isinstance(node, NavigableString):
            s = str(node)
            # HTML collapses whitespace runs (incl. source newlines) to one space.
            parts.append(s if in_pre else re.sub(r"\s+", " ", s))
            return
        if isinstance(node, Tag):
            block = node.name in BLOCK_TAGS
            if node.name == "pre":
                in_pre = True
            if block:
                parts.append("\n")
            for child in node.children:
                walk(child)
            if node.name == "pre":
                in_pre = False
            if block:
                parts.append("\n")

    walk(soup)
    text = "".join(parts)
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
    if sample.startswith("<!doctype") or any(t in sample for t in ("<html", "<head", "<body")):
        return True
    # Doctype-less fragments that still open with a tag and close one (e.g. a
    # page served without <html>/<head> wrappers but starting at <head>).
    return bool(re.match(r"<[a-z][\w-]*(?:\s|>)", sample)) and bool(re.search(r"</[a-z]", sample))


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


_DOC_HEADER = re.compile(r"^==\s*doc:\s*([A-Za-z0-9_-]+)\s*==\s*$", re.MULTILINE)
_META = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):\s*(.*)$")


def parse_legaltxt(text: str) -> LegalTxt:
    """Parse a v1 legal.txt (CRLF normalized; see README spec).

    Sections: '== doc: <key> ==', then 'key: value' metadata lines, then a
    '--' separator line, then the body. The 'legal-txt' doc carries the
    standard revision in its 'standard:' metadata as '<semver>/<YYYYMMDD>'.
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
        m = re.match(r"([0-9]+\.[0-9]+\.[0-9]+)/(\d{8})", std)
        if m:
            version, standard_date = m.group(1), m.group(2)
    for doc in docs.values():
        doc.body = doc.body.strip() + "\n"
    return LegalTxt(version=version, standard_date=standard_date, docs=docs)


def split_legaltxt(text: str) -> dict[str, str]:
    """Split a legal.txt into {doc_key: body}."""
    return {k: d.body for k, d in parse_legaltxt(text).docs.items()}
