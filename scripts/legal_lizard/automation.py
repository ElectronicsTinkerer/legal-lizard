"""Automation helpers: run the scraper, commit changes per org, and push.

Used by scripts/auto_update.py (typically driven by the systemd timer) so a
scheduled run scrapes every org, creates one commit per org whose files
changed, and then pushes once to the remote.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class GitError(RuntimeError):
    """A git subprocess failed."""


DEFAULT_RUNNER_BRANCH = "nightly-runner"


def ensure_branch(repo: Path, branch: str, remote: str = "origin",
                  base: str = "main") -> None:
    """Check out the runner branch, creating it from remote/<base> if missing.

    The scheduled runner works on a dedicated branch (default: nightly-runner)
    so its commits never land directly on the interactive main branch.
    """
    if current_branch(repo) == branch:
        return
    proc = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
                check=False)
    if proc.returncode != 0:
        # Best-effort fetch so a freshly installed runner knows origin/main.
        _git(repo, "fetch", remote, base, check=False)
        _git(repo, "checkout", "-b", branch, f"{remote}/{base}")
    else:
        _git(repo, "checkout", branch)


def pull_updates(repo: Path, remote: str = "origin", branch: str | None = None) -> bool:
    """Fast-forward the current (or given) branch from the remote before scraping.

    Returns True when the branch is already up to date or was fast-forwarded.
    On any git error — unreachable remote, auth failure, or a non-fast-forward
    pull (aborted atomically by --ff-only, leaving the checkout untouched) — a
    warning is printed and False is returned, so the caller can abort the pull
    and continue with the local state instead of failing the whole run.
    """
    branch = branch or current_branch(repo)
    probe = _git(repo, "ls-remote", "--heads", remote, branch, check=False)
    if probe.returncode != 0:
        print(f"WARNING: could not reach remote '{remote}' to pull {branch} "
              f"({probe.stderr.strip()}); aborting pull and continuing with "
              f"local state", file=sys.stderr)
        return False
    if not probe.stdout.strip():
        return True  # remote has no such branch yet (e.g. first run); nothing to pull
    try:
        _git(repo, "pull", "--ff-only", remote, branch)
    except GitError as e:
        print(f"WARNING: git pull of {remote}/{branch} failed; aborting pull "
              f"and continuing with local state: {e}", file=sys.stderr)
        return False
    return True


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True,
    )
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed (exit {proc.returncode}): "
                       f"{proc.stderr.strip()}")
    return proc


def run_scraper(argv: list[str]) -> int:
    """Run the scraper in-process; returns its exit code."""
    from .cli import main
    return main(argv)


@dataclass
class OrgChange:
    org_key: str          # e.g. "com.duckduckgo"
    org_dir: str          # repo-relative, e.g. "domains/com/duckduckgo"
    doc_keys: list[str]   # sorted file stems, e.g. ["legal.txt", "tos"]


def changed_paths(repo: Path, under: str = "domains/") -> list[str]:
    """Repo-relative paths with any staged/unstaged/untracked change under `under`.
    """
    # -uall lists every untracked file instead of collapsing a wholly-untracked
    # directory to its top-level path (e.g., '?? domains/io/'), which would not
    # map back to an org in group_by_org since there's no files listed under the
    # path (and group_by_org requires at least a domain/foo/bar/file (four parts)
    # path to detect a change).
    proc = _git(repo, "status", "--porcelain", "-uall", "--", under)
    paths = []
    for line in proc.stdout.splitlines():
        if not line.strip():
            continue
        # Format: "XY <path>"; renames are "XY <old> -> <new>".
        path_part = line[3:]
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1]
        paths.append(path_part.strip().strip('"'))
    return paths


def group_by_org(paths: list[str]) -> list[OrgChange]:
    """Group changed paths under domains/ by org.

    'domains/com/duckduckgo/tos.md' -> OrgChange('com.duckduckgo',
    'domains/com/duckduckgo', ['tos.md', ...]). File stems keep their extension
    so 'legal.txt' stays distinguishable from 'legal-txt.md' style docs.
    """
    stems: dict[str, set[str]] = {}
    dirs: dict[str, str] = {}
    for p in paths:
        parts = Path(p).parts
        if len(parts) < 4 or parts[0] != "domains":
            continue
        org_key = ".".join(parts[1:3])
        org_dir = str(Path(*parts[:3]))
        stems.setdefault(org_key, set()).add(parts[3])
        dirs[org_key] = org_dir
    return [OrgChange(key, dirs[key], sorted(stems[key])) for key in sorted(stems)]


def commit_message(change: OrgChange) -> str:
    lines = [f"Detected updates to {change.org_key}", "Sections"]
    lines += [f"- {stem}" for stem in change.doc_keys]
    return "\n".join(lines)


def commit_org(repo: Path, change: OrgChange, dry_run: bool = False) -> bool:
    """Stage and commit one org's directory. Returns True if a commit was made
    (or, in dry-run, would have been made); False when nothing changed."""
    _git(repo, "add", "--", change.org_dir)
    staged = _git(repo, "diff", "--cached", "--quiet", "--", change.org_dir,
                  check=False)
    if staged.returncode == 0:
        return False
    if not dry_run:
        _git(repo, "commit", "-m", commit_message(change), "--", change.org_dir)
    return True


def current_branch(repo: Path) -> str:
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def push(repo: Path, remote: str, branch: str) -> None:
    """Push branch to remote; raises GitError on failure (e.g. auth or non-fast-forward)."""
    _git(repo, "push", remote, branch)
