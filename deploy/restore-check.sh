#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

if [[ $# != 3 || ! -r "$1" || ! -r "$2" || ! -r "$3" ]]; then
  printf 'Usage: %s encrypted-backup.dump.cms recovery-cert.pem recovery-key.pem\n' "$0" >&2
  exit 2
fi

export OLEA_IMAGE="$image_repository:main"
tmp="$(mktemp)"
restore_db="olea_restore_$(date -u +%Y%m%d%H%M%S)_$$"
created=false
started=$SECONDS
database=("${compose[@]}" exec -T --user postgres postgres)
cleanup() {
  rm -f -- "$tmp"
  if [[ "$created" == true ]]; then
    "${database[@]}" dropdb -U olea "$restore_db"
  fi
}
trap cleanup EXIT

openssl cms -decrypt -binary -inform DER -in "$1" -recip "$2" -inkey "$3" -out "$tmp"
"${database[@]}" createdb -U olea "$restore_db"
created=true
"${database[@]}" pg_restore -U olea --exit-on-error --no-owner --no-privileges \
  -d "$restore_db" < "$tmp"
"${database[@]}" psql -X -U olea -d "$restore_db" -v ON_ERROR_STOP=1 -c \
  'SELECT version_num FROM alembic_version; SELECT count(*) AS user_count FROM users;'
printf 'Restore check completed in %ss\n' "$((SECONDS - started))"
