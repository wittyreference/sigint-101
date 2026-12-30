#!/bin/bash
# ABOUTME: Status line for Claude Code: model, folder, and context-window use — green under 40%, amber under 70%, red above, "n/a" when absent.
# The stdin fields (model.display_name, workspace.current_dir, context_window.used_percentage) are documented on the
# status line page <!-- verified: code.claude.com/docs/en/statusline 2026-09-09 -->.
# ABOUTME: Reads the JSON Claude Code sends on stdin; costs no API tokens. The human's gauge for /clear at a topic switch or /compact in a long task.

input=$(cat)
if ! command -v jq >/dev/null 2>&1; then
    echo "context: (jq not installed)"
    exit 0
fi
MODEL=$(printf '%s' "$input" | jq -r '.model.display_name // "?"')
DIR=$(printf '%s' "$input" | jq -r '.workspace.current_dir // ""')
# A missing reading is printed as "n/a", never as a number: 0% would read as an empty window.
PCT=$(printf '%s' "$input" | jq -r '.context_window.used_percentage // empty' | cut -d. -f1)
RESET=$'\e[0m'
case "$PCT" in
    ''|*[!0-9]*) printf '[%s] %s | context n/a\n' "$MODEL" "${DIR##*/}"; exit 0 ;;
esac
if [ "$PCT" -lt 40 ]; then COLOR=$'\e[32m'; elif [ "$PCT" -lt 70 ]; then COLOR=$'\e[33m'; else COLOR=$'\e[31m'; fi
printf '[%s] %s | %s%s%% context%s\n' "$MODEL" "${DIR##*/}" "$COLOR" "$PCT" "$RESET"
