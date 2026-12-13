#!/bin/sh
set -eu

password_file=/var/lib/grafana/.initial-admin-password
if [ -z "${GF_SECURITY_ADMIN_PASSWORD:-}" ]; then
    unset GF_SECURITY_ADMIN_PASSWORD
    if [ ! -e /var/lib/grafana/grafana.db ] && [ ! -s "$password_file" ]; then
        umask 077
        head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$password_file"
        umask 022
    fi
    if [ -s "$password_file" ]; then
        export GF_SECURITY_ADMIN_PASSWORD__FILE="$password_file"
    fi
fi

exec /run.sh "$@"
