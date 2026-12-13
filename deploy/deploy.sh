#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# shellcheck source=deploy/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

tag="${1:-}"
if [[ $# != 1 || ! "$tag" =~ ^(sha-[0-9a-f]{40}|v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)$ ]]; then
  printf 'Usage: %s sha-<40-character-commit> | v<major>.<minor>.<patch>\n' "$0" >&2
  exit 2
fi
wait_timeout="${DEPLOY_WAIT_TIMEOUT:-120}"
if [[ ! "$wait_timeout" =~ ^[1-9][0-9]*$ ]]; then
  printf 'DEPLOY_WAIT_TIMEOUT must be a positive number of seconds\n' >&2
  exit 2
fi

mkdir -p "$deploy_state_dir"
install -d -m 0755 "$deploy_state_dir/backup-metrics"
lock="$deploy_state_dir/deploy.lock"
mkdir "$lock" || {
  printf 'Another deployment holds %s\n' "$lock" >&2
  exit 1
}
state_file="$deploy_state_dir/active-image"
stamp="$lock/active-image"
cleanup() {
  rm -f -- "$stamp"
  rmdir -- "$lock"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
previous=""
if [[ -f "$state_file" ]]; then
  IFS= read -r previous < "$state_file"
  if [[ ! "$previous" =~ ^[^[:space:]@]+@sha256:[0-9a-f]{64}$ ]]; then
    printf 'Invalid image digest in %s\n' "$state_file" >&2
    exit 1
  fi
fi

export OLEA_IMAGE="$image_repository:$tag"
"${compose[@]}" config --quiet
"${compose[@]}" pull app
candidate="$(docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$OLEA_IMAGE" |
  awk -v prefix="$image_repository@sha256:" 'index($0, prefix) == 1 {print; exit}')"
if [[ ! "$candidate" =~ ^[^[:space:]@]+@sha256:[0-9a-f]{64}$ ]]; then
  printf 'Could not resolve a registry digest for %s\n' "$OLEA_IMAGE" >&2
  exit 1
fi
export OLEA_IMAGE="$candidate"

# Check the exact candidate and effective runtime environment before changing
# services or migrating a schema that the currently deployed image may use.
"${compose[@]}" run --rm --no-deps -T app python -c \
  'from core.database import engine; from core.settings import get_settings; get_settings()'

"${compose[@]}" up -d --wait --wait-timeout "$wait_timeout" \
  postgres redis redis-cache redis-security
"${compose[@]}" exec -T --user postgres postgres psql -X -U olea -d olea \
  -f /opt/olea/postgres-roles.sql
"${compose[@]}" exec -T --user postgres postgres psql -X -U olea -d olea \
  -f /opt/olea/init-postgres-exporter.sql
"${compose[@]}" up -d --wait --wait-timeout "$wait_timeout" pgbouncer

legacy_journal_schema="$("${compose[@]}" exec -T --user postgres postgres psql \
  -X -A -t -U olea -d olea -v ON_ERROR_STOP=1 -c "
    SELECT EXISTS (
      SELECT FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = 'entry_idempotency_keys'
        AND column_name = 'response'
    )")"
if [[ "$legacy_journal_schema" == t ]]; then
  running_services="$("${compose[@]}" ps --services --status running caddy app beat worker)"
  if ! "${compose[@]}" stop caddy app beat worker || ! "$deploy_dir/backup.sh"; then
    printf 'Could not stop writers and back up the legacy schema. Migration cancelled.\n' >&2
    if [[ -n "$running_services" ]]; then
      resume=()
      while IFS= read -r service; do
        resume+=("$service")
      done <<< "$running_services"
      if ! "${compose[@]}" start --wait --wait-timeout "$wait_timeout" "${resume[@]}"; then
        printf 'Could not restart the previous application services.\n' >&2
      fi
    fi
    exit 1
  fi
  if [[ -f "$state_file" ]]; then
    mv -f -- "$state_file" "$deploy_state_dir/pre-journal-privacy-image"
    previous=""
  fi
fi

"${compose[@]}" run --rm --no-deps migrate
"${compose[@]}" exec -T --user postgres postgres psql -X -U olea -d olea \
  -v ON_ERROR_STOP=1 -c 'REVOKE ALL ON TABLE public.alembic_version FROM olea_app'

activate() {
  "${compose[@]}" up -d --wait --wait-timeout "$wait_timeout" --no-deps app worker beat &&
    "${compose[@]}" exec -T app python -c \
      "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/readyz', timeout=5).close()" &&
    "${compose[@]}" up -d --wait --wait-timeout "$wait_timeout" --no-deps \
      caddy prometheus celery-exporter redis-exporter postgres-exporter
}

if ! activate; then
  printf 'Activation failed for %s\n' "$candidate" >&2
  if [[ -n "$previous" && "$legacy_journal_schema" != t ]]; then
    export OLEA_IMAGE="$previous"
    if activate; then
      printf 'Restored application services at %s\n' "$previous" >&2
    else
      printf 'Rollback failed for %s\n' "$previous" >&2
    fi
  else
    "${compose[@]}" stop caddy app beat worker
    if [[ "$legacy_journal_schema" == t ]]; then
      printf 'The journal schema changed. Deploy a compatible release or use the pre-upgrade backup.\n' >&2
    fi
  fi
  exit 1
fi

printf '%s\n' "$candidate" > "$stamp"
mv -f -- "$stamp" "$state_file"
printf 'Ready at %s\n' "$candidate"
