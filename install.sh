#!/usr/bin/env bash
# GunJon Hosting installer. Uses its own directory, compose project "gunjon", and database.
set -euo pipefail
cd "$(dirname "$0")"
PROJECT_DIR=$(pwd -P)
if [[ ! "$PROJECT_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
  echo "Install the project in a simple path without spaces or shell-special characters (for example /opt/mac-bot-hosting)." >&2
  exit 1
fi
if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run this installer as root: sudo bash ./install.sh" >&2
  exit 1
fi
command -v systemctl >/dev/null || { echo "systemd is required on the Ubuntu server"; exit 1; }
command -v docker >/dev/null || { echo "Docker not found"; exit 1; }
command -v git >/dev/null || { echo "git not found; install it with apt-get install git"; exit 1; }
command -v flock >/dev/null || { echo "flock not found; install util-linux"; exit 1; }
docker compose version >/dev/null || { echo "Docker Compose v2 plugin required"; exit 1; }
systemctl enable --now docker
if [ ! -f .env ]; then
  DBP=$(openssl rand -hex 16); ROOTP=$(openssl rand -hex 16); ADMINP=$(openssl rand -hex 24)
  read -rp "Admin email: " AEMAIL
  read -rp "Local port for the HTTPS reverse proxy [8808]: " PORT; PORT=${PORT:-8808}
  read -rp "GitHub repository URL [https://github.com/arkabarua69/mac-bot-hosting.git]: " DEPLOY_REPO_URL
  DEPLOY_REPO_URL=${DEPLOY_REPO_URL:-https://github.com/arkabarua69/mac-bot-hosting.git}
  read -rp "GitHub deployment branch [main]: " DEPLOY_BRANCH
  DEPLOY_BRANCH=${DEPLOY_BRANCH:-main}
  DEPLOY_WEBHOOK_SECRET=$(openssl rand -hex 32)
  if ! [[ "$AEMAIL" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]]; then
    echo "Enter a valid admin email address" >&2
    exit 1
  fi
  if ! [[ "$PORT" =~ ^[0-9]{1,5}$ ]] || ((10#$PORT < 1 || 10#$PORT > 65535)); then
    echo "Port must be a number from 1 to 65535" >&2
    exit 1
  fi
  DATA=${GUNJON_HOST_DATA_DIR:-$(pwd)/data}
  if [[ ! "$DATA" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
    echo "Choose a simple absolute Linux path for the data directory" >&2
    exit 1
  fi
  cat > .env <<ENV
GUNJON_PORT=$PORT
GUNJON_BIND_IP=127.0.0.1
GUNJON_DATA_DIR=/data
GUNJON_HOST_DATA_DIR=$DATA
MYSQL_ROOT_PASSWORD=$ROOTP
MYSQL_DATABASE=gunjon
MYSQL_USER=gunjon
MYSQL_PASSWORD=$DBP
DATABASE_URL=mysql+aiomysql://gunjon:$DBP@db:3306/gunjon
JWT_SECRET=$(openssl rand -hex 48)
JWT_EXPIRE_MINUTES=60
FERNET_KEY=$(openssl rand -base64 32 | tr '+/' '-_')
DOCKER_HOST=tcp://dockerproxy:2375
BOT_NETWORK=gunjon_bots
BOT_IMAGE_PYTHON=gunjon/runner-python:latest
BOT_IMAGE_NODE=gunjon/runner-node:latest
EMAIL_VERIFICATION=false
ADMIN_EMAIL=$AEMAIL
ADMIN_PASSWORD=$ADMINP
DEPLOY_REPO_URL=$DEPLOY_REPO_URL
DEPLOY_BRANCH=$DEPLOY_BRANCH
DEPLOY_WEBHOOK_PORT=9001
DEPLOY_WEBHOOK_SECRET=$DEPLOY_WEBHOOK_SECRET
ENV
  echo ">>> Admin login: $AEMAIL / $ADMINP   (saved in .env)"
  echo ">>> GitHub webhook secret: $DEPLOY_WEBHOOK_SECRET"
fi
grep -q '^DEPLOY_REPO_URL=' .env || echo "DEPLOY_REPO_URL=https://github.com/arkabarua69/mac-bot-hosting.git" >> .env
grep -q '^DEPLOY_BRANCH=' .env || echo "DEPLOY_BRANCH=main" >> .env
grep -q '^DEPLOY_WEBHOOK_PORT=' .env || echo "DEPLOY_WEBHOOK_PORT=9001" >> .env
if ! grep -q '^DEPLOY_WEBHOOK_SECRET=' .env; then
  DEPLOY_WEBHOOK_SECRET=$(openssl rand -hex 32)
  echo "DEPLOY_WEBHOOK_SECRET=$DEPLOY_WEBHOOK_SECRET" >> .env
  echo ">>> GitHub webhook secret: $DEPLOY_WEBHOOK_SECRET"
fi
chmod 600 .env

read_env_value() {
  awk -F= -v key="$1" '$1 == key { sub(/^[^=]*=/, ""); print; found++ } END { if (found != 1) exit 1 }' .env
}

if ! GUNJON_DATA_DIR=$(read_env_value GUNJON_DATA_DIR) ||
   ! DATA_DIR=$(read_env_value GUNJON_HOST_DATA_DIR) ||
   ! PORT=$(read_env_value GUNJON_PORT); then
  echo "The .env file is missing required deployment settings or contains duplicate keys." >&2
  exit 1
fi
if [[ "$GUNJON_DATA_DIR" != "/data" || ! "$DATA_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
  echo "Invalid production data paths. Set GUNJON_DATA_DIR=/data and GUNJON_HOST_DATA_DIR to an absolute Linux path; do not replace existing production secrets." >&2
  exit 1
fi
DATA_DIR=$(realpath -m -- "$DATA_DIR")
case "$DATA_DIR" in
  /|/bin|/boot|/dev|/etc|/home|/lib|/lib64|/media|/mnt|/opt|/proc|/root|/run|/sbin|/srv|/sys|/tmp|/usr|/var)
    echo "The data directory must be a dedicated application directory, not a system directory." >&2
    exit 1
    ;;
esac
if [[ "$DATA_DIR" == "$PROJECT_DIR" || "$PROJECT_DIR" == "$DATA_DIR/"* ]]; then
  echo "The data directory must not be the project directory or one of its parent directories." >&2
  exit 1
fi
if ! [[ "$PORT" =~ ^[0-9]{1,5}$ ]] || ((10#$PORT < 1 || 10#$PORT > 65535)); then
  echo "GUNJON_PORT must be a number from 1 to 65535" >&2
  exit 1
fi
mkdir -p "$DATA_DIR/bots" backups
chown -R 1000:1000 "$DATA_DIR"
docker build -t gunjon/runner-python:latest runners/python
docker build -t gunjon/runner-node:latest runners/node
docker compose -p gunjon up -d --build
DOCKER_BIN=$(command -v docker)
cat > /etc/systemd/system/mac-bot-hosting.service <<UNIT
[Unit]
Description=Mac Bot Hosting containers
Requires=docker.service
After=docker.service

[Service]
Type=oneshot
RemainAfterExit=yes
WorkingDirectory=$PROJECT_DIR
ExecStartPre=$DOCKER_BIN compose -p gunjon config --quiet
ExecStart=$DOCKER_BIN compose -p gunjon up -d
ExecStop=$DOCKER_BIN compose -p gunjon stop
TimeoutStartSec=0

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now mac-bot-hosting.service
chmod 750 deploy/redeploy.sh
sed "s|__PROJECT_DIR__|$PROJECT_DIR|g" deploy/mac-bot-hosting-deploy.service > /etc/systemd/system/mac-bot-hosting-deploy.service
systemctl daemon-reload
systemctl enable --now mac-bot-hosting-deploy.service
echo "Mac Bot Hosting is running in the background."
echo "Local reverse-proxy upstream: http://127.0.0.1:$PORT"
echo "Service status: systemctl status mac-bot-hosting"
echo "Logs: docker compose -p gunjon logs -f --tail=100"
