#!/usr/bin/env bash
# Make a new MCP token (the old one stops working; reconnect your AI tools).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
umask 077
openssl rand -hex 24 > /etc/keel/mcp-token
BRANCH=$(git -C /opt/keel rev-parse --abbrev-ref HEAD) bash /opt/keel/deploy/install.sh >/dev/null
echo "New token set. Connection details:"
cat /etc/keel/credentials.txt
