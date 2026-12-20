#!/usr/bin/env bash
# Switch to your own domain: point its DNS A record at this server first, then
#   sudo business-agents-set-domain agents.example.com [you@example.com]
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo." >&2; exit 1; }
[[ -n ${1:-} ]] || { echo "Usage: business-agents-set-domain <domain> [acme-email]" >&2; exit 1; }
DOMAIN=$1 ACME_EMAIL=${2:-} BRANCH=$(git -C /opt/business-agents rev-parse --abbrev-ref HEAD) \
  bash /opt/business-agents/deploy/install.sh
