#!/bin/bash

set -eu

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
PROJECT_DIR="$(dirname -- "$SCRIPT_DIR")"
COMPOSE_FILE="${SCRIPT_DIR}/docker-compose.yml"
DEV_COMPOSE_FILE="${SCRIPT_DIR}/docker-compose.dev.yml"
HOST_USER="$(id -un)"
ENV_FILE="${PROJECT_DIR}/.env"
USER_ENV_FILE="${PROJECT_DIR}/.env.${HOST_USER}"

if [ ! -f "$ENV_FILE" ]; then
    echo "Missing environment file: $ENV_FILE" >&2
    exit 1
fi

export USER="$HOST_USER"
export HOST_UID="$(id -u)"
export HOST_GID="$(id -g)"
export COMPOSE_PROJECT_NAME="ai-ocr-test-${HOST_USER}"

APP_ENV_VALUE="$(awk -F= '$1 == "APP_ENV" { print $2; exit }' "$ENV_FILE")"

COMPOSE_ARGS=(--env-file "$ENV_FILE")

if [ -f "$USER_ENV_FILE" ]; then
    COMPOSE_ARGS+=(--env-file "$USER_ENV_FILE")
fi

COMPOSE_ARGS+=(-f "$COMPOSE_FILE")

if [ "$APP_ENV_VALUE" = "dev" ]; then
    COMPOSE_ARGS+=(-f "$DEV_COMPOSE_FILE")
fi

exec docker compose \
    "${COMPOSE_ARGS[@]}" \
    up --build
