#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
output="${LOADTEST_OUTPUT_DIR:-docs/load-test/runs/$(date -u +%Y%m%dT%H%M%SZ)}"
mkdir -p "$output"
printf 'Locust output: %s\n' "$output"
exec uv run --locked python -m locust \
  -f loadtests/locustfile.py --headless --only-summary --stop-timeout 15 \
  --host "${LOADTEST_HOST:-http://127.0.0.1:18120}" \
  --csv "$output/locust" --csv-full-history --html "$output/locust.html" "$@"
