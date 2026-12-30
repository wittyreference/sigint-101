#!/bin/bash
# ABOUTME: Phase-driven quality gate hook for TaskCompleted events, behind teamGates.enabled.
# ABOUTME: Runs configured test/lint commands in the caller's checkout with timeout and 3-refusal cap.

# Fast-exit when switch is off, config missing/invalid, or jq unavailable (no helpers, no git).
CFG_DIR="${CLAUDE_PROJECT_DIR:-}"
[ -n "$CFG_DIR" ] && [ -f "$CFG_DIR/ff.config.json" ] && [ -r "$CFG_DIR/ff.config.json" ] || exit 0
command -v jq >/dev/null 2>&1 || exit 0
jq -se 'length == 1 and (.[0] | type == "object") and (.[0].teamGates | type == "object") and .[0].teamGates.enabled == true' "$CFG_DIR/ff.config.json" >/dev/null 2>&1 || exit 0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

WORK_TMP=""
CMD_RUNNER=""
CMD_TIMER=""

stop_cmd() {
    if [ -n "${CMD_RUNNER:-}" ]; then
        kill -KILL -- "-$CMD_RUNNER" 2>/dev/null || kill -KILL "$CMD_RUNNER" 2>/dev/null || true
        wait "$CMD_RUNNER" 2>/dev/null || true
        CMD_RUNNER=""
    fi
    if [ -n "${WORK_TMP:-}" ]; then
        rm -f "$WORK_TMP/runner.pid" "$WORK_TMP/runner.pid.tmp" 2>/dev/null || true
    fi
    if [ -n "${CMD_TIMER:-}" ]; then
        kill -KILL -- "-$CMD_TIMER" 2>/dev/null || kill -KILL "$CMD_TIMER" 2>/dev/null || true
        wait "$CMD_TIMER" 2>/dev/null || true
        CMD_TIMER=""
    fi
}

cleanup_work() {
    if [ -n "${WORK_TMP:-}" ] && [ -d "$WORK_TMP" ]; then
        rm -rf "$WORK_TMP" 2>/dev/null || true
        WORK_TMP=""
    fi
}

block_unjudgeable() {
    local why="$1"
    local msg="Team gate could not judge this task: ${why}. Tell the team lead and do not retry this task. Ways out: repair the configured command or timeoutSeconds in ff.config.json, or set teamGates.enabled to false."
    jq -nc --arg r "$msg" '{decision:"block", reason:$r, continue:false, stopReason:$r}'
    exit 0
}

block_three_strikes() {
    local why="$1"
    local msg="Team gate stopped retrying this task: three attempts did not change the result (${why}). Tell the team lead to decide (for example, a wrong linter configuration, a missing module, or a test that cannot be repaired) and do not retry. Ways out: repair the configured command or timeoutSeconds in ff.config.json, or set teamGates.enabled to false."
    jq -nc --arg r "$msg" '{decision:"block", reason:$r, continue:false, stopReason:$r}'
    exit 0
}

real_dir() {
    (cd -P -- "$1" 2>/dev/null && pwd -P)
}

# Read payload safely via bounded stdin reader.
if [ ! -f "$SCRIPT_DIR/_read-stdin.sh" ]; then
    block_unjudgeable "missing helper _read-stdin.sh"
fi
source "$SCRIPT_DIR/_read-stdin.sh"
HOOK_INPUT=""
if ! read_hook_stdin HOOK_INPUT || [ -z "$HOOK_INPUT" ]; then
    block_unjudgeable "empty or unreadable hook payload"
fi

# Install traps after read_hook_stdin, which resets EXIT/INT/TERM traps on completion.
trap 'stop_cmd; cleanup_work' EXIT
trap 'stop_cmd; cleanup_work; exit 129' HUP
trap 'stop_cmd; cleanup_work; exit 130' INT
trap 'stop_cmd; cleanup_work; exit 143' TERM

