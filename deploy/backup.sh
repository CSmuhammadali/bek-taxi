#!/usr/bin/env bash
# Daily database + media backup. Keeps the last $KEEP_DAYS days.
# Installed into cron by setup-server.sh; safe to run by hand.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/bektaxi}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/bektaxi}"
KEEP_DAYS="${KEEP_DAYS:-14}"
COMPOSE=(docker compose -f "$APP_DIR/deploy/docker-compose.prod.yml" --env-file "$APP_DIR/.env")

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
stamp="$(date +%Y%m%d-%H%M%S)"

"${COMPOSE[@]}" exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
  > "$BACKUP_DIR/db-$stamp.dump"
"${COMPOSE[@]}" exec -T app tar -C /data -czf - media > "$BACKUP_DIR/media-$stamp.tar.gz"

find "$BACKUP_DIR" -type f \( -name 'db-*.dump' -o -name 'media-*.tar.gz' \) -mtime +"$KEEP_DAYS" -delete
echo "backup ok: $BACKUP_DIR/db-$stamp.dump"
