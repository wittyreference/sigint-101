#!/bin/bash
# ABOUTME: Post-bash hook for tracking command completions: bash_command, test_run, deploy, and fetch events.
# ABOUTME: The fetch event (network fetches, package installs) is computed from the command string — urls, packages, pinned.

# ============================================
# PARSE TOOL INPUT FROM STDIN
# ============================================
# Claude Code passes tool input as JSON on stdin, not env vars.
# Capture it before anything else consumes stdin.
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_read-stdin.sh"
read_hook_stdin _POST_BASH_HOOK_INPUT || true

# ============================================
# COMPACT-PENDING MARKER CHECK
# ============================================
# After auto-compaction, PreCompact leaves a marker file. Pick it up here
# to run the compaction summary extraction (since SessionStart only fires
# for manual /compact, not auto-compaction).
_check_compact_pending() {
    local HOOK_DIR="$(dirname "${BASH_SOURCE[0]}")"
    source "$HOOK_DIR/_meta-mode.sh"
    ff_can_write_state || exit 0
    local MARKER
    if [ "$CLAUDE_META_MODE" = "true" ]; then
        MARKER="$PROJECT_ROOT/.meta/.compact-pending"
    else
        MARKER="$PROJECT_ROOT/.claude/.compact-pending"
    fi
    if [ -f "$MARKER" ]; then
        "$HOOK_DIR/post-compact-summary.sh" < "$MARKER"
        rm -f "$MARKER"
    fi
}
_check_compact_pending

COMMAND=""
_POST_BASH_SESSION_ID=""
if [ -n "$_POST_BASH_HOOK_INPUT" ] && ! command -v jq &> /dev/null; then
    echo "WARNING: jq not installed — post-bash hooks disabled (deployment tracking). Run: brew install jq" >&2
fi
if [ -n "$_POST_BASH_HOOK_INPUT" ] && command -v jq &> /dev/null; then
    COMMAND="$(echo "$_POST_BASH_HOOK_INPUT" | jq -r '.tool_input.command // empty' 2>/dev/null)"
    _POST_BASH_SESSION_ID="$(echo "$_POST_BASH_HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
fi

# Exit if no command
if [ -z "$COMMAND" ]; then
    exit 0
fi

# Source config reader
if [ -f "$SCRIPT_DIR/_config-reader.sh" ]; then
    source "$SCRIPT_DIR/_config-reader.sh"
fi

# Source meta-mode detection for environment-aware paths
source "$SCRIPT_DIR/_meta-mode.sh"
# Cross-platform helpers (portable notifications, etc.)
source "$SCRIPT_DIR/_platform.sh"

# ============================================
# TOOL-CALL COUNTER (context pressure awareness)
# ============================================
if [ -n "$_POST_BASH_SESSION_ID" ]; then
    _BASH_SESSION_DIR="$(dirname "$CLAUDE_PENDING_ACTIONS")"
    _BASH_SESSIONS_DIR="$_BASH_SESSION_DIR/.sessions"
    mkdir -p "$_BASH_SESSIONS_DIR"
    COUNTER_FILE="$_BASH_SESSIONS_DIR/${_POST_BASH_SESSION_ID}.tool-calls"
    COUNT=$(cat "$COUNTER_FILE" 2>/dev/null || echo 0)
    COUNT=$((COUNT + 1))
    echo "$COUNT" > "$COUNTER_FILE"
    if [ $((COUNT % 50)) -eq 0 ]; then
        echo "Context checkpoint: $COUNT tool calls this session." >&2
    fi
fi

# ============================================
# DEPLOYMENT COMPLETION (CONFIG-DRIVEN)
# ============================================

DEPLOY_CMD=$(ff_config ".deployment.command" "" 2>/dev/null)
if [ -n "$DEPLOY_CMD" ] && echo "$COMMAND" | grep -qF "$DEPLOY_CMD"; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "Deployment command completed."
    echo "Check the output above for deployed URLs."
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""

    # Send desktop notification (cross-platform)
    notify_desktop "Claude Code" "Deployment complete - check terminal for URLs"
fi

# ============================================
# TEST/BUILD COMPLETION - Doc reminder
# ============================================

# After tests or builds complete is a great time to remind about docs
# because significant work was just completed and verified
if echo "$COMMAND" | grep -qE "(npm\s+(test|run\s+(test|build))|jest|vitest|pytest|cargo\s+test|go\s+test|make\s+test)"; then
    # Call the consolidated flywheel-doc-check (environment-aware)
    FLYWHEEL_HOOK="$SCRIPT_DIR/flywheel-doc-check.sh"
    if [ -x "$FLYWHEEL_HOOK" ]; then
        "$FLYWHEEL_HOOK" --force
    fi
