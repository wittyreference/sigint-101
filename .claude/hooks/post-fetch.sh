#!/bin/bash
# ABOUTME: PostToolUse hook for WebFetch and WebSearch: records a web_tool_use event (tool, url or query, host).
# ABOUTME: Ledger completeness and citation trail: fetched content enters context (an injection surface) and the URL is on record; no gate.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_read-stdin.sh"
read_hook_stdin _POST_FETCH_INPUT || true
[ -n "$_POST_FETCH_INPUT" ] || exit 0
command -v jq >/dev/null 2>&1 || exit 0

source "$SCRIPT_DIR/_meta-mode.sh"
source "$SCRIPT_DIR/_emit-event.sh"

TOOL="$(echo "$_POST_FETCH_INPUT" | jq -r '.tool_name // empty' 2>/dev/null)"
URL="$(echo "$_POST_FETCH_INPUT" | jq -r '.tool_input.url // empty' 2>/dev/null)"
QUERY="$(echo "$_POST_FETCH_INPUT" | jq -r '.tool_input.query // empty' 2>/dev/null)"
EMIT_SESSION_ID="$(echo "$_POST_FETCH_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
# agent_type is present when the hook fires inside a subagent (hooks reference, common input fields).
AGENT="$(echo "$_POST_FETCH_INPUT" | jq -r '.agent_type // empty' 2>/dev/null)"

[ -n "$TOOL" ] || exit 0
[ -n "$URL$QUERY" ] || exit 0

# Host is computed from the URL, never typed: the fetch list in /wrap-up groups by it.
HOST=""
if [ -n "$URL" ]; then
    HOST="$(printf '%s' "$URL" | sed -E 's#^[a-zA-Z]+://##; s#[/:?].*$##')"
fi

emit_event "web_tool_use" "$(jq -nc --arg tool "$TOOL" --arg url "$URL" --arg query "$QUERY" --arg host "$HOST" --arg agent "$AGENT" \
    '{tool: $tool} + (if $url != "" then {url: $url, host: $host} else {} end) + (if $query != "" then {query: $query} else {} end) + (if $agent != "" then {agent: $agent} else {} end)')"

exit 0
