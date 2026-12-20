#!/usr/bin/env bash
# usage: scripts/restore.sh backups/2026-12-19_0300
set -euo pipefail; cd "$(dirname "$0")/.."; B=${1:?backup dir}
DATA_DIR=$(awk -F= '$1 == "GUNJON_HOST_DATA_DIR" { sub(/^[^=]*=/, ""); print; found++ } END { if (found != 1) exit 1 }' .env)
if [[ "$DATA_DIR" != /* ]]; then echo "GUNJON_HOST_DATA_DIR must be an absolute path" >&2; exit 1; fi
if [[ ! -d "$B" ]]; then echo "Backup directory not found: $B" >&2; exit 1; fi
if [[ ! -f "$B/db.sql.gz" ]]; then echo "Backup is missing its database archive" >&2; exit 1; fi
if [[ ! -f "$B/data.tar.gz" && ! -f "$B/bot-files.tar.gz" ]]; then echo "Backup is missing its data archive" >&2; exit 1; fi
gunzip -c "$B/db.sql.gz" | docker compose -p gunjon exec -T db sh -c 'exec mysql -uroot -p"$MYSQL_ROOT_PASSWORD" "$MYSQL_DATABASE"'
if [[ -f "$B/data.tar.gz" ]]; then
 tar xzf "$B/data.tar.gz" -C "$DATA_DIR"
elif [[ -f "$B/bot-files.tar.gz" ]]; then
 tar xzf "$B/bot-files.tar.gz" -C "$DATA_DIR"
else
 echo "Backup is missing its data archive" >&2
 exit 1
fi
chown -R 1000:1000 "$DATA_DIR"
echo "Restored. Run: docker compose -p gunjon restart api"
