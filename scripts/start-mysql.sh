#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MYSQLD="/opt/homebrew/opt/mysql/bin/mysqld"

exec "$MYSQLD" \
  --datadir="$ROOT_DIR/mysql-data" \
  --port=3307 \
  --socket="$ROOT_DIR/mysql-run/mysql.sock" \
  --pid-file="$ROOT_DIR/mysql-run/mysql.pid" \
  --bind-address=127.0.0.1
