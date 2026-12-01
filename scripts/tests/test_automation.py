import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from legal_lizard import automation
from legal_lizard.automation import (
    GitError,
    changed_paths,
    commit_message,
    commit_org,
    group_by_org,
)
import auto_update


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-b", "main")
    git(r, "config", "user.name", "Test")
    git(r, "config", "user.email", "test@localhost")
    (r / "domains" / "com" / "example").mkdir(parents=True)
    (r / "domains" / "com" / "example" / "tos.md").write_text("old terms\n")
    (r / "domains" / "org" / "zrcn").mkdir(parents=True)
    (r / "domains" / "org" / "zrcn" / "pp.md").write_text("old privacy\n")
    git(r, "add", "-A")
    git(r, "commit", "-m", "initial")
    return r


def test_changed_paths_modified_and_untracked(repo):
    (repo / "domains/com/example/tos.md").write_text("new terms\n")
    (repo / "domains/com/example/pp.md").write_text("new privacy\n")  # untracked
    paths = changed_paths(repo)
    assert sorted(paths) == [
        "domains/com/example/pp.md",
        "domains/com/example/tos.md",
    ]


def test_changed_paths_rename(repo):
    git(repo, "mv", "domains/com/example/tos.md", "domains/com/example/aup.md")
    paths = changed_paths(repo)
    assert paths == ["domains/com/example/aup.md"]


def test_changed_paths_new_org_dir_not_collapsed(repo):
    # A brand-new org directory is wholly untracked; plain --porcelain reports
    # only '?? domains/io/' (collapsed), so changed_paths must expand it to
    # individual files for group_by_org to see the org.
    new_dir = repo / "domains" / "io" / "itch"
    new_dir.mkdir(parents=True)
    (new_dir / "tos.md").write_text("new terms\n")
    (new_dir / "legal.txt").write_text("legal\n")
    paths = changed_paths(repo)
    assert sorted(paths) == [
        "domains/io/itch/legal.txt",
        "domains/io/itch/tos.md",
    ]
    changes = group_by_org(paths)
    assert len(changes) == 1
    assert changes[0].org_key == "io.itch"
    assert changes[0].org_dir == "domains/io/itch"
    assert changes[0].doc_keys == ["legal.txt", "tos.md"]


def test_group_by_org_and_message(repo):
    changes = group_by_org([
        "domains/com/example/tos.md",
        "domains/com/example/legal.txt",
        "domains/org/zrcn/pp.md",
        "scripts/legal_lizard/cli.py",  # outside domains/ -> ignored
    ])
    assert [c.org_key for c in changes] == ["com.example", "org.zrcn"]
    assert changes[0].org_dir == "domains/com/example"
    assert changes[0].doc_keys == ["legal.txt", "tos.md"]
    assert commit_message(changes[0]) == (
        "Detected updates to com.example\nSections\n- legal.txt\n- tos.md"
    )


def test_commit_org_only_commits_changed_org(repo):
    (repo / "domains/com/example/tos.md").write_text("new terms\n")
    (repo / "domains/org/zrcn/pp.md").write_text("new privacy\n")
    changes = group_by_org(changed_paths(repo))
    made = {c.org_key: commit_org(repo, c) for c in changes}
    assert made == {"com.example": True, "org.zrcn": True}
    log = subprocess.run(["git", "-C", str(repo), "log", "--format=%s"],
                         capture_output=True, text=True).stdout.splitlines()
    assert log[0].startswith("Detected updates to org.zrcn")
    assert "- pp.md" in log[0]
    assert log[1].startswith("Detected updates to com.example")
    # Re-running with no new changes commits nothing.
    assert commit_org(repo, changes[0]) is False


def test_dry_run_makes_no_commit(repo):
    (repo / "domains/com/example/tos.md").write_text("new terms\n")
    change = group_by_org(changed_paths(repo))[0]
    assert commit_org(repo, change, dry_run=True) is True
    log = subprocess.run(["git", "-C", str(repo), "log", "--format=%s"],
                         capture_output=True, text=True).stdout
    assert "Detected updates" not in log


