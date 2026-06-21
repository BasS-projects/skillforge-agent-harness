#!/bin/sh
set -eu

TAILSCALE_CLI="/usr/local/bin/tailscale --socket=/tmp/tailscaled.sock"

/usr/local/bin/containerboot &
containerboot_pid="$!"

if [ -z "${TAILSCALE_AUTHKEY:-}" ]; then
  echo "[tailscale] TAILSCALE_AUTHKEY is unset; tailscale will not join a tailnet." >&2
  wait "$containerboot_pid"
fi

for _ in $(seq 1 60); do
  if $TAILSCALE_CLI status --json >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

if [ "${TAILSCALE_SERVE:-true}" = "true" ]; then
  $TAILSCALE_CLI serve --bg --http="${TAILSCALE_PORTAL_PORT:-3010}" http://portal:8000
  $TAILSCALE_CLI serve --bg --http="${TAILSCALE_OPENWEBUI_PORT:-3000}" http://openwebui:8080
  $TAILSCALE_CLI serve --bg --http="${TAILSCALE_SEARXNG_PORT:-18084}" http://searxng:8080
fi

wait "$containerboot_pid"
