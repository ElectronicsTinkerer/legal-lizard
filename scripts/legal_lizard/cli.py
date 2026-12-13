"""Command-line orchestration: scrape all orgs in domains.toml."""
from __future__ import annotations

import argparse
import collections
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import extractors  # noqa: F401  (loads per-org extractor overrides)
from .config import OrgConfig, load_config
from .extract import extract_main_soup, get_extractor
from .fetch import FetchError, FetchHTTPError, PoliteFetcher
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
    p.add_argument("--key", action="append", default=None, metavar="DOC_KEY",
                   help="only process this doc key within --org (e.g. tos); "
                        "may be stacked multiple times. Requires --org.")
    p.add_argument("--dry-run", action="store_true",
                   help="fetch and report, but do not write any files")
    p.add_argument("--delay", type=float, default=1.0,
                   help="seconds to wait between requests (default: 1.0)")
    p.add_argument("--max-retries", type=int, default=3,
                   help="max attempts per URL for requeueable errors like 429 "
                        "(default: 3)")
    p.add_argument("--retry-delay", type=float, default=60.0,
                   help="minimum seconds to wait before retrying a requeued job "
                        "when the server sends no Retry-After header (default: 60)")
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
    A 406 triggers one retry with a broad Accept header (see
    PoliteFetcher.fetch_with_accept_fallback); a 429 propagates as FetchHTTPError
    so the caller can requeue the job.
    """
    raw = fetcher.fetch_with_accept_fallback(
        url, ignore_robots=bool(org and org.robots_override))
    rendered = sentence_per_line(render_document(raw, org))
    if dry_run:
        print(f"[dry-run] would write {dest} ({len(rendered)} chars)")
        return "written", raw, rendered
    if write_if_changed(dest, rendered):
        print(f"wrote {dest}")
        return "written", raw, rendered
    print(f"unchanged {dest}")
    return "unchanged", raw, rendered


@dataclass
class Job:
    url: str
    dest: Path
    is_legaltxt: bool
    org: OrgConfig
    attempts: int = field(default=1)


def _process_job(fetcher: PoliteFetcher, job: Job, dry_run: bool,
                 doc_bodies: dict[str, dict[str, str]], stats: dict[str, int]) -> None:
    """Fetch/render/write one job, updating stats and the org's doc_bodies.

    Fetch errors propagate to the caller (which may requeue 429s); success is
    recorded in stats here.
    """
    org = job.org
    org_dir = job.dest.parent
    result, raw, rendered = scrape_url(fetcher, job.url, job.dest, dry_run, org=org)
    stats[result] += 1
    if job.is_legaltxt:
        lt = parse_legaltxt(raw)
        print(f"legal.txt standard: {lt.version} ({lt.standard_date})")
        if result == "written":
            # The fetched legal.txt is saved whole above; also split its
            # sections into per-type markdown files (e.g. tos.md).
            for key, section in split_legaltxt(raw).items():
                section_dest = org_dir / f"{key}.md"
                formatted = sentence_per_line(section)
                doc_bodies.setdefault(org.key, {})[key] = formatted
                if dry_run:
                    print(f"[dry-run] would write {section_dest}")
                elif write_if_changed(section_dest, formatted):
                    print(f"wrote {section_dest}")
    else:
        doc_bodies.setdefault(org.key, {})[job.dest.stem] = rendered


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    orgs = load_config(args.config)
    if args.key and not args.org:
        print("error: --key requires --org")
        return 2
    if args.org:
        orgs = [o for o in orgs if o.key == args.org]
        if not orgs:
            print(f"error: org '{args.org}' not found in {args.config}")
            return 2
        if args.key:
            org = orgs[0]
            unknown = [k for k in args.key if k not in org.docs]
            if unknown:
                print(f"error: org '{args.org}' has no doc key(s): "
                      f"{', '.join(unknown)} (have: {', '.join(org.docs) or 'none'})")
                return 2
            org.docs = {k: org.docs[k] for k in args.key if k in org.docs}

    fetcher = PoliteFetcher(delay=args.delay)
    output_dir = Path(args.output_dir)
    stats = {"written": 0, "unchanged": 0, "failed": 0}

    # One global queue across all orgs: a 429 job is requeued to the very back,
    # which maximizes the spacing before its next attempt without stalling the
    # rest of the run.
    queue: collections.deque[Job] = collections.deque()
    for org in orgs:
        org_dir = output_dir / org.out_dir
        for key, url in org.docs.items():
            queue.append(Job(url, org_dir / f"{key}.md", False, org))
        if org.has_legaltxt and not args.key:
            queue.append(Job(org.legaltxt_url, org_dir / "legal.txt", True, org))

    doc_bodies: dict[str, dict[str, str]] = {}
    while queue:
        job = queue.popleft()
        try:
            _process_job(fetcher, job, args.dry_run, doc_bodies, stats)
        except FetchHTTPError as e:
            if e.status_code == 429 and job.attempts < args.max_retries:
                wait = e.retry_after if e.retry_after is not None else args.retry_delay
                job.attempts += 1
                queue.append(job)
                print(f"REQUEUED {job.url} (429, attempt {job.attempts}/{args.max_retries}, "
                      f"retry in {wait:g}s)")
                time.sleep(wait)
            else:
                stats["failed"] += 1
                print(f"FAILED {job.url}: {e}")
        except FetchError as e:
            stats["failed"] += 1
            print(f"FAILED {job.url}: {e}")

    # Generate a legal.txt for every org from its scraped docs. For orgs with
    # has_legaltxt the fetched legal.txt above is authoritative; regenerate
    # only when we do not have one. Skip generation when --key selected a subset:
    # a partial set of docs must not overwrite the org's full legal.txt.
    key_subset = bool(args.key)
    for org in orgs:
        bodies = doc_bodies.get(org.key)
        if org.has_legaltxt or not bodies or key_subset:
            continue
        lt_dest = output_dir / org.out_dir / "legal.txt"
        lt_text = build_legaltxt(bodies)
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
