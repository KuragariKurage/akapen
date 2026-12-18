#!/bin/sh
# Send one request to the run's review page, the same requests the page's buttons send.
# Usage: review-call.sh <run-id> GET [route]          route: '' (page), candidates, stats
#        review-call.sh <run-id> POST <route> <json>  route: decide, done
set -eu
. "$(dirname "$0")/common.sh"
require_run "${1:-}"
. "$(run_dir "$1")/env.sh"
method=${2:-GET}
route=${3:-}
[ -f "$AK_RUN/review.url" ] || die "no review.url; run review-start.sh first"
url="$(cat "$AK_RUN/review.url")$route"
origin=$(printf '%s' "$url" | sed -E 's#^(http://[^/]+)/.*#\1#')

step=$(next_step "review-$method-${route:-page}")
printf '%s %s\n' "$method" "$url" >"$step/command"
set +e
if [ "$method" = POST ]; then
    printf '%s' "${4:-}" >"$step/request"
    curl --noproxy '*' -sS -o "$step/response" -w '%{http_code}\n' -X POST \
        -H 'Content-Type: application/json' -H "Origin: $origin" \
        --data-binary "@$step/request" "$url" >"$step/status" 2>"$step/stderr"
else
    curl --noproxy '*' -sS -o "$step/response" -w '%{http_code}\n' "$url" \
        >"$step/status" 2>"$step/stderr"
fi
code=$?
set -e
cp "$AK_RUN/review.out" "$step/server.out" 2>/dev/null || true
printf 'HTTP %s\n' "$(cat "$step/status")"
cat "$step/response"
printf '\n[review-call] curl exit=%s evidence=%s\n' "$code" "$step" >&2
exit "$code"
