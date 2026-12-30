#!/bin/bash
# ABOUTME: Hook for SubagentStop events - logs agent type and triggers doc update reminder.
# ABOUTME: Records the served model and effort level on subagent_complete; the SubagentStop checkpoint that triggers the doc flywheel.

# Subagent completion is a great time to remind about docs because:
# - Work was just completed that might need documenting
# - There's a natural pause before the next task
# - The debounce (2 min) prevents spam during rapid subagent calls

# Read JSON input from stdin (CC v2.1.47+ provides last_assistant_message,
# CC v2.1.69+ provides agent_id and agent_type)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_read-stdin.sh"
read_hook_stdin HOOK_INPUT || true

source "$SCRIPT_DIR/_meta-mode.sh"

# Source config reader
if [ -f "$SCRIPT_DIR/_config-reader.sh" ]; then
    source "$SCRIPT_DIR/_config-reader.sh"
fi

# Log agent completion with type info if available
SERVED_MODEL="unknown"
EFFORT_LEVEL="unknown"
if [ -n "$HOOK_INPUT" ] && command -v jq &>/dev/null; then
    AGENT_TYPE=$(echo "$HOOK_INPUT" | jq -r '.agent_type // "unknown"' 2>/dev/null)
    AGENT_ID=$(echo "$HOOK_INPUT" | jq -r '.agent_id // ""' 2>/dev/null)

    # The model that actually served the subagent is an observation, not a setting: it is the
    # model on the last assistant message of the subagent's own transcript. The hooks reference
    # documents agent_transcript_path and effort.level on the SubagentStop input and $CLAUDE_EFFORT
    # <!-- verified: code.claude.com/docs/en/hooks 2026-09-08 -->; the transcript shape read below
    # (a "message.model" field on lines of type "assistant") is observed, not documented, so a
    # transcript that lacks it records "unknown", never a guessed value. The transcript can also lag
    # the hook (the page says so), so "unknown" on a short seat may be a write race.
    AGENT_TRANSCRIPT=$(echo "$HOOK_INPUT" | jq -r '.agent_transcript_path // ""' 2>/dev/null)
    AGENT_TRANSCRIPT="${AGENT_TRANSCRIPT/#\~/$HOME}"
    if [ -n "$AGENT_TRANSCRIPT" ] && [ -f "$AGENT_TRANSCRIPT" ]; then
        LAST_MODEL=$(jq -r 'select(.type == "assistant") | .message.model // empty' "$AGENT_TRANSCRIPT" 2>/dev/null | tail -1)
        [ -n "$LAST_MODEL" ] && SERVED_MODEL="$LAST_MODEL"
    fi
    INPUT_EFFORT=$(echo "$HOOK_INPUT" | jq -r '.effort.level // ""' 2>/dev/null)
    if [ -n "$INPUT_EFFORT" ]; then
        EFFORT_LEVEL="$INPUT_EFFORT"
    elif [ -n "${CLAUDE_EFFORT:-}" ]; then
        EFFORT_LEVEL="$CLAUDE_EFFORT"
    fi

    if [ "$AGENT_TYPE" != "unknown" ] && [ "$AGENT_TYPE" != "null" ]; then
        echo "Subagent completed: type=$AGENT_TYPE id=${AGENT_ID:0:8} served_model=$SERVED_MODEL effort=$EFFORT_LEVEL" >&2
    fi
fi

# Structured event emission (observability)
if [ -n "$HOOK_INPUT" ] && command -v jq &>/dev/null; then
    SUBAGENT_SESSION_ID=$(echo "$HOOK_INPUT" | jq -r '.session_id // ""' 2>/dev/null)
    source "$SCRIPT_DIR/_emit-event.sh"
    EMIT_SESSION_ID="$SUBAGENT_SESSION_ID"
    emit_event "subagent_complete" "$(jq -nc \
        --arg type "${AGENT_TYPE:-unknown}" \
        --arg aid "${AGENT_ID:-}" \
        --arg served "$SERVED_MODEL" \
        --arg effort "$EFFORT_LEVEL" \
        '{subagent_type: $type, agent_id: $aid, served_model: $served, effort_level: $effort}')"
fi

# Call the consolidated flywheel-doc-check (environment-aware)
FLYWHEEL_HOOK="$SCRIPT_DIR/flywheel-doc-check.sh"
if [ -x "$FLYWHEEL_HOOK" ]; then
    "$FLYWHEEL_HOOK"
fi

# Trigger learning exercise generation after autonomous work completes
LEARNING_HOOK="$SCRIPT_DIR/generate-learning-exercises.sh"
if [ -x "$LEARNING_HOOK" ]; then
    "$LEARNING_HOOK" 2>/dev/null || true
fi

exit 0
