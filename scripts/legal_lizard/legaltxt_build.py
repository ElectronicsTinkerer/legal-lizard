"""Build a legal.txt v1 document from an org's scraped docs.

Emits CRLF line endings per the spec (README.MD), with a `legal-txt` section
carrying the standard revision, followed by one `== doc: <key> ==` section per
document. Body content is the (markdown) document text.
"""
from __future__ import annotations

import re

STANDARD_VERSION = "1.0.0"
STANDARD_DATE = "20261127"


def _title_for(key: str, body: str) -> str:
    """Derive a human-readable title: first markdown heading, else the doc key."""
    for line in body.splitlines():
        m = re.match(r"^#{1,6}\s+(.+?)\s*$", line.strip())
        if m:
            return m.group(1)
    return key.replace("-", " ").title()


def build_legaltxt(docs: dict[str, str]) -> str:
    """Assemble a legal.txt v1 string from {doc_key: markdown_body}.

    Line endings are CRLF as required by the spec.
    """
    lines: list[str] = [
        "== doc: legal-txt ==",
        "title: legal.txt",
        f"standard: {STANDARD_VERSION}/{STANDARD_DATE}",
        "--",
        "",
    ]
    for key, body in docs.items():
        # Doc keys already use hyphens (domains.toml bare keys), matching the
        # legal.txt spec variant suffixes directly (e.g. tos-corporate).
        # The whole file is CRLF per the spec, so normalize body line endings.
        body_crlf = body.replace("\r\n", "\n").replace("\n", "\r\n").rstrip("\r\n")
        lines += [
            f"== doc: {key} ==",
            f"title: {_title_for(key, body)}",
            "--",
            body_crlf,
            "",
        ]
    return "\r\n".join(lines) + "\r\n"
