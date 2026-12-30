#!/bin/bash
# ABOUTME: Documentation flywheel hook - suggests doc updates from multiple sources.
# ABOUTME: Environment-aware: writes to .meta/ (meta) or .claude/ (shipped).

# This hook combines FOUR sources for doc suggestions:
# 1. Uncommitted files (git status) - catches pre-commit needs
# 2. Recent commits (since session start) - catches post-commit needs
# 3. Session-tracked files (from post-write hook) - catches everything touched
# 4. Validation failures (from PatternTracker) - catches unresolved issues
#
# It writes two kinds of line to pending-actions.md:
#   - [time] • DOC - ...         something in DOC is out of date; pre-bash-validate.sh stops the commit
#   - (note) [time] • DOC - ...  something the hook only suspects; it stops nothing

# Parse hook input for session_id (PostToolUse passes JSON on stdin)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/_read-stdin.sh"
read_hook_stdin HOOK_INPUT || true
HOOK_SESSION_ID=""
if [ -n "$HOOK_INPUT" ] && command -v jq &> /dev/null; then
    HOOK_SESSION_ID="$(echo "$HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
fi

# Source environment detection helper
source "$SCRIPT_DIR/_meta-mode.sh"
ff_can_write_state || exit 0

# Source config reader for doc mappings
if [ -f "$SCRIPT_DIR/_config-reader.sh" ]; then
    source "$SCRIPT_DIR/_config-reader.sh"
fi

# Use environment-aware paths from _meta-mode.sh
PENDING_ACTIONS_FILE="$CLAUDE_PENDING_ACTIONS"
SESSION_DIR="$(dirname "$CLAUDE_PENDING_ACTIONS")"

# Session-scoped state: read from per-session files for concurrent session support
if [ -n "$HOOK_SESSION_ID" ]; then
    SESSIONS_DIR="$SESSION_DIR/.sessions"
    SESSION_FILE="$SESSIONS_DIR/${HOOK_SESSION_ID}.files"
    SESSION_START_FILE="$SESSIONS_DIR/${HOOK_SESSION_ID}.start"
    LAST_RUN_FILE="$SESSIONS_DIR/${HOOK_SESSION_ID}.doc-check"
else
    # Fallback for missing session_id
    SESSION_FILE="$SESSION_DIR/.session-files"
    SESSION_START_FILE="$SESSION_DIR/.session-start"
    LAST_RUN_FILE="$SESSION_DIR/.last-doc-check"
fi

# Accept --force flag to skip debounce
FORCE=false
if [ "$1" = "--force" ]; then
    FORCE=true
fi

# Debounce: Only run if 2+ minutes have passed since last check
if [ "$FORCE" = false ] && [ -f "$LAST_RUN_FILE" ]; then
    LAST_RUN=$(cat "$LAST_RUN_FILE" 2>/dev/null | head -1)
    NOW=$(date +%s)
    DIFF=$((NOW - LAST_RUN))
    if [ "$DIFF" -lt 120 ]; then
        exit 0
    fi
fi

# Check if we're in a git repo (including linked worktrees where .git is a file)
cd "$PROJECT_ROOT" || exit 0
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || exit 0

# Update last run timestamp
mkdir -p "$(dirname "$LAST_RUN_FILE")"
date +%s > "$LAST_RUN_FILE"

# Get timestamp for display
TIMESTAMP=$(date '+%Y-%m-%d %H:%M')

# ============================================
# LISTS THAT A STAGED FILE MAKES INCOMPLETE (BLOCKING)
# ============================================

# A document that names every file of a folder (same extension, four or more) is a list of that folder.
# When a commit adds a file there, the list has to name it too. A document that names only some of them is
# no list, and nothing is asked. A name counts as the full file name, behind the path to it from the top or from
# the document's folder; alone only in a document of that folder or of one above it. When in doubt nothing is
# asked: a missed reminder does no harm, a commit stopped without reason does.

