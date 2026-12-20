#!/usr/bin/env bash
set -euo pipefail; umask 077; cd "$(dirname "$0")/.."
DATA_DIR=$(awk -F= '$1 == "GUNJON_HOST_DATA_DIR" { sub(/^[^=]*=/, ""); print; found++ } END { if (found != 1) exit 1 }' .env)
if [[ "$DATA_DIR" != /* ]]; then echo "GUNJON_HOST_DATA_DIR must be an absolute path" >&2; exit 1; fi
D=backups/$(date +%F_%H%M); mkdir -p "$D"
chmod 700 backups "$D"
docker compose -p gunjon exec -T db sh -c 'exec mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction "$MYSQL_DATABASE"' | gzip > "$D/db.sql.gz"
tar czf "$D/data.tar.gz" -C "$DATA_DIR" .
cp .env "$D/env.backup"; chmod 600 "$D/env.backup"
find backups -maxdepth 1 -mtime +14 -type d -exec rm -rf {} + 2>/dev/null || true
echo "Backup saved in $D (keep .env safe: without FERNET_KEY, bot tokens cannot be decrypted)"
