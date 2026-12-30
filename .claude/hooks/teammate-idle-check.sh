#!/bin/bash
# ABOUTME: Documentation check hook for TeammateIdle events, behind teamGates.enabled.
# ABOUTME: Delegates to flywheel-doc-check.sh when enabled; TeammateIdle carries no task data.

# Fast-exit when switch is off, config missing/invalid, or jq unavailable (no helpers, no git).
CFG_DIR="${CLAUDE_PROJECT_DIR:-}"
[ -n "$CFG_DIR" ] && [ -f "$CFG_DIR/ff.config.json" ] && [ -r "$CFG_DIR/ff.config.json" ] || exit 0
command -v jq >/dev/null 2>&1 || exit 0
jq -se 'length == 1 and (.[0] | type == "object") and (.[0].teamGates | type == "object") and .[0].teamGates.enabled == true' "$CFG_DIR/ff.config.json" >/dev/null 2>&1 || exit 0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FLYWHEEL_HOOK="$SCRIPT_DIR/flywheel-doc-check.sh"
if [ -x "$FLYWHEEL_HOOK" ]; then
    "$FLYWHEEL_HOOK" 2>/dev/null || true
fi

exit 0
