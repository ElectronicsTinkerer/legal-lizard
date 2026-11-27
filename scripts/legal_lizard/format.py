"""Formatting rules for diff-friendly output (see README.MD)."""
from __future__ import annotations

import re


def sentence_per_line(text: str) -> str:
    """Convert each sentence-ending period into a period + newline.

    A period only ends a sentence when followed by whitespace or end of
    line, so domains (zrcn.org), decimals (1.5), and mid-word periods are
    left intact.
    """
    out = re.sub(r"\.(?:[ \t]+|(?=\n|$))", ".\n", text, flags=re.MULTILINE)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip() + "\n"
