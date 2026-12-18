#!/bin/sh
# Start `akapen review --no-open` for a run in the background and wait for its URL.
# Usage: review-start.sh <run-id> [idle-timeout-seconds]   (needs local port binding)
set -eu
. "$(dirname "$0")/common.sh"
require_run "${1:-}"
. "$(run_dir "$1")/env.sh"
idle=${2:-300}

if [ -f "$AK_RUN/review.pid" ] && ps -p "$(cat "$AK_RUN/review.pid")" >/dev/null 2>&1; then
    die "a review server is already running for this run: $(cat "$AK_RUN/review.url")"
fi
: >"$AK_RUN/review.out"
cd "$AK_RUN/work"
nohup "$AK_PYTHON" -m akapen review --no-open --idle-timeout "$idle" \
    >"$AK_RUN/review.out" 2>"$AK_RUN/review.err" </dev/null &
printf '%s\n' "$!" >"$AK_RUN/review.pid"

tries=0
while [ "$tries" -lt 100 ]; do
    url=$(head -n 1 "$AK_RUN/review.out")
    case $url in http://127.0.0.1:*/) break ;; esac
    if ! ps -p "$(cat "$AK_RUN/review.pid")" >/dev/null 2>&1; then
        cat "$AK_RUN/review.err" >&2
        die "review server exited before printing a URL ('Operation not permitted' means: rerun with the sandbox off)"
    fi
    tries=$((tries + 1))
    sleep 0.1
done
case ${url:-} in http://127.0.0.1:*/) ;; *) die "no URL after 10s; see $AK_RUN/review.err" ;; esac
printf '%s\n' "$url" >"$AK_RUN/review.url"
printf '%s\n' "$url" >"$AK_EVIDENCE/review.url"
printf '%s\n' "$url"
