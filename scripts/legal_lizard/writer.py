"""Write scraped documents, skipping writes when nothing changed."""
from __future__ import annotations

from pathlib import Path


def write_if_changed(path: str | Path, content: str) -> bool:
    """Write content to path; return True if the file was (re)written.

    Returns False when the existing file already has identical content,
    so git history only records real changes.
    """
    path = Path(path)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True