escape_pattern() { printf '%s' "$1" | sed 's/[][\.*^$+?(){}|]/\\&/g'; }

# path_pattern DIR DOC: a pattern for the paths to DIR that may stand in front of a file name in DOC: the path
# from the top, or the one from DOC's own folder.
path_pattern() {
    local dir="$1/" from="" up="" full="" alone=""
    [ "$1" != . ] || dir=""
    case "$2" in */*) from="${2%/*}/" ;; esac
    case "$dir" in "$from"*) alone="?" ;; esac
    [ -z "$dir" ] || full="$(escape_pattern "$dir")|"
    # Drop what both have in common, then go up once for each folder left.
    while [ -n "$from" ] && [ "${dir%%/*}" = "${from%%/*}" ]; do dir="${dir#*/}"; from="${from#*/}"; done
    while [ -n "$from" ]; do up="../$up"; from="${from#*/}"; done
    printf '%s' "($full([.]/)?$(escape_pattern "$up$dir"))$alone"
}

# names_all TEXT PATH_PATTERN NAME...: true when TEXT names each of them. Only blanks, quotes, brackets and the
# signs below separate names; anything else, @ and bytes beyond ASCII included, belongs to one.
names_all() {
    local text="$1" path="$2" name other=$'[][:space:]"\'`(){}<>|,;:=*[]'
    shift 2
    for name in "$@"; do
        name=$(escape_pattern "$name")
        LC_ALL=C grep -qE "(^|$other)$path$name([.]?\$|[.]?$other|[#?!])" <<< "$text" || return 1
    done
}

incomplete_lists() {
    local -a added=() siblings=() staying=() patterns=()
    local file kind dir ext path doc text here
    # No renames: a file moved into a folder is new there.
    while IFS= read -r -d '' file; do
        case "${file##*/}" in *.*) added+=("$file") ;; esac
    done < <(git diff --cached --name-only --no-renames --diff-filter=A -z HEAD 2>/dev/null)
    [ "${#added[@]}" -gt 0 ] || return 0
    # One pass for each folder and extension, with or without a slash in the path.
    printf '%s\n' "${added[@]}" | sed -e '/\//!s|^|./|' -e 's|/[^/]*\([.][^./]*\)$|/\1|' | sort -u | while IFS= read -r kind; do
        dir="${kind%/*}"
        ext="${kind##*/}"
        siblings=()
        patterns=()
        while IFS= read -r -d '' file; do
            case "$file" in *"$ext") siblings+=("${file##*/}"); patterns+=(-e "${file##*/}") ;; esac
        done < <(git ls-tree -z --name-only HEAD "$dir/" 2>/dev/null)
        [ "${#siblings[@]}" -ge 4 ] || continue
        staying=()
        for file in "${siblings[@]}"; do
            if git cat-file -e ":$([ "$dir" = . ] || printf '%s/' "$dir")$file" 2>/dev/null; then staying+=("$file"); fi
        done
        [ "${#staying[@]}" -gt 0 ] || continue
        while IFS= read -r -d '' doc; do
            doc="${doc#HEAD:}"
            path=$(path_pattern "$dir" "$doc")
            names_all "$(git show "HEAD:$doc")" "$path" "${siblings[@]}" || continue
            text=$(git show ":$doc" 2>/dev/null) && [ -f "$doc" ] && [ ! -L "$doc" ] || continue
            here=$(cat < "$doc") || continue
            # "git commit -a" takes the worktree's text of the document along: it has to be a list still, like the
            # staged one, and a name in either is enough.
            names_all "$text" "$path" "${staying[@]}" && names_all "$here" "$path" "${staying[@]}" || continue
            text="$text"$'\n'"$here"
            for file in "${added[@]}"; do
                [ "$dir" != . ] || file="./$file"
                [ "${file%/*}" = "$dir" ] || continue
                case "$file" in *"$ext") ;; *) continue ;; esac
                names_all "$text" "$path" "${file##*/}" ||
                    printf '%s\n' "• $doc: does not name ${file#./}, but every other $ext file beside it"
            done
        done < <(git grep -lzF --all-match "${patterns[@]}" HEAD -- '*.md' 2>/dev/null)
    done
}

