#!/bin/bash
# ABOUTME: Pre-write validation hook for credential safety, ABOUTME, and meta isolation.
# ABOUTME: Blocks writes containing hardcoded credentials, missing headers, or violating meta mode.
#
# META MODE BYPASS: A person sets CLAUDE_ALLOW_PRODUCTION_WRITE=true in the environment
# that Claude Code is started from (tier 1; logged as bypass_used).

# Check the source status and required functions, including the last one in each file.
load_helper() {
    local _file=$1 _checks="The safety checks"
    shift
    if [[ -f "$_file" && -r "$_file" ]] && source "$_file" && declare -F "$@" >/dev/null; then
        return 0
    fi
    if [[ ${_file##*/} = _config-reader.sh ]]; then _checks="The credential check and other safety checks"; fi
    echo "BLOCKED: $_checks could not run because $_file could not be loaded!" >&2
    echo "In your own terminal or with the ! prefix, from the project root:" >&2
    echo "  git checkout -- .claude/hooks/${_file##*/}" >&2
    echo "Or move .claude/hooks/${_file##*/} aside and run bash scripts/init.sh /path/to/project from a Feature Factory checkout." >&2
    exit 2
}

# Claude Code passes tool input as JSON on stdin, not env vars.
HOOK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
load_helper "$HOOK_DIR/_read-stdin.sh" read_hook_stdin
if ! read_hook_stdin HOOK_INPUT; then
    echo "BLOCKED: failed to read hook input from stdin, so the safety checks could not run!" >&2
    exit 2
fi
# Claude Code sends a payload with every call. None, or one that came too late, means nothing was checked.
if [ ! -t 0 ] && [[ "$HOOK_INPUT" != *[![:space:]]* ]]; then
    echo "BLOCKED: no hook input arrived on stdin, so the safety checks could not run! Try the call again." >&2
    exit 2
fi

FILE_PATH=""
CONTENT=""
if [ -n "$HOOK_INPUT" ] && ! command -v jq &> /dev/null; then
    echo "BLOCKED: jq not installed — safety hooks cannot run (credential detection, pipeline gate, ABOUTME). Install: brew install jq" >&2
    exit 2
fi
# A notebook edit is judged as a Write of its cell: its two fields under Write's names, and no other. Where one of them
# cannot be used nothing is left, which the next check refuses as unreadable.
if [[ "$HOOK_INPUT" == *NotebookEdit* ]]; then
    HOOK_INPUT="$(printf '%s' "$HOOK_INPUT" | jq -c 'if type == "object" and .tool_name == "NotebookEdit" then
        .tool_input = (.tool_input | {file_path: (.notebook_path | strings | select(. != "")),
            content: (.new_source | if . == null then "" else strings end)}) else . end' 2>/dev/null)" || HOOK_INPUT=
    HOOK_INPUT="${HOOK_INPUT:-unreadable}"
fi
if [ -n "$HOOK_INPUT" ] && command -v jq &> /dev/null; then
    # Exactly one object: nothing (only a byte order mark) or a second value, cut off or whole, is no payload.
    if ! FILE_PATH="$(printf '%s' "$HOOK_INPUT" | jq -rs 'if length == 1 and (.[0] | type) == "object" then .[0].tool_input.file_path // empty else error("no payload") end' 2>/dev/null)" ||
       ! CONTENT="$(printf '%s' "$HOOK_INPUT" | jq -r '.tool_input.content // .tool_input.new_string // empty' 2>/dev/null)" ||
       ! OLD_STRING="$(printf '%s' "$HOOK_INPUT" | jq -r '.tool_input.old_string // empty' 2>/dev/null)"; then
        echo "BLOCKED: the hook's payload could not be read, so the safety checks could not run!" >&2
        exit 2
    fi
    # The shell drops a line break at the end of a name or a folder, so the checks would judge another file.
    if [[ "$(printf '%s' "$HOOK_INPUT" | jq -r '.tool_input.file_path // "" | contains("\n")' 2>/dev/null)" = true ]]; then
        echo "BLOCKED: there is a line break in the file name! Write the file without it." >&2
        exit 2
    fi
fi

# ============================================
# META-MODE ISOLATION CHECK
# ============================================

# Source meta-mode detection
load_helper "$HOOK_DIR/_project-root.sh" git_at ff_project_root ff_can_write_state ff_enforcement ff_own ff_is_own ff_same_repository ff_read_enforcement ff_notice ff_problem ff_finish ff_available ff_reviewer_hint ff_may
# Resolve relative destinations before looking for a worktree. Preserve the
# missing suffix for source-directory checks when creating nested files.
if [[ "$FILE_PATH" != /* ]]; then FILE_PATH="${PWD%/}/$FILE_PATH"; fi
# plain_path: sets FILE_PATH without double slashes and _PARENT to the nearest folder on disk. A .. behind a folder
# that does not exist yet has no place on disk to go up from, so it is taken out by its text.
plain_path() {
    local missing
    while [[ "$FILE_PATH" == *//* ]]; do FILE_PATH="${FILE_PATH//\/\///}"; done
    # Not dirname: $( ) would drop a line break at the end of a folder's name.
    _PARENT="${FILE_PATH%/*}"
    while [ ! -d "${_PARENT:-/}" ]; do
        if [ -L "$_PARENT" ]; then
            echo "BLOCKED: the link $_PARENT leads to no folder, so the safety checks could not run!" >&2
            exit 2
        fi
        _PARENT="${_PARENT%/*}"
    done
    _PARENT="${_PARENT:-/}"
    missing="${FILE_PATH#"${_PARENT%/}/"}"
    case "/$missing" in
        */../*)
            _PARENT=$(cd -P "$_PARENT" && pwd -P) || exit 2
            FILE_PATH=$(printf '%s' "${_PARENT%/}/$missing" | tr '\n' '\001' | awk -F/ '{
                for (i = 1; i <= NF; i++) if ($i == "..") { if (n) n-- } else if ($i != "" && $i != ".") part[++n] = $i
                for (i = 1; i <= n; i++) printf "/%s", part[i]
            }' | tr '\001' '\n')
            plain_path ;;
    esac
}
resolve_write() {
plain_path
# A link to a file is judged by the file it leads to, there or not yet.
_LINKS=0
while [ -L "$FILE_PATH" ]; do
    _LINKS=$((_LINKS + 1))
    if [ "$_LINKS" -gt 40 ]; then
        echo "BLOCKED: the link $FILE_PATH leads to no file (too many links), so the safety checks could not run!" >&2
        exit 2
    fi
    # The stop behind the target keeps a line break at its end. Without -n the readlink of macOS adds a line break only
    # when the target has none, that of GNU always.
    _LINK_TARGET=$(readlink -n "$FILE_PATH" && printf .) || exit 2
    _LINK_TARGET=${_LINK_TARGET%.}
    if [[ "$_LINK_TARGET" = *$'\n'* ]]; then
        echo "BLOCKED: there is a line break in the target of the link $FILE_PATH, so the safety checks could not run!" >&2
        exit 2
    fi
    case "$_LINK_TARGET" in
        /*) FILE_PATH="$_LINK_TARGET" ;;
        *) FILE_PATH="$(dirname "$FILE_PATH")/$_LINK_TARGET" ;;
    esac
    plain_path
done
# Get project root for path comparison
ff_project_root "$_PARENT"

# ============================================
# RESOLVE PATHS FOR DOWNSTREAM CHECKS
# ============================================
# Resolve symlinks once for all downstream sections.
# macOS: /tmp → /private/tmp causes ${FILE_PATH#$PROJECT_ROOT/} to fail
# when git rev-parse returns /private/tmp but Claude passes /tmp.
# For new files (pre-write), realpath fails on the file itself because it
# doesn't exist yet. Resolve the directory portion instead, then reattach
# the filename. This handles the /tmp → /private/tmp symlink on macOS.

_PHYSICAL_PARENT=$(cd -P "$_PARENT" && pwd -P) || exit 2
RESOLVED_FILE_PATH="${_PHYSICAL_PARENT%/}/${FILE_PATH#"${_PARENT%/}/"}"
}

# True when the write target is the project's own ff.config.json (by real path or same file).
is_project_config() {
    local root=${1:-$PROJECT_ROOT} real
    [ -n "$root" ] || return 1
    real=$(cd -P "$root" 2>/dev/null && pwd -P) || real=$root
    [ "$RESOLVED_FILE_PATH" = "${real%/}/ff.config.json" ] || [ "$RESOLVED_FILE_PATH" -ef "${root%/}/ff.config.json" ]
}

ff_warning=
ask_write() {
    ff_enforcement
    [ "$FF_ENFORCE" != off ] || return 0
    case "$RESOLVED_FILE_PATH" in
        "$FF_REPO"/.ff|"$FF_REPO"/.ff/*)
            ff_problem "BLOCKED: Records are written by ff-change.sh only. The next step is shown by: bash $(printf '%q --repo %q' "$HOOK_DIR/ff-change.sh" "$FF_REPO") status" ;;
        "$FF_REPO/ff.config.json") return 0 ;;
        # While the config is broken it can be repaired by any path; a sound one behind a link is judged as the file it is.
        *) [ "$FF_ENFORCE" = invalid ] && is_project_config "$FF_REPO" && return 0
           ff_available "$HOOK_DIR/ff-change.sh" && ff_may "$HOOK_DIR" may-write "$RESOLVED_FILE_PATH" ;;
    esac
}

# Exit early if no content to validate. A failed resolution used to pass here.
if [ -z "$CONTENT" ]; then
    ( trap 'exit 0' EXIT
      resolve_write 2>/dev/null
      trap - EXIT
      ask_write
      ff_finish )
    exit $?
fi
resolve_write
RESOLVED_PROJECT_ROOT="$(realpath "$PROJECT_ROOT" 2>/dev/null || echo "$PROJECT_ROOT")"
load_helper "$HOOK_DIR/_meta-mode.sh" run_if_meta get_claude_dir

# pw_emit_bypass CHECK TIER MECHANISM: logs a write-guard bypass_used event (no path, no text).
pw_emit_bypass() {
    local check="$1" tier="$2" mech="$3" ev_payload=""
    EMIT_SESSION_ID=$(printf '%s' "$HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)
    if ! declare -F emit_event >/dev/null 2>&1; then
        [ ! -f "$HOOK_DIR/_emit-event.sh" ] || source "$HOOK_DIR/_emit-event.sh" 2>/dev/null
    fi
    ev_payload=$(jq -nc \
        --arg check "$check" \
        --argjson tier "$tier" \
        --arg mech "$mech" \
        '{check:$check, tier:$tier, reason:$mech, mechanism:$mech, caller:"guard"}' 2>/dev/null) || ev_payload=""
    if [ -z "$ev_payload" ] || ! emit_event "bypass_used" "$ev_payload" 2>/dev/null; then
        echo "pre-write-validate: could not log bypass_used event for $check (tier $tier, reason $mech)." >&2
    fi
}

# Check meta-mode isolation (can be bypassed with CLAUDE_ALLOW_PRODUCTION_WRITE=true in environment)
if [ "$CLAUDE_META_MODE" = "true" ]; then
    # Resolve symlinks in both paths to handle macOS /tmp → /private/tmp
    # For new files, resolve directory portion (file doesn't exist yet)

    # Compute relative path from both resolved and raw FILE_PATH.
    # When .meta/ is a symlink to an external directory (e.g., factory-workshop),
    # realpath resolves it outside PROJECT_ROOT, breaking the prefix strip.
    # Fall back to the raw FILE_PATH (relative to PROJECT_ROOT) for pattern matching.
    RELATIVE_PATH="${RESOLVED_FILE_PATH#$RESOLVED_PROJECT_ROOT/}"
    if [[ "$RELATIVE_PATH" == "$RESOLVED_FILE_PATH" ]]; then
        # Resolved path is outside project root — use raw path instead
        RELATIVE_PATH="${FILE_PATH#$RESOLVED_PROJECT_ROOT/}"
        # If still absolute, try stripping unresolved PROJECT_ROOT
        if [[ "$RELATIVE_PATH" == "$FILE_PATH" ]]; then
            RELATIVE_PATH="${FILE_PATH#$PROJECT_ROOT/}"
        fi
        # A way out of the project by .. is no path inside it.
        case "/$RELATIVE_PATH/" in */../*) RELATIVE_PATH="$FILE_PATH" ;; esac
    fi

    # Only enforce meta-mode isolation for files INSIDE the project root.
    # Files outside (e.g., ~/.claude/plans/, ~/.claude/memory/) are not
    # production code — credential checks below still apply to them.
    if [[ "$RELATIVE_PATH" != "$FILE_PATH" ]]; then
        # Allowed paths in meta mode
        # - .meta/* - meta development files
        # - .claude/* - Claude Code configuration (hooks, plans, etc.)
        # - scripts/* - development scripts (often need updating)
        # - __tests__/* - test files (part of development)
        # - *.md in root - documentation files

        ALLOWED=false
        case "$RELATIVE_PATH" in
            .meta/*)
                ALLOWED=true
                ;;
            .claude/*)
                ALLOWED=true
                ;;
            scripts/*)
                ALLOWED=true
                ;;
            .github/*)
                ALLOWED=true
                ;;
            __tests__/*)
                ALLOWED=true
                ;;
            .env|.env.*)
                # .env files are gitignored local config, not production code
                ALLOWED=true
                ;;
            */CLAUDE.md)
                # Domain CLAUDE.md files are development documentation, not production code
                ALLOWED=true
                ;;
            *.md)
                # Root-level markdown files are docs
                if [[ "$RELATIVE_PATH" != */* ]]; then
                    ALLOWED=true
                fi
                ;;
        esac

        if [ "$ALLOWED" = "false" ]; then
            if [ "${CLAUDE_ALLOW_PRODUCTION_WRITE:-}" = "true" ]; then
                ff_notice "CLAUDE_ALLOW_PRODUCTION_WRITE let this through: Meta mode active - write to production code."
                pw_emit_bypass meta_write 1 CLAUDE_ALLOW_PRODUCTION_WRITE
            else
                echo "BLOCKED: Meta mode active - changes to production code blocked!" >&2
                echo "" >&2
                echo "You are in META DEVELOPMENT mode (.meta/ directory exists)." >&2
                echo "Changes should go to .meta/ during meta-development." >&2
                echo "" >&2
                echo "Attempted to write: $RELATIVE_PATH" >&2
                echo "" >&2
                echo "Allowed paths in meta mode:" >&2
                echo "  - .meta/*" >&2
                echo "  - .claude/plans/*" >&2
                echo "  - .claude/archive/*" >&2
                echo "" >&2
                echo "To intentionally promote changes to production code:" >&2
                echo "  a person sets CLAUDE_ALLOW_PRODUCTION_WRITE=true in the environment that Claude Code is started from." >&2
                echo "" >&2
                echo "Or remove .meta/ directory to exit meta mode entirely." >&2
                echo "" >&2
                if is_project_config; then
                    echo "To repair ff.config.json while in meta mode, fix it outside the session (an editor, or a ! command)." >&2
                    echo "" >&2
                fi
                exit 2
            fi
        fi
    fi
fi

# Source config reader once for all config-driven checks below
load_helper "$HOOK_DIR/_config-reader.sh" ff_credential_patterns ff_credential_match ff_credential_forms ff_credential_form_hint ff_credential_form_match ff_credential_exempt ff_config ff_config_array ff_requires_header ff_is_tracked_file ff_is_test_file ff_warns
CONFIG_READER_LOADED=true

# Compare the actual bytes, even for an untracked or assume-unchanged file.
learnings_in_head() {
    local rel=${RESOLVED_FILE_PATH#"$FF_REPO"/} saved current
    [ -n "$FF_REPO" ] &&
        git_at "$FF_REPO" ls-files --error-unmatch -- ":(literal)$rel" >/dev/null 2>&1 &&
        saved=$(git_at "$FF_REPO" rev-parse --verify "HEAD:$rel" 2>/dev/null) &&
        current=$(git_at "$FF_REPO" hash-object --no-filters -- "$rel" 2>/dev/null) &&
        [ "$saved" = "$current" ]
}

# ============================================
# LEARNINGS ARCHIVAL GUARD
# ============================================
# Blocks bulk truncation of learnings.md without a recent archive update.
# Prevents the doc-flywheel Step 3 archival step from being skipped.
# Bypass: SKIP_LEARNINGS_GUARD=true

if [[ "$FILE_PATH" =~ learnings\.md$ ]] && \
   [[ ! "$FILE_PATH" =~ learnings-archive\.md$ ]]; then
    # Resolve the actual file (may be behind a symlink)
    _LEARNINGS_DIR="$(dirname "$FILE_PATH")"
    _LEARNINGS_REAL_DIR="$(realpath "$_LEARNINGS_DIR" 2>/dev/null || echo "$_LEARNINGS_DIR")"
    _LEARNINGS_REAL="$_LEARNINGS_REAL_DIR/$(basename "$FILE_PATH")"
    if [ -f "$_LEARNINGS_REAL" ]; then
        _CURRENT_LINES=$(wc -l < "$_LEARNINGS_REAL" | tr -d ' ')
        # An Edit names a part of the file, so it is applied to the text and the lines that remain are counted. The
        # tool reads Windows line ends as plain ones, so carriage returns are left out on both sides.
        _NEW_LINES=$(set -o pipefail; printf '%s' "$HOOK_INPUT" | jq -j --rawfile text <(tr -d '\r' < "$_LEARNINGS_REAL") '
            .tool_input | (.content // .new_string) as $new | ((.old_string // "") | split("\r") | join("")) as $old |
            if (.old_string // "") == "" then $new
            elif $old == "" then $text
            elif .replace_all == true then $text | split($old) | join($new)
            else ($text | split($old)) as $part |
                if ($part | length) < 2 then $text else $part[0] + $new + ($part[1:] | join($old)) end end' 2>/dev/null |
            wc -l | tr -d ' ') || _NEW_LINES=0
        # Trigger: file >100 lines being reduced to <50% of current size
        if [ "$_CURRENT_LINES" -gt 100 ] && [ "$_NEW_LINES" -lt $(( _CURRENT_LINES / 2 )) ]; then
            _ARCHIVE_REAL="$_LEARNINGS_REAL_DIR/learnings-archive.md"
            _ARCHIVE_FRESH=false
            if [ -f "$_ARCHIVE_REAL" ]; then
                # GNU first: on Linux "stat -f" means the file system and prints text before it fails.
                _ARCHIVE_MTIME=$(stat -c %Y "$_ARCHIVE_REAL" 2>/dev/null || stat -f %m "$_ARCHIVE_REAL" 2>/dev/null || echo 0)
                _NOW=$(date +%s)
                # Archive must have been modified within last 5 minutes
                if [ $(( _NOW - _ARCHIVE_MTIME )) -lt 300 ]; then
                    _ARCHIVE_FRESH=true
                fi
            fi
            if [ "$_ARCHIVE_FRESH" = "false" ]; then
                if [ "${SKIP_LEARNINGS_GUARD:-}" = "true" ]; then
                    ff_notice "SKIP_LEARNINGS_GUARD let this through: learnings.md reduced from $_CURRENT_LINES to $_NEW_LINES lines without a recent learnings-archive.md update."
                    pw_emit_bypass learnings 2 SKIP_LEARNINGS_GUARD
                elif ff_warns "$FF_REPO" qualityChecks && learnings_in_head; then
                    ff_notice "Notice: learnings.md is being reduced from $_CURRENT_LINES to $_NEW_LINES lines without a recent update to learnings-archive.md."
                else
                    echo "BLOCKED: learnings.md is being reduced from $_CURRENT_LINES to $_NEW_LINES lines" >&2
                    echo "without a recent update to learnings-archive.md." >&2
                    echo "" >&2
                    echo "Per doc-flywheel Step 3: ALWAYS copy entries to learnings-archive.md" >&2
                    echo "before clearing them from learnings.md." >&2
                    echo "" >&2
                    echo "To fix: append entries to learnings-archive.md first, then clear." >&2
                    echo "Override: a person sets SKIP_LEARNINGS_GUARD=true in the environment that Claude Code is started from." >&2
                    exit 2
                fi
            fi
        fi
    fi
fi

# ============================================
# CREDENTIAL SAFETY CHECK (CONFIG-DRIVEN)
# ============================================

# Skip credential checks for infrastructure/config files that legitimately
# contain credentials, plus test files, docs, and env examples.
# The place inside the project decides: test/../src/a.js is no test file, and a project may lie below a folder
# named test. A file outside the project is known by its whole path only.
# Uses a flag instead of exit 0 so downstream checks (assertion warnings,
# naming patterns) still run — those are specifically designed for .md files.
SKIP_CREDENTIALS=false
PROJECT_FILE_PATH="/${RESOLVED_FILE_PATH#"${RESOLVED_PROJECT_ROOT%/}/"}"

# Test files, docs, env examples, node_modules (shared with commit-check), plus .env* files (gitignored local config)
if ff_credential_exempt "$PROJECT_FILE_PATH" || \
   [[ "$(basename "$PROJECT_FILE_PATH")" =~ ^\.env(\..*)?$ ]]; then
    SKIP_CREDENTIALS=true
fi

if [ "$SKIP_CREDENTIALS" = "false" ] && [ "$CONFIG_READER_LOADED" = "true" ] && declare -F ff_credential_patterns &>/dev/null; then
    if ! CRED_PATTERNS=$(set -o pipefail; ff_credential_patterns); then
        if ! is_project_config; then
            if ! _JQ_ERR=$(jq empty "$FF_CONFIG" 2>&1); then
                _JQ_ERR=${_JQ_ERR//$'\r'/}
                echo "BLOCKED: ff.config.json could not be parsed, so the credential check could not run!" >&2
                echo "" >&2
                echo "  ${_JQ_ERR%%$'\n'*}" >&2
                echo "" >&2
                echo "Fix ff.config.json (Write or Edit can still update it; in meta mode fix it outside the session)." >&2
                echo "" >&2
                exit 2
            fi
            echo "BLOCKED: ff.config.json has the wrong shape for credentialPatterns, so the credential check could not run!" >&2
            echo "" >&2
            echo "  ff.config.json must be one JSON object, with credentialPatterns absent, null, or a list of pattern objects." >&2
            echo "" >&2
            echo "Fix ff.config.json (Write or Edit can still update it; in meta mode fix it outside the session)." >&2
            echo "" >&2
            exit 2
        fi
        CRED_PATTERNS=""
    fi
    # Check each configured credential pattern
    while IFS=$'\t' read -r PATTERN NAME EXCLUDE; do
        [ -z "$PATTERN" ] && continue

        MATCH_RC=0
        ff_credential_match "$CONTENT" "$PATTERN" "$EXCLUDE" || MATCH_RC=$?
        case "$MATCH_RC" in
            0)
                echo "BLOCKED: Hardcoded ${NAME#Hardcoded } detected!" >&2
                echo "" >&2
                echo "Found pattern matching '$NAME' which appears to be a hardcoded credential." >&2
                echo "Use environment variables instead." >&2
                echo "" >&2
                exit 2 ;;
            1) ;;
            *)
                if is_project_config; then continue; fi
                PART="pattern"
                [ "$MATCH_RC" -ne 3 ] || PART="the exclusion of pattern"
                echo "BLOCKED: The credential check could not run because grep -E rejected $PART '$NAME' in ff.config.json!" >&2
                echo "" >&2
                echo "Fix ff.config.json's credentialPatterns: each pattern and exclusion must be an ERE that grep -E accepts." >&2
                echo "Write or Edit can still fix ff.config.json (in meta mode fix it outside the session)." >&2
                echo "" >&2
                exit 2 ;;
        esac
    done < <(printf '%s\n' "$CRED_PATTERNS")
    # Built-in key forms (after the project's rows, skipping names the project defines).
    if ff_credential_form_hint "$CONTENT"; then
        FORM_ROWS=$(ff_credential_forms "$CRED_PATTERNS")
        if [ -n "$FORM_ROWS" ]; then
            FORM_RC=0
            FORM_NAME=$(ff_credential_form_match "$CONTENT" "$FORM_ROWS") || FORM_RC=$?
            case "$FORM_RC" in
                0)
                    echo "BLOCKED: Hardcoded ${FORM_NAME#Hardcoded } detected!" >&2
                    echo "" >&2
                    echo "Found pattern matching '$FORM_NAME' which appears to be a hardcoded credential." >&2
                    echo "Use environment variables instead." >&2
                    echo "A row named '$FORM_NAME' in credentialPatterns of ff.config.json takes this form's place." >&2
                    echo "" >&2
                    exit 2 ;;
                1) ;;
                *)
                    if ! is_project_config; then
                        echo "BLOCKED: The credential check could not run because grep -E failed while scanning built-in key forms!" >&2
                        echo "" >&2
                        exit 2
                    fi ;;
            esac
        fi
    fi
fi

# ============================================
# MARKDOWN CREDENTIAL CHECK
# ============================================
# .md files are exempt from SID checks (credential patterns appear in format docs),
# but we still catch ACTUAL credential values — 32-char hex strings
# directly assigned to credential keywords. This catches real tokens
# leaked into test-results.md or similar documentation files.
# Pattern: keyword followed by separator then a quoted 32-char hex value
# e.g., auth_token: "ff5711..." or secret = "abc123..."

if [[ "$FILE_PATH" =~ \.md$ ]] && [ -n "$CONTENT" ]; then
    if echo "$CONTENT" | grep -qiE '(auth_token|_secret|password|authtoken)["'"'"'"]?[[:space:]]*[:=][[:space:]]*["'"'"'"][a-f0-9]{32}["'"'"'"]'; then
        echo "BLOCKED: Possible credential value in markdown file!" >&2
        echo "" >&2
        echo "Found a 32-character hex string adjacent to a credential keyword" >&2
        echo "in: $FILE_PATH" >&2
        echo "" >&2
        echo "If this is a real credential, replace it with [REDACTED] or a placeholder." >&2
        echo "If this is a format example, use a clearly fake value like:" >&2
        echo "  a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4" >&2
        echo "" >&2
        exit 2
    fi
fi

# ============================================
# PROMPT INJECTION HEURISTIC CHECK
# ============================================

# Skip injection checks for documentation files (they legitimately discuss these topics)
SKIP_INJECTION=false
if [[ "$PROJECT_FILE_PATH" =~ \.md$ ]] || [[ "$PROJECT_FILE_PATH" =~ CLAUDE\.md$ ]] || \
   [[ "$PROJECT_FILE_PATH" =~ \.test\.(js|ts)$ ]] || [[ "$PROJECT_FILE_PATH" =~ __tests__/ ]] || \
   [[ "$PROJECT_FILE_PATH" =~ _safety-patterns\.sh$ ]]; then
    SKIP_INJECTION=true
fi

if [ "$SKIP_INJECTION" = "false" ] && [ -n "$CONTENT" ]; then
    source "$HOOK_DIR/_emit-event.sh"
    load_helper "$HOOK_DIR/_safety-patterns.sh" check_injection_patterns
    EMIT_SESSION_ID="$(echo "$HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"

    if ! check_injection_patterns "$CONTENT" "file_content"; then
        if ff_warns "$FF_REPO" qualityChecks; then
            ff_notice "Notice: Content contains text matching known prompt injection patterns."
        else
            echo "BLOCKED: Content contains text matching known prompt injection patterns." >&2
            echo "" >&2
            echo "This may be a false positive. If the content is legitimate:" >&2
            echo "  - Documentation files (.md) are exempt from this check" >&2
            echo "  - Test files are exempt from this check" >&2
            echo "  - Review the content and use Bash write if needed" >&2
            echo "" >&2
            exit 2
        fi
    fi
fi

# ============================================
# ABOUTME VALIDATION FOR NEW FILES (CONFIG-DRIVEN)
# ============================================

if [ "$CONFIG_READER_LOADED" = "true" ] && declare -F ff_requires_header &>/dev/null; then
    # Get the relative path for header check
    # Uses RESOLVED_FILE_PATH/RESOLVED_PROJECT_ROOT from top-of-file resolution
    REL_PATH="${RESOLVED_FILE_PATH#$RESOLVED_PROJECT_ROOT/}"

    # Check if this file type requires headers
    if ff_requires_header "$REL_PATH"; then
        HEADER_PATTERN=$(ff_config ".fileHeaders.pattern" "ABOUTME:")

        # Check if file doesn't exist yet (new file) and content is being written (Write tool)
        if [ ! -f "$FILE_PATH" ] && [ ! -f "$RESOLVED_FILE_PATH" ] && echo "$HOOK_INPUT" | jq -e '.tool_input.content' &>/dev/null; then
            # Validate header is present in content being written
            if ! echo "$CONTENT" | head -5 | grep -q "$HEADER_PATTERN"; then
                HEADER_LINES="$(ff_config ".fileHeaders.requiredLines" "2") line(s) with $HEADER_PATTERN"
                if ff_is_test_file "$REL_PATH"; then
                    ff_notice "WARNING: New test file missing $HEADER_PATTERN comment! Consider saying at the top what the file verifies ($HEADER_LINES)."
                elif ff_warns "$FF_REPO" qualityChecks; then
                    ff_notice "Notice: New file missing $HEADER_PATTERN comment! All source files must start with $HEADER_LINES."
                else
                    echo "BLOCKED: New file missing $HEADER_PATTERN comment!" >&2
                    echo "" >&2
                    echo "All source files must start with $HEADER_LINES:" >&2
                    echo "" >&2
                    echo "// $HEADER_PATTERN [What this file does - action-oriented]" >&2
                    echo "// $HEADER_PATTERN [Additional context - key behaviors, dependencies]" >&2
                    echo "" >&2
                    exit 2
                fi
            fi
        fi
    fi
else
    echo "WARNING: Skipping ABOUTME header check — config reader missing or failed to load ($HOOK_DIR/_config-reader.sh)." >&2
fi

# ============================================
# PIPELINE GATE — New source files require tests (CONFIG-DRIVEN)
# ============================================

# Escape glob metacharacters so git :(glob) pathspecs match filename parts literally.
_gate_glob_escape() {
    local s="$1" out="" i=0 len=${#1} ch
    while [ "$i" -lt "$len" ]; do
        ch=${s:i:1}
        case "$ch" in
            \\|\*|\?|\[|\]) out="${out}\\${ch}" ;;
            *) out="${out}${ch}" ;;
        esac
        i=$((i + 1))
    done
    printf '%s' "$out"
}

# Check one directory for a matching test filename (used outside a git repository).
_gate_dir_has_test() {
    local d="$1" e f
    [ -d "$d" ] || return 1
    for e in "${_gate_exts[@]}"; do
        if [ -f "$d/test_${GATE_NAME}.${e}" ] || \
           [ -f "$d/${GATE_NAME}_test.${e}" ] || \
           [ -f "$d/${GATE_NAME}.test.${e}" ] || \
           [ -f "$d/${GATE_NAME}.spec.${e}" ]; then
            return 0
        fi
        for f in "$d/test_${GATE_NAME}_"*".${e}"; do
            if [ -f "$f" ]; then
                return 0
            fi
        done
    done
    return 1
}

_gate_search_known_dirs() {
    local test_dir
    for test_dir in __tests__ test tests; do
        if _gate_dir_has_test "$PROJECT_ROOT/${test_dir}" || \
           _gate_dir_has_test "$PROJECT_ROOT/${test_dir}/${GATE_DIR#*/}"; then
            return 0
        fi
    done
    _gate_dir_has_test "$PROJECT_ROOT/${GATE_DIR}" || \
    _gate_dir_has_test "$RESOLVED_PROJECT_ROOT/${GATE_DIR}"
}

# Only check new files in tracked source directories when pipeline.enforce is "warn" or in a toolkit clone.
# With "off" or without the key, neither look nor speak; "block" is judged elsewhere by ff-change.sh.
ask_write
GATE_ENFORCE="$FF_ENFORCE"
if [ -z "$FF_REPO" ] && [ -f "$FF_CONFIG" ] && [ -r "$FF_CONFIG" ] && [[ $(<"$FF_CONFIG") == *'"enforce"'* ]]; then
    GATE_ENFORCE=$(ff_read_enforcement <"$FF_CONFIG") || GATE_ENFORCE=invalid
    if [ "$GATE_ENFORCE" = invalid ] && ! is_project_config; then
        FF_ENFORCE=invalid
        ff_problem "BLOCKED: Fix pipeline.enforce in $FF_CONFIG (block, warn or off)."
    fi
fi
if { [ "$GATE_ENFORCE" = warn ] || [ "$FF_OWN" = true ]; } && [ "$CONFIG_READER_LOADED" = "true" ] && declare -F ff_config_array &>/dev/null; then
    # Uses RESOLVED_FILE_PATH/RESOLVED_PROJECT_ROOT from top-of-file resolution
    GATE_REL_PATH="${RESOLVED_FILE_PATH#$RESOLVED_PROJECT_ROOT/}"

    # Check if this is a new file in a tracked source directory
    IS_SOURCE_FILE=false
    TRACKED_DIRS=$(ff_config_array ".project.sourceDirectories" 2>/dev/null)
    if [ -n "$TRACKED_DIRS" ]; then
        # Normalize relative path: strip leading ./ for consistent matching
        GATE_NORM="${GATE_REL_PATH#./}"
        while IFS= read -r dir; do
            # Normalize dir: strip leading ./ and treat empty/. as root (match all)
            dir="${dir#./}"
            if [ -z "$dir" ] || [ "$dir" = "." ]; then
                IS_SOURCE_FILE=true
                break
            fi
            if [[ "$GATE_NORM" == "$dir"* ]]; then
                IS_SOURCE_FILE=true
                break
            fi
        done <<< "$TRACKED_DIRS"
    fi

    # Skip test files, Python package/fixture files, and Markdown docs
    GATE_BASENAME=$(basename "$GATE_REL_PATH")
    if ff_is_test_file "$GATE_REL_PATH" || \
       [[ "$GATE_REL_PATH" =~ (\.test\.|\.spec\.|__tests__|/tests?/) ]] || \
       [[ "$GATE_REL_PATH" =~ \.[mM][dD]$ ]] || \
       [ "$GATE_BASENAME" = "__init__.py" ] || [ "$GATE_BASENAME" = "conftest.py" ]; then
        IS_SOURCE_FILE=false
    fi

    if [ "$IS_SOURCE_FILE" = true ] && [ ! -f "$FILE_PATH" ] && [ ! -f "$RESOLVED_FILE_PATH" ]; then
        # This is a NEW source file — check for corresponding tests
        GATE_EXT="${GATE_BASENAME##*.}"
        GATE_NAME="${GATE_BASENAME%.*}"
        GATE_DIR=$(dirname "$GATE_REL_PATH")

        # JS and TS file endings share one test extension family across all five patterns.
        _gate_exts=("$GATE_EXT")
        case "$GATE_EXT" in
            js|jsx|mjs|cjs|ts|tsx|mts|cts) _gate_exts=(js jsx mjs cjs ts tsx mts cts) ;;
        esac

        TEST_FOUND=false
        # Rust convention: inline #[cfg(test)] module in the same source file
        if [ "$GATE_EXT" = "rs" ] && [ -n "$CONTENT" ] && printf '%s\n' "$CONTENT" | grep -q '#\[cfg(test)\]'; then
            TEST_FOUND=true
        elif [ -n "$FF_REPO" ]; then
            _G_NAME=$(_gate_glob_escape "$GATE_NAME")
            _gate_pats=()
            for _gate_e in "${_gate_exts[@]}"; do
                _G_EXT=$(_gate_glob_escape "$_gate_e")
                _gate_pats+=(
                    ":(glob)**/test_${_G_NAME}.${_G_EXT}"
                    ":(glob)**/test_${_G_NAME}_*.${_G_EXT}"
                    ":(glob)**/${_G_NAME}_test.${_G_EXT}"
                    ":(glob)**/${_G_NAME}.test.${_G_EXT}"
                    ":(glob)**/${_G_NAME}.spec.${_G_EXT}"
                )
            done
            # Read NUL-delimited matches via a pipe (Bash 3.2 cannot hold NUL in a variable)
            # and drain to EOF so git never gets SIGPIPE; accept only files that exist on disk.
            # When git fails inside a repository, treat it as no test found (never search folders).
            (
                unset GIT_LITERAL_PATHSPECS GIT_GLOB_PATHSPECS GIT_NOGLOB_PATHSPECS GIT_ICASE_PATHSPECS
                git_at "$FF_REPO" ls-files -z --cached --others --exclude-standard -- \
                    "${_gate_pats[@]}" 2>/dev/null
            ) | (
                _gate_found=1
                while IFS= read -r -d '' _GATE_CAND; do
                    if [ "$_gate_found" -ne 0 ] && [ -f "$FF_REPO/$_GATE_CAND" ]; then
                        _gate_found=0
                    fi
                done
                exit "$_gate_found"
            )
            _GATE_GIT_RC=${PIPESTATUS[0]} _GATE_MATCH_RC=${PIPESTATUS[1]}
            if [ "$_GATE_GIT_RC" -eq 0 ] && [ "$_GATE_MATCH_RC" -eq 0 ]; then
                TEST_FOUND=true
            fi
        elif _gate_search_known_dirs; then
            TEST_FOUND=true
        fi

        if [ "$TEST_FOUND" = false ]; then
            if [ "$FF_OWN" != true ]; then
                ff_notice "New source file has no corresponding tests: ${GATE_REL_PATH} (expected test file for ${GATE_NAME}.${GATE_EXT})."
            elif [ "${SKIP_PIPELINE_GATE:-}" = "true" ]; then
                ff_notice "SKIP_PIPELINE_GATE let this through: New source file has no corresponding tests."
                pw_emit_bypass pipeline_new_file 1 SKIP_PIPELINE_GATE
            else
                echo "" >&2
                echo "BLOCKED: New source file has no corresponding tests!" >&2
                echo "" >&2
                echo "  Source:   ${GATE_REL_PATH}" >&2
                echo "  Expected: test file for ${GATE_NAME}.${GATE_EXT}" >&2
                echo "" >&2
                echo "This project enforces pipeline-driven development." >&2
                echo "For new features, use the development pipeline:" >&2
                echo "" >&2
                echo "  /architect [feature]   # Start with design review" >&2
                echo "  /test-gen [feature]    # Write failing tests first" >&2
                echo "  /dev [task]            # Then implement" >&2
                echo "" >&2
                echo "See .claude/references/workflow-patterns.md for full phase sequences." >&2
                echo "" >&2
                echo "Override: a person sets SKIP_PIPELINE_GATE=true in the environment that Claude Code is started from." >&2
                exit 2
            fi
        fi
    fi
fi

# ============================================
# HIGH-RISK ASSERTION WARNING (not blocking)
# ============================================

# Check documentation files for high-risk assertion patterns
# Knowledge claims (platform, dependency, model facts) live in CLAUDE.md, skills, rules, reviewer
# personas, commands, and references; all six surfaces get the citation warning. The warning goes to
# stderr from a hook that exits 0, which reaches the debug log and not the session; the register of
# encoded facts (.claude/references/platform-assumptions.md) is the record a reader can act on.
if [[ "$FILE_PATH" =~ CLAUDE\.md$ ]] || [[ "$FILE_PATH" =~ \.claude/(skills|rules|reviewers|commands|references)/.*\.md$ ]]; then
    WARNED=false

    # Check for negative behavioral claims without citation
    if echo "$CONTENT" | grep -qiE "(cannot|can't|not able to|impossible|not supported|not available)" && \
       ! echo "$CONTENT" | grep -qE "<!-- (verified|UNVERIFIED):"; then
        if [ "$WARNED" = false ]; then
            echo "" >&2
            echo "HIGH-RISK ASSERTION WARNING" >&2
            echo "   File: $FILE_PATH" >&2
            WARNED=true
        fi
        echo "   -> Negative behavioral claim detected (cannot/not supported/etc.)" >&2
    fi

    # Check for absolute claims about APIs/services without citation
    if echo "$CONTENT" | grep -qE "\b(always|never|must|only)\b" && \
       echo "$CONTENT" | grep -qiE "(api|webhook|endpoint|service)" && \
       ! echo "$CONTENT" | grep -qE "<!-- (verified|UNVERIFIED):"; then
        if [ "$WARNED" = false ]; then
            echo "" >&2
            echo "HIGH-RISK ASSERTION WARNING" >&2
            echo "   File: $FILE_PATH" >&2
            WARNED=true
        fi
        echo "   -> Absolute claim detected (always/never/must/only)" >&2
    fi

    # Check for numeric limits without citation (e.g., "max 16KB", "up to 4")
    if echo "$CONTENT" | grep -qE "(max|maximum|up to|at least|limit)[^a-z]*[0-9]+" && \
       ! echo "$CONTENT" | grep -qE "<!-- (verified|UNVERIFIED):"; then
        if [ "$WARNED" = false ]; then
            echo "" >&2
            echo "HIGH-RISK ASSERTION WARNING" >&2
            echo "   File: $FILE_PATH" >&2
            WARNED=true
        fi
        echo "   -> Numeric limit detected without citation" >&2
    fi

    if [ "$WARNED" = true ]; then
        echo "" >&2
        echo "   Did you verify these claims against official documentation?" >&2
        echo "   Add citations, dated: <!-- verified: docs.example.com/... YYYY-MM-DD -->" >&2
        echo "   Or mark uncertain: <!-- UNVERIFIED: reason -->" >&2
        echo "" >&2
    fi
fi

# ============================================
# NON-EVERGREEN NAMING PATTERN WARNING (not blocking)
# ============================================

# Check for naming patterns that indicate temporal context
# These names will become misleading as codebase evolves
if echo "$CONTENT" | grep -qE "\b(Improved|Enhanced|Better|Refactored)[A-Z][a-zA-Z]*"; then
    MATCHED_NAMES=$(echo "$CONTENT" | grep -oE "\b(Improved|Enhanced|Better|Refactored)[A-Z][a-zA-Z]*" | head -5 | tr '\n' ', ' | sed 's/,$//')
    echo "" >&2
    echo "NON-EVERGREEN NAMING WARNING" >&2
    echo "   File: $FILE_PATH" >&2
    echo "   Found: $MATCHED_NAMES" >&2
    echo "" >&2
    echo "   Names like 'ImprovedX' or 'BetterY' become misleading over time." >&2
    echo "   What's 'improved' today will be 'old' tomorrow." >&2
    echo "   Use descriptive names that explain WHAT it does, not WHEN it was written." >&2
    echo "" >&2
fi

# Also check for "New" prefix followed by uppercase (but allow "new" in sentences)
if echo "$CONTENT" | grep -qE "(const|let|var|function|class|type|interface|def|func|fn)\s+New[A-Z]"; then
    MATCHED_NAMES=$(echo "$CONTENT" | grep -oE "(const|let|var|function|class|type|interface|def|func|fn)\s+New[A-Z][a-zA-Z]*" | sed 's/^[a-z]* //' | head -5 | tr '\n' ', ' | sed 's/,$//')
    echo "" >&2
    echo "NON-EVERGREEN NAMING WARNING" >&2
    echo "   File: $FILE_PATH" >&2
    echo "   Found: $MATCHED_NAMES" >&2
    echo "" >&2
    echo "   Names like 'NewHandler' will be outdated when you add another one." >&2
    echo "   Use descriptive names instead: 'StreamingHandler', 'BatchHandler', etc." >&2
    echo "" >&2
fi

ff_finish
