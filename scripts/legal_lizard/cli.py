"""Command-line orchestration: scrape all orgs in domains.toml."""
from __future__ import annotations

import argparse
from pathlib import Path

from . import extractors  # noqa: F401  (loads per-org extractor overrides)
from .config import OrgConfig, load_config
from .extract import extract_main_soup, get_extractor
from .fetch import FetchError, PoliteFetcher
from .format import sentence_per_line
from .legaltxt_build import build_legaltxt
from .markdown import html_to_markdown
from .parse import looks_like_html, parse_legaltxt, split_legaltxt
from .writer import write_if_changed

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scrape.py",
        description="Scrape legal documents into domains/<specifier>/<name>/<doc>.md "
                    "plus a generated legal.txt per org",
    )
    p.add_argument("--config", default=REPO_ROOT / "domains.toml",
                   help="path to domains.toml")
    p.add_argument("--output-dir", default=REPO_ROOT / "domains",
                   help="root directory; orgs land in <output-dir>/<specifier>/<name>/")
    p.add_argument("--org", help="only process this org key (e.g. com.duckduckgo)")
    p.add_argument("--dry-run", action="store_true",
                   help="fetch and report, but do not write any files")
    p.add_argument("--delay", type=float, default=1.0,
                   help="seconds to wait between requests (default: 1.0)")
    return p


def render_document(raw: str, org: OrgConfig | None) -> str:
    """Turn a fetched document into markdown (HTML pages) or cleaned plain text.

    Non-HTML bodies (e.g. JSON API responses) still go through the org's
    registered extractor, if any, so it can unwrap them.
    """
    if looks_like_html(raw) or (org is not None and get_extractor(org.key) is not None):
        keep = drop = None
        if org is not None and org.extract:
            keep = org.extract.get("keep")
            drop = org.extract.get("drop")
        soup = extract_main_soup(raw, org_key=org.key if org else None,
                                 keep=keep, drop=drop)
        return html_to_markdown(str(soup))
    return raw


def scrape_url(fetcher: PoliteFetcher, url: str, dest: Path, dry_run: bool,
               org: OrgConfig | None = None) -> tuple[str, str, str]:
    """Fetch one URL, render it, and write it to dest.

    Returns (result, raw_text, rendered_text) where result is 'written' or 'unchanged'.
    """
    raw = fetcher.fetch(url, ignore_robots=bool(org and org.robots_override))
    rendered = sentence_per_line(render_document(raw, org))
    if dry_run:
        print(f"[dry-run] would write {dest} ({len(rendered)} chars)")
        return "written", raw, rendered
    if write_if_changed(dest, rendered):
        print(f"wrote {dest}")
        return "written", raw, rendered
    print(f"unchanged {dest}")
    return "unchanged", raw, rendered


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    orgs = load_config(args.config)
    if args.org:
        orgs = [o for o in orgs if o.key == args.org]
        if not orgs:
            print(f"error: org '{args.org}' not found in {args.config}")
            return 2

    fetcher = PoliteFetcher(delay=args.delay)
    output_dir = Path(args.output_dir)
    stats = {"written": 0, "unchanged": 0, "failed": 0}

    for org in orgs:
        org_dir = output_dir / org.out_dir
        jobs = [(url, org_dir / f"{key}.md", False) for key, url in org.docs.items()]
        if org.has_legaltxt:
            jobs.append((org.legaltxt_url, org_dir / "legal.txt", True))

        doc_bodies: dict[str, str] = {}
        for url, dest, is_legaltxt in jobs:
            try:
                result, raw, rendered = scrape_url(fetcher, url, dest, args.dry_run, org=org)
                stats[result] += 1
                if is_legaltxt:
                    lt = parse_legaltxt(raw)
                    print(f"legal.txt standard: {lt.version} ({lt.standard_date})")
                    if result == "written":
                        # The fetched legal.txt is saved whole above; also split its
                        # sections into per-type markdown files (e.g. tos.md).
                        for key, section in split_legaltxt(raw).items():
                            section_dest = org_dir / f"{key}.md"
                            formatted = sentence_per_line(section)
                            doc_bodies[key] = formatted
                            if args.dry_run:
                                print(f"[dry-run] would write {section_dest}")
                            elif write_if_changed(section_dest, formatted):
                                print(f"wrote {section_dest}")
                else:
                    doc_bodies[dest.stem] = rendered
            except FetchError as e:
                stats["failed"] += 1
                print(f"FAILED {url}: {e}")

        # Generate a legal.txt for every org from its scraped docs. For orgs with
        # has_legaltxt the fetched legal.txt above is authoritative; regenerate
        # only when we do not have one.
        if not org.has_legaltxt and doc_bodies:
            lt_dest = org_dir / "legal.txt"
            lt_text = build_legaltxt(doc_bodies)
            if args.dry_run:
                print(f"[dry-run] would write {lt_dest} (generated, {len(lt_text)} chars)")
                stats["written"] += 1
            elif write_if_changed(lt_dest, lt_text):
                print(f"wrote {lt_dest} (generated)")
                stats["written"] += 1
            else:
                print(f"unchanged {lt_dest}")
                stats["unchanged"] += 1

    total = sum(stats.values())
    print(f"\nDone: {stats['written']} written, {stats['unchanged']} unchanged, "
          f"{stats['failed']} failed ({total} attempted)")
    if total and stats["written"] + stats["unchanged"] == 0:
        return 1
    return 0
