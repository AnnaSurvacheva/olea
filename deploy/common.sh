#!/usr/bin/env bash

deploy_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export DEPLOY_ENV_FILE="${DEPLOY_ENV_FILE:-$deploy_dir/.env}"
if [[ ! -r "$DEPLOY_ENV_FILE" ]]; then
  printf 'Cannot read environment file %s\n' "$DEPLOY_ENV_FILE" >&2
  exit 1
fi
DEPLOY_ENV_FILE="$(cd -- "$(dirname -- "$DEPLOY_ENV_FILE")" && pwd)/$(basename -- "$DEPLOY_ENV_FILE")"
deploy_state_dir="${DEPLOY_STATE_DIR:-$deploy_dir/.state}"
image_repository="${DEPLOY_IMAGE_REPOSITORY:-ghcr.io/annasurvacheva/olea-api}"
if [[ ! "$image_repository" =~ ^[a-z0-9][a-z0-9./:_-]*$ ]]; then
  printf 'Invalid DEPLOY_IMAGE_REPOSITORY\n' >&2
  exit 2
fi
compose=(docker compose --env-file "$DEPLOY_ENV_FILE" -f "$deploy_dir/docker-compose.prod.yml")
