#!/bin/sh
# Read-only health check. Usage: doctor.sh [run-id]
# Exits 1 when a FAIL line is printed; WARN lines do not block CLI drives.
set -u
. "$(dirname "$0")/common.sh"

failed=0
ok() { printf 'OK    %s\n' "$*"; }
warn() { printf 'WARN  %s\n' "$*"; }
fail() {
    printf 'FAIL  %s\n' "$*"
    failed=1
}

printf 'repo: %s\nhead: %s\n' "$REPO" "$(git -C "$REPO" log --oneline -1 2>/dev/null || echo unknown)"
dirty=$(git -C "$REPO" status --porcelain -uall 2>/dev/null | grep -v '^?? .claude/skills/verify-akapen/' | wc -l | tr -d ' ')
[ "$dirty" = 0 ] && ok "checkout has no uncommitted changes" || warn "checkout has $dirty uncommitted paths; they are part of what you drive"

if [ -x "$PYTHON" ]; then
    module=$("$PYTHON" -c 'import akapen; print(akapen.__file__)' 2>&1)
    case $module in
    "$REPO/src/akapen/"*) ok "venv imports akapen from this checkout ($module)" ;;
    *) fail "venv imports akapen from elsewhere: $module (run 'uv sync' in $REPO)" ;;
    esac
    "$PYTHON" -m akapen --help >/dev/null 2>&1 && ok "akapen --help exits 0" || fail "akapen --help fails"
else
    fail "$PYTHON is missing (run 'uv sync' in $REPO)"
fi

installed=$(command -v akapen 2>/dev/null || true)
[ -n "$installed" ] && warn "PATH has an installed akapen at $installed; the helpers never use it" || ok "no installed akapen on PATH"

if "$PYTHON" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); s.close()' 2>/dev/null; then
    ok "can bind 127.0.0.1 (review page can start)"
else
    warn "cannot bind 127.0.0.1 here; run review-start.sh and review-call.sh with the sandbox off"
fi

dir=$BASE
leak=
while :; do
    [ -f "$dir/.akapen/rules.toml" ] && leak="$dir/.akapen/rules.toml"
    [ "$dir" = / ] && break
    dir=$(dirname "$dir")
done
[ -z "$leak" ] && ok "no project .akapen/rules.toml above $BASE" || fail "$leak would change rule levels in every run; set VERIFY_AKAPEN_BASE elsewhere"

if [ -n "${1:-}" ]; then
    require_run "$1"
    . "$(run_dir "$1")/env.sh"
    for name in HOME AKAPEN_CONFIG_DIR AKAPEN_STATE_DIR AKAPEN_SESSION_DIR AKAPEN_CLAUDE_PROJECTS AKAPEN_CODEX_SESSIONS AKAPEN_CLAUDE_BIN; do
        eval "value=\$$name"
        case $value in
        "$AK_RUN"/*) ;;
        *) fail "$name points outside the run: $value" ;;
        esac
    done
    ok "run $1 isolates HOME and every AKAPEN_* path under $AK_RUN"
    if [ -f "$AKAPEN_RULES" ] && (cd "$AK_RUN/work" && "$PYTHON" -m akapen check >/dev/null 2>&1); then
        ok "run rules file passes 'akapen check'"
    else
        fail "run rules file missing or failing 'akapen check': $AKAPEN_RULES"
    fi
    if [ -f "$AK_RUN/review.pid" ]; then
        pid=$(cat "$AK_RUN/review.pid")
        if ps -p "$pid" -o command= 2>/dev/null | grep -q 'akapen review'; then
            ok "review server pid $pid is up at $(cat "$AK_RUN/review.url" 2>/dev/null)"
        else
            warn "review.pid $pid is not a running review server (finished, or not visible from this sandbox)"
        fi
    fi
fi

exit "$failed"
