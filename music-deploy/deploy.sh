#!/usr/bin/env bash
# Harmony Auralis — Idempotent Production/CD Deployment Script
# Works identically on WSL 2 + Cloudflare Tunnel and on a Linux VPS.
#
# Usage:
#   ./music-deploy/deploy.sh                        # Pull pre-built GHCR images & roll out
#   ./music-deploy/deploy.sh --autodeploy           # Pull GHCR images & start Watchtower auto-updater
#   ./music-deploy/deploy.sh --scale                # Enable unified PostgreSQL + Redis + dedicated studio-worker
#   ./music-deploy/deploy.sh --scale --autodeploy   # Full production scale stack + Watchtower CD
#   ./music-deploy/deploy.sh --local-build          # Build locally from source instead of pulling GHCR

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT_DIR/music-deploy/.env}"
BASE_COMPOSE="$ROOT_DIR/music-deploy/docker-compose.yml"
PROD_COMPOSE="$ROOT_DIR/music-deploy/docker-compose.prod.yml"
SCALE_COMPOSE="$ROOT_DIR/music-deploy/docker-compose.scale.yml"

if [ ! -f "$ENV_FILE" ]; then
  echo "[deploy] Missing $ENV_FILE. Copy music-deploy/.env.deploy.example first." >&2
  exit 1
fi

MODE="ghcr"
ENABLE_AUTODEPLOY=0
ENABLE_SCALE=0
for arg in "$@"; do
  case "$arg" in
    --local-build) MODE="local" ;;
    --autodeploy) ENABLE_AUTODEPLOY=1 ;;
    --scale) ENABLE_SCALE=1 ;;
    *)
      echo "[deploy] Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

read_env_var() {
  local key="$1"
  grep -E "^${key}=" "$ENV_FILE" | tail -n 1 | cut -d'=' -f2- | tr -d '\r' || true
}

TUNNEL_TOKEN="$(read_env_var CLOUDFLARE_TUNNEL_TOKEN)"
ACCOUNTS_PORT="$(read_env_var ACCOUNTS_PORT)"
STUDIO_PORT="$(read_env_var STUDIO_PORT)"
FRONTEND_PORT="$(read_env_var FRONTEND_PORT)"
ACCOUNTS_PORT="${ACCOUNTS_PORT:-8000}"
STUDIO_PORT="${STUDIO_PORT:-8100}"
FRONTEND_PORT="${FRONTEND_PORT:-8081}"

COMPOSE_ARGS=(-f "$BASE_COMPOSE")
if [ "$ENABLE_SCALE" -eq 1 ]; then
  COMPOSE_ARGS+=(-f "$SCALE_COMPOSE")
fi
if [ "$MODE" = "ghcr" ]; then
  COMPOSE_ARGS+=(-f "$PROD_COMPOSE")
  if [ "$ENABLE_SCALE" -eq 1 ]; then
    GHCR_OWNER_VAL="$(read_env_var GHCR_OWNER)"
    IMAGE_TAG_VAL="$(read_env_var IMAGE_TAG)"
    export STUDIO_IMAGE="ghcr.io/${GHCR_OWNER_VAL:-sisternia}/harmony-auralis-studio:${IMAGE_TAG_VAL:-latest}"
  fi
fi
COMPOSE_ARGS+=(--env-file "$ENV_FILE")

if [ -n "$TUNNEL_TOKEN" ]; then
  COMPOSE_ARGS+=(--profile tunnel)
fi
if [ "$ENABLE_AUTODEPLOY" -eq 1 ] && [ "$MODE" = "ghcr" ]; then
  COMPOSE_ARGS+=(--profile autodeploy)
fi

cd "$ROOT_DIR"

if [ "$MODE" = "ghcr" ]; then
  echo "[deploy] Pulling GHCR images (GHCR_OWNER=${GHCR_OWNER:-sisternia}, IMAGE_TAG=${IMAGE_TAG:-latest})..."
  docker compose "${COMPOSE_ARGS[@]}" pull accounts studio frontend
  echo "[deploy] Starting updated containers..."
  docker compose "${COMPOSE_ARGS[@]}" up -d --remove-orphans
else
  echo "[deploy] Building images locally and restarting containers..."
  docker compose "${COMPOSE_ARGS[@]}" up -d --build --remove-orphans
fi

wait_health() {
  local name="$1"
  local url="$2"
  local tries=30
  for i in $(seq 1 "$tries"); do
    if curl -fsS -m 5 "$url" >/dev/null 2>&1; then
      echo "[deploy] OK: $name ($url)"
      return 0
    fi
    sleep 2
  done
  echo "[deploy] FAILED healthcheck: $name ($url)" >&2
  return 1
}

wait_health "accounts" "http://127.0.0.1:${ACCOUNTS_PORT}/healthz"
wait_health "studio" "http://127.0.0.1:${STUDIO_PORT}/healthz"
wait_health "frontend" "http://127.0.0.1:${FRONTEND_PORT}/healthz"

docker image prune -f >/dev/null 2>&1 || true
echo "[deploy] Deployment complete."

