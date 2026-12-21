#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run as root: sudo bash ./install_native.sh" >&2
  exit 1
fi

cd "$(dirname "$0")"
PROJECT_DIR=$(pwd -P)
APP_DIR=/opt/mac-bot-hosting

for source_file in /etc/apt/sources.list.d/*deadsnakes*; do
  [[ -e "$source_file" ]] && rm -f "$source_file"
done
while read -r source_file; do
  [[ -n "$source_file" ]] && rm -f "$source_file"
done < <(grep -rl "ppa.launchpadcontent.net/deadsnakes" /etc/apt/sources.list.d 2>/dev/null || true)
apt-get update
apt-get install -y software-properties-common ca-certificates git nodejs npm rsync curl haproxy

PYTHON_VERSION=3.12
UV_BIN=/usr/local/bin/uv
if [[ ! -x "$UV_BIN" ]]; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
fi
"$UV_BIN" python install "$PYTHON_VERSION"
PYTHON_BIN=$("$UV_BIN" python find "$PYTHON_VERSION")
[[ -n "$PYTHON_BIN" ]] || { echo "Could not locate managed Python $PYTHON_VERSION" >&2; exit 1; }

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
sed -i '/^DATABASE_URL=/d' "$APP_DIR/.env"
chmod 600 "$APP_DIR/.env"

rm -rf "$APP_DIR/.venv"
"$UV_BIN" venv --python "$PYTHON_BIN" "$APP_DIR/.venv"
"$UV_BIN" pip install --python "$APP_DIR/.venv/bin/python" --upgrade pip
"$UV_BIN" pip install --python "$APP_DIR/.venv/bin/python" -r "$APP_DIR/backend/requirements.txt"
systemctl stop mac-bot-hosting.service 2>/dev/null || true
if [[ -f /etc/systemd/system/mac-bot-hosting.service ]]; then
  cp -a /etc/systemd/system/mac-bot-hosting.service "/etc/systemd/system/mac-bot-hosting.service.backup.$(date +%s)"
fi
install -m 0644 "$PROJECT_DIR/deploy/mac-bot-hosting-native.service" /etc/systemd/system/mac-bot-hosting.service
grep -q "ExecStart=.*/opt/mac-bot-hosting/.venv/bin/python /opt/mac-bot-hosting/run_native.py" /etc/systemd/system/mac-bot-hosting.service ||
  { echo "Native systemd unit was not installed correctly" >&2; exit 1; }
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
    server app-backend 127.0.0.1:8809 check
HAPROXY
haproxy -c -f /etc/haproxy/haproxy.cfg

systemctl daemon-reload
systemctl enable mac-bot-hosting haproxy
systemctl restart mac-bot-hosting
systemctl restart haproxy

if command -v ufw >/dev/null 2>&1; then
  ufw allow 8808/tcp comment 'Mac Bot Hosting load balancer'
fi

sleep 3

for _ in $(seq 1 30); do
  if curl --noproxy '*' -fsS "http://127.0.0.1:8808/healthz" >/dev/null; then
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
