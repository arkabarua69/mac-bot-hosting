#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

DATA_DIR=${GUNJON_DATA_DIR:-data}
DB_FILE="$DATA_DIR/mac-gunjon.sqlite3"
if [[ "$DB_FILE" != /* ]]; then DB_FILE="$(pwd)/$DB_FILE"; fi
[[ -f "$DB_FILE" ]] || { echo "Database not found: $DB_FILE" >&2; exit 1; }

D=backups/$(date +%F_%H%M)
mkdir -p "$D"
chmod 700 backups "$D"
cp "$DB_FILE" "$D/mac-gunjon.sqlite3"
tar czf "$D/data.tar.gz" -C "$(dirname "$DB_FILE")" .
[[ -f .env ]] && cp .env "$D/env.backup" && chmod 600 "$D/env.backup"
echo "Backup saved in $D"
