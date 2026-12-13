#!/bin/sh
set -eu

find "${PROMETHEUS_MULTIPROC_DIR:?}" -maxdepth 1 -type f -name '*.db' -delete
exec "$@"
