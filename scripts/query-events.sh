#!/bin/bash
# ABOUTME: Query structured events from the observability JSONL log.
# ABOUTME: Convenience wrapper around jq for common event queries.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Detect meta-mode for correct log path
if [ -d "$PROJECT_ROOT/.meta" ]; then
    EVENTS_FILE="$PROJECT_ROOT/.meta/logs/events.jsonl"
else
    EVENTS_FILE="$PROJECT_ROOT/.claude/logs/events.jsonl"
fi

# Tests and out-of-tree callers point at another log with FF_EVENTS_FILE.
EVENTS_FILE="${FF_EVENTS_FILE:-$EVENTS_FILE}"

if [ ! -f "$EVENTS_FILE" ]; then
    echo "No events file found at $EVENTS_FILE"
    echo "Events are emitted by hooks during normal Claude Code operation."
    exit 0
fi

# shown: a value as text on one line. Control characters are written as in JSON (\n, \t, \u001b); quotes and backslashes stand as they are.
SHOWN='def shown: tostring | tojson | .[1:-1] | gsub("\\\\(?<c>[\"\\\\])"; .c); '

usage() {
    cat <<EOF
Usage: $(basename "$0") <command> [args]

Commands:
  summary              Event counts by type
  failures             Failed or interrupted bash commands (and legacy non-zero exit codes)
  timeline [N]         Last N events chronologically (default: 20)
  session <id>         Filter to specific session (prefix match)
  safety               Safety check events (injection detection)
  deploys              Deployment events
  tests                Test run events
  types                List all event types seen
  vulns                Vulnerability scan events
  knowledge            Knowledge miss events (RAG decision data)
  fetches [session]    Network fetches and package installs (fetch, web_tool_use); flags UNPINNED and NEW-HOST
  today                Events from today only
  raw                  Dump raw JSONL

Examples:
  $(basename "$0") summary
  $(basename "$0") timeline 50
  $(basename "$0") session abc123
  $(basename "$0") safety
EOF
}

