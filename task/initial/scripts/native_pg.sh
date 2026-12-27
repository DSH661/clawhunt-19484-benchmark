#!/usr/bin/env bash
# Start/stop a native PostgreSQL instance (no Docker required).
set -euo pipefail

ACTION="${1:-start}"
DATADIR="${PGDATA:-/tmp/dispatch-pgdata}"
PORT="${PGPORT:-54329}"

if ! command -v pg_ctl >/dev/null 2>&1; then
  echo "pg_ctl not found; install PostgreSQL 16 and put its bin on PATH" >&2
  exit 1
fi

case "$ACTION" in
  start)
    if [ ! -d "$DATADIR" ]; then
      initdb -D "$DATADIR" -U postgres -A trust --encoding=UTF8
      echo "initialized data dir $DATADIR"
    fi
    pg_ctl -D "$DATADIR" -o "-p $PORT -c listen_addresses=127.0.0.1 -c log_statement=all -c lc_messages=C" \
      -l "$DATADIR/postgresql.log" start || pg_ctl -D "$DATADIR" status
    echo "PostgreSQL running on 127.0.0.1:$PORT (log: $DATADIR/postgresql.log)"
    ;;
  stop)
    pg_ctl -D "$DATADIR" stop
    ;;
  status)
    pg_ctl -D "$DATADIR" status
    ;;
  *)
    echo "unknown action $ACTION" >&2
    exit 1
    ;;
esac