@pytest.fixture
def remote(repo, tmp_path):
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True,
                   capture_output=True)
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-u", "origin", "main")
    return bare


def remote_log(remote: Path, branch: str = "main") -> str:
    return subprocess.run(
        ["git", "--git-dir", str(remote), "log", "--format=%s", branch],
        capture_output=True, text=True).stdout


def local_log(repo: Path, branch: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "log", "--format=%s", branch],
                          capture_output=True, text=True).stdout


def test_ensure_branch_creates_runner_from_origin_main(repo, remote):
    automation.ensure_branch(repo, automation.DEFAULT_RUNNER_BRANCH)
    assert automation.current_branch(repo) == "nightly-runner"
    tip = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "nightly-runner"],
        capture_output=True, text=True).stdout.strip()
    origin_main = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "origin/main"],
        capture_output=True, text=True).stdout.strip()
    assert tip == origin_main  # runner branch starts at origin/main
    # Idempotent: a second call is a no-op.
    automation.ensure_branch(repo, automation.DEFAULT_RUNNER_BRANCH)
    assert automation.current_branch(repo) == "nightly-runner"


def test_main_commits_per_org_and_pushes_runner_branch(repo, remote, monkeypatch):
    (repo / "domains/com/example/tos.md").write_text("new terms\n")
    monkeypatch.setattr(auto_update, "run_scraper", lambda argv: 0)
    rc = auto_update.main(["--repo", str(repo)])
    assert rc == 0
    # Default runner branch: commits land on nightly-runner, not main.
    assert automation.current_branch(repo) == "nightly-runner"
    assert "Detected updates to com.example" in local_log(repo, "nightly-runner")
    assert "Detected updates" not in local_log(repo, "main")
    assert local_log(repo, "nightly-runner") == remote_log(remote, "nightly-runner")


def test_main_custom_branch(repo, remote, monkeypatch):
    (repo / "domains/com/example/tos.md").write_text("new terms\n")
    monkeypatch.setattr(auto_update, "run_scraper", lambda argv: 0)
    rc = auto_update.main(["--repo", str(repo), "--branch", "weekly-runner"])
    assert rc == 0
    assert automation.current_branch(repo) == "weekly-runner"
    assert "Detected updates" in remote_log(remote, "weekly-runner")


def test_main_push_failure_leaves_commits_local(repo, remote, monkeypatch, tmp_path):
    # Diverge the remote's runner branch so the push is rejected (non-fast-forward).
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", str(remote), str(clone)], check=True,
                   capture_output=True)
    git(clone, "config", "user.name", "Other")
    git(clone, "config", "user.email", "other@localhost")
    git(clone, "checkout", "-b", "nightly-runner", "origin/main")
    (clone / "domains/com/example/tos.md").write_text("conflicting\n")
    git(clone, "commit", "-am", "conflict")
    git(clone, "push", "origin", "nightly-runner")

    (repo / "domains/com/example/tos.md").write_text("new terms\n")
    monkeypatch.setattr(auto_update, "run_scraper", lambda argv: 0)
    rc = auto_update.main(["--repo", str(repo)])
    assert rc == 1  # non-zero so systemd marks the run failed
    assert "Detected updates to com.example" in local_log(repo, "nightly-runner")
    assert "Detected updates" not in remote_log(remote, "nightly-runner")


def test_main_no_changes_skips_push(repo, monkeypatch):
    monkeypatch.setattr(auto_update, "run_scraper", lambda argv: 0)
    monkeypatch.setattr(automation, "push",
                        lambda *a: (_ for _ in ()).throw(AssertionError("pushed")))
    # --branch main == current branch, so no remote is needed for ensure_branch.
    # The pre-scrape pull fails (no remote) but must not abort the run.
    rc = auto_update.main(["--repo", str(repo), "--branch", "main"])
    assert rc == 0