if [ $# -eq 0 ]; then
    usage
    exit 0
fi

COMMAND="$1"
shift

case "$COMMAND" in
    summary)
        echo "Event counts by type:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -s 'group_by(.event_type) | map({type: .[0].event_type, count: length}) | sort_by(-.count) | .[] | "\(.type): \(.count)"' "$EVENTS_FILE" | tr -d '"'
        echo ""
        TOTAL=$(wc -l < "$EVENTS_FILE" | tr -d ' ')
        echo "Total events: $TOTAL"
        ;;

    failures)
        echo "Failed bash commands:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        # Current PostToolUse (post-bash.sh) omits `result` on success; PostToolUseFailure records
        # `result: "failed"` or `"interrupted"`. Preserve explicit legacy non-zero exit_code rows.
        jq -sr '[.[] | select(.event_type == "bash_command" and (.result == "failed" or .result == "interrupted" or (.exit_code != null and .exit_code != 0)))] | if length == 0 then "None" else .[] | "\(.timestamp) \(if .result == "failed" or .result == "interrupted" then "result=\(.result)" else "exit=\(.exit_code)" end) cmd=\((.command // "") | gsub("\r"; "\\r") | gsub("\n"; "\\n"))" end' "$EVENTS_FILE"
        ;;

    timeline)
        N="${1:-20}"
        echo "Last $N events:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        tail -n "$N" "$EVENTS_FILE" | jq -r '"\(.timestamp) [\(.event_type)] \(del(.timestamp, .event_type, .session_id) | to_entries | map("\(.key)=\(.value)") | join(" "))"'
        ;;

    session)
        if [ $# -eq 0 ]; then
            echo "Usage: $(basename "$0") session <session_id_prefix>"
            exit 1
        fi
        SESSION_PREFIX="$1"
        echo "Events for session $SESSION_PREFIX*:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -r "select(.session_id | startswith(\"$SESSION_PREFIX\")) | \"\(.timestamp) [\(.event_type)] \(del(.timestamp, .event_type, .session_id) | to_entries | map(\"\(.key)=\(.value)\") | join(\" \"))\"" "$EVENTS_FILE"
        ;;

    safety)
        echo "Safety check events:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -sr "$SHOWN"'[.[] | select(.event_type == "safety_check")] | if length == 0 then "No safety events recorded" else .[] | "\(.timestamp | shown) check=\(.check | shown) source=\(.input_source | shown) result=\(.result | shown) \(if .matched_pattern then "pattern=\(.matched_pattern | shown)" else "" end)" end' "$EVENTS_FILE"
        ;;

    deploys)
        echo "Deployment events:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -sr "$SHOWN"'[.[] | select(.event_type == "deploy")] | if length == 0 then "No deployments recorded" else .[] | "\(.timestamp | shown) \(.command // "unknown" | shown)" end' "$EVENTS_FILE"
        ;;

    tests)
        echo "Test run events:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -sr "$SHOWN"'[.[] | select(.event_type == "test_run")] | if length == 0 then "No test runs recorded" else .[] | "\(.timestamp | shown) \(.command // "unknown" | shown)" end' "$EVENTS_FILE"
        ;;

    types)
        echo "Event types seen:"
        jq -r '.event_type' "$EVENTS_FILE" | sort -u
        ;;

    today)
        TODAY=$(date -u +%Y-%m-%d)
        echo "Events from $TODAY:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -r "select(.timestamp | startswith(\"$TODAY\")) | \"\(.timestamp) [\(.event_type)] \(del(.timestamp, .event_type, .session_id) | to_entries | map(\"\(.key)=\(.value)\") | join(\" \"))\"" "$EVENTS_FILE"
        ;;

    raw)
        cat "$EVENTS_FILE"
        ;;

    vulns)
        echo "Vulnerability scan events:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        jq -sr "$SHOWN"'[.[] | select(.event_type == "vuln_scan")] | if length == 0 then "No scans recorded" else .[] | "\(.timestamp | shown) total=\(.total | shown) critical=\(.critical | shown) high=\(.high | shown) new=\(.new | shown) resolved=\(.resolved | shown)" end' "$EVENTS_FILE"
        ;;

    knowledge)
        echo "Knowledge miss events:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        MISSES=$(jq -s '[.[] | select(.event_type == "knowledge_miss")]' "$EVENTS_FILE")
        COUNT=$(echo "$MISSES" | jq 'length')
        if [ "$COUNT" -eq 0 ]; then
            echo "No knowledge misses recorded yet."
            echo "Use /knowledge-miss to log when Claude lacks expected context."
        else
            echo "Total: $COUNT misses"
            echo ""
            echo "By category:"
            echo "$MISSES" | jq -r 'group_by(.category) | map({cat: .[0].category, count: length}) | sort_by(-.count) | .[] | "  \(.cat): \(.count)"'
            echo ""
            echo "Last 5:"
            echo "$MISSES" | jq -r '.[-5:] | .[] | "  \(.timestamp) [\(.category)] \(.description)"'

            # 7-day window stats for RAG decision threshold
            WEEK_AGO=$(date -u -v-7d +%Y-%m-%dT 2>/dev/null || date -u -d '7 days ago' +%Y-%m-%dT 2>/dev/null || echo "")
            if [ -n "$WEEK_AGO" ]; then
                WEEK_COUNT=$(echo "$MISSES" | jq --arg since "$WEEK_AGO" '[.[] | select(.timestamp >= $since)] | length')
                WEEK_SEMANTIC=$(echo "$MISSES" | jq --arg since "$WEEK_AGO" '[.[] | select(.timestamp >= $since and .category == "semantic_gap")] | length')
                echo ""
                echo "7-day window: $WEEK_COUNT misses ($WEEK_SEMANTIC semantic_gap)"
            fi
        fi
        ;;

    fetches)
        # Network fetches and package installs: `fetch` (from post-bash.sh) and `web_tool_use` (from
        # post-fetch.sh), plus bash_command events from before the fetch event existed that match the same
        # shape. Flags UNPINNED installs and the first appearance of a host in the log.
        SESSION_PREFIX="${1:-}"
        echo "Fetched and installed${SESSION_PREFIX:+ (session $SESSION_PREFIX*)}:"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━"
        # Slurped so that bash_command rows are consulted only for logs written before the fetch event
        # existed; once any fetch event is present, every fetch already has a bash_command twin.
        # NEW-HOST is judged against the whole log, not the selected session: a host first seen in an
        # earlier session is not new. The session filter is applied when printing.
        jq -s -r '
          (any(.[]; .event_type == "fetch")) as $has_fetch
          | .[]
          | select(.event_type == "fetch" or .event_type == "web_tool_use"
                   or (($has_fetch | not) and .event_type == "bash_command" and .result != "failed" and .result != "interrupted" and ((.command // "") | test("(^|[^a-zA-Z])(curl|wget) |pip3? install |npm (install|i|add|ci)( |$)|npx [a-zA-Z@]|git clone |gh release download|brew install "))))
          | (if .event_type == "web_tool_use" then (if .host then [{k:"host", s:.host}] else [{k:"search", s:("search: " + (.query // ""))}] end)
             elif (.urls // []) | length > 0 then [.urls[] | {k:"host", s:(sub("^[a-zA-Z]+://"; "") | sub("[/:?].*$"; ""))}]
             elif (.packages // []) | length > 0 then [.packages[] | {k:"pkg", s:.}]
             else [{k:"bash", s:"(bash)"}] end) as $subjects
          | $subjects[] as $s
          | "\(.timestamp)\t\($s.s)\t\(if .event_type == "fetch" and .pinned == false and ((.packages // []) | length > 0) then "UNPINNED" else "-" end)\t\($s.k)\t\((.session_id // ""))\t\((.command // .url // .query // "") | gsub("\n"; " ") | .[0:70])"
        ' "$EVENTS_FILE" \
        | awk -F'\t' -v sp="$SESSION_PREFIX" 'BEGIN{OFS="  "} { flag=$3; if ($4 == "host" && !($2 in seen)) { seen[$2]=1; flag = (flag=="-") ? "NEW-HOST" : flag "+NEW-HOST" } if (sp == "" || index($5, sp) == 1) print $1, $2, flag, $6 }' \
        || true
        echo ""
        echo "Confirm any UNPINNED install or NEW-HOST you do not recognise."
        ;;

    *)
        echo "Unknown command: $COMMAND"
        usage
        exit 1
        ;;
esac
