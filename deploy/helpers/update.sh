#!/usr/bin/env bash
# Update Business Agents to the latest code on its branch (keeps data, password and token).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
BRANCH=$(git -C /opt/business-agents rev-parse --abbrev-ref HEAD)
/usr/local/bin/business-agents-backup
BRANCH=$BRANCH bash /opt/business-agents/deploy/install.sh
