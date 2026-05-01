#!/bin/bash

set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
DB_FILE="$PROJECT_DIR/app.db"
BACKUP_DIR="$PROJECT_DIR/backups"

mkdir -p "$BACKUP_DIR"

if [ ! -f "$DB_FILE" ]; then
  echo "❌ app.db not found"
  exit 1
fi

TIMESTAMP="$(date +"%Y-%m-%d_%H-%M-%S")"
BACKUP_FILE="$BACKUP_DIR/app_$TIMESTAMP.db"

cp "$DB_FILE" "$BACKUP_FILE"

echo "✅ Backup created:"
echo "$BACKUP_FILE"
find "$BACKUP_DIR" -name "app_*.db" -type f -mtime +7 -delete
