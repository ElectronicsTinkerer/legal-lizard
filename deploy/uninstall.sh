#!/usr/bin/env bash
# Remove the Legal Lizard systemd units installed by install.sh.
# Usage: sudo ./uninstall.sh [--user-units]
set -euo pipefail

USER_UNITS=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --user-units) USER_UNITS=1; shift ;;
        -h|--help) sed -n '2,3p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

if [[ $USER_UNITS -eq 1 ]]; then
    UNIT_DIR="$HOME/.config/systemd/user"
    SYSTEMCTL="systemctl --user"
else
    [[ $EUID -eq 0 ]] || { echo "error: system uninstall needs root (or use --user-units)" >&2; exit 1; }
    UNIT_DIR="/etc/systemd/system"
    SYSTEMCTL="systemctl"
fi

$SYSTEMCTL disable --now legal-lizard.timer || true
rm -f "$UNIT_DIR/legal-lizard.service" "$UNIT_DIR/legal-lizard.timer"
$SYSTEMCTL daemon-reload
$SYSTEMCTL reset-failed || true
echo "removed Legal Lizard units from $UNIT_DIR"