if ! printf '%s' "$HOOK_INPUT" | jq -se 'length == 1 and (.[0] | type == "object")' >/dev/null 2>&1; then
    block_unjudgeable "hook payload is not a valid JSON object"
fi

# Parse explicit phase line from task_description first (unmarked tasks complete even without cwd).
PHASE=$(printf '%s' "$HOOK_INPUT" | jq -r '
    ((if (.task_description | type) == "string" then .task_description else "" end)
        | split("\n")
        | map(gsub("\r$"; "") | ascii_downcase | sub("^[ \t]+"; "") | sub("[ \t]+$"; ""))
        | map(if test("^phase:[ \t]*red$") then "red"
              elif test("^phase:[ \t]*green$") then "green"
              else empty end)
        | unique) as $p
    | if ($p | length) == 0 then "none"
      elif ($p | length) == 1 then $p[0]
      else "both"
      end
' 2>/dev/null) || block_unjudgeable "could not parse task_description"

if [ "$PHASE" = "none" ]; then
    jq -nc '{systemMessage:"Team gate: this task names no phase (phase: red or phase: green), so its tests were not looked at."}'
    exit 0
fi
if [ "$PHASE" = "both" ]; then
    block_unjudgeable "task description names both red and green phases"
fi

PAYLOAD_CWD=$(printf '%s' "$HOOK_INPUT" | jq -r 'if (.cwd | type) == "string" then .cwd else "" end' 2>/dev/null)
SESSION_ID=$(printf '%s' "$HOOK_INPUT" | jq -r 'if (.session_id | type) == "string" or (.session_id | type) == "number" then (.session_id | tostring) else "" end' 2>/dev/null)
TASK_ID=$(printf '%s' "$HOOK_INPUT" | jq -r 'if (.task_id | type) == "string" or (.task_id | type) == "number" then (.task_id | tostring) else "" end' 2>/dev/null)

# Strip all caller git local env vars before checkout discovery and command execution.
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_PREFIX GIT_SUPER_PREFIX
if command -v git >/dev/null 2>&1; then
    while IFS= read -r _gv; do
        [ -n "$_gv" ] && unset "$_gv" 2>/dev/null || true
    done < <(git rev-parse --local-env-vars 2>/dev/null)
fi

# Validate payload cwd and resolve checkout project folder.
[ -n "$PAYLOAD_CWD" ] && [ -d "$PAYLOAD_CWD" ] || block_unjudgeable "missing, empty, or nonexistent payload cwd"
PROJ_REAL=$(real_dir "$CFG_DIR") || block_unjudgeable "cannot resolve CLAUDE_PROJECT_DIR"
CWD_REAL=$(real_dir "$PAYLOAD_CWD") || block_unjudgeable "cannot resolve payload cwd"

PROJ_TOP=""
PROJ_COMMON=""
if command -v git >/dev/null 2>&1 && PROJ_TOP=$(git -C "$PROJ_REAL" rev-parse --show-toplevel 2>/dev/null); then
    PROJ_TOP=$(real_dir "$PROJ_TOP") || PROJ_TOP=""
    PROJ_COMMON=$(git -C "$PROJ_REAL" rev-parse --git-common-dir 2>/dev/null) || PROJ_COMMON=""
    if [ -n "$PROJ_COMMON" ]; then
        case "$PROJ_COMMON" in
            /*) ;;
            *) PROJ_COMMON="$PROJ_REAL/$PROJ_COMMON" ;;
        esac
        PROJ_COMMON=$(real_dir "$PROJ_COMMON") || PROJ_COMMON=""
    fi
fi

RUN_DIR=""
if [ -n "$PROJ_TOP" ] && [ -n "$PROJ_COMMON" ]; then
    REL_SUB=""
    if [ "$PROJ_REAL" = "$PROJ_TOP" ]; then
        REL_SUB=""
    else
        case "$PROJ_REAL" in
            "$PROJ_TOP"/*) REL_SUB="${PROJ_REAL#"$PROJ_TOP/"}" ;;
            *) block_unjudgeable "CLAUDE_PROJECT_DIR is outside its git top-level" ;;
        esac
    fi

    CWD_TOP=$(git -C "$CWD_REAL" rev-parse --show-toplevel 2>/dev/null) || block_unjudgeable "payload cwd is not inside a git checkout of this project"
    CWD_TOP=$(real_dir "$CWD_TOP") || block_unjudgeable "cannot resolve checkout git top-level"
    CWD_COMMON=$(git -C "$CWD_REAL" rev-parse --git-common-dir 2>/dev/null) || block_unjudgeable "cannot resolve checkout git common dir"
    case "$CWD_COMMON" in
        /*) ;;
        *) CWD_COMMON="$CWD_REAL/$CWD_COMMON" ;;
    esac
    CWD_COMMON=$(real_dir "$CWD_COMMON") || block_unjudgeable "cannot resolve checkout git common dir"
    [ "$CWD_COMMON" = "$PROJ_COMMON" ] || block_unjudgeable "payload cwd belongs to a different git repository"

    if [ -z "$REL_SUB" ]; then
        RUN_DIR="$CWD_TOP"
    else
        CANDIDATE="$CWD_TOP/$REL_SUB"
        [ -d "$CANDIDATE" ] || block_unjudgeable "project subdirectory '$REL_SUB' does not exist in this checkout"
        CAND_REAL=$(real_dir "$CANDIDATE") || block_unjudgeable "cannot resolve '$REL_SUB' in this checkout"
        [ "$CAND_REAL" = "$CWD_TOP/$REL_SUB" ] || block_unjudgeable "project subdirectory '$REL_SUB' resolves outside the checkout"
        CAND_TOP=$(git -C "$CAND_REAL" rev-parse --show-toplevel 2>/dev/null) || block_unjudgeable "cannot verify git top-level for '$REL_SUB'"
        CAND_TOP=$(real_dir "$CAND_TOP") || block_unjudgeable "cannot verify git top-level for '$REL_SUB'"
        [ "$CAND_TOP" = "$CWD_TOP" ] || block_unjudgeable "project subdirectory '$REL_SUB' is a submodule or nested repository"
        RUN_DIR="$CAND_REAL"
    fi
else
    case "$CWD_REAL" in
        "$PROJ_REAL"|"$PROJ_REAL"/*)
            if command -v git >/dev/null 2>&1 && git -C "$CWD_REAL" rev-parse --show-toplevel >/dev/null 2>&1; then
                block_unjudgeable "payload cwd is inside a nested git repository"
            fi
            RUN_DIR="$PROJ_REAL"
            ;;
        *) block_unjudgeable "payload cwd is outside the project directory" ;;
    esac
fi

# Read commands and timeout from checkout ff.config.json if present, else project's.
if [ -e "$RUN_DIR/ff.config.json" ] || [ -L "$RUN_DIR/ff.config.json" ]; then
    RUN_CFG="$RUN_DIR/ff.config.json"
else
    RUN_CFG="$PROJ_REAL/ff.config.json"
fi
[ -f "$RUN_CFG" ] && [ -r "$RUN_CFG" ] || block_unjudgeable "cannot read $RUN_CFG"
jq -se 'length == 1 and (.[0] | type == "object")' "$RUN_CFG" >/dev/null 2>&1 || block_unjudgeable "$RUN_CFG is not a single JSON object"

if ! jq -e '(.testing | type == "object") and (.testing.command | type == "string" and test("\\S"))' "$RUN_CFG" >/dev/null 2>&1; then
    block_unjudgeable "missing or invalid testing.command in $RUN_CFG"
fi
TEST_CMD=$(jq -r '.testing.command + "x"' "$RUN_CFG")
TEST_CMD="${TEST_CMD%x}"

LINT_CMD=""
if jq -e '(.linting | type == "object") and (.linting.command | type == "string" and test("\\S"))' "$RUN_CFG" >/dev/null 2>&1; then
    LINT_CMD=$(jq -r '.linting.command + "x"' "$RUN_CFG")
    LINT_CMD="${LINT_CMD%x}"
fi

read_timeout() {
    jq -r '
        if (.teamGates | type == "object") and (.teamGates | has("timeoutSeconds")) then
            .teamGates.timeoutSeconds |
            if type == "number" and (. == floor) and . >= 1 and . <= 540 then floor | tostring
            else "480"
            end
        else
            "ABSENT"
        end
    ' "$1" 2>/dev/null
}

TIMEOUT_SEC=$(read_timeout "$RUN_CFG")
if [ "$TIMEOUT_SEC" = "ABSENT" ] && [ "$RUN_CFG" != "$PROJ_REAL/ff.config.json" ]; then
    TIMEOUT_SEC=$(read_timeout "$PROJ_REAL/ff.config.json")
fi
case "$TIMEOUT_SEC" in
    ''|*[!0-9]*) TIMEOUT_SEC=480 ;;
esac
[ "$TIMEOUT_SEC" -ge 1 ] && [ "$TIMEOUT_SEC" -le 540 ] || TIMEOUT_SEC=480

validate_command() {
    local label="$1" cmd="$2"
    case "$cmd" in
        *"no test specified"*) block_unjudgeable "placeholder $label command" ;;
    esac
    if ! printf '%s\n' "$cmd" | bash -n >/dev/null 2>&1; then
        block_unjudgeable "$label command has a shell syntax error"
    fi
}

validate_command "test" "$TEST_CMD"
if [ "$PHASE" = "green" ] && [ -n "$LINT_CMD" ]; then
    validate_command "lint" "$LINT_CMD"
fi

# If the project's own folder has package.json, the checkout folder must have one too
# (otherwise a package manager would walk up and run the parent package's script).
if [ -f "$PROJ_REAL/package.json" ] && [ ! -f "$RUN_DIR/package.json" ]; then
    block_unjudgeable "package.json exists in the project directory but is missing in $RUN_DIR"
fi

# Refusal state directory: common git dir for git repos, .claude/.sessions for non-git projects.
if [ -n "$PROJ_COMMON" ]; then
    STATE_DIR="$PROJ_COMMON/ff-team-gates"
else
    STATE_DIR="$PROJ_REAL/.claude/.sessions"
fi

safe_key() {
    if command -v sha256sum >/dev/null 2>&1; then
        printf '%s\0%s' "$1" "$2" | sha256sum | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        printf '%s\0%s' "$1" "$2" | shasum -a 256 | awk '{print $1}'
    else
        printf '%s\0%s' "$1" "$2" | od -An -tx1 | tr -d ' \n'
    fi
}

sweep_old_counters() {
    [ -d "$STATE_DIR" ] || return 0
    find "$STATE_DIR" -maxdepth 1 -type f -name 'team-gate-*.count' -mtime +7 -exec rm -f {} + 2>/dev/null || true
}

COUNT_KEY=$(safe_key "$SESSION_ID" "$TASK_ID")
COUNT_FILE="$STATE_DIR/team-gate-${COUNT_KEY}.count"

# Sweep expired counters (>7 days) and read prior count BEFORE running commands,
# so a command that cleans .claude/.sessions in a non-git project cannot erase prior refusals.
sweep_old_counters
PRIOR_COUNT=0
if [ -f "$COUNT_FILE" ]; then
    _raw_cnt=$(cat "$COUNT_FILE" 2>/dev/null || true)
    case "$_raw_cnt" in
        ''|*[!0-9]*) PRIOR_COUNT=0 ;;
        *) PRIOR_COUNT="$_raw_cnt" ;;
    esac
fi

record_refusal() {
    local why="$1"
    local new_count=$((PRIOR_COUNT + 1))
    if ! mkdir -p "$STATE_DIR" 2>/dev/null; then
        block_unjudgeable "cannot create refusal state directory ($STATE_DIR); ${why}"
    fi
    local tmp_cnt
    if ! tmp_cnt=$(mktemp "$STATE_DIR/.team-gate-tmp.XXXXXX" 2>/dev/null); then
        block_unjudgeable "cannot write refusal state directory ($STATE_DIR); ${why}"
    fi
    if ! printf '%s\n' "$new_count" > "$tmp_cnt" 2>/dev/null || ! mv -f "$tmp_cnt" "$COUNT_FILE" 2>/dev/null; then
        rm -f "$tmp_cnt" 2>/dev/null || true
        block_unjudgeable "cannot write refusal count ($COUNT_FILE); ${why}"
    fi
    if [ "$new_count" -ge 3 ]; then
        block_three_strikes "$why"
    fi
}

complete_task() {
    rm -f "$COUNT_FILE" 2>/dev/null || true
    sweep_old_counters
    exit 0
}

# In the git folder no test command cleans it away; when that cannot be written, the system's folder does.
if [ -n "$PROJ_COMMON" ] && mkdir -p "$STATE_DIR" 2>/dev/null; then
    WORK_TMP=$(mktemp -d "$STATE_DIR/team-gate-work.XXXXXX" 2>/dev/null) || WORK_TMP=""
fi
if [ -z "$WORK_TMP" ]; then
    WORK_TMP=$(mktemp -d 2>/dev/null) || block_unjudgeable "cannot create temporary directory"
fi

# Start one shared deadline over both commands, closing extra FDs.
start_deadline() {
    rm -f "$WORK_TMP/timeout" "$WORK_TMP/runner.pid" "$WORK_TMP/runner.pid.tmp"
    set -m
    (
        set +m
        exec 3>&- 4>&- 5>&- 6>&- 7>&- 8>&- 9>&-
        sleep "$TIMEOUT_SEC" || :
        : > "$WORK_TMP/timeout"
        _p=$(cat "$WORK_TMP/runner.pid" 2>/dev/null || true)
        if [ -n "$_p" ]; then
            kill -KILL -- "-$_p" 2>/dev/null || kill -KILL "$_p" 2>/dev/null || :
        fi
    ) </dev/null >/dev/null 2>&1 &
    CMD_TIMER=$!
    set +m
}

# Run one command in RUN_DIR inside its own process group under the shared deadline,
# writing to a file with descriptors 3..9 closed and ending any surviving process-group members.
LAST_CMD_EXIT=0
LAST_CMD_TIMED_OUT=0
run_under_deadline() {
    local cmd="$1"
    LAST_CMD_EXIT=0
    LAST_CMD_TIMED_OUT=0
    # A new file for each command: a server that the tests left running keeps writing into the old one.
    rm -f "$WORK_TMP/cmd.out"
    : > "$WORK_TMP/cmd.out"

    if [ -f "$WORK_TMP/timeout" ]; then
        LAST_CMD_TIMED_OUT=1
        return 0
    fi

    set -m
    (
        cd "$RUN_DIR" || exit 126
        exec 3>&- 4>&- 5>&- 6>&- 7>&- 8>&- 9>&-
        exec bash -c "$cmd"
    ) </dev/null >"$WORK_TMP/cmd.out" 2>&1 &
    CMD_RUNNER=$!
    set +m

    printf '%s\n' "$CMD_RUNNER" > "$WORK_TMP/runner.pid.tmp" && mv -f "$WORK_TMP/runner.pid.tmp" "$WORK_TMP/runner.pid"

    if [ -f "$WORK_TMP/timeout" ]; then
        kill -KILL -- "-$CMD_RUNNER" 2>/dev/null || kill -KILL "$CMD_RUNNER" 2>/dev/null || true
        wait "$CMD_RUNNER" 2>/dev/null || true
        rm -f "$WORK_TMP/runner.pid"
        CMD_RUNNER=""
        LAST_CMD_TIMED_OUT=1
        return 0
    fi

    wait "$CMD_RUNNER" 2>/dev/null || LAST_CMD_EXIT=$?
    rm -f "$WORK_TMP/runner.pid"
    kill -KILL -- "-$CMD_RUNNER" 2>/dev/null || true
    CMD_RUNNER=""

    [ ! -f "$WORK_TMP/timeout" ] || LAST_CMD_TIMED_OUT=1
}

check_unjudgeable_exit() {
    local label="$1" cmd="$2" code="$3" timed_out="$4"
    if [ "$timed_out" -eq 1 ]; then
        block_unjudgeable "$label command timed out after ${TIMEOUT_SEC}s"
    fi
    if [ "$code" -eq 124 ] || [ "$code" -ge 126 ]; then
        block_unjudgeable "$label command exited with status $code (not a valid test or lint result)"
    fi
    if [ "$code" -ge 2 ] && [ "$code" -le 6 ]; then
        if printf '%s\n' "$cmd" | grep -E '(^|[[:space:]/;&|()'\''"])(pytest|py\.test)($|[[:space:];&|()<>'\''"])' >/dev/null 2>&1; then
            block_unjudgeable "pytest ($label) exited with status $code (not a test failure)"
        fi
    fi
    if [ "$code" -ne 0 ]; then
        if grep -Eq 'Missing script:|Command "[^"]+" not found|find a script named|Script not found|no test specified|No workspaces found' "$WORK_TMP/cmd.out" 2>/dev/null; then
            block_unjudgeable "$label command reported a missing or placeholder script (exit $code)"
        fi
    fi
}

start_deadline
run_under_deadline "$TEST_CMD"
check_unjudgeable_exit "test" "$TEST_CMD" "$LAST_CMD_EXIT" "$LAST_CMD_TIMED_OUT"

if [ "$PHASE" = "red" ]; then
    stop_cmd
    if [ "$LAST_CMD_EXIT" -ne 0 ]; then
        if ! grep -q '[^[:space:]]' "$WORK_TMP/cmd.out" 2>/dev/null; then
            block_unjudgeable "test command failed (exit $LAST_CMD_EXIT) without output; let the command speak (e.g. without --silent)"
        fi
        complete_task
    fi
    record_refusal "red phase expects failing tests, but tests passed (exit 0)"
    printf 'QUALITY GATE (phase: red): Tests passed, but red phase requires failing tests.\n\nLast 15 lines of output:\n' >&2
    tail -n 15 "$WORK_TMP/cmd.out" >&2
    exit 2
fi

# PHASE == green
if [ "$LAST_CMD_EXIT" -ne 0 ]; then
    stop_cmd
    record_refusal "green phase tests failed (exit $LAST_CMD_EXIT)"
    printf 'QUALITY GATE (phase: green): Tests failed (exit %s).\n\nLast 15 lines of output:\n' "$LAST_CMD_EXIT" >&2
    tail -n 15 "$WORK_TMP/cmd.out" >&2
    exit 2
fi

if [ -n "$LINT_CMD" ]; then
    run_under_deadline "$LINT_CMD"
    stop_cmd
    check_unjudgeable_exit "lint" "$LINT_CMD" "$LAST_CMD_EXIT" "$LAST_CMD_TIMED_OUT"
    if [ "$LAST_CMD_EXIT" -ne 0 ]; then
        record_refusal "green phase linting failed (exit $LAST_CMD_EXIT)"
        printf 'QUALITY GATE (phase: green): Linting failed (exit %s).\n\nLast 15 lines of output:\n' "$LAST_CMD_EXIT" >&2
        tail -n 15 "$WORK_TMP/cmd.out" >&2
        exit 2
    fi
else
    stop_cmd
fi

complete_task
