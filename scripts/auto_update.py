#!/usr/bin/env python3
"""Entry point: pull, scrape, commit per-org changes, and push — for scheduled runs.

Typically driven by the systemd timer (see deploy/). Before scraping, fast-forwards
the runner branch from the remote (--ff-only); if the pull fails for any reason
(unreachable remote, non-fast-forward), the pull is aborted and scraping
continues with the local state. Then runs the scraper, creates one commit per
org whose files under domains/ changed, and pushes once.
If the push fails, the commits are left in the local repository, an error is
logged, and the exit code is non-zero so systemd marks the run as failed.
"""
import argparse
import sys
from pathlib import Path

if sys.version_info < (3, 13):
    sys.exit("error: Legal Lizard requires Python >= 3.13 "
             f"(found {sys.version.split()[0]})")

sys.path.insert(0, str(Path(__file__).resolve().parent))

from legal_lizard.automation import (
    DEFAULT_RUNNER_BRANCH,
    GitError,
    changed_paths,
    commit_org,
    ensure_branch,
    group_by_org,
    pull_updates,
    push,
    run_scraper,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="auto_update.py",
        description="Scrape all orgs, commit each org's changes separately, "
                    "and push to the remote.",
    )
    p.add_argument("--repo", default=REPO_ROOT, type=Path,
                   help="path to the git repository (default: repo root)")
    p.add_argument("--remote", default="origin", help="git remote to push to")
    p.add_argument("--branch", default=DEFAULT_RUNNER_BRANCH,
                   help=f"runner branch to commit to and push "
                        f"(default: {DEFAULT_RUNNER_BRANCH})")
    p.add_argument("--scraper-args", default="",
                   help="extra args forwarded to scrape.py (e.g. '--delay 2 --org com.x')")
    p.add_argument("--dry-run", action="store_true",
                   help="run the scraper and report commits, but make no commits or push")
    p.add_argument("--no-push", action="store_true",
                   help="commit locally but do not push")
    p.add_argument("--no-pull", action="store_true",
                   help="do not pull the latest repo state from the remote "
                        "before scraping")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo = args.repo.resolve()
    branch = args.branch

    # The runner works on its own branch, based on the remote's main branch.
    if not args.dry_run:
        ensure_branch(repo, branch, remote=args.remote)
        print(f"on runner branch {branch}")

    # Pull the latest remote state before scraping so runs always start from the
    # newest committed documents. Any pull error aborts the pull (the working
    # tree is left untouched by --ff-only) and scraping continues with local
    # state, so a network or divergence problem never blocks the run.
    if not args.dry_run and not args.no_pull:
        if pull_updates(repo, remote=args.remote, branch=branch):
            print(f"pulled latest {args.remote}/{branch}")
        else:
            print(f"continuing without pull; scraping with local state of {branch}")

    scraper_argv = ["--output-dir", str(repo / "domains")]
    if args.dry_run and "--dry-run" not in args.scraper_args:
        scraper_argv.append("--dry-run")
    if args.scraper_args:
        scraper_argv += args.scraper_args.split()
    scrape_rc = run_scraper(scraper_argv)

    changes = group_by_org(changed_paths(repo))
    if not changes:
        print("No changes under domains/; nothing to commit.")
        return scrape_rc

    committed = 0
    for change in changes:
        if commit_org(repo, change, dry_run=args.dry_run):
            committed += 1
            print(f"committed {change.org_key}: {', '.join(change.doc_keys)}")
    if args.dry_run:
        print(f"[dry-run] would commit {committed} org(s); skipping push")
        return scrape_rc

    if args.no_push:
        print(f"--no-push: left {committed} commit(s) local")
        return scrape_rc

    try:
        push(repo, args.remote, branch)
    except GitError as e:
        print(f"ERROR: push failed; {committed} commit(s) left local: {e}",
              file=sys.stderr)
        return 1
    print(f"Pushed {committed} commit(s) to {args.remote}/{branch}")
    return scrape_rc


if __name__ == "__main__":
    raise SystemExit(main())
