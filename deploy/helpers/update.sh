#!/usr/bin/env bash
# Update Keel to the latest code on its branch (keeps data, password and token).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
BRANCH=$(git -C /opt/keel rev-parse --abbrev-ref HEAD)
/usr/local/bin/keel-backup
BRANCH=$BRANCH bash /opt/keel/deploy/install.sh
