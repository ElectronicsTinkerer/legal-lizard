#!/usr/bin/env bash
# Install the Legal Lizard systemd timer+service for an existing service account.
#
# Usage:
#   sudo ./install.sh --user legal-lizard --repo /opt/legal-lizard \
#       [--python /usr/bin/python3] [--git-name "Legal Lizard"] \
#       [--git-email "legal-lizard@localhost"] [--branch nightly-runner] \
#       [--user-units] [--no-venv]
#
# By default a virtualenv is created at <repo>/.venv (as the service account) with
# scripts/requirements.txt installed into it, and the service uses that venv's
# python. Pass --no-venv to use --python directly instead.
#
# --user must be an EXISTING account; this script fails if it does not exist.
# The account needs an SSH key authorized for git@github.com (push access);
# this script only warns if that key cannot reach GitHub.
set -euo pipefail

USER_NAME=""
REPO=""
PYTHON=""
GIT_NAME="Legal Lizard"
GIT_EMAIL="legal-lizard@localhost"
BRANCH="nightly-runner"
USER_UNITS=0
NO_VENV=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --user) USER_NAME="${2:?--user needs a value}"; shift 2 ;;
        --repo) REPO="${2:?--repo needs a value}"; shift 2 ;;
        --python) PYTHON="${2:?--python needs a value}"; shift 2 ;;
        --git-name) GIT_NAME="${2:?}"; shift 2 ;;
        --git-email) GIT_EMAIL="${2:?}"; shift 2 ;;
        --branch) BRANCH="${2:?--branch needs a value}"; shift 2 ;;
        --user-units) USER_UNITS=1; shift ;;
        --no-venv) NO_VENV=1; shift ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

[[ -n "$USER_NAME" ]] || { echo "error: --user is required" >&2; exit 2; }
[[ -n "$REPO" ]] || { echo "error: --repo is required" >&2; exit 2; }

# The service account must already exist.
if ! id -u "$USER_NAME" >/dev/null 2>&1; then
    echo "error: service account '$USER_NAME' does not exist; create it first, e.g.:" >&2
    echo "  sudo useradd --system --home-dir $REPO --shell /usr/sbin/nologin $USER_NAME" >&2
    exit 1
fi

REPO=$(readlink -f "$REPO")
[[ -d "$REPO/.git" ]] || { echo "error: $REPO is not a git repository" >&2; exit 1; }
PYTHON=${PYTHON:-$(command -v python3)}
[[ -x "$PYTHON" ]] || { echo "error: python not found at $PYTHON" >&2; exit 1; }
# The scraper needs Python >= 3.13 (Path.read_text/write_text newline= support).
PY_VER=$("$PYTHON" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
PY_MAJOR=${PY_VER%%.*}; PY_MINOR=${PY_VER##*.}
if [[ "$PY_MAJOR" -lt 3 ]] || { [[ "$PY_MAJOR" -eq 3 ]] && [[ "$PY_MINOR" -lt 13 ]]; }; then
    echo "error: $PYTHON is $PY_VER, but Legal Lizard requires Python >= 3.13" >&2
    exit 1
fi

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# All repo-touching git commands below run AS the service account via runuser, so
# files git writes (e.g. .git/config) stay owned by that account. No safe.directory
# entry is needed: git always trusts repositories owned by the invoking user, and
# the installer itself never runs git against the repo as root.
if [[ $USER_UNITS -eq 1 ]]; then
    GIT_AS=(git)
else
    GIT_AS=(runuser -u "$USER_NAME" -- git)
fi

# Repo-local git identity: the service account has no global git config.
"${GIT_AS[@]}" -C "$REPO" config user.name "$GIT_NAME"
"${GIT_AS[@]}" -C "$REPO" config user.email "$GIT_EMAIL"

# Everything below that touches the repo runs as the service account.
if [[ $USER_UNITS -eq 1 ]]; then
    RUN_AS=()
else
    RUN_AS=(runuser -u "$USER_NAME" --)
fi

# Virtualenv with the scraper's dependencies, created and owned by the service
# account so the timer can use it without root.
if [[ $NO_VENV -eq 0 ]]; then
    VENV="$REPO/.venv"
    "${RUN_AS[@]}" "$PYTHON" -m venv "$VENV"
    "${RUN_AS[@]}" "$VENV/bin/python" -m pip install --upgrade pip
    "${RUN_AS[@]}" "$VENV/bin/python" -m pip install -r "$REPO/scripts/requirements.txt"
    PYTHON="$VENV/bin/python"
    echo "created venv at $VENV and installed scripts/requirements.txt"
fi

if [[ $USER_UNITS -eq 1 ]]; then
    UNIT_DIR="$HOME/.config/systemd/user"
    SYSTEMCTL="systemctl --user"
else
    [[ $EUID -eq 0 ]] || { echo "error: system install needs root (or use --user-units)" >&2; exit 1; }
    UNIT_DIR="/etc/systemd/system"
    SYSTEMCTL="systemctl"
fi
mkdir -p "$UNIT_DIR"

for unit in legal-lizard.service legal-lizard.timer; do
    sed -e "s|@SERVICE_USER@|$USER_NAME|g" \
        -e "s|@REPO@|$REPO|g" \
        -e "s|@PYTHON@|$PYTHON|g" \
        -e "s|@BRANCH@|$BRANCH|g" \
        "$SCRIPT_DIR/$unit" > "$UNIT_DIR/$unit"
done
echo "installed units to $UNIT_DIR"

# Push uses the SSH remote, so the service account needs a working key.
# Use `runuser -u <user> --` (not `sudo -u <user>`) because sudo runs the command
# through the account's login shell, which is /usr/sbin/nologin for the system
# account we recommend — that would make the check fail even with a valid key.
# runuser execs ssh directly, and ssh finds the key via the account's passwd home.
if command -v ssh >/dev/null 2>&1; then
    if [[ $USER_UNITS -eq 1 ]]; then
        SSH_AS=(ssh)  # user units run as the invoking user
    elif command -v runuser >/dev/null 2>&1; then
        SSH_AS=(runuser -u "$USER_NAME" -- ssh)
    else
        SSH_AS=(sudo -u "$USER_NAME" -s /bin/sh -c 'exec ssh "$@"' ssh)
    fi
    # GitHub answers `ssh -T git@github.com` with "successfully authenticated, but
    # GitHub does not provide shell access" and exit code 1 even on SUCCESS, so
    # match the message instead of relying on the exit status.
    SSH_OUT=$("${SSH_AS[@]}" -o BatchMode=yes -o ConnectTimeout=10 -T git@github.com 2>&1 || true)
    if grep -qi "successfully authenticated" <<<"$SSH_OUT"; then
        echo "SSH auth to git@github.com OK for $USER_NAME"
    else
        echo "WARNING: $USER_NAME cannot SSH to git@github.com (BatchMode)." >&2
        echo "         Output was: $SSH_OUT" >&2
        echo "         Push will fail until an authorized key is in ~$USER_NAME/.ssh" >&2
        echo "         (ssh finds it via the account's home directory, not \$HOME)." >&2
    fi
fi

$SYSTEMCTL daemon-reload
$SYSTEMCTL enable --now legal-lizard.timer
echo "enabled legal-lizard.timer (daily 06:00, persistent)"
$SYSTEMCTL list-timers legal-lizard.timer --no-pager || true
