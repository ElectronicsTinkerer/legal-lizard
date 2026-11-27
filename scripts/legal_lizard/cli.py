"""Command-line orchestration: scrape all orgs in domains.toml."""
from __future__ import annotations

import argparse
from pathlib import Path

from . import extractors  # noqa: F401  (loads per-org extractor overrides)
from .config import OrgConfig, load_config
from .extract import extract_main_content
from .fetch import FetchError, PoliteFetcher
from .format import sentence_per_line
from .parse import looks_like_html, parse_legaltxt, split_legaltxt
from .writer import write_if_changed

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="scrape.py",
        description="Scrape legal documents into domains/<specifier>/<name>/<doc>.txt",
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


def scrape_url(fetcher: PoliteFetcher, url: str, dest: Path, dry_run: bool,
               org: OrgConfig | None = None) -> tuple[str, str]:
    """Fetch one URL, extract the legal text, format it, and write it to dest.

    Returns (result, raw_text) where result is 'written' or 'unchanged'.
    """
    raw = fetcher.fetch(url)
    if looks_like_html(raw):
        keep = drop = None
        if org is not None and org.extract:
            keep = org.extract.get("keep")
            drop = org.extract.get("drop")
        text = extract_main_content(raw, org_key=org.key if org else None,
                                    keep=keep, drop=drop)
    else:
        text = raw
    formatted = sentence_per_line(text)
    if dry_run:
        print(f"[dry-run] would write {dest} ({len(formatted)} chars)")
        return "written", raw
    if write_if_changed(dest, formatted):
        print(f"wrote {dest}")
        return "written", raw
    print(f"unchanged {dest}")
    return "unchanged", raw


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
        jobs = [(url, org_dir / f"{key}.txt", False) for key, url in org.docs.items()]
        if org.has_legaltxt:
            jobs.append((org.legaltxt_url, org_dir / "legal.txt", True))

        for url, dest, is_legaltxt in jobs:
            try:
                result, raw = scrape_url(fetcher, url, dest, args.dry_run, org=org)
                stats[result] += 1
                if is_legaltxt and result == "written":
                    # legal.txt is saved whole above; also split its sections
                    # into per-type files (e.g. tos.txt, tos-corporate.txt).
                    lt = parse_legaltxt(raw)
                    print(f"legal.txt standard: {lt.version} ({lt.standard_date})")
                    for key, section in split_legaltxt(raw).items():
                        section_dest = org_dir / f"{key}.txt"
                        formatted = sentence_per_line(section)
                        if args.dry_run:
                            print(f"[dry-run] would write {section_dest}")
                        elif write_if_changed(section_dest, formatted):
                            print(f"wrote {section_dest}")
            except FetchError as e:
                stats["failed"] += 1
                print(f"FAILED {url}: {e}")

    total = sum(stats.values())
    print(f"\nDone: {stats['written']} written, {stats['unchanged']} unchanged, "
          f"{stats['failed']} failed ({total} attempted)")
    if total and stats["written"] + stats["unchanged"] == 0:
        return 1
    return 0
