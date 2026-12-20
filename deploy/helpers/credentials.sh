#!/usr/bin/env bash
# Show the dashboard password, MCP token and connector URL.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
cat /etc/business-agents/credentials.txt
