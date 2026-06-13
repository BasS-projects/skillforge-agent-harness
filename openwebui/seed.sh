#!/usr/bin/env bash
# Seed OpenWebUI's webui.db before the app starts.
#
# 1. Insert the admin user + API key.
# 2. Remove legacy skill-pipe functions so they do not appear as models.
# 3. Insert the 10 native OpenWebUI skills cloned from prompts/skills/*.md.
#
# Called by the openwebui container's entrypoint (overridden in
# docker-compose.yml) on every start. Waits up to 60s for the tables to exist
# (created by OpenWebUI's lifespan on first boot). Idempotent.

set -euo pipefail

CLEANUP_FUNCS_PY="/app/cleanup_functions.py"
SEED_SKILLS_PY="/app/seed_skills.py"
SEED_USER_PY="/app/seed_user.py"

run_step() {
  local label="$1" script="$2"
  if [ ! -f "$script" ]; then
    echo "[seed.sh] $label: $script missing — skipping." >&2
    return 0
  fi
  echo "[seed.sh] $label..."
  if ! python "$script"; then
    local rc=$?
    echo "[seed.sh] $label failed (rc=$rc) — continuing startup." >&2
    return 0
  fi
}

run_step "seeding admin user + api key"  "$SEED_USER_PY"
run_step "removing legacy skill-pipe functions" "$CLEANUP_FUNCS_PY"
run_step "seeding native skills" "$SEED_SKILLS_PY"
