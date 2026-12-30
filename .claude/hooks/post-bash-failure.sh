#!/bin/bash
# ABOUTME: PostToolUseFailure hook for Bash: records failed/interrupted bash_command and test_run events.
# ABOUTME: Increments the session tool-call counter only; emits no deploy, fetch, notification, or doc reminder.

# Missing `result` on bash_command/test_run is the current PostToolUse (post-bash.sh) convention for
# exit-zero commands (explicit legacy exit_code fields on older logs are preserved by readers).
# `result` ("failed" or "interrupted") reflects the status of the whole shell command as the client
# reports it (for example, without pipefail, `npm test | tail` succeeds when tail exits 0), not individual test outcomes.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_read-stdin.sh"
read_hook_stdin _POST_BASH_FAIL_INPUT || true

if [ -z "$_POST_BASH_FAIL_INPUT" ] || ! command -v jq &>/dev/null; then
    exit 0
fi

COMMAND="$(printf '%s' "$_POST_BASH_FAIL_INPUT" | jq -r '.tool_input.command // empty' 2>/dev/null)"
_POST_BASH_FAIL_SESSION_ID="$(printf '%s' "$_POST_BASH_FAIL_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
IS_INTERRUPT="$(printf '%s' "$_POST_BASH_FAIL_INPUT" | jq -r '.is_interrupt // false' 2>/dev/null)"

if [ -z "$COMMAND" ]; then
    exit 0
fi

RESULT="failed"
if [ "$IS_INTERRUPT" = "true" ]; then
    RESULT="interrupted"
fi

# Asked for by itself: a project can have an older _meta-mode.sh, which neither brings it nor finds the project
# from a repository inside of it.
source "$SCRIPT_DIR/_project-root.sh"
ff_project_root
source "$SCRIPT_DIR/_meta-mode.sh"
ff_can_write_state || exit 0

# Share the session tool-call counter with post-bash.sh and post-write.sh.
if [ -n "$_POST_BASH_FAIL_SESSION_ID" ]; then
    _BASH_SESSION_DIR="$(dirname "$CLAUDE_PENDING_ACTIONS")"
    _BASH_SESSIONS_DIR="$_BASH_SESSION_DIR/.sessions"
    mkdir -p "$_BASH_SESSIONS_DIR"
    COUNTER_FILE="$_BASH_SESSIONS_DIR/${_POST_BASH_FAIL_SESSION_ID}.tool-calls"
    COUNT=$(cat "$COUNTER_FILE" 2>/dev/null || echo 0)
    COUNT=$((COUNT + 1))
    echo "$COUNT" > "$COUNTER_FILE"
fi

source "$SCRIPT_DIR/_emit-event.sh"
EMIT_SESSION_ID="$_POST_BASH_FAIL_SESSION_ID"

emit_event "bash_command" "$(jq -nc --arg cmd "$COMMAND" --arg res "$RESULT" '{command: $cmd, result: $res}')"

# Test-command expression matches post-bash.sh (held equal by test-all-hooks.sh).
if echo "$COMMAND" | grep -qE "(npm\s+(test|run\s+test)|jest|vitest|pytest|cargo\s+test|go\s+test|make\s+test)"; then
    emit_event "test_run" "$(jq -nc --arg cmd "$COMMAND" --arg res "$RESULT" '{command: $cmd, result: $res}')"
fi

exit 0
