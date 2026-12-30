#!/bin/bash
# ABOUTME: Convention scanner — finds source modules with no test coverage at all.
# ABOUTME: Reads scan roots from ff.config.json (.project.sourceDirectories). JSON output for tooling.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ALLOWLIST_FILE="$PROJECT_ROOT/.claude/coverage-allowlist.txt"
LCOV_FILE="$PROJECT_ROOT/coverage/lcov.info"

# Config reader provides ff_config / ff_config_array (reads ff.config.json).
CONFIG_READER="$PROJECT_ROOT/.claude/hooks/_config-reader.sh"
if [ -f "$CONFIG_READER" ]; then
    # shellcheck source=/dev/null
    source "$CONFIG_READER"
fi

QUIET=false
JSON_OUTPUT=false
REPORT=false
for arg in "$@"; do
    case "$arg" in
        --quiet) QUIET=true ;;
        --json) JSON_OUTPUT=true ;;
        --report) REPORT=true ;;
        --help|-h)
            echo "Usage: audit-test-coverage.sh [--quiet] [--json] [--report]"
            echo ""
            echo "  --quiet   Print one-line summary only (for session-start)"
            echo "  --json    Emit machine-readable JSON to stdout"
            echo "  --report  Print full per-module table (default if no flags)"
            echo ""
            echo "Scans the source directories configured in ff.config.json"
            echo "(.project.sourceDirectories; falls back to src/ lib/) and finds"
            echo "modules without any associated test."
            echo "Honors .claude/coverage-allowlist.txt (one path per line)."
            echo "Exit code: 0 if no untested modules, 1 if gaps found."
            exit 0
            ;;
    esac
done

if ! $QUIET && ! $JSON_OUTPUT; then
    REPORT=true
fi

# --- Scan roots: config-driven, with a sensible fallback --------------------
declare -a SOURCE_DIRS
if declare -f ff_config_array >/dev/null 2>&1; then
    while IFS= read -r d; do
        # Normalize: strip a trailing slash so path joins are clean.
        d="${d%/}"
        [ -n "$d" ] && SOURCE_DIRS+=("$d")
    done < <(ff_config_array ".project.sourceDirectories" 2>/dev/null)
fi
if [ "${#SOURCE_DIRS[@]}" -eq 0 ]; then
    SOURCE_DIRS=("src" "lib")
fi

# Source-file extensions that count as testable modules (from ff.config.json
# .fileHeaders.fileExtensions when available, else a sensible default).
declare -a SRC_EXTS
if declare -f ff_config_array >/dev/null 2>&1; then
    while IFS= read -r e; do
        e="${e#.}"   # ".js" -> "js"
        [ -n "$e" ] && SRC_EXTS+=("$e")
    done < <(ff_config_array ".fileHeaders.fileExtensions" 2>/dev/null)
fi
if [ "${#SRC_EXTS[@]}" -eq 0 ]; then
    SRC_EXTS=(js ts jsx tsx mjs cjs py go rs java rb php)
fi

# Build a find predicate ARRAY for source files: ( -name '*.js' -o -name '*.ts' ... )
# An array (not a command-substituted string) avoids word-splitting and glob
# expansion of the *.ext patterns against the current directory.
declare -a EXT_EXPR
_ext_first=true
for ext in "${SRC_EXTS[@]}"; do
    if $_ext_first; then _ext_first=false; else EXT_EXPR+=(-o); fi
    EXT_EXPR+=(-name "*.$ext")
done

# --- Allowlist (paths intentionally without tests) --------------------------
declare -a ALLOWLIST
if [ -f "$ALLOWLIST_FILE" ]; then
    while IFS= read -r line; do
        [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
        ALLOWLIST+=("$line")
    done < "$ALLOWLIST_FILE"
fi

is_allowlisted() {
    local target="$1"
    for entry in "${ALLOWLIST[@]+"${ALLOWLIST[@]}"}"; do
        if [ "$target" = "$entry" ]; then
            return 0
        fi
    done
    return 1
}

# --- Test detection ---------------------------------------------------------
# A module (a directory or a top-level source file under a scan root) is TESTED
# if any conventional signal is present. This intentionally accepts several
# layouts so the scanner works across project conventions rather than one.
dir_has_source() {
    local dir="$1"
    find "$dir" -type f '(' "${EXT_EXPR[@]}" ')' -not -path '*/node_modules/*' -print -quit 2>/dev/null | grep -q .
}

name_test_exists() {
    # A <base>.test.* / <base>.spec.* / <base>_test.* file anywhere (excl node_modules).
    local base="$1"
    find "$PROJECT_ROOT" -path '*/node_modules/*' -prune -o \
        -type f \( -name "${base}.test.*" -o -name "${base}.spec.*" -o -name "${base}_test.*" \) \
        -print -quit 2>/dev/null | grep -q .
}

module_is_tested() {
    local module_path="$1"   # absolute path (dir or file)
    local base
    if [ -d "$module_path" ]; then
        base=$(basename "$module_path")
        # (a) sibling __tests__/ or a jest config inside the module
        [ -d "$module_path/__tests__" ] && return 0
        [ -f "$module_path/jest.config.js" ] && return 0
        [ -f "$module_path/jest.config.ts" ] && return 0
        # (b) any *.test.* / *.spec.* file within the module tree
        find "$module_path" -type f \( -name '*.test.*' -o -name '*.spec.*' -o -name '*_test.*' \) \
            -print -quit 2>/dev/null | grep -q . && return 0
        # (c) conventional __tests__/unit/<name>/ at project root
        if [ -d "$PROJECT_ROOT/__tests__/unit/$base" ]; then
            find "$PROJECT_ROOT/__tests__/unit/$base" -type f \( -name '*.test.*' -o -name '*.spec.*' \) \
                -print -quit 2>/dev/null | grep -q . && return 0
        fi
        # (d) name-matched test file anywhere
        name_test_exists "$base" && return 0
    else
        base=$(basename "$module_path")
        base="${base%.*}"   # strip extension
        name_test_exists "$base" && return 0
    fi
    return 1
}

# --- Scan -------------------------------------------------------------------
TESTED_COUNT=0
UNTESTED_COUNT=0
ALLOWLISTED_COUNT=0
declare -a UNTESTED
declare -a TESTED

record_module() {
    local module_path="$1"
    local rel="${module_path#"$PROJECT_ROOT"/}"
    if module_is_tested "$module_path"; then
        TESTED+=("$rel")
        TESTED_COUNT=$((TESTED_COUNT + 1))
    elif is_allowlisted "$rel"; then
        ALLOWLISTED_COUNT=$((ALLOWLISTED_COUNT + 1))
    else
        UNTESTED+=("$rel")
        UNTESTED_COUNT=$((UNTESTED_COUNT + 1))
    fi
}

# A module is: (1) each immediate subdirectory of a scan root that contains
# source files, and (2) each top-level source file directly under a scan root.
# A directory named like a test dir is never itself a module.
is_test_dirname() {
    case "$1" in
        __tests__|test|tests|__mocks__|node_modules) return 0 ;;
        *) return 1 ;;
    esac
}

