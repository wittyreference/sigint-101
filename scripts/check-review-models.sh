#!/bin/bash
# ABOUTME: Compares the model that served each subagent in a session against the session's own model.
# ABOUTME: Reads session_start and subagent_complete events; exit 1 on any mismatch, 2 when the session model is unrecorded.

# Usage: scripts/check-review-models.sh <session_id> [--events FILE]
#
# The served model is the `served_model` field subagent-log.sh records from the subagent's own
# transcript; the session's model is the `model` field of that session's session_start event.
# A seat whose served model differs from the session's is reported as MISMATCH — a tier the
# caller did not choose, in either direction. "unknown" is reported as UNKNOWN and never counted
# as a match. There is no list of model names to fail on: names rot at every rename, and a
# per-seat comparison catches a downgrade from any tier to any other.
#
# Exit codes: 0 every known seat matches; 1 at least one MISMATCH; 2 nothing to compare —
# the session's model is unrecorded (a session_start without a model field), no events file
# was found, or jq is missing; 64 bad usage.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

SESSION_ID=""
EVENTS_OVERRIDE=""
while [ $# -gt 0 ]; do
    case "$1" in
        --events)
            [ $# -ge 2 ] || { echo "--events needs a file argument" >&2; exit 64; }
            EVENTS_OVERRIDE="$2"; shift 2 ;;
        -h|--help) sed -n '5,16p' "$0"; exit 0 ;;
        -*) echo "Unknown argument: $1" >&2; exit 64 ;;
        *) SESSION_ID="$1"; shift ;;
    esac
done

if [ -z "$SESSION_ID" ]; then
    echo "Usage: $(basename "$0") <session_id> [--events FILE]" >&2
    exit 64
fi

if ! command -v jq &>/dev/null; then
    echo "ERROR: jq is required" >&2
    exit 2
fi

if [ -n "$EVENTS_OVERRIDE" ]; then
    EVENTS_FILE="$EVENTS_OVERRIDE"
else
    # Same log-directory routing as the hooks: .meta/logs in meta-development, else .claude/logs.
    LOG_DIR="${CLAUDE_LOGS_DIR:-$PROJECT_ROOT/.claude/logs}"
    [ -d "$PROJECT_ROOT/.meta/logs" ] && LOG_DIR="$PROJECT_ROOT/.meta/logs"
    source "$SCRIPT_DIR/_resolve-events-file.sh"
    resolve_events_file "$LOG_DIR"
fi

if [ -z "${EVENTS_FILE:-}" ] || [ ! -f "$EVENTS_FILE" ]; then
    echo "No events file found (looked for ${EVENTS_FILE:-events.jsonl})" >&2
    exit 2
fi

SESSION_MODEL=$(jq -r --arg sid "$SESSION_ID" \
    'select(.event_type == "session_start" and .session_id == $sid) | .model // empty | select(. != "" and . != "unknown")' \
    "$EVENTS_FILE" 2>/dev/null | tail -1)

SEATS=$(jq -c --arg sid "$SESSION_ID" \
    'select(.event_type == "subagent_complete" and .session_id == $sid) | {agent_id: (.agent_id // ""), type: (.subagent_type // "unknown"), served: (.served_model // "unknown"), effort: (.effort_level // "unknown")}' \
    "$EVENTS_FILE" 2>/dev/null)

if [ -z "$SESSION_MODEL" ]; then
    echo "Session $SESSION_ID: no session_start event with a model field — nothing to compare against." >&2
    echo "$SEATS" | jq -r 'select(.agent_id != "") | "UNCOMPARED agent=\(.agent_id) type=\(.type) served=\(.served) effort=\(.effort)"'
    exit 2
fi

MATCH=0; MISMATCH=0; UNKNOWN=0
while IFS= read -r seat; do
    [ -n "$seat" ] || continue
    aid=$(echo "$seat" | jq -r '.agent_id'); typ=$(echo "$seat" | jq -r '.type')
    served=$(echo "$seat" | jq -r '.served'); effort=$(echo "$seat" | jq -r '.effort')
    if [ "$served" = "unknown" ] || [ -z "$served" ]; then
        UNKNOWN=$((UNKNOWN + 1))
        echo "UNKNOWN   agent=$aid type=$typ served=unknown session=$SESSION_MODEL effort=$effort"
    elif [ "$served" = "$SESSION_MODEL" ]; then
        MATCH=$((MATCH + 1))
        echo "MATCH     agent=$aid type=$typ served=$served effort=$effort"
    else
        MISMATCH=$((MISMATCH + 1))
        echo "MISMATCH  agent=$aid type=$typ served=$served session=$SESSION_MODEL effort=$effort"
    fi
done <<< "$SEATS"

echo "Session $SESSION_ID model=$SESSION_MODEL seats=$((MATCH + MISMATCH + UNKNOWN)) match=$MATCH mismatch=$MISMATCH unknown=$UNKNOWN"
[ "$MISMATCH" -eq 0 ] || exit 1
exit 0
