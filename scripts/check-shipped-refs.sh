#!/bin/bash
# ABOUTME: Checks that every file path the shipped docs and hooks reference exists on the tree.
# ABOUTME: Reports CLAUDE.md blocks whose first bullet is duplicated verbatim in a rule; exit 1 on a dead reference.

# Usage: scripts/check-shipped-refs.sh [--root DIR] [--quiet] [--allow REGEX]
#
# Sources: CLAUDE.md, .claude/rules/*.md, .claude/skills/*/SKILL.md, .claude/commands/*.md,
# .claude/references/*.md, .claude/workflows/*.md, every $PROJECT_ROOT/… or $SCRIPT_DIR/… script
# path a hook invokes, and slash commands referenced in docs or printed by hooks.
#
# What counts as a reference: a token ending in .md, .sh, or .js that is backticked, sits in a
# Markdown table cell, or is path-qualified inside a fenced code block. A bare name in prose is an
# example, not a claim. A bare name resolves by basename anywhere in the tracked tree (a hook named
# in a table is a reference to .claude/hooks/<name>). A line that marks its own reference conditional
# ("if … exists", "if present", "if any", "not shipped", "could add", a `2>/dev/null` guard) is not a
# claim of existence. Runtime-created, gitignored, placeholder, and overlay-provided paths are
# allowlisted below; --allow adds a project-specific regex.
#
# Output, one line per finding:
#   DEAD-REF    <file>:<line> <path>      a referenced file that does not exist        (exit 1)
#   DEAD-SCRIPT <hook>:<line> <path>      a script a hook invokes that does not exist  (exit 1)
#   DUPLICATE   CLAUDE.md "<heading>" -> <rule>   first bullet verbatim in a rule       (report only)
# The duplicate check is report-only: a near-duplicate of a path-scoped rule may be deliberate,
# and the always-loaded copy is a judgment for the maintainer, not a gate.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
QUIET=false
EXTRA_ALLOW=""
while [ $# -gt 0 ]; do
    case "$1" in
        --root)
            [ $# -ge 2 ] && [ -d "$2" ] || { echo "--root: no such directory: ${2:-}" >&2; exit 64; }
            ROOT="$(cd "$2" && pwd)"; shift 2 ;;
        --quiet) QUIET=true; shift ;;
        --allow) EXTRA_ALLOW="$2"; shift 2 ;;
        -h|--help) sed -n '5,24p' "$0"; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; exit 64 ;;
    esac
done

# Runtime-created or gitignored (.meta, logs, caches, review reports, session state, learnings,
# pending actions, todo, the user's ~/.claude), placeholders ($VAR, <angle>, [path], {slug}, YYYY,
# foo, your-, a path segment or file named example), overlay-provided files (platform-patterns.md), generic file-role names that
# are not paths in this tree (SKILL.md, MEMORY.md, INDEX.md, REFERENCE.md, and the optional project
# docs a reviewer is told to look for: ONBOARDING.md, GOTCHAS.md, docs/gotchas.md), the artifacts a
# review skill writes into its run directory (phase-N-*.md, SWEEP-RESULTS.md, audit-log.md, an edit
# list), and the worked-example source trees the skills narrate (src/, lib/, __tests__/ — this
# toolkit ships no source tree; a project that references its own must extend this with --allow).
# A line that draws a directory tree (├── └── │) describes a layout the skill produces, not a claim.
ALLOW_RE='(^|/)\.meta/|~|\$|<|\{|\[|\.\.\.|pending-actions\.(md|json)|learnings(-archive)?\.md|(^|/)todo\.md|\.session-|\.claude/logs/|\.update-cache/|harness-reviews/|hostile-reviews/|\.claude/editorial-review/|^editorial-review/|autonomous-sessions/|settings\.local\.json|node_modules/|(^|/)foo|your-|(^|/)examples?(\.(md|sh|js))?($|/)|placeholder|platform-patterns\.md|^SKILL\.md$|^MEMORY\.md$|^INDEX\.md$|^REFERENCE\.md$|^ONBOARDING\.md$|^GOTCHAS\.md$|^docs/gotchas\.md$|YYYY|slug|^phase-[0-9]|^SWEEP-RESULTS\.md$|^audit-log\.md$|edit-list\.md$|^src/|^lib/|^__tests__/'
[ -n "$EXTRA_ALLOW" ] && ALLOW_RE="$ALLOW_RE|$EXTRA_ALLOW"
CONDITIONAL_RE='\b[Ii]f\b.*\b(exist|exists|present|any|kept|keeps|available)\b|if present|if any|not shipped|not implemented|could add|future|planned|2>/dev/null'
# Claude Code's built-in slash commands referenced in shipped docs.
# Add a new built-in command here if check-shipped-refs refuses a real Claude Code command.
CLAUDE_CODE_COMMANDS="clear code-review compact context model plan rename resume"
SYS_DIRS="bin etc lib lib64 sbin tmp usr var"

