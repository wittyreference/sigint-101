# ABOUTME: Select the configured worktree or session project for hook policy.
# ABOUTME: Keep hook state out of unrelated repositories without configuration.

# git_at DIR ARGS: git as it answers in DIR, whatever repository GIT_DIR in the environment names.
git_at() { env -u GIT_DIR -u GIT_WORK_TREE -u GIT_COMMON_DIR git -C "$@"; }

ff_project_root() {
    local repo
    if [ "$#" -gt 0 ] || [ -z "${PROJECT_ROOT:-}" ]; then
        repo=$(git_at "${1:-$PWD}" rev-parse --show-toplevel 2>/dev/null) || repo=""
        # Inside .git there is no worktree; the repository around it still has its policy.
        if [ -z "$repo" ] && repo=$(git_at "${1:-$PWD}" rev-parse --absolute-git-dir 2>/dev/null); then repo="${repo%/.git/*}"; repo="${repo%/.git}"; fi
        if [ "$#" -gt 0 ]; then FF_REPO=$repo; export -n FF_REPO; fi
    fi
    if [ -z "${PROJECT_ROOT:-}" ]; then
        if [ -n "$repo" ] && [ -f "$repo/ff.config.json" ]; then
            PROJECT_ROOT="$repo"
        else
            PROJECT_ROOT="${CLAUDE_PROJECT_DIR:-${repo:-$PWD}}"
        fi
    fi
    export PROJECT_ROOT
}

ff_can_write_state() {
    [ -f "$PROJECT_ROOT/ff.config.json" ] ||
        [ "$PROJECT_ROOT" -ef "${CLAUDE_PROJECT_DIR:-}" ] ||
        ! git_at "$PROJECT_ROOT" rev-parse --git-dir >/dev/null 2>&1
}

# FF_REPO is the target worktree, never the session fallback.
ff_enforcement() {
    local file=$FF_REPO/ff.config.json
    FF_ENFORCE=off FF_OWN=false FF_OWN_UNTOLD=
    [ -n "$FF_REPO" ] && [ -f "$file" ] && [ -r "$file" ] && [[ $(<"$file") == *'"enforce"'* ]] || return 0
    FF_ENFORCE=$(ff_read_enforcement <"$file") || FF_ENFORCE=invalid
    ff_own "$(<"$file")"
}

# A clone can list source folders of its own in info/ff-sources, beside git's info/exclude; no merge carries that file.
# With it a project that says warn is judged as if it said block. ff-change.sh reads the folders. The key ownRepository
# of the config, the text in $1, does the same in the clones of the repository that it names (ff_is_own).
ff_own() {
    local list own=0
    FF_OWN=false FF_OWN_UNTOLD=
    [ "$FF_ENFORCE" = warn ] && list=$(git_at "$FF_REPO" rev-parse --git-path info/ff-sources 2>/dev/null) || return 0
    [[ "$list" = /* ]] || list=$FF_REPO/$list
    if [ -e "$list" ] || [ -L "$list" ]; then FF_ENFORCE=block FF_OWN=true; fi
    ff_is_own "$FF_REPO" "$1" || own=$?
    case $own in
        0) FF_ENFORCE=block FF_OWN=true ;;
        2) FF_OWN_UNTOLD="The address of origin has no known form, so it can't be told whether ownRepository in ff.config.json means this clone; its folders are left out." ;;
    esac
}

# ff_is_own DIR CONFIG: 0 when git fetches origin in DIR from the repository that ownRepository names in the text CONFIG,
# 1 when not or when there is no such key, 2 when the address of origin has no known form. A key of the wrong shape is
# nobody's; ff-change.sh calls it an invalid config.
ff_is_own() {
    local address origin
    [[ "$2" = *'"ownRepository"'* ]] || return 1
    address=$(jq -r '.ownRepository | select(.sourceDirectories|type=="array" and all(.[]; type=="string" and length>0)) |
        .address | strings | select(test("^[^/]+/[^/]+/[^/]+$"))' <<<"$2" 2>/dev/null) && [ -n "$address" ] || return 1
    origin=$(git_at "$1" remote get-url origin 2>/dev/null) || return 1
    ff_same_repository "$origin" "$address"
}

# ff_same_repository URL HOST/OWNER/NAME: by text alone, with the results of ff_is_own. Over ssh the host doesn't count,
# because it may be an alias of the person's ssh configuration.
ff_same_repository() {
    local url want host path ssh=false
    url=$(printf %s "$1" | tr '[:upper:]' '[:lower:]') want=$(printf %s "$2" | tr '[:upper:]' '[:lower:]')
    case "$url" in
        http://*|https://*|git://*) ;;
        ssh://*|git+ssh://*|ssh+git://*) ssh=true ;;
        file://*|/*|.*) return 1 ;;
        *://*) return 2 ;;
        *)
            # NAME::ADDRESS calls a helper program of git's.
            [[ ! "$url" =~ ^[a-z][a-z0-9+.-]*:: ]] || return 2
            # A letter and a colon are a drive on Windows, elsewhere an ssh host.
            case "$OSTYPE:$url" in msys*:[a-z]:[/\\]*|cygwin*:[a-z]:[/\\]*) return 1 ;; esac
            # An IPv6 host stands in brackets, for its colons.
            case "${url%%/*}" in *\[*\]:*) url=host:${url#*\]:} ;; esac
            # HOST:PATH, as git reads it, only when no slash stands before the colon; else a folder.
            [[ "${url%%:*}" != "$url" && "${url%%:*}" != */* ]] || return 1
            ssh=true url=ssh://${url%%:*}/${url#*:} ;;
    esac
    url=${url#*://} host=${url%%/*} path=/${url#*/}
    host=${host##*@}
    case "$host" in *\]) ;; *) host=${host%:*} ;; esac
    while [[ "$path" = //* ]]; do path=${path#/}; done
    path=${path%/} path=${path%.git}
    [ "$path" = "/${want#*/}" ] && { $ssh || [ "$host" = "${want%%/*}" ]; }
}

ff_read_enforcement() {
    jq -rs '
        if length!=1 or (.[0]|type)!="object" then "invalid" else .[0].pipeline.enforce |
        if .==null or .=="off" then "off" elif .=="warn" or .=="block" then . else "invalid" end end
    ' 2>/dev/null
}

# Keep stdout available for exactly one hook response, only on success.
ff_warned=false
ff_warning="${ff_warning:-}"
ff_notice() {
    if [ -z "${ff_warning:-}" ]; then exec 8>&1 1>&2; fi
    printf '%s\n' "$1" >&2
    ff_warning="${ff_warning:+$ff_warning }${1//$'\n'/ }"
}

ff_problem() {
    if [ "$FF_ENFORCE" != warn ]; then
        printf '%s\n' "$1" >&2
        exit 2
    fi
    if ! $ff_warned; then
        ff_warned=true
        ff_notice "pipeline.enforce is warn, so this call goes through. With block it would be refused: ${1#BLOCKED: }"
    fi
}

ff_finish() {
    if [ -n "${ff_warning:-}" ]; then
        printf '%s' "$ff_warning" | jq -Rsc '{systemMessage:.,
            hookSpecificOutput:{hookEventName:"PreToolUse",additionalContext:.}}' >&8
    fi
    exit 0
}

