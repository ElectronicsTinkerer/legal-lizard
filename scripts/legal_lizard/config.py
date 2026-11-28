"""Load watched organizations from domains.toml."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass
class OrgConfig:
    key: str            # e.g. "com.duckduckgo"
    domain: str         # e.g. "duckduckgo.com"
    has_legaltxt: bool
    docs: dict[str, str]  # doc key (tos, pp, ...) -> URL
    extract: dict[str, str] | None = None  # optional {keep = "...", drop = "..."} CSS selectors
    robots_override: bool = False  # ignore robots.txt for this org's URLs

    @property
    def legaltxt_url(self) -> str:
        return f"https://{self.domain}/legal.txt"

    @property
    def out_dir(self) -> str:
        """Directory under domains/ mirroring the TOML key:
        'com.duckduckgo' -> 'com/duckduckgo'."""
        return "/".join(self.key.split("."))


def domain_from_key(key: str) -> str:
    """'com.duckduckgo' -> 'duckduckgo.com', 'org.zrcn' -> 'zrcn.org'."""
    return ".".join(reversed(key.split(".")))


def _flatten(data: dict, prefix: str = "") -> dict[str, dict]:
    """Flatten TOML dotted keys: [org.zrcn] parses as nested {'org': {'zrcn': ...}}.

    The inline `extract = { ... }` table stays attached to its org entry.
    """
    flat = {}
    for k, v in data.items():
        key = f"{prefix}.{k}" if prefix else k
        if k == "extract" and prefix:
            continue  # already attached to the parent org entry
        if isinstance(v, dict) and any(isinstance(x, dict) for x in v.values()):
            leaf = {kk: vv for kk, vv in v.items()
                    if not isinstance(vv, dict) or kk == "extract"}
            if leaf:
                flat[key] = leaf
            flat.update(_flatten(v, key))
        elif isinstance(v, dict):
            flat[key] = v
    return flat


def load_config(path: str | Path) -> list[OrgConfig]:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    orgs = []
    for key, table in _flatten(data).items():
        docs = {
            k: v for k, v in table.items()
            if k not in ("has_legaltxt", "extract", "robots_override") and isinstance(v, str)
        }
        extract = table.get("extract")
        if not isinstance(extract, dict):
            extract = None
        else:
            extract = {k: str(v) for k, v in extract.items()}
        orgs.append(OrgConfig(
            key=key,
            domain=domain_from_key(key),
            has_legaltxt=bool(table.get("has_legaltxt", False)),
            docs=docs,
            extract=extract,
            robots_override=bool(table.get("robots_override", False)),
        ))
    return orgs
