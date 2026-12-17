#!/usr/bin/env bash
# Daily backup of the AI Work data directory. Keeps 30 days.
# Install:  sudo cp deploy/backup.sh /etc/cron.daily/aiwork-backup && sudo chmod +x /etc/cron.daily/aiwork-backup
set -euo pipefail

DATA_DIR="${AI_WORK_TASKS_DATA_DIR:-/var/lib/ai-work}"
BACKUP_DIR="${AIWORK_BACKUP_DIR:-/var/backups/aiwork}"
KEEP_DAYS=30

if [ ! -d "$DATA_DIR" ]; then
  echo "aiwork-backup: data dir $DATA_DIR missing, nothing to do" >&2
  exit 0
fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
STAMP="$(date +%Y-%m-%d_%H%M)"
TARGET="$BACKUP_DIR/aiwork-$STAMP.tar.gz"

# users.json holds password hashes; sessions.json holds live tokens. Both stay in the archive,
# so the backup directory must be root-only (chmod 700 above).
tar -czf "$TARGET" -C "$(dirname "$DATA_DIR")" "$(basename "$DATA_DIR")"
chmod 600 "$TARGET"

# Rotate: delete archives older than KEEP_DAYS.
find "$BACKUP_DIR" -name 'aiwork-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
echo "aiwork-backup: wrote $TARGET ($(du -h "$TARGET" | cut -f1))"