ff_available() {
    if [ "$FF_ENFORCE" = invalid ]; then
        ff_problem "BLOCKED: Fix pipeline.enforce in $FF_REPO/ff.config.json (block, warn or off)."
    fi
    [ -f "$1" ] && [ -r "$1" ] && return 0
    ff_problem "BLOCKED: Cannot read $1. From a terminal run git checkout -- .claude/hooks/${1##*/} or run scripts/init.sh."
    return 1
}

ff_reviewer_hint() {
    local hint="A subagent ff-reviewer records this verdict."
    if [ ! -f "$FF_REPO/.claude/agents/ff-reviewer.md" ]; then
        hint="$hint Install .claude/agents/ff-reviewer.md with scripts/init.sh. It becomes available a message or two later without a restart."
    fi
    echo "$hint"
}

ff_may() {
    local dir=$1 answer hint summary
    shift
    [ -z "${FF_OWN_UNTOLD:-}" ] || ff_notice "$FF_OWN_UNTOLD"
    if ! answer=$(unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR
        bash "$dir/ff-change.sh" --repo "$FF_REPO" "$@" 2>&1); then
        if [ "$FF_ENFORCE" != warn ] && [ "${SKIP_PIPELINE_GATE:-}" = true ]; then
            summary=${answer#BLOCKED: }
            summary=$(printf '%s\n' "$summary" | tail -n 15)
            if [ "${#summary}" -gt 2000 ]; then
                summary="...${summary:$((${#summary} - 1997))}"
            fi
            ff_notice "SKIP_PIPELINE_GATE let this through: $summary"
            if ! ( PROJECT_ROOT=$FF_REPO CLAUDE_LOGS_DIR=
                   EMIT_SESSION_ID=$(printf '%s' "$HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)
                   source "$dir/_emit-event.sh" 2>/dev/null &&
                   emit_event bypass_used '{"check":"pipeline","tier":1,"reason":"SKIP_PIPELINE_GATE","mechanism":"SKIP_PIPELINE_GATE","caller":"guard"}' ); then
                echo "ff-may: could not log bypass_used event for pipeline (tier 1, reason SKIP_PIPELINE_GATE)." >&2
            fi
            return 0
        fi
        hint=${answer##*$'\n'}
        case "$hint" in
            *"ff-change.sh --repo "*" status"|*".ff/changes"*) hint="If the session cannot repair this, use a person's terminal." ;;
            *" plan-verdict "*|*" verdict "*) hint=$(ff_reviewer_hint) ;;
            *) hint= ;;
        esac
        ff_problem "$answer${hint:+$'\n'$hint}"
    fi
}
