#!/bin/sh
set -eu

environment=${PROMETHEUS_ENVIRONMENT:-compose}
case "$environment" in
    *[!a-zA-Z0-9_-]*)
        echo 'PROMETHEUS_ENVIRONMENT may contain only letters, digits, underscores and hyphens' >&2
        exit 1
        ;;
esac

# External labels alone are not available to local PromQL queries.
sed 's/[$]{PROMETHEUS_ENVIRONMENT}/'"$environment"'/g' \
    /etc/prometheus/prometheus.yml > /tmp/prometheus.yml
exec /bin/prometheus "$@"
