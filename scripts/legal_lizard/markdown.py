"""Convert extracted HTML content to markdown (headings, lists, links, tables).

No new dependencies: a small BeautifulSoup walker emitting markdown for the
common legal-page constructs. Plain-text/legal.txt bodies never pass through here.
"""
from __future__ import annotations

import re

from bs4 import (
    BeautifulSoup, CData, Comment, Declaration, Doctype, NavigableString,
    ProcessingInstruction, Tag,
)

_HEADINGS = {"h1": "#", "h2": "##", "h3": "###", "h4": "####", "h5": "#####", "h6": "######"}

# Comment/CData/etc. are NavigableString subclasses — without this check their
# text would be emitted as if it were real content (e.g. <!--/* Button text-->).
_NON_TEXT_STRINGS = (CData, Comment, Declaration, Doctype, ProcessingInstruction)


def _inline(node) -> str:
    """Render the inline content of a node as markdown."""
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, _NON_TEXT_STRINGS):
            continue
        if isinstance(child, NavigableString):
            parts.append(re.sub(r"\s+", " ", str(child)))
        elif isinstance(child, Tag):
            t = child.name
            inner = _inline(child)
            if t in ("strong", "b"):
                parts.append(f"**{inner.strip()}**" if inner.strip() else inner)
            elif t in ("em", "i"):
                parts.append(f"*{inner.strip()}*" if inner.strip() else inner)
            elif t == "a":
                href = child.get("href", "")
                text = inner.strip() or href
                parts.append(f"[{text}]({href})" if href else text)
            elif t == "code":
                parts.append(f"`{inner.strip()}`")
            elif t == "br":
                parts.append("\n")
            elif t in ("script", "style", "noscript"):
                continue
            else:
                parts.append(inner)
    return re.sub(r"[ \t]+", " ", "".join(parts)).strip()


def _table_md(table: Tag) -> str:
    rows: list[list[str]] = []
    for tr in table.find_all("tr"):
        cells = [_inline(c) for c in tr.find_all(["th", "td"])]
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    header, body = rows[0], rows[1:]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
        *["| " + " | ".join(r) + " |" for r in body],
    ]
    return "\n".join(lines)


def _walk(node, out: list[str], stack: list[list]) -> None:
    """Append markdown blocks for `node`'s children to `out`.

    `stack` tracks enclosing list tags ([tag_name, item_counter]) so <ol> items
    are numbered and <ul> items get dashes, nested with two-space indents.
    """
    for child in node.children:
        if isinstance(child, _NON_TEXT_STRINGS):
            continue
        if isinstance(child, NavigableString):
            t = re.sub(r"\s+", " ", str(child)).strip()
            if t:
                out.append(t)
            continue
        if not isinstance(child, Tag):
            continue
        t = child.name
        if t in _HEADINGS:
            _emit(out, f"{_HEADINGS[t]} {_inline(child)}")
        elif t == "p":
            _emit(out, _inline(child))
        elif t in ("ul", "ol"):
            _walk(child, out, stack + [[t, 0]])
        elif t == "li":
            indent = "  " * (len(stack) - 1)
            if stack and stack[-1][0] == "ol":
                stack[-1][1] += 1
                marker = f"{stack[-1][1]}."
            else:
                marker = "-"
            # Item text excludes nested lists, which are rendered after it.
            item_html = "".join(
                str(c) for c in child.children
                if not (isinstance(c, Tag) and c.name in ("ul", "ol"))
            )
            _emit(out, f"{indent}{marker} {_inline(BeautifulSoup(item_html, 'html.parser'))}")
            for sub in child.find_all(["ul", "ol"], recursive=False):
                _walk(sub, out, stack + [[sub.name, 0]])
        elif t == "pre":
            _emit(out, "```\n" + child.get_text().strip("\n") + "\n```")
        elif t == "blockquote":
            sub: list[str] = []
            _walk(child, sub, [])
            _emit(out, "\n".join("> " + ln if ln else ">" for ln in "\n\n".join(sub).splitlines()))
        elif t == "table":
            _emit(out, _table_md(child))
        elif t == "hr":
            _emit(out, "---")
        elif t == "br":
            out.append("")
        else:
            _walk(child, out, stack)


def _emit(out: list[str], text: str) -> None:
    # Preserve leading indent of nested list items; only drop surrounding blanks.
    text = text.strip("\n")
    if text.strip():
        out.append(text)


def html_to_markdown(html: str) -> str:
    """Convert an HTML fragment (already boilerplate-stripped) to markdown text."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    out: list[str] = []
    _walk(soup, out, [])
    text = "\n\n".join(out)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
