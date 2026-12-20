#!/usr/bin/env bash
# Back up the database (consistent snapshot) and the agents/profile/packs; keep 14 days.
set -euo pipefail
DATA=/var/lib/business-agents
OUT=$DATA/backups
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$OUT"
if [[ -f $DATA/data/business-agents.db ]]; then
  sqlite3 "$DATA/data/business-agents.db" ".backup '$OUT/db-$STAMP.sqlite'"
fi
tar -czf "$OUT/files-$STAMP.tar.gz" -C "$DATA" --exclude=backups --exclude=data .
find "$OUT" -type f -mtime +14 -delete
chown -R business-agents:business-agents "$OUT"
echo "Backed up to $OUT ($STAMP)"
