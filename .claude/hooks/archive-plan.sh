#!/bin/bash
# ABOUTME: Archives the active plan file on Stop, once per plan version (content hash), since Stop fires every turn.
# ABOUTME: Environment-aware: writes to .meta/plans/ (meta) or .claude/archive/plans/ (shipped).

set -euo pipefail

# Source shared meta-mode detection for consistent routing
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_meta-mode.sh"
ff_can_write_state || exit 0

# CLAUDE_PLANS_DIR (from _meta-mode.sh) = archive DESTINATION
# ACTIVE_PLANS_DIR = SOURCE where Claude Code stores active plans
ACTIVE_PLANS_DIR="$HOME/.claude/plans"
ARCHIVE_DIR="$CLAUDE_PLANS_DIR"
LOG_DIR="$CLAUDE_LOGS_DIR"

# Ensure archive directory exists
mkdir -p "$ARCHIVE_DIR"

# Find the most recently modified plan file
if [[ ! -d "$ACTIVE_PLANS_DIR" ]]; then
    exit 0  # No plans directory, nothing to archive
fi

# Find the newest plan file with a glob and -nt. INDEX.md lists the plans and
# NAME-agent-a<16 hex digits>.md belongs to a subagent; index-plans.sh leaves both out too.
LATEST_PLAN=""
for plan in "$ACTIVE_PLANS_DIR"/*.md; do
    [[ -f "$plan" ]] || continue
    plan_name="${plan##*/}"
    case "$plan_name" in
        INDEX.md|?*-agent-a[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F].md)
            continue ;;
    esac
    if [[ -z "$LATEST_PLAN" || "$plan" -nt "$LATEST_PLAN" ]]; then
        LATEST_PLAN="$plan"
    fi
done

if [[ -z "$LATEST_PLAN" || ! -f "$LATEST_PLAN" ]]; then
    exit 0  # No plan files found
fi

# Check if plan was modified in the last 8 hours (likely from this session)
# GNU stat takes -c %Y; BSD/macOS stat takes -f %m. GNU must be tried first: on GNU, `stat -f %m`
# treats %m as a file operand, prints a filesystem block to stdout, and exits 1 — a BSD-first order
# then appends the real mtime to that block and the age arithmetic dies on it.
PLAN_MTIME=$(stat -c %Y "$LATEST_PLAN" 2>/dev/null || stat -f %m "$LATEST_PLAN" 2>/dev/null)
case "$PLAN_MTIME" in ''|*[!0-9]*) exit 0 ;; esac  # unreadable mtime: nothing to decide
CURRENT_TIME=$(date +%s)
AGE=$((CURRENT_TIME - PLAN_MTIME))

if [[ $AGE -gt 28800 ]]; then
    exit 0  # Plan is older than 8 hours, probably not from this session
fi

# Stop fires every time Claude finishes responding. Archive each plan version once: the content
# hash is written into the metadata header, and an archive that already carries it means this
# version is on disk. Feed the file on stdin so a line break in the name never escapes the hash.
PLAN_SHA=$(sha256sum < "$LATEST_PLAN" 2>/dev/null | cut -d' ' -f1 || shasum -a 256 < "$LATEST_PLAN" 2>/dev/null | cut -d' ' -f1)
if [[ -n "$PLAN_SHA" ]] && grep -rlq "^source_sha256: $PLAN_SHA$" "$ARCHIVE_DIR" 2>/dev/null; then
    exit 0  # this plan version is already archived
fi

# Extract title from first heading
TITLE=$(grep -m1 '^# ' "$LATEST_PLAN" 2>/dev/null | sed 's/^# //' | head -1 || true)  # a plan with no heading is still archived
if [[ -z "$TITLE" ]]; then
    TITLE="untitled-plan"
fi

# Create slug from title
SLUG=$(echo "$TITLE" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]/-/g' | sed 's/--*/-/g' | sed 's/^-//' | sed 's/-$//' | cut -c1-50)

# Generate timestamp; the short content hash keeps two versions archived in the same second apart
TIMESTAMP=$(date +%Y-%m-%d-%H%M%S)
ARCHIVE_FILENAME="${TIMESTAMP}-${SLUG}-${PLAN_SHA:0:8}.md"

# Get git branch (if in a git repo)
BRANCH=$(git -C "$PROJECT_ROOT" rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown")

# Get source filename, writing any line break as a blank
_nl=$'\n'
SOURCE_FILENAME="${LATEST_PLAN##*/}"
SOURCE_FILENAME="${SOURCE_FILENAME//$_nl/ }"

# Create metadata header
METADATA="---
archived: $(date -Iseconds)
branch: $BRANCH
project: $(basename "$PROJECT_ROOT")
source: ~/.claude/plans/$SOURCE_FILENAME
source_sha256: ${PLAN_SHA:-unknown}
title: $TITLE
---

"

# Archive to appropriate directory based on environment
{
    echo "$METADATA"
    cat "$LATEST_PLAN"
} > "$ARCHIVE_DIR/$ARCHIVE_FILENAME"

# Log the archive action
mkdir -p "$LOG_DIR"
MODE="meta"
if [[ "$CLAUDE_META_MODE" != "true" ]]; then
    MODE="shipped"
fi
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Archived plan: $ARCHIVE_FILENAME (mode: $MODE)" >> "$LOG_DIR/plan-archive.log"

# The index lists the active plans; without it the hook has still done its work.
bash "$SCRIPT_DIR/index-plans.sh" >/dev/null 2>&1 || true

exit 0
