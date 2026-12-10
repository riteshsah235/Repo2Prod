#!/bin/sh
# Prepare the data folder, apply migrations, then start the API or a standalone worker.
set -eu

DATA_DIR="${DATA_DIR:-/data}"
mkdir -p "$DATA_DIR/workspaces" "$DATA_DIR/artifacts" "$DATA_DIR/uv-cache" "$DATA_DIR/db"
# Sandboxed code may enter its own workspace but must never list other jobs or read artifacts.
chmod 711 "$DATA_DIR" "$DATA_DIR/workspaces"
chmod 700 "$DATA_DIR/artifacts" "$DATA_DIR/db"

cd /app
alembic upgrade head

case "${1:-api}" in
  api)
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
    ;;
  worker)
    exec python -m app.worker
    ;;
  *)
    exec "$@"
    ;;
esac
