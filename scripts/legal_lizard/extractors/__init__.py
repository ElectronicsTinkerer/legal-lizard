"""Per-org extractor overrides.

Register a callable with @register_extractor("<org.key>") that takes the RAW
response text and returns a Tag/BeautifulSoup (HTML to convert) or a str
(HTML fragment to convert, or plain text). Return None to fall through to
the generic pipeline. Simple cases should instead use the declarative
`extract` table in domains.toml (keep/drop CSS selectors) — see extract.py.
"""
from __future__ import annotations

from ..extract import register_extractor
from . import mastodon  # noqa: F401  (registers social.mastodon)

__all__ = ["register_extractor"]
