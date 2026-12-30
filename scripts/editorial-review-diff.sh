#!/bin/bash
# ABOUTME: Compare two runs of /editorial-review for one artifact via git diff --no-index.
# ABOUTME: Resolves date-stamped run dirs under .claude/editorial-review/<slug>/ and diffs two.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BASE_DIR="$PROJECT_ROOT/.claude/editorial-review"

usage() {
    cat <<'EOF'
Usage: editorial-review-diff.sh <slug> [--from <run>] [--to <run>]

  <slug>          artifact directory under .claude/editorial-review/
  --from <run>    the earlier run directory name (default: second-most-recent)
  --to <run>      the later run directory name   (default: most recent)

Diffs the two date-stamped run directories with `git diff --no-index`.
With no --from/--to, compares the two most recent runs.
EOF
}

SLUG=""
FROM=""
TO=""
while [ $# -gt 0 ]; do
    case "$1" in
        --from) FROM="${2:-}"; shift 2 ;;
        --from=*) FROM="${1#*=}"; shift ;;
        --to) TO="${2:-}"; shift 2 ;;
        --to=*) TO="${1#*=}"; shift ;;
        --narrative) echo "note: --narrative (LLM-summarized arc) is not implemented; showing the textual diff." >&2; shift ;;
        --help|-h) usage; exit 0 ;;
        -*) echo "unknown option: $1" >&2; usage >&2; exit 2 ;;
        *) [ -z "$SLUG" ] && SLUG="$1"; shift ;;
    esac
done

if [ -z "$SLUG" ]; then
    echo "error: provide a <slug>." >&2
    if [ -d "$BASE_DIR" ]; then
        echo "Available artifacts under .claude/editorial-review/:" >&2
        find "$BASE_DIR" -mindepth 1 -maxdepth 1 -type d -exec basename {} \; 2>/dev/null | sort | sed 's/^/  /' >&2
    fi
    usage >&2
    exit 2
fi

SLUG_DIR="$BASE_DIR/$SLUG"
if [ ! -d "$SLUG_DIR" ]; then
    echo "error: no editorial-review runs for '$SLUG' (looked in $SLUG_DIR)." >&2
    exit 1
fi

# Enumerate run directories, excluding the 'latest' symlink. Run names are
# date-stamped (YYYY-MM-DD, with -2/-3 suffixes for same-day re-runs), so a
# lexical sort is chronological.
run_list=$(find "$SLUG_DIR" -mindepth 1 -maxdepth 1 -type d -not -name latest -exec basename {} \; 2>/dev/null | sort)
run_count=$(printf '%s\n' "$run_list" | grep -c . || true)

# Only need >=2 auto-discovered runs when the user didn't name both ends.
if { [ -z "$FROM" ] || [ -z "$TO" ]; } && [ "$run_count" -lt 2 ]; then
    echo "error: need at least two runs to diff for '$SLUG' (found $run_count under $SLUG_DIR)." >&2
    exit 1
fi

[ -z "$TO" ] && TO=$(printf '%s\n' "$run_list" | tail -1)
[ -z "$FROM" ] && FROM=$(printf '%s\n' "$run_list" | tail -2 | head -1)

RUN_A="$SLUG_DIR/$FROM"
RUN_B="$SLUG_DIR/$TO"
[ -d "$RUN_A" ] || { echo "error: run directory not found: $RUN_A" >&2; exit 1; }
[ -d "$RUN_B" ] || { echo "error: run directory not found: $RUN_B" >&2; exit 1; }

echo "Diffing editorial-review runs for '$SLUG':"
echo "  from: $FROM"
echo "  to:   $TO"
echo ""

# git diff --no-index exits 1 when differences exist (the normal case); that is
# not an error, so don't let it fail the script.
git diff --no-index --color "$RUN_A" "$RUN_B" || true