for root in "${SOURCE_DIRS[@]}"; do
    abs_root="$PROJECT_ROOT/$root"
    [ -d "$abs_root" ] || continue

    # (1) immediate subdirectories that hold source
    while IFS= read -r sub; do
        [ -n "$sub" ] || continue
        base=$(basename "$sub")
        is_test_dirname "$base" && continue
        dir_has_source "$sub" || continue
        record_module "$sub"
    done < <(find "$abs_root" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort)

    # (2) top-level source files directly under the root
    while IFS= read -r file; do
        [ -n "$file" ] || continue
        record_module "$file"
    done < <(find "$abs_root" -mindepth 1 -maxdepth 1 -type f '(' "${EXT_EXPR[@]}" ')' 2>/dev/null | sort)
done

TOTAL=$((TESTED_COUNT + UNTESTED_COUNT + ALLOWLISTED_COUNT))
EXIT_CODE=0
[ "$UNTESTED_COUNT" -gt 0 ] && EXIT_CODE=1

# --- Output -----------------------------------------------------------------

if $JSON_OUTPUT; then
    printf '{\n'
    printf '  "scanned_at": "%s",\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf '  "total_modules": %d,\n' "$TOTAL"
    printf '  "tested": %d,\n' "$TESTED_COUNT"
    printf '  "untested": %d,\n' "$UNTESTED_COUNT"
    printf '  "allowlisted": %d,\n' "$ALLOWLISTED_COUNT"
    printf '  "untested_modules": ['
    first=true
    for m in "${UNTESTED[@]+"${UNTESTED[@]}"}"; do
        if $first; then first=false; else printf ','; fi
        printf '\n    "%s"' "$m"
    done
    if ! $first; then printf '\n  '; fi
    printf ']\n}\n'
    exit $EXIT_CODE
fi

if $QUIET; then
    if [ "$UNTESTED_COUNT" -gt 0 ]; then
        echo "TEST-COVERAGE: $UNTESTED_COUNT module(s) with no tests detected. Run /audit-test-coverage to review." >&2
    fi
    exit $EXIT_CODE
fi

if $REPORT; then
    echo "Test Coverage Audit"
    echo "==================="
    echo ""
    echo "Scan roots: ${SOURCE_DIRS[*]}"
    echo "Scanned $TOTAL module(s):"
    echo "  - $TESTED_COUNT tested"
    echo "  - $UNTESTED_COUNT untested"
    echo "  - $ALLOWLISTED_COUNT allowlisted (intentionally without tests)"
    echo ""

    if [ "$UNTESTED_COUNT" -gt 0 ]; then
        echo "UNTESTED modules:"
        for m in "${UNTESTED[@]+"${UNTESTED[@]}"}"; do
            echo "  - $m"
        done
        echo ""
        echo "To add a module to the allowlist (intentional decision):"
        echo "  echo '<path>' >> .claude/coverage-allowlist.txt"
        echo ""
    fi

    if [ -f "$LCOV_FILE" ]; then
        lf_total=$(grep -c '^LF:' "$LCOV_FILE" 2>/dev/null) || lf_total=0
        if [ "$lf_total" -gt 0 ]; then
            lf_sum=$(awk -F: '/^LF:/ {sum+=$2} END {print sum+0}' "$LCOV_FILE")
            lh_sum=$(awk -F: '/^LH:/ {sum+=$2} END {print sum+0}' "$LCOV_FILE")
            if [ "$lf_sum" -gt 0 ]; then
                pct=$(awk -v h="$lh_sum" -v f="$lf_sum" 'BEGIN { printf "%.1f", (h/f)*100 }')
                echo "Aggregate line coverage (from coverage/lcov.info): $pct% ($lh_sum/$lf_sum)"
            fi
        fi
    else
        echo "No coverage/lcov.info found. Run 'npm run test:coverage' for line-level metrics."
    fi
fi

exit $EXIT_CODE
