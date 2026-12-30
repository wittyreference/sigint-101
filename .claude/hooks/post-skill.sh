#!/bin/bash
# ABOUTME: Post-skill hook for tracking which skills/slash commands get invoked.
# ABOUTME: Emits skill_invoked events to the structured JSONL observability log.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_read-stdin.sh"
read_hook_stdin HOOK_INPUT || true

if [ -z "$HOOK_INPUT" ] || ! command -v jq &>/dev/null; then
    exit 0
fi

SKILL_NAME="$(echo "$HOOK_INPUT" | jq -r '.tool_input.skill // empty' 2>/dev/null)"
SKILL_ARGS="$(echo "$HOOK_INPUT" | jq -r '.tool_input.args // empty' 2>/dev/null)"
SESSION_ID="$(echo "$HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"

if [ -z "$SKILL_NAME" ]; then
    exit 0
fi

source "$SCRIPT_DIR/_meta-mode.sh"
source "$SCRIPT_DIR/_emit-event.sh"

EMIT_SESSION_ID="$SESSION_ID"
emit_event "skill_invoked" "$(jq -nc \
    --arg skill "$SKILL_NAME" \
    --arg args "${SKILL_ARGS:0:200}" \
    '{skill: $skill, args: $args}')" || true
exit 0
