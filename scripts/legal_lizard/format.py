"""Formatting rules for diff-friendly output (see README.MD)."""
from __future__ import annotations

import re


# Tokens (without the trailing period) whose period never ends a sentence.
ABBREVIATIONS = {
    "e.g", "i.e", "etc", "vs", "cf", "dr", "mr", "mrs", "ms", "prof",
    "st", "ave", "blvd", "rd", "inc", "ltd", "co", "corp", "llc", "plc",
    "no", "nos", "fig", "dept", "est", "approx", "a.m", "p.m",
    "u.s", "u.k", "jan", "feb", "mar", "apr", "jun", "jul", "aug",
    "sep", "sept", "oct", "nov", "dec",
}


def _is_abbreviation(token: str) -> bool:
    t = token.lower()
    return t in ABBREVIATIONS or (len(t) == 1 and token.isupper())  # e.g. "J."


def sentence_per_line(text: str) -> str:
    """Convert each sentence-ending period into a period + newline.

    A period only ends a sentence when it follows a word that is not a
    known abbreviation (e.g., i.e., etc.) or a single uppercase initial,
    and is followed by whitespace or end of line — so domains (zrcn.org)
    and decimals (1.5) are left intact.
    """
    def repl(m: re.Match) -> str:
        token = m.group(1)
        if _is_abbreviation(token):
            return m.group(0)
        return token + ".\n"

    out = re.sub(r"([A-Za-z]+(?:\.[A-Za-z]+)*)\.([ \t]+|(?=\n|$))", repl, text)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip() + "\n"
