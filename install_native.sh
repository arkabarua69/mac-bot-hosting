#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run as root: sudo bash ./install_native.sh" >&2
  exit 1
fi

cd "$(dirname "$0")"
PROJECT_DIR=$(pwd -P)
APP_DIR=/opt/mac-bot-hosting

apt-get update
apt-get install -y software-properties-common ca-certificates git nodejs npm rsync curl haproxy

PYTHON_BIN=""
for candidate in python3.12 python3.11 python3.10; do
  if command -v "$candidate" >/dev/null 2>&1; then
    PYTHON_BIN=$(command -v "$candidate")
    break
  fi
done

if [[ -z "$PYTHON_BIN" ]]; then
  if ! apt-get install -y python3.12 python3.12-venv python3-pip; then
    add-apt-repository -y ppa:deadsnakes/ppa
    apt-get update
    apt-get install -y python3.12 python3.12-venv python3-pip
  fi
  PYTHON_BIN=$(command -v python3.12)
fi

"$PYTHON_BIN" -m pip --version >/dev/null 2>&1 || apt-get install -y python3-pip

for required in backend frontend db run_native.py deploy/mac-bot-hosting-native.service; do
  [[ -e "$PROJECT_DIR/$required" ]] || { echo "Missing required project path: $required" >&2; exit 1; }
done

mkdir -p "$APP_DIR"
rsync -a --delete \
  --exclude '.git' \
  --exclude '.env' \
  --exclude 'data' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  "$PROJECT_DIR/" "$APP_DIR/"
mkdir -p "$APP_DIR/data"

if [[ ! -f "$APP_DIR/.env" ]]; then
  read -rp "Admin email: " ADMIN_EMAIL
  read -rsp "Admin password (minimum 8 characters): " ADMIN_PASSWORD
  echo
  [[ ${#ADMIN_PASSWORD} -ge 8 ]] || { echo "Admin password must be at least 8 characters" >&2; exit 1; }
  cat > "$APP_DIR/.env" <<ENV
PROCESS_BACKEND=native
GUNJON_BIND_IP=0.0.0.0
GUNJON_PORT=8809
GUNJON_DATA_DIR=$APP_DIR/data
GUNJON_HOST_DATA_DIR=$APP_DIR/data
ADMIN_EMAIL=$ADMIN_EMAIL
ADMIN_PASSWORD=$ADMIN_PASSWORD
FRONTEND_DIR=$APP_DIR/frontend
ENV
  chmod 600 "$APP_DIR/.env"
fi

set_env_value() {
  local key=$1
  local value=$2
  if grep -q "^${key}=" "$APP_DIR/.env"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$APP_DIR/.env"
  else
    echo "${key}=${value}" >> "$APP_DIR/.env"
  fi
}
set_env_value PROCESS_BACKEND native
set_env_value GUNJON_BIND_IP 0.0.0.0
set_env_value GUNJON_PORT 8809
set_env_value GUNJON_DATA_DIR "$APP_DIR/data"
set_env_value GUNJON_HOST_DATA_DIR "$APP_DIR/data"
set_env_value FRONTEND_DIR "$APP_DIR/frontend"
chmod 600 "$APP_DIR/.env"

rm -rf "$APP_DIR/.venv"
"$PYTHON_BIN" -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade pip
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/backend/requirements.txt"
cp "$PROJECT_DIR/deploy/mac-bot-hosting-native.service" /etc/systemd/system/mac-bot-hosting.service
cat > /etc/haproxy/haproxy.cfg <<'HAPROXY'
global
    log /dev/log local0
    maxconn 4096

defaults
    log global
    mode http
    option httplog
    timeout connect 5s
    timeout client 60s
    timeout server 60s

frontend mac_bot_public
    bind 0.0.0.0:8808
    default_backend mac_bot_app

backend mac_bot_app
    option httpchk GET /healthz
    http-check expect status 200
    server app-backend 0.0.0.0:8809 check
HAPROXY
haproxy -c -f /etc/haproxy/haproxy.cfg

systemctl daemon-reload
systemctl enable --now mac-bot-hosting
systemctl enable --now haproxy

sleep 3

for _ in $(seq 1 30); do
  if curl --noproxy '*' -fsS "http://0.0.0.0:8808/healthz" >/dev/null; then
    echo "Native app and load balancer installed."
    echo "Check: systemctl status mac-bot-hosting haproxy"
    echo "Open: http://<VPS_PUBLIC_IP>:8808"
    exit 0
  fi
  sleep 2
done

echo "Load balancer/app did not become healthy." >&2
echo "Check: sudo systemctl status mac-bot-hosting haproxy" >&2
echo "Logs: sudo journalctl -u mac-bot-hosting -n 100" >&2
exit 1
