#!/usr/bin/env bash
# Seed the 10 skill-pipe functions into OpenWebUI's webui.db.
#
# Called by the openwebui container's entrypoint (overridden in docker-compose.yml)
# on every start. Waits up to 60s for the function table to exist (created by
# OpenWebUI's lifespan on first boot), then runs the Python seeder.
#
# Idempotent: re-runs DELETE all prior rows and re-insert from /app/backend/data/functions/.

set -euo pipefail

SEED_PY="/app/seed_functions.py"

if [ ! -f "$SEED_PY" ]; then
  echo "[seed_functions.sh] $SEED_PY missing — skipping seed." >&2
  exit 0
fi

echo "[seed_functions.sh] seeding OpenWebUI skill-pipe functions..."
python "$SEED_PY" || {
  rc=$?
  echo "[seed_functions.sh] seed failed (rc=$rc) — continuing startup." >&2
  exit 0
}
