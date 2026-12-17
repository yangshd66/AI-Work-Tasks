#!/usr/bin/env bash
# Push the current code to the server over SSH (key-based, host alias "aiwork" in ~/.ssh/config).
#
#   bash deploy/push.sh            # upload + restart + health check
#   bash deploy/push.sh --dry-run  # only build the archive
#
# Data on the server (/var/lib/ai-work) is never touched.
set -euo pipefail
cd "$(dirname "$0")/.."

HOST="${AIWORK_SSH_HOST:-aiwork}"
REMOTE_DIR=/opt/ai-work
DATA_DIR=/var/lib/ai-work
PUBLIC_ORIGIN="${AIWORK_PUBLIC_ORIGIN:-http://123.57.160.187:8765}"

echo "==> packing"
tar --exclude='.git' --exclude='.venv' --exclude='desktop/dist' --exclude='__pycache__' \
    --exclude='.local' --exclude='.workbuddy' --exclude='.DS_Store' \
    -czf /tmp/aiwork.tar.gz .
[ "${1:-}" = "--dry-run" ] && { ls -lh /tmp/aiwork.tar.gz; exit 0; }

echo "==> uploading to $HOST"
scp -q /tmp/aiwork.tar.gz "$HOST:/root/aiwork.tar.gz"

echo "==> restarting"
# The script is piped to bash so pkill never matches an ssh command line containing the pattern.
ssh "$HOST" REMOTE_DIR="$REMOTE_DIR" DATA_DIR="$DATA_DIR" PUBLIC_ORIGIN="$PUBLIC_ORIGIN" 'bash -s' <<'REMOTE'
set -e
tar -xzf /root/aiwork.tar.gz -C "$REMOTE_DIR" 2>/dev/null
# Prefer systemd when installed; fall back to nohup for first-time setups.
if systemctl list-unit-files aiwork.service >/dev/null 2>&1 && systemctl list-unit-files aiwork.service | grep -q aiwork; then
  systemctl restart aiwork
else
  for pid in $(pgrep -f "^$REMOTE_DIR/.venv/bin/python -m ai_work_tasks"); do kill "$pid" || true; done
  sleep 1
  nohup "$REMOTE_DIR/.venv/bin/python" -m ai_work_tasks --data-dir "$DATA_DIR" \
    --host 0.0.0.0 --port 8765 --public-origin "$PUBLIC_ORIGIN" > /var/log/aiwork.log 2>&1 &
fi
sleep 2
echo "--- health: $(curl -s http://127.0.0.1:8765/api/auth/me | head -c 40)"
echo "--- accounts: $(python3 -c "import json;print(len(json.load(open('$DATA_DIR/users.json'))['users']))" 2>/dev/null || echo 0)"
REMOTE
echo "==> done"
