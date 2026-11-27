"""Per-org HTML extractor overrides.

Register a callable with @register_extractor("<org.key>") that takes a
BeautifulSoup and returns a Tag/BeautifulSoup (HTML to convert) or a str
(plain text). Simple cases should instead use the declarative `extract`
table in domains.toml (keep/drop CSS selectors) — see extract.py.
"""
from __future__ import annotations

from ..extract import register_extractor

__all__ = ["register_extractor"]
