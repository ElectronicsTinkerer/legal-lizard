"""Mastodon: the public HTML pages are a JS shell ("please enable JavaScript").

The legal text is served by the instance API (e.g.
https://mastodon.social/api/v1/instance/privacy_policy) as JSON with an HTML
"content" field — this extractor unwraps it.
"""
from __future__ import annotations

import json

from . import register_extractor


@register_extractor("social.mastodon")
def mastodon_extractor(raw: str) -> str | None:
    """Unwrap {"content": "<html fragment>"} API responses; else None (fall through).

    Receives the raw response text: HTML-parsing the JSON first would decode
    entities like &quot; inside the string and break json.loads.
    """
    stripped = raw.lstrip()
    if not stripped.startswith("{"):
        return None
    try:
        data = json.loads(stripped)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    content = data.get("content")
    if isinstance(content, str) and "<" in content:
        return content
    return None
