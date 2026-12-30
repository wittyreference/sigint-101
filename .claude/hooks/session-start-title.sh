#!/bin/bash
# ABOUTME: SessionStart hook that sets the Claude Code session title for `claude agents` triage.
# ABOUTME: Emits {sessionTitle} only on source=startup; fail-open, fast, stderr-only diagnostics.

# Read the hook payload from stdin. Never block session start: we don't `set -e`,
# and every step below fails open (exit 0, no stdout) rather than erroring.
INPUT=$(cat)

# Fail-open gate 1: jq is the only parser used. No jq -> emit nothing, exit 0.
# session-start-log.sh already surfaces the one user-facing jq-missing warning;
# staying silent here avoids a duplicate and keeps stdout clean.
command -v jq >/dev/null 2>&1 || exit 0

# Only set the title on a brand-new session (source=startup). On resume / compact
# / clear / any other value, emit nothing so a user's manual `/rename` survives.
SOURCE=$(printf '%s' "$INPUT" | jq -r '.source // "unknown"' 2>/dev/null)
[ "$SOURCE" = "startup" ] || exit 0

# Fail-open gate 2: must be inside a git work tree. --show-toplevel resolves the
# worktree's own root (works from main OR a linked worktree, at any CWD depth).
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
[ -n "$ROOT" ] || exit 0

# Location token. In a linked worktree the PER-WORKTREE git dir lives under
# '<main>/.git/worktrees/<name>', so --git-dir contains '/worktrees/'. On the main
# tree --git-dir is just '.git'. (Note: --git-common-dir is the WRONG signal — it
# resolves to the shared main '.git' from a worktree too, so it never carries the
# segment.) This is independent of CWD depth — git resolves it from repo metadata.
GIT_DIR=$(git rev-parse --git-dir 2>/dev/null)
case "$GIT_DIR" in
    */worktrees/*) LOC="wt:$(basename "$ROOT")" ;;
    *)             LOC="main" ;;
esac

# Branch token, with detached-HEAD fallback to the short SHA (never an empty []).
BRANCH=$(git branch --show-current 2>/dev/null)
if [ -z "$BRANCH" ]; then
    BRANCH=$(git rev-parse --short HEAD 2>/dev/null || echo "detached")
fi
# Truncate an over-long branch (e.g. worktree-very-long-name) to keep the title tidy.
if [ "${#BRANCH}" -gt 18 ]; then
    BRANCH="${BRANCH:0:17}…"
fi

TITLE="$LOC [$BRANCH]"

# Backstop clamp: a long worktree basename can still push past the budget. Keep the
# whole title <= 40 characters.
if [ "${#TITLE}" -gt 40 ]; then
    TITLE="${TITLE:0:39}…"
fi

# The title JSON is the SOLE stdout token. jq -nc --arg JSON-escapes any special
# characters in the worktree/branch name (quotes, $, ;, backticks, spaces), so a
# hostile name is rendered as data, never executed.
jq -nc --arg t "$TITLE" \
    '{hookSpecificOutput:{hookEventName:"SessionStart",sessionTitle:$t}}'

exit 0
