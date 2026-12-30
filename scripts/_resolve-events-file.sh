#!/bin/bash
# ABOUTME: Shared helper that resolves EVENTS_FILE for the eval scripts (eval-summary, eval-baseline, eval-regression).
# ABOUTME: Source it, then call resolve_events_file LOG_DIR — prefers the live events.jsonl, else the newest rotated events-*.jsonl.

# resolve_events_file LOG_DIR
#
# Sets EVENTS_FILE to "$LOG_DIR/events.jsonl" when the live file exists; otherwise to the
# newest "$LOG_DIR/events-*.jsonl" archive (the rotation stamp sorts lexically by date, so the
# last glob match is the newest); otherwise to an empty string. Callers test
# `[ -n "$EVENTS_FILE" ] && [ -f "$EVENTS_FILE" ]` before reading. Uses a glob rather than
# `ls | tail` so it is safe under `set -euo pipefail` when no archive exists.
resolve_events_file() {
    local log_dir="$1"
    local archive
    EVENTS_FILE=""
    if [ -f "$log_dir/events.jsonl" ]; then
        EVENTS_FILE="$log_dir/events.jsonl"
        return 0
    fi
    for archive in "$log_dir"/events-*.jsonl; do
        [ -f "$archive" ] && EVENTS_FILE="$archive"
    done
    return 0
}