fi

# ============================================
# STRUCTURED EVENT EMISSION (observability)
# ============================================

source "$SCRIPT_DIR/_emit-event.sh"
EMIT_SESSION_ID="$_POST_BASH_SESSION_ID"

# Emit bash_command event for every command
emit_event "bash_command" "$(jq -nc --arg cmd "$COMMAND" '{command: $cmd}')"

# Emit specialized test_run event when tests are run
if echo "$COMMAND" | grep -qE "(npm\s+(test|run\s+test)|jest|vitest|pytest|cargo\s+test|go\s+test|make\s+test)"; then
    emit_event "test_run" "$(jq -nc --arg cmd "$COMMAND" '{command: $cmd}')"
fi

# Emit deploy event when deployment commands are run
if [ -n "$DEPLOY_CMD" ] && echo "$COMMAND" | grep -qF "$DEPLOY_CMD"; then
    emit_event "deploy" "$(jq -nc --arg cmd "$COMMAND" '{command: $cmd}')"
fi

# ============================================
# FETCH LEDGER — network fetches and package installs, computed from the command
# ============================================
# Everything in the payload is derived from the command string by this hook (urls, packages, whether
# a version was pinned). No reason field, no gate: the ledger is what /wrap-up reads back.
# Heredoc bodies are prose (a commit message that mentions "npm install" is not an install): drop the
# lines between a `<<TERM` marker and its terminator before matching. Install verbs must sit at a
# command position (line start or after ; & |) so that words inside quoted text do not count.
CMD_SCAN="$(printf '%s\n' "$COMMAND" | awk '
    skip == 1 { if ($0 == term) { skip = 0 }; next }
    match($0, /<<-?["'"'"']?[A-Za-z_][A-Za-z0-9_]*/) {
        term = substr($0, RSTART, RLENGTH); sub(/^<<-?["'"'"']?/, "", term); skip = 1; print; next }
    { print }')"
FETCH_RE='(^|[^a-zA-Z])(curl|wget) |(^|[;&|] *)(pip3? install |npm (install|i|add|ci)( |$)|brew install |gh release download|git clone )|(^|[;&|] *)npx( +-[-a-zA-Z]+)* +[a-zA-Z@]'
if echo "$CMD_SCAN" | grep -qE "$FETCH_RE"; then
    FETCH_URLS="$(echo "$CMD_SCAN" | grep -oE 'https?://[^ "'"'"'<>|;&]+' | jq -R . | jq -sc .)"
    # Package operands: every token after an install verb, minus flags, quotes, and the file after
    # -r/--requirement; for npx only the first non-flag operand is the package (the rest are arguments).
    FETCH_PKGS="$({ echo "$CMD_SCAN" \
        | grep -oE '(^|[;&|] *)(pip3? install|npm (install|i|add)|brew install)( +[^ ;|&]+)+' \
        | sed -E 's/^.*(pip3? install|npm (install|i|add)|brew install) +//' \
        | tr ' ' '\n' | tr -d "\"'" \
        | awk 'skipnext { skipnext = 0; next } /^(-r|--requirement)$/ { skipnext = 1; next } /^-/ { next } /^https?:/ { next } /^$/ { next } { print }';
      echo "$CMD_SCAN" | grep -oE '(^|[;&|] *)npx( +-[-a-zA-Z]+)* +[^ ;|&-][^ ;|&]*' | sed -E 's/^.*npx +//; s/^(-[-a-zA-Z]+ +)*//'; } | jq -R . | jq -sc .)"
    FETCH_PINNED=false
    # Pinned when a lockfile install runs (npm ci) or an operand names a version (pkg@1.2.3, pkg==1.2.3, pkg@^1).
    if echo "$COMMAND" | grep -qE 'npm ci( |$)'; then
        FETCH_PINNED=true
    elif echo "$FETCH_PKGS" | jq -e 'length > 0 and all(test("(==|@[~^]?[0-9])"))' >/dev/null 2>&1; then
        FETCH_PINNED=true
    fi
    emit_event "fetch" "$(jq -nc --arg cmd "$COMMAND" --argjson urls "${FETCH_URLS:-[]}" --argjson pkgs "${FETCH_PKGS:-[]}" --argjson pinned "$FETCH_PINNED" \
        '{command: $cmd, urls: $urls, packages: $pkgs, pinned: $pinned}')"
fi

exit 0
