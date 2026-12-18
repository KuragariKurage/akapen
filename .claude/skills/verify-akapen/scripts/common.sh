# Shared paths for the verify-akapen helpers. Sourced, not executed.
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$SCRIPT_DIR/../../../.." && pwd)
# Same path with and without a sandbox ($TMPDIR is not), and outside any repo .akapen/.
BASE=${VERIFY_AKAPEN_BASE:-${XDG_CACHE_HOME:-$HOME/.cache}/verify-akapen}
PYTHON="$REPO/.venv/bin/python"

die() {
    printf 'verify-akapen: %s\n' "$*" >&2
    exit 2
}

run_dir() { printf '%s/runs/%s' "$BASE" "$1"; }
evidence_dir() { printf '%s/evidence/%s' "$BASE" "$1"; }

require_run() {
    [ -n "${1:-}" ] || die "missing run id (create one with new-run.sh)"
    case $1 in */* | .*) die "invalid run id: $1" ;; esac
    [ -f "$(run_dir "$1")/env.sh" ] || die "no run '$1' under $BASE/runs"
}

# Number the next evidence step directory and create it.
next_step() {
    count=$(find "$AK_EVIDENCE/steps" -mindepth 1 -maxdepth 1 -type d | wc -l | tr -d ' ')
    step="$AK_EVIDENCE/steps/$(printf '%03d' $((count + 1)))-$1"
    mkdir -p "$step"
    printf '%s' "$step"
}
