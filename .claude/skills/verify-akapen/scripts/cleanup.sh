#!/bin/sh
# Stop what a run started, keep a final snapshot of its files as evidence, remove the run dir.
# Usage: cleanup.sh <run-id>     evidence stays in $BASE/evidence/<run-id>
set -eu
. "$(dirname "$0")/common.sh"
require_run "${1:-}"
. "$(run_dir "$1")/env.sh"

if [ -f "$AK_RUN/review.pid" ]; then
    pid=$(cat "$AK_RUN/review.pid")
    # Only kill the pid this run recorded, and only while it is still our review server.
    if ps -p "$pid" -o command= 2>/dev/null | grep -q "akapen review"; then
        kill "$pid" && printf 'stopped review server pid %s\n' "$pid"
    fi
fi

final="$AK_EVIDENCE/final"
mkdir -p "$final"
for part in state home config sessions calls; do
    [ -d "$AK_RUN/$part" ] && cp -R "$AK_RUN/$part" "$final/$part"
done
for file in review.out review.err review.url; do
    [ -f "$AK_RUN/$file" ] && cp "$AK_RUN/$file" "$final/$file"
done

case $AK_RUN in
"$BASE"/runs/?*) rm -rf "$AK_RUN" ;;
*) die "refusing to remove unexpected path: $AK_RUN" ;;
esac
printf 'removed %s\nevidence kept at %s\n' "$AK_RUN" "$AK_EVIDENCE"
