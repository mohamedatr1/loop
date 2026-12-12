#!/usr/bin/env bash
# Nightly logical backup. Cron example: 0 3 * * * /path/to/loop/scripts/backup.sh
set -euo pipefail
DEST="${LOOP_BACKUP_DIR:-./backups}"
mkdir -p "$DEST"
STAMP="$(date +%Y%m%d-%H%M%S)"
loop backup create --file "$DEST/loop-backup-$STAMP.json"
# Prune backups older than 30 days (DB dump only; keep payload dir in sync separately)
find "$DEST" -name 'loop-backup-*.json' -mtime +30 -delete
echo "backup written to $DEST/loop-backup-$STAMP.json"
