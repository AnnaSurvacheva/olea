#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

# shellcheck source=deploy/common.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"

backup_config="${BACKUP_CONFIG_FILE:-$deploy_dir/.env.backup}"
if [[ -r "$backup_config" ]]; then
  source "$backup_config"
fi
backup_dir="${BACKUP_DIR:-$deploy_dir/backups}"
retention="${BACKUP_RETENTION_DAYS:-14}"
recipient_cert="${BACKUP_RECIPIENT_CERT:-}"
offsite="${BACKUP_REMOTE:-}"
if [[ ! -r "$recipient_cert" ]]; then
  printf 'Set BACKUP_RECIPIENT_CERT to a readable recovery certificate\n' >&2
  exit 2
fi
if [[ "${BACKUP_REQUIRE_OFFSITE:-false}" == true && -z "$offsite" ]]; then
  printf 'Set BACKUP_REMOTE to the off-site rclone destination\n' >&2
  exit 2
fi
if [[ ! "$retention" =~ ^[1-9][0-9]{0,3}$ ]]; then
  printf 'BACKUP_RETENTION_DAYS must be between 1 and 9999\n' >&2
  exit 2
fi

# Compose resolves service images even though only the running database is used.
export OLEA_IMAGE="$image_repository:main"
mkdir -p "$backup_dir"
tmp="$(mktemp "$backup_dir/.olea-XXXXXXXX")"
encrypted="$(mktemp "$backup_dir/.olea-encrypted-XXXXXXXX")"
metric_tmp=""
trap 'rm -f -- "$tmp" "$encrypted" ${metric_tmp:+"$metric_tmp"}' EXIT
destination="$backup_dir/olea-$(date -u +%Y%m%dT%H%M%SZ).dump.cms"

"${compose[@]}" exec -T --user postgres postgres pg_dump \
  --username=olea --dbname=olea --format=custom --compress=gzip:6 > "$tmp"
"${compose[@]}" exec -T --user postgres postgres pg_restore --list < "$tmp" > /dev/null
openssl cms -encrypt -binary -aes-256-gcm -outform DER \
  -in "$tmp" -out "$encrypted" "$recipient_cert"
rm -f -- "$tmp"
openssl cms -cmsout -noout -inform DER -in "$encrypted"
# An atomic link avoids readers seeing a partial dump and preserves an existing copy.
ln -- "$encrypted" "$destination"
if [[ -n "$offsite" ]]; then
  rclone copyto --immutable -- "$destination" "${offsite%/}/$(basename -- "$destination")"
  metrics_dir="$deploy_state_dir/backup-metrics"
  install -d -m 0755 "$metrics_dir"
  metric_tmp="$(mktemp "$metrics_dir/.offsite-success-XXXXXXXX")"
  date +%s > "$metric_tmp"
  chmod 0644 "$metric_tmp"
  mv -f -- "$metric_tmp" "$metrics_dir/offsite-success"
fi
find "$backup_dir" -maxdepth 1 -type f -name 'olea-????????T??????Z.dump.cms' \
  -mtime "+$((retention - 1))" -delete
# Expire any plaintext archives created by releases predating backup encryption.
find "$backup_dir" -maxdepth 1 -type f -name 'olea-????????T??????Z.dump' \
  -mtime "+$((retention - 1))" -delete
printf '%s\n' "$destination"
