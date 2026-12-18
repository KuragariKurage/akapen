#!/bin/sh
# Write three open candidates and point latest.json at them, as a weekly run would.
# Usage: seed-candidates.sh <run-id>    prints the candidates.json path.
set -eu
. "$(dirname "$0")/common.sh"
require_run "${1:-}"
. "$(run_dir "$1")/env.sh"

week=$(date +%F)
reports="$AKAPEN_STATE_DIR/reports"
path="$reports/$week/candidates.json"
mkdir -p "$reports/$week"
cp "$SCRIPT_DIR/../fixtures/candidates.json" "$path"
printf '{"path": "%s"}\n' "$path" >"$reports/latest.json"
cp "$path" "$AK_EVIDENCE/candidates.seeded.json"
printf '%s\n' "$path"
