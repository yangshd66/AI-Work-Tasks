#!/usr/bin/env bash
# One-shot server installer for AI Work on Debian 12 / Ubuntu 22.04+.
#
#   sudo bash deploy/setup.sh ai.example.com [admin_account] [admin_password]
#
# Idempotent: safe to re-run after updating the code (it restarts the service).
# What it does:
#   1. installs Python 3 + venv + Caddy
#   2. creates the 'aiwork' system user and /opt/ai-work (or reuses an existing checkout)
#   3. installs dependencies into /opt/ai-work/.venv
#   4. creates the first admin account if none exists yet
#   5. installs the systemd unit and Caddyfile, enables both, opens the firewall
set -euo pipefail

DOMAIN="${1:-}"
ADMIN_ACCOUNT="${2:-admin}"
ADMIN_PASSWORD="${3:-}"
APP_DIR=/opt/ai-work
DATA_DIR=/var/lib/ai-work
SERVICE_USER=aiwork
APP_PORT=8765

if [ "$(id -u)" -ne 0 ]; then
  echo "请用 root 运行：sudo bash $0 $*" >&2
  exit 1
fi
if [ -z "$DOMAIN" ]; then
  echo "用法：sudo bash $0 <域名> [管理员账号] [管理员密码]" >&2
  echo "示例：sudo bash $0 ai.example.com boss 'MyStrongPass!'" >&2
  exit 1
fi
if [ -z "$ADMIN_PASSWORD" ] && [ ! -f "$DATA_DIR/users.json" ]; then
  read -r -s -p "为管理员 $ADMIN_ACCOUNT 设置密码（至少 8 位）：" ADMIN_PASSWORD; echo
fi

log() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }

log "1/6 安装系统依赖"
export DEBIAN_FRONTEND=noninteractive
if command -v apt-get >/dev/null; then
  apt-get update -qq
  apt-get install -y -qq python3 python3-venv python3-pip git curl debian-keyring debian-archive-keyring apt-transport-https >/dev/null
  if ! command -v caddy >/dev/null; then
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
      | tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
    apt-get update -qq && apt-get install -y -qq caddy >/dev/null
  fi
else
  echo "仅支持 Debian/Ubuntu（apt）。" >&2; exit 1
fi

log "2/6 创建服务用户与目录"
if ! id "$SERVICE_USER" >/dev/null 2>&1; then
  useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
fi
mkdir -p "$DATA_DIR" "$APP_DIR"
chown "$SERVICE_USER:$SERVICE_USER" "$DATA_DIR"
chmod 700 "$DATA_DIR"

log "3/6 部署代码"
if [ -d "$APP_DIR/.git" ]; then
  echo "检测到已有代码，跳过（如需更新请手动 git pull）"
elif [ -f "$(dirname "$0")/../ai_work_tasks/__main__.py" ]; then
  # Running from a checkout: copy it to the app dir.
  rsync -a --delete --exclude '.git' --exclude '.venv' --exclude 'desktop/dist' --exclude '__pycache__' \
    "$(dirname "$0")/../" "$APP_DIR/"
else
  echo "请在项目仓库根目录运行此脚本，或先手动克隆代码到 $APP_DIR。" >&2; exit 1
fi
chown -R "$SERVICE_USER:$SERVICE_USER" "$APP_DIR"
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  sudo -u "$SERVICE_USER" python3 -m venv "$APP_DIR/.venv"
fi
# Runtime uses the Python standard library only; pip step kept for future deps.
sudo -u "$SERVICE_USER" "$APP_DIR/.venv/bin/python" -m pip install -q --upgrade pip >/dev/null 2>&1 || true

log "4/6 初始化管理员账号"
if [ -f "$DATA_DIR/users.json" ]; then
  echo "已存在用户数据，跳过（不覆盖现有账号）"
else
  if [ "${#ADMIN_PASSWORD}" -lt 8 ]; then
    echo "密码至少 8 位。" >&2; exit 1
  fi
  sudo -u "$SERVICE_USER" "$APP_DIR/.venv/bin/python" -m ai_work_tasks \
    --data-dir "$DATA_DIR" --init-admin "$ADMIN_ACCOUNT" "$ADMIN_PASSWORD"
fi

log "5/6 配置 systemd 与 Caddy"
sed "s/__DOMAIN__/$DOMAIN/g" "$APP_DIR/deploy/aiwork.service" > /etc/systemd/system/aiwork.service
sed "s/__DOMAIN__/$DOMAIN/g" "$APP_DIR/deploy/Caddyfile" > /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable --now aiwork
systemctl enable --now caddy
systemctl restart aiwork
systemctl reload caddy || systemctl restart caddy

log "6/6 防火墙与备份"
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q active; then
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  echo "ufw 已放行 80/443（8765 端口不对外开放，仅经 Caddy 转发）"
fi
if [ -d /etc/cron.daily ]; then
  cp "$APP_DIR/deploy/backup.sh" /etc/cron.daily/aiwork-backup
  chmod 700 /etc/cron.daily/aiwork-backup
  echo "每日备份已安装到 /var/backups/aiwork（保留 30 天）"
fi

# Wait for the app to answer, then report.
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS -H "Host: $DOMAIN" "http://127.0.0.1:$APP_PORT/api/auth/me" >/dev/null 2>&1; then break; fi
  sleep 1
done

cat <<EOF

部署完成。

  访问地址：https://$DOMAIN
  管理员：  $ADMIN_ACCOUNT
  数据目录：$DATA_DIR（每日自动备份到 /var/backups/aiwork）
  日志：    journalctl -u aiwork -f

常用命令：
  systemctl restart aiwork     # 更新代码后重启
  systemctl status aiwork      # 查看状态
  journalctl -u aiwork -e      # 看最近日志

下一步：
  1. 浏览器打开 https://$DOMAIN，用管理员账号登录
  2. 在「用户管理」确认团队账号，或让成员自行注册
  3. 在「公司设置」填写禅道地址等公司级配置
EOF
