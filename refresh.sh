#!/usr/bin/env bash
# refresh.sh — rebuild and restart services without wiping images from scratch.
# Uses Docker layer cache: only changed layers rebuild. Fast for code-only changes.
#
# Usage:
#   ./refresh.sh              # rebuilds pipeline + km-exporter (most common)
#   ./refresh.sh pipeline     # single service
#   ./refresh.sh pipeline km-exporter feynman   # explicit list
set -euo pipefail

SERVICES="${@:-pipeline km-exporter}"

echo "==> building: $SERVICES"
docker compose build $SERVICES

echo "==> restarting: $SERVICES"
docker compose up -d $SERVICES

echo "==> waiting for containers to be healthy..."
sleep 3

echo "==> status:"
docker compose ps $SERVICES
