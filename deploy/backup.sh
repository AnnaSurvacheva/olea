#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# shellcheck source=deploy/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

backup_dir="${BACKUP_DIR:-$deploy_dir/backups}"
retention="${BACKUP_RETENTION_DAYS:-14}"
if [[ ! "$retention" =~ ^[1-9][0-9]{0,3}$ ]]; then
  printf 'BACKUP_RETENTION_DAYS must be between 1 and 9999\n' >&2
  exit 2
fi

# Compose resolves service images even though only the running database is used.
export OLEA_IMAGE="$image_repository:main"
mkdir -p "$backup_dir"
tmp="$(mktemp "$backup_dir/.olea-XXXXXXXX")"
trap 'rm -f -- "$tmp"' EXIT
destination="$backup_dir/olea-$(date -u +%Y%m%dT%H%M%SZ).dump"

"${compose[@]}" exec -T --user postgres postgres pg_dump \
  --username=olea --dbname=olea --format=custom --compress=gzip:6 > "$tmp"
"${compose[@]}" exec -T --user postgres postgres pg_restore --list < "$tmp" > /dev/null
# An atomic link avoids readers seeing a partial dump and preserves an existing copy.
ln -- "$tmp" "$destination"
find "$backup_dir" -maxdepth 1 -type f -name 'olea-????????T??????Z.dump' \
  -mtime "+$((retention - 1))" -delete
printf '%s\n' "$destination"