# The blocking lines are worked out afresh each time, so one goes by itself once it is no longer true. So do
# the open questions that this hook once wrote in the same form. Lines of anyone else stay.
if [ -f "$PENDING_ACTIONS_FILE" ]; then
    KEPT_ACTIONS=$(grep -vE '^- \[[0-9: -]*\] • (.*: does not name .* file beside it|.+\.(md|mdx|markdown|txt|rst|adoc) - if patterns changed in .*|Root CLAUDE\.md - (hooks section if behavior changed|if new test patterns established)|Verify doc-map\.md points to updated references|Relevant CLAUDE\.md - (if interfaces or config options changed|[0-9]+ unresolved validation patterns( \(categories: .*\))?)|\.meta/todo\.md - update task tracking|DESIGN_DECISIONS\.md - review if architectural decisions were made|\.env\.example - ensure new env vars are documented)$' "$PENDING_ACTIONS_FILE" |
        awk 'FILENAME != "-" { own[$0] = 1; next }
            { text = $0; if (!(sub(/^- \[[0-9: -]*\] /, "", text) && text in own)) print }' \
            <(ff_doc_mappings | awk -F '\t' '{ print "• " $2 " - if patterns changed in " $1 }') -)
    printf '%s\n' "$KEPT_ACTIONS" > "$PENDING_ACTIONS_FILE"
fi
INCOMPLETE_LISTS=$(incomplete_lists)

# ============================================
# COLLECT FILES FROM ALL THREE SOURCES
# ============================================

ALL_FILES=""

# Source 1: Uncommitted files (staged, modified, untracked)
UNCOMMITTED=$(git status --porcelain 2>/dev/null | grep -E "^(M|A| M| A|\?\?)" | awk '{print $NF}')
if [ -n "$UNCOMMITTED" ]; then
    ALL_FILES="$ALL_FILES"$'\n'"$UNCOMMITTED"
fi

# Source 2: Files from recent commits (since session start)
if [ -f "$SESSION_START_FILE" ]; then
    SESSION_START=$(cat "$SESSION_START_FILE")
    # Get files changed in commits since session start
    COMMITTED_FILES=$(git log --since="@$SESSION_START" --name-only --pretty=format: 2>/dev/null | grep -v "^$" | sort -u)
    if [ -n "$COMMITTED_FILES" ]; then
        ALL_FILES="$ALL_FILES"$'\n'"$COMMITTED_FILES"
    fi
fi

# Source 3: Session-tracked files (from post-write hook)
if [ -f "$SESSION_FILE" ]; then
    # Extract just the file paths (format is timestamp|filepath)
    SESSION_TRACKED=$(cut -d'|' -f2 "$SESSION_FILE" 2>/dev/null)
    if [ -n "$SESSION_TRACKED" ]; then
        ALL_FILES="$ALL_FILES"$'\n'"$SESSION_TRACKED"
    fi
fi

# Source 4: Validation failure patterns (from PatternTracker)
# Check for pattern database in both .meta and .claude locations
PATTERN_DB_META="$PROJECT_ROOT/.meta/pattern-db.json"
PATTERN_DB_CLAUDE="$PROJECT_ROOT/.claude/pattern-db.json"
PATTERN_DB=""
if [ -f "$PATTERN_DB_META" ]; then
    PATTERN_DB="$PATTERN_DB_META"
elif [ -f "$PATTERN_DB_CLAUDE" ]; then
    PATTERN_DB="$PATTERN_DB_CLAUDE"
fi

# Track unresolved pattern count for later use
UNRESOLVED_PATTERNS=0
PATTERN_CATEGORIES=""
if [ -n "$PATTERN_DB" ] && command -v jq &> /dev/null; then
    UNRESOLVED_PATTERNS=$(jq '[.patterns | to_entries[] | select(.value.resolved == false)] | length' "$PATTERN_DB" 2>/dev/null || echo "0")
    if [ "$UNRESOLVED_PATTERNS" -gt 0 ]; then
        PATTERN_CATEGORIES=$(jq -r '[.patterns | to_entries[] | select(.value.resolved == false) | .value.category] | unique | join(", ")' "$PATTERN_DB" 2>/dev/null || echo "")
    fi
fi

# Deduplicate, clean up, and exclude flywheel's own output files
ALL_FILES=$(echo "$ALL_FILES" | grep -v "^$" | grep -v "pending-actions\.\(md\|json\)" | grep -v "\.session-files" | grep -v "\.session-start" | grep -v "\.last-doc-check" | grep -v "\.sessions/" | sort -u)

if [ -z "$ALL_FILES" ] && [ -z "$INCOMPLETE_LISTS" ]; then
    exit 0
fi

# ============================================
# GENERATE DOC SUGGESTIONS (CONFIG-DRIVEN)
# ============================================

SUGGESTIONS=""

# Config-driven doc mappings: map source directories to documentation files
while IFS=$'\t' read -r SOURCE_PATTERN DOC_TARGET; do
    [ -z "$SOURCE_PATTERN" ] && continue
    if echo "$ALL_FILES" | grep -q "$SOURCE_PATTERN"; then
        SUGGESTIONS="${SUGGESTIONS}• ${DOC_TARGET} - if patterns changed in ${SOURCE_PATTERN}\n"
    fi
done < <(ff_doc_mappings)

# Generic suggestions that apply to any project

# Check for hook changes
if echo "$ALL_FILES" | grep -q ".claude/hooks"; then
    SUGGESTIONS="${SUGGESTIONS}• Root CLAUDE.md - hooks section if behavior changed\n"
fi

# Check for reference doc changes
if echo "$ALL_FILES" | grep -q ".claude/references"; then
    SUGGESTIONS="${SUGGESTIONS}• Verify doc-map.md points to updated references\n"
fi

# Check for config/type changes
if echo "$ALL_FILES" | grep -qE "(types|config)\.(ts|js|json)$"; then
    SUGGESTIONS="${SUGGESTIONS}• Relevant CLAUDE.md - if interfaces or config options changed\n"
fi

# Check for test changes
if echo "$ALL_FILES" | grep -qE "(__tests__|test/|tests/|\.test\.|\.spec\.)"; then
    SUGGESTIONS="${SUGGESTIONS}• Root CLAUDE.md - if new test patterns established\n"
fi

# Check for significant code changes that should be tracked in todo
TRACKED_DIRS=$(ff_config_array ".trackedDirectories" 2>/dev/null)
TRACKED_MATCH=false
if [ -n "$TRACKED_DIRS" ]; then
    while IFS= read -r dir; do
        if echo "$ALL_FILES" | grep -q "^${dir}"; then
            TRACKED_MATCH=true
            break
        fi
    done <<< "$TRACKED_DIRS"
fi
if [ "$TRACKED_MATCH" = true ]; then
    if [ "$CLAUDE_META_MODE" = "true" ]; then
        SUGGESTIONS="${SUGGESTIONS}• .meta/todo.md - update task tracking\n"
    fi
fi

# Check for design decision changes (many files changed = possible architectural decision)
NEW_FILES_COUNT=$(echo "$ALL_FILES" | wc -l | tr -d ' ')
if [ "$NEW_FILES_COUNT" -gt 3 ]; then
    SUGGESTIONS="${SUGGESTIONS}• DESIGN_DECISIONS.md - review if architectural decisions were made\n"
fi

# Check for env changes
if echo "$ALL_FILES" | grep -qE "\.env"; then
    SUGGESTIONS="${SUGGESTIONS}• .env.example - ensure new env vars are documented\n"
fi

# Check for validation failure patterns (Source 4)
if [ "$UNRESOLVED_PATTERNS" -gt 0 ]; then
    SUGGESTIONS="${SUGGESTIONS}• Relevant CLAUDE.md - $UNRESOLVED_PATTERNS unresolved validation patterns"
    if [ -n "$PATTERN_CATEGORIES" ]; then
        SUGGESTIONS="${SUGGESTIONS} (categories: $PATTERN_CATEGORIES)"
    fi
    SUGGESTIONS="${SUGGESTIONS}\n"
fi

# ============================================
# WRITE SUGGESTIONS TO PENDING-ACTIONS
# ============================================

if [ -n "$SUGGESTIONS" ] || [ -n "$INCOMPLETE_LISTS" ]; then
    # Initialize pending-actions.md if it doesn't exist
    if [ ! -f "$PENDING_ACTIONS_FILE" ]; then
        mkdir -p "$(dirname "$PENDING_ACTIONS_FILE")"
        cat > "$PENDING_ACTIONS_FILE" << 'EOF'
# Pending Documentation Actions

Actions detected by the documentation flywheel. Review before committing.

---

EOF
    fi

    if [ -n "$INCOMPLETE_LISTS" ]; then
        printf '%s\n' "$INCOMPLETE_LISTS" | sed "s/^/- [$TIMESTAMP] /" >> "$PENDING_ACTIONS_FILE"
    fi

    # Count sources for context
    UNCOMMITTED_COUNT=$(echo "$UNCOMMITTED" | grep -c "." 2>/dev/null | tr -d '\n' || echo "0")
    COMMITTED_COUNT=$(echo "$COMMITTED_FILES" | grep -c "." 2>/dev/null | tr -d '\n' || echo "0")
    SESSION_COUNT=$(echo "$SESSION_TRACKED" | grep -c "." 2>/dev/null | tr -d '\n' || echo "0")

    # Append new actions (dedup with 24h staleness)
    NOW_EPOCH=$(date +%s)
    STALE_THRESHOLD=86400  # 24 hours in seconds

    echo -e "$SUGGESTIONS" | while IFS= read -r line; do
        if [ -n "$line" ]; then
            SUGGESTION_TEXT=$(echo "$line" | sed 's/^• //')
            EXISTING_LINE=$(grep -F "$SUGGESTION_TEXT" "$PENDING_ACTIONS_FILE" 2>/dev/null | tail -1)

            if [ -z "$EXISTING_LINE" ]; then
                echo "- (note) [$TIMESTAMP] $line" >> "$PENDING_ACTIONS_FILE"
            else
                EXISTING_TS=$(echo "$EXISTING_LINE" | sed -n 's/^.*\[\([0-9-]* [0-9:]*\)\].*$/\1/p')
                if [ -n "$EXISTING_TS" ]; then
                    EXISTING_EPOCH=$(date -j -f "%Y-%m-%d %H:%M" "$EXISTING_TS" "+%s" 2>/dev/null \
                        || date -d "$EXISTING_TS" "+%s" 2>/dev/null \
                        || echo "0")
                    AGE=$((NOW_EPOCH - EXISTING_EPOCH))
                    if [ "$AGE" -gt "$STALE_THRESHOLD" ]; then
                        echo "- (note) [$TIMESTAMP] $line" >> "$PENDING_ACTIONS_FILE"
                    fi
                fi
            fi
        fi
    done

    # Output summary to stderr (visible in hook output)
    TOTAL_FILES=$(echo "$ALL_FILES" | wc -l | tr -d ' ')
    SUMMARY="Doc flywheel: Analyzed $TOTAL_FILES files (uncommitted:$UNCOMMITTED_COUNT, committed:$COMMITTED_COUNT, session:$SESSION_COUNT"
    if [ "$UNRESOLVED_PATTERNS" -gt 0 ]; then
        SUMMARY="$SUMMARY, validation-failures:$UNRESOLVED_PATTERNS"
    fi
    SUMMARY="$SUMMARY)"
    echo "$SUMMARY" >&2
fi

exit 0