def advance_remote(remote: Path, tmp_path: Path, filename: str, content: str) -> None:
    """Push one extra commit to the remote's main from a throwaway clone."""
    clone = tmp_path / "advancing-clone"
    subprocess.run(["git", "clone", str(remote), str(clone)], check=True,
                   capture_output=True)
    git(clone, "config", "user.name", "Other")
    git(clone, "config", "user.email", "other@localhost")
    (clone / filename).write_text(content)
    git(clone, "add", "-A")
    git(clone, "commit", "-m", "remote advance")
    git(clone, "push", "origin", "main")


def rev_parse(repo: Path, ref: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", ref],
                          capture_output=True, text=True).stdout.strip()


def remote_rev(remote: Path, ref: str) -> str:
    return subprocess.run(["git", "--git-dir", str(remote), "rev-parse", ref],
                          capture_output=True, text=True).stdout.strip()


def test_pull_updates_fast_forwards(repo, remote, tmp_path):
    advance_remote(remote, tmp_path, "domains/com/example/tos.md", "remote terms\n")
    assert automation.pull_updates(repo, "origin", "main") is True
    assert rev_parse(repo, "main") == remote_rev(remote, "main")
    assert (repo / "domains/com/example/tos.md").read_text() == "remote terms\n"


def test_pull_updates_failure_aborts_and_leaves_local_state(repo, remote, tmp_path):
    advance_remote(remote, tmp_path, "extra.md", "remote\n")
    (repo / "local.md").write_text("local\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "local commit")  # diverge -> pull is non-ff
    head_before = rev_parse(repo, "HEAD")
    assert automation.pull_updates(repo, "origin", "main") is False
    assert rev_parse(repo, "HEAD") == head_before  # untouched by the aborted pull
    assert not (repo / "extra.md").exists()


def test_pull_updates_unreachable_remote_returns_false(repo):
    # The repo fixture has no 'origin' remote, so ls-remote fails.
    head_before = rev_parse(repo, "HEAD")
    assert automation.pull_updates(repo, "origin", "main") is False
    assert rev_parse(repo, "HEAD") == head_before


def test_pull_updates_no_remote_branch_is_noop(repo, remote):
    # origin exists but has no nightly-runner branch: nothing to pull.
    assert automation.pull_updates(repo, "origin", "main") is True
    assert rev_parse(repo, "main") == remote_rev(remote, "main")


def test_main_pulls_remote_before_scraping(repo, remote, tmp_path, monkeypatch):
    advance_remote(remote, tmp_path, "domains/com/example/tos.md", "remote terms\n")
    monkeypatch.setattr(auto_update, "run_scraper", lambda argv: 0)
    rc = auto_update.main(["--repo", str(repo), "--branch", "main"])
    assert rc == 0
    assert rev_parse(repo, "main") == remote_rev(remote, "main")
    assert "remote advance" in local_log(repo, "main")


def test_main_continues_scraping_when_pull_fails(repo, remote, tmp_path, monkeypatch):
    advance_remote(remote, tmp_path, "extra.md", "remote\n")
    (repo / "local.md").write_text("local\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", "local commit")  # diverge -> pull fails

    def fake_scraper(argv):
        (repo / "domains/com/example/tos.md").write_text("scraped terms\n")
        return 0

    monkeypatch.setattr(auto_update, "run_scraper", fake_scraper)
    rc = auto_update.main(["--repo", str(repo), "--branch", "main", "--no-push"])
    assert rc == 0  # pull failure did not fail the run
    assert "Detected updates to com.example" in local_log(repo, "main")
    assert "remote advance" not in local_log(repo, "main")  # pull was aborted


def test_main_no_pull_skips_pull(repo, remote, monkeypatch):
    monkeypatch.setattr(auto_update, "run_scraper", lambda argv: 0)

    def boom(*a, **k):
        raise AssertionError("pull_updates must not be called with --no-pull")

    monkeypatch.setattr(auto_update, "pull_updates", boom)
    rc = auto_update.main(["--repo", str(repo), "--branch", "main", "--no-pull"])
    assert rc == 0
