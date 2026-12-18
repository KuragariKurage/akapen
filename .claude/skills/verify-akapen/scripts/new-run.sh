#!/bin/sh
# Create an isolated akapen instance: own HOME, config, state, sessions and stubbed externals.
# Usage: new-run.sh [label]    prints the run id on the last stdout line.
set -eu
. "$(dirname "$0")/common.sh"

label=${1:-run}
case $label in *[!A-Za-z0-9_-]* | '') die "label must match [A-Za-z0-9_-]+" ;; esac
[ -x "$PYTHON" ] || die "$PYTHON is missing; run 'uv sync' in $REPO first"

id="$(date +%Y%m%d-%H%M%S)-$label-$$"
run=$(run_dir "$id")
ev=$(evidence_dir "$id")
[ ! -e "$run" ] || die "run dir already exists: $run"
mkdir -p "$run/home" "$run/config" "$run/state" "$run/sessions" "$run/projects" \
    "$run/codex" "$run/work" "$run/bin" "$run/calls" "$ev/steps"

stub() {
    # $1 name, $2 exit status, $3 stderr message
    cat >"$run/bin/$1" <<EOF
#!/bin/sh
printf '%s\n' "\$0 \$*" >>"$run/calls/$1.log"
${3:+printf '%s\n' "$3" >&2}
exit $2
EOF
    chmod 700 "$run/bin/$1"
}
stub claude 97 "verify-akapen: the real Claude CLI is disabled in this run"
stub security 44 "verify-akapen: keychain access is disabled in this run"
stub open 0 ""
stub launchctl 0 ""
stub systemctl 0 ""

cat >"$run/env.sh" <<EOF
export HOME='$run/home'
export AKAPEN_CONFIG_DIR='$run/config'
export AKAPEN_RULES='$run/config/rules.toml'
export AKAPEN_STATE_DIR='$run/state'
export AKAPEN_SESSION_DIR='$run/sessions'
export AKAPEN_CLAUDE_PROJECTS='$run/projects'
export AKAPEN_CODEX_SESSIONS='$run/codex'
export AKAPEN_CLAUDE_BIN='$run/bin/claude'
export AKAPEN_SECURITY_BIN='$run/bin/security'
export AKAPEN_LAUNCHCTL_BIN='$run/bin/launchctl'
export AKAPEN_SYSTEMCTL_BIN='$run/bin/systemctl'
export PATH="$run/bin:\$PATH"
unset XDG_CONFIG_HOME XDG_STATE_HOME CLAUDE_CODE_OAUTH_TOKEN AKAPEN_KEYCHAIN_SERVICE
export AK_ID='$id'
export AK_RUN='$run'
export AK_EVIDENCE='$ev'
export AK_PYTHON='$PYTHON'
export AK_REPO='$REPO'
EOF

{
    printf 'run id: %s\ncreated: %s\nrepo: %s\n' "$id" "$(date -u +%FT%TZ)" "$REPO"
    printf 'head: %s\n' "$(git -C "$REPO" rev-parse HEAD 2>/dev/null || echo unknown)"
    printf 'uncommitted files: %s\n' "$(git -C "$REPO" status --porcelain 2>/dev/null | wc -l | tr -d ' ')"
} >"$ev/meta.txt"

# Seed the rules file from the packaged template, the same way a new user starts.
(
    . "$run/env.sh"
    cd "$run/work"
    "$PYTHON" -m akapen init >"$ev/init.out" 2>&1
) || die "akapen init failed; see $ev/init.out"

printf 'run dir:      %s\nevidence dir: %s\n%s\n' "$run" "$ev" "$id"
