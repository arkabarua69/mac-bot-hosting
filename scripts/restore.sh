#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
B=${1:?backup directory}
DATA_DIR=${GUNJON_DATA_DIR:-data}
if [[ "$DATA_DIR" != /* ]]; then DATA_DIR="$(pwd)/$DATA_DIR"; fi
[[ -f "$B/mac-gunjon.sqlite3" ]] || { echo "Backup database not found" >&2; exit 1; }
mkdir -p "$DATA_DIR"
cp "$B/mac-gunjon.sqlite3" "$DATA_DIR/mac-gunjon.sqlite3"
if [[ -f "$B/data.tar.gz" ]]; then tar xzf "$B/data.tar.gz" -C "$DATA_DIR"; fi
echo "Restored. Restart: sudo systemctl restart mac-bot-hosting"