DEAD=0
DEAD_CMD=0
DUPS=0

is_known_cmd() {
    local name="$1"
    [ -f "$ROOT/.claude/commands/$name.md" ] && return 0
    [ -f "$ROOT/.claude/skills/$name/SKILL.md" ] && return 0
    case " $CLAUDE_CODE_COMMANDS " in *" $name "*) return 0 ;; esac
    case " $SYS_DIRS " in *" $name "*) return 0 ;; esac
    return 1
}

exists_in_tree() {
    local tok="$1"
    [ -e "$ROOT/$tok" ] && return 0
    git -C "$ROOT" ls-files --error-unmatch "$tok" >/dev/null 2>&1 && return 0
    case "$tok" in
        */*) return 1 ;;
        *) [ -n "$(git -C "$ROOT" ls-files "*/$tok" 2>/dev/null | head -1)" ] && return 0 ;;
    esac
    return 1
}

# --- 1. Referenced paths in the shipped docs ---
for src in "$ROOT"/CLAUDE.md "$ROOT"/.claude/rules/*.md "$ROOT"/.claude/skills/*/SKILL.md "$ROOT"/.claude/commands/*.md "$ROOT"/.claude/references/*.md "$ROOT"/.claude/workflows/*.md; do
    [ -f "$src" ] || continue
    rel="${src#$ROOT/}"
    in_fence=false
    n=0
    while IFS= read -r line_text || [ -n "$line_text" ]; do
        n=$((n + 1))
        case "$line_text" in '```'*) if [ "$in_fence" = true ]; then in_fence=false; else in_fence=true; fi; continue ;; esac
        # Most lines name no file; passing over them here saves a handful of processes for each.
        case "$line_text" in *.md*|*.sh*|*.js*) ;; *) continue ;; esac
        echo "$line_text" | grep -qE "$CONDITIONAL_RE" && continue
        case "$line_text" in *'├──'*|*'└──'*|*'│'*) continue ;; esac
        is_table=false; case "$line_text" in '|'*) is_table=true ;; esac
        # Backticked tokens always; bare tokens only in a table cell or, when path-qualified, in a fence.
        # Tokens are read line by line, never word-split: an unquoted expansion would glob a token
        # such as `.claude/skills/*.md` against the current directory instead of skipping it.
        toks=$(printf '%s\n' "$line_text" | grep -o -E '`[^` ]+\.(md|sh|js)`' | tr -d '`' || true)
        if [ "$is_table" = true ] || [ "$in_fence" = true ]; then
            bare=$(printf '%s\n' "$line_text" | grep -o -E '(^|[| (])[A-Za-z0-9_./~-]+\.(md|sh|js)($|[| ),.:])' | sed -E 's/^[| (]*//; s/[| ),.:]+$//' || true)
            toks="$toks"$'\n'"$bare"
        fi
        while IFS= read -r tok; do
            tok="${tok#./}"
            [ -n "$tok" ] || continue
            case "$tok" in http*|*'*'*) continue ;; esac
            [ "$in_fence" = true ] && [ "$is_table" = false ] && [[ "$tok" != */* ]] && continue
            printf '%s\n' "$tok" | grep -qE "$ALLOW_RE" && continue
            if ! exists_in_tree "$tok"; then
                DEAD=$((DEAD + 1)); echo "DEAD-REF    $rel:$n $tok"
            fi
        done <<< "$toks"
    done < "$src"
done

# --- 1b. Slash commands in the shipped docs ---
for src in "$ROOT"/CLAUDE.md "$ROOT"/.claude/rules/*.md "$ROOT"/.claude/skills/*/SKILL.md "$ROOT"/.claude/commands/*.md "$ROOT"/.claude/references/*.md "$ROOT"/.claude/workflows/*.md; do
    [ -f "$src" ] || continue
    rel="${src#$ROOT/}"
    awk_rc=0
    awk_out=$(awk '
    BEGIN { in_fence = 0 }
    /^```/ { in_fence = !in_fence; next }
    in_fence { next }
    {
        split("", seen)
        rest = $0
        while (length(rest) > 0) {
            idx = index(rest, "`")
            has_code = 0
            if (idx == 0) {
                prose = rest
                rest = ""
            } else {
                bt_len = 0
                while (substr(rest, idx + bt_len, 1) == "`") bt_len++
                delim = substr(rest, idx, bt_len)
                prose = substr(rest, 1, idx - 1)
                after = substr(rest, idx + bt_len)
                close_idx = index(after, delim)
                if (close_idx == 0) {
                    prose = rest
                    rest = ""
                } else {
                    code = substr(after, 1, close_idx - 1)
                    rest = substr(after, close_idx + bt_len)
                    has_code = 1
                }
            }
            p = prose
            while (match(p, /(^|[^A-Za-z0-9_])[RrUuWw][A-Za-z]+[ \t]+\/[A-Za-z][A-Za-z0-9_-]*/)) {
                seg = substr(p, RSTART, RLENGTH)
                after_char = substr(p, RSTART + RLENGTH, 1)
                after2 = substr(p, RSTART + RLENGTH, 2)
                s = seg
                sub(/^[^A-Za-z0-9_]*/, "", s)
                verb = tolower(s)
                sub(/[ \t].*$/, "", verb)
                cmd = s
                sub(/^[^\/]*\//, "", cmd)
                if (verb == "run" || verb == "use" || verb == "with") {
                    if (after_char != "/" && !(after2 ~ /^\.[A-Za-z0-9]/)) {
                        if (length(cmd) > 1 && !seen[cmd]++) {
                            print NR ":" cmd
                        }
                    }
                }
                p = substr(p, RSTART + RLENGTH)
            }
            if (has_code) {
                c = code
                sub(/^[ \t]+/, "", c)
                sub(/[ \t].*$/, "", c)
                if (c ~ /^\/[A-Za-z][A-Za-z0-9_-]*$/) {
                    cmd = substr(c, 2)
                    if (length(cmd) > 1 && !seen[cmd]++) {
                        print NR ":" cmd
                    }
                }
            }
        }
    }
    ' "$src") || awk_rc=$?
    if [ "$awk_rc" -ne 0 ]; then
        echo "check-shipped-refs: awk failed while scanning $rel (exit $awk_rc)" >&2
        exit 1
    fi
    [ -n "$awk_out" ] || continue
    while IFS=: read -r ln cmd; do
        [ -n "$cmd" ] || continue
        is_known_cmd "$cmd" && continue
        line_text=$(sed -n "${ln}p" "$src")
        printf '%s\n' "$line_text" | grep -qE "$CONDITIONAL_RE" && continue
        case "$line_text" in *'├──'*|*'└──'*|*'│'*) continue ;; esac
        DEAD=$((DEAD + 1)); DEAD_CMD=$((DEAD_CMD + 1))
        echo "DEAD-REF    $rel:$ln /$cmd"
    done <<< "$awk_out"
