#!/usr/bin/env bash
# Back up the database (consistent snapshot), the agents/profile/packs and the logs; keep 14 days.
set -euo pipefail
DATA=/var/lib/keel
OUT=$DATA/backups
STAMP=$(date +%Y%m%d-%H%M%S)
mkdir -p "$OUT"
if [[ -f $DATA/data/keel.db ]]; then
  sqlite3 "$DATA/data/keel.db" ".backup '$OUT/db-$STAMP.sqlite'"
fi
# Logs: apply retention (archive old lines), then one zip of every line, archive and log file.
if [[ -x /opt/keel/.venv/bin/keel && -f /etc/keel/env ]]; then
  (
    set -a
    # shellcheck disable=SC1091
    . /etc/keel/env
    set +a
    runuser -u keel -- /opt/keel/.venv/bin/keel logs prune >/dev/null || echo "Log prune failed (see keel logs search --level error)" >&2
    runuser -u keel -- /opt/keel/.venv/bin/keel logs backup --to "$OUT" || echo "Log backup failed" >&2
  )
fi
tar -czf "$OUT/files-$STAMP.tar.gz" -C "$DATA" --exclude=backups --exclude=data --exclude=logs/backups .
find "$OUT" -type f -mtime +14 -delete
chown -R keel:keel "$OUT"
echo "Backed up to $OUT ($STAMP)"
