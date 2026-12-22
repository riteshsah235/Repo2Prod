#!/bin/sh
# Prepare the data folder, apply migrations, then start the API or a standalone worker.
set -eu

DATA_DIR="${DATA_DIR:-/data}"
mkdir -p "$DATA_DIR/workspaces" "$DATA_DIR/artifacts" "$DATA_DIR/db"
# Sandboxed code may enter its own workspace but must never list other jobs or read artifacts.
chmod 711 "$DATA_DIR" "$DATA_DIR/workspaces"
chmod 700 "$DATA_DIR/artifacts" "$DATA_DIR/db"

cd /app

case "${1:-api}" in
  api)
    # Migrations run inside the server process: one Python start-up instead of two, which
    # matters on a 0.1 CPU free instance waking from sleep.
    export MIGRATE_ON_START=1
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
    ;;
  worker)
    alembic upgrade head
    exec python -m app.worker
    ;;
  *)
    exec "$@"
    ;;
esac