done

# --- 2. Script paths the hooks invoke ---
for hook in "$ROOT"/.claude/hooks/*.sh; do
    [ -f "$hook" ] || continue
    rel="${hook#$ROOT/}"
    while IFS= read -r hit; do
        n="${hit%%:*}"; tok="${hit#*:}"
        tok="${tok//\"/}"
        tok="${tok//\$\{PROJECT_ROOT\}\//}"; tok="${tok//\$PROJECT_ROOT\//}"
        tok="${tok//\$\{SCRIPT_DIR\}\//.claude/hooks/}"; tok="${tok//\$SCRIPT_DIR\//.claude/hooks/}"
        tok="${tok//\$\{HOOK_DIR\}\//.claude/hooks/}"; tok="${tok//\$HOOK_DIR\//.claude/hooks/}"
        case "$tok" in *'$'*) continue ;; esac
        printf '%s\n' "$tok" | grep -qE "$ALLOW_RE" && continue
        if [ ! -e "$ROOT/$tok" ]; then
            DEAD=$((DEAD + 1)); echo "DEAD-SCRIPT $rel:$n $tok"
        fi
    done < <(grep -n -o -E '"?\$\{?(PROJECT_ROOT|SCRIPT_DIR|HOOK_DIR)\}?/[A-Za-z0-9_./-]+\.(sh|js)"?($|[^A-Za-z0-9_])' "$hook" 2>/dev/null | sed -E 's/[^A-Za-z0-9_"]$//' | sort -u)
done

# --- 2b. Slash commands printed by hooks ---
for hook in "$ROOT"/.claude/hooks/*.sh; do
    [ -f "$hook" ] || continue
    rel="${hook#$ROOT/}"
    awk_rc=0
    awk_out=$(awk '
    BEGIN { in_heredoc = 0; delim = ""; strip_tabs = 0; sq = sprintf("%c", 39) }
    {
        lines[NR] = $0
        line = $0
        is_print = 0
        if (in_heredoc) {
            check = line
            if (strip_tabs) sub(/^\t+/, "", check)
            if (check == delim) {
                in_heredoc = 0
                delim = ""
                strip_tabs = 0
                next
            }
            is_print = 1
        } else {
            if (line ~ /^[ \t]*#/) next
            if (match(line, /(^|[ \t])<<-?[ \t]*('\''[A-Za-z_][A-Za-z0-9_]*'\''|"[A-Za-z_][A-Za-z0-9_]*"|\\[A-Za-z_][A-Za-z0-9_]*|[A-Za-z_][A-Za-z0-9_]*)([ \t;&|)>]|$)/)) {
                tok = substr(line, RSTART, RLENGTH)
                sub(/^[ \t]*/, "", tok)
                sub(/[ \t;&|)>]$/, "", tok)
                strip_tabs = (substr(tok, 1, 3) == "<<-") ? 1 : 0
                d = tok
                sub(/^<<-?[ \t]*/, "", d)
                gsub(/["\\]/, "", d)
                gsub(sq, "", d)
                if (length(d) > 0) {
                    in_heredoc = 1
                    delim = d
                }
            }
            if (line ~ /(^|[^A-Za-z0-9_-])(echo|printf)([ \t]|$)/) {
                is_print = 1
            }
        }
        if (is_print) {
            split("", seen)
            p = line
            pos = 0
            while (match(p, /(^|[^A-Za-z0-9_])[Rr]un[ \t]+\/[A-Za-z][A-Za-z0-9_-]*/)) {
                seg = substr(p, RSTART, RLENGTH)
                after_char = substr(p, RSTART + RLENGTH, 1)
                after2 = substr(p, RSTART + RLENGTH, 2)
                before = substr(line, 1, pos + RSTART - 1)
                cmd = seg
                sub(/^[^\/]*\//, "", cmd)
                if (after_char != "/" && !(after2 ~ /^\.[A-Za-z0-9]/)) {
                    cond = 0
                    want = ".claude/commands/" cmd ".md"
                    for (k = NR - 1; k >= 1 && k >= NR - 3; k--) {
                        prev = lines[k]
                        if (prev ~ /^[ \t]*(fi|else)([ \t;#]|$)/ || prev ~ /;[ \t]*(fi|else)([ \t;&|#]|$)/) break
                        if (prev ~ /(^|[^A-Za-z0-9_])(if|elif)[ \t]/ && index(prev, want) > 0 && !(prev ~ /![ \t]*(-[efr]|\[)/)) {
                            cond = 1
                            break
                        }
                    }
                    if (!cond && before ~ /(^|[^A-Za-z0-9_])if[ \t]/ && index(before, want) > 0 && !(before ~ /![ \t]*(-[efr]|\[)/) && !(before ~ /;[ \t]*(fi|else)([ \t;&|#]|$)/)) {
                        cond = 1
                    }
                    if (!cond && !seen[cmd]++) {
                        print NR ":" cmd
                    }
                }
                pos += RSTART + RLENGTH - 1
                p = substr(p, RSTART + RLENGTH)
            }
        }
    }
    ' "$hook") || awk_rc=$?
    if [ "$awk_rc" -ne 0 ]; then
        echo "check-shipped-refs: awk failed while scanning $rel (exit $awk_rc)" >&2
        exit 1
    fi
    [ -n "$awk_out" ] || continue
    while IFS=: read -r ln cmd; do
        [ -n "$cmd" ] || continue
        is_known_cmd "$cmd" && continue
        line_text=$(sed -n "${ln}p" "$hook")
        printf '%s\n' "$line_text" | grep -qE "$CONDITIONAL_RE" && continue
        DEAD=$((DEAD + 1)); DEAD_CMD=$((DEAD_CMD + 1))
        echo "DEAD-REF    $rel:$ln /$cmd"
    done <<< "$awk_out"
done

# --- 3. CLAUDE.md blocks whose first bullet is duplicated verbatim in a rule (report only) ---
if [ -f "$ROOT/CLAUDE.md" ] && ls "$ROOT"/.claude/rules/*.md >/dev/null 2>&1; then
    heading=""; want_bullet=false
    while IFS= read -r l; do
        case "$l" in
            '#'*) heading="$l"; want_bullet=true ;;
            '- '*)
                if [ "$want_bullet" = true ]; then
                    want_bullet=false
                    dup=$(grep -l -F -x -- "$l" "$ROOT"/.claude/rules/*.md 2>/dev/null | head -1)
                    if [ -n "$dup" ]; then DUPS=$((DUPS + 1)); echo "DUPLICATE   CLAUDE.md \"${heading#\#* }\" -> ${dup#$ROOT/} (first bullet verbatim; report only)"; fi
                fi ;;
        esac
    done < "$ROOT/CLAUDE.md"
fi

if [ "$DEAD_CMD" -gt 0 ]; then
    echo "note: Claude Code's built-in commands are listed in CLAUDE_CODE_COMMANDS in scripts/check-shipped-refs.sh" >&2
fi
[ "$QUIET" = true ] || echo "check-shipped-refs: $DEAD dead reference(s), $DUPS duplicate block(s) under $ROOT"
[ "$DEAD" -eq 0 ] || exit 1
exit 0
