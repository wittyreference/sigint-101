#!/bin/bash
# ABOUTME: Shared configuration reader for Feature Factory hooks.
# ABOUTME: Provides ff_config() and ff_config_array() to read ff.config.json via jq.

# Get project root (caller can override if already set)
source "$(dirname "${BASH_SOURCE[0]}")/_project-root.sh" || return 1
ff_project_root

# Config file path
FF_CONFIG="$PROJECT_ROOT/ff.config.json"

# Only a finding pays for this read. An empty target must never inherit the session's policy.
ff_warns() {
    local file="$1/ff.config.json" key=$2 value
    [ -n "$1" ] && [ -f "$file" ] || return 1
    value=$(jq -res --arg key "$key" '
        if length == 1 and (.[0]|type) == "object" then .[0][$key] | tojson
        else error("expected one object") end' "$file" 2>/dev/null) || {
        echo "Cannot read $key from $file" >&2
        return 1
    }
    case "${value%$'\r'}" in
        '"warn"') return 0 ;;
        null|'"block"') ;;
        *) printf 'Invalid %s in %s: %s (expected "block" or "warn").\n' "$key" "$file" "$value" >&2 ;;
    esac
    return 1
}

# Read a single value from ff.config.json
# Usage: ff_config ".testing.command" "npm test"
#   $1 = jq path (e.g., ".testing.command")
#   $2 = default value if key missing or file not found
ff_config() {
    local key="$1"
    local default="$2"
    if [ -f "$FF_CONFIG" ] && command -v jq &>/dev/null; then
        local result
        result=$(jq -r "$key // empty" "$FF_CONFIG" 2>/dev/null)
        result=${result//$'\r'/}
        if [ -n "$result" ] && [ "$result" != "null" ]; then
            echo "$result"
        else
            echo "$default"
        fi
    else
        echo "$default"
    fi
}

# Read an array from ff.config.json, one element per line
# Usage: ff_config_array ".project.sourceDirectories"
ff_config_array() {
    local key="$1"
    if [ -f "$FF_CONFIG" ] && command -v jq &>/dev/null; then
        jq -r "$key[]? // empty" "$FF_CONFIG" 2>/dev/null | tr -d '\r'
    fi
}

# Read credential patterns as tab-separated: pattern\tname\texcludePattern
# Usage:
#   patterns=$(set -o pipefail; ff_credential_patterns) || { ...; exit 2; }
#   while IFS=$'\t' read -r pattern name exclude; do ... done <<<"$patterns"
# Callers match with grep -E, which has no (?:...) groups and no \s, so both are rewritten
# into ERE here; carriage returns from Windows jq builds are dropped. A tab is whitespace to
# read, so an empty field would shift the next one into its place: an entry without a pattern
# is left out, and an entry without a name gets a placeholder name.
ff_credential_patterns() {
    if [ -f "$FF_CONFIG" ]; then
        command -v jq &>/dev/null || return 1
        jq -rs '
            def field($k):
                .[$k] |
                if . == null or . == false then ""
                elif type == "string" then
                    if any(explode[]; . < 32 or . == 127) then error("shape") else . end
                elif type == "number" or . == true then tostring
                else error("shape")
                end;
            if length == 0 then empty
            elif length != 1 or (.[0] | type) != "object" then error("shape")
            else .[0].credentialPatterns |
                if . == null then empty
                elif type != "array" then error("shape")
                else map(
                    if type != "object" then error("shape")
                    else [field("pattern"), field("name"), field("excludePattern")] end
                ) | .[] | select(.[0] != "") |
                [.[0], (if .[1] == "" then "unnamed credential" else .[1] end), .[2]] | join("\t")
                end
            end' "$FF_CONFIG" 2>/dev/null |
            tr -d '\r' | sed -e 's/(?:/(/g' -e 's/\\s/[[:space:]]/g'
        local p0=${PIPESTATUS[0]} p1=${PIPESTATUS[1]} p2=${PIPESTATUS[2]}
        [ "$p0" -eq 0 ] || return "$p0"
        [ "$p1" -eq 0 ] || return "$p1"
        return "$p2"
    fi
}

# Search TEXT for a credential: ff_credential_match TEXT PATTERN EXCLUDE
# Returns 0 when a line matches PATTERN and not EXCLUDE (which may be empty), 1 when none does, 2 when grep
# cannot search for PATTERN and 3 when it cannot for EXCLUDE. Pipes only: without room for a temporary file a
# here-string ends with 1, which reads as "no match".
ff_credential_match() {
    local matches rc=0
    # The x keeps the empty lines at the end, which a command substitution drops.
    matches=$(printf '%s\n' "$1" 2>/dev/null | grep -E -e "$2" 2>/dev/null; rc=${PIPESTATUS[1]}; printf x; exit "$rc") || rc=$?
    [ "$rc" -le 1 ] || return 2
    [ "$rc" -eq 0 ] || return 1
    [ -n "$3" ] || return 0
    printf '%s' "${matches%x}" 2>/dev/null | grep -vqE -e "$3" 2>/dev/null
    rc=${PIPESTATUS[1]}
    [ "$rc" -le 1 ] || return 3
    return "$rc"
}

# Print built-in key forms as tab-separated: pattern\tname, omitting every row whose name
# appears in the project's rows ($1, tab-separated pattern\tname[\texcludePattern]).
ff_credential_forms() {
    local skip=$'\n' rows="${1:-}" row rest name pat
    while [ -n "$rows" ]; do
        case "$rows" in
            *$'\n'*) row=${rows%%$'\n'*}; rows=${rows#*$'\n'} ;;
            *) row=$rows; rows="" ;;
        esac
        case "$row" in *$'\t'*) ;; *) continue ;; esac
        rest=${row#*$'\t'}
        name=${rest%%$'\t'*}
        [ -n "$name" ] && skip="${skip}${name}"$'\n'
    done
    # This table is shared with another scanner; change both.
    local -a table=(
        'anthropic-key	sk-ant-[A-Za-z0-9_-]{8,}'
        'openrouter-key	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})sk-or-(v[0-9]+-)?[0-9a-f]{20,}'
        'openai-key	sk-(proj|svcacct|admin)-([a-z_-]{0}[A-Z0-9][A-Za-z0-9_-]{19,}|[a-z_-]{1}[A-Z0-9][A-Za-z0-9_-]{18,}|[a-z_-]{2}[A-Z0-9][A-Za-z0-9_-]{17,}|[a-z_-]{3}[A-Z0-9][A-Za-z0-9_-]{16,}|[a-z_-]{4}[A-Z0-9][A-Za-z0-9_-]{15,}|[a-z_-]{5}[A-Z0-9][A-Za-z0-9_-]{14,}|[a-z_-]{6}[A-Z0-9][A-Za-z0-9_-]{13,}|[a-z_-]{7}[A-Z0-9][A-Za-z0-9_-]{12,}|[a-z_-]{8}[A-Z0-9][A-Za-z0-9_-]{11,}|[a-z_-]{9}[A-Z0-9][A-Za-z0-9_-]{10,}|[a-z_-]{10}[A-Z0-9][A-Za-z0-9_-]{9,}|[a-z_-]{11}[A-Z0-9][A-Za-z0-9_-]{8,}|[a-z_-]{12}[A-Z0-9][A-Za-z0-9_-]{7,}|[a-z_-]{13}[A-Z0-9][A-Za-z0-9_-]{6,}|[a-z_-]{14}[A-Z0-9][A-Za-z0-9_-]{5,}|[a-z_-]{15}[A-Z0-9][A-Za-z0-9_-]{4,}|[a-z_-]{16}[A-Z0-9][A-Za-z0-9_-]{3,}|[a-z_-]{17}[A-Z0-9][A-Za-z0-9_-]{2,}|[a-z_-]{18}[A-Z0-9][A-Za-z0-9_-]{1,}|[a-z_-]{19}[A-Z0-9][A-Za-z0-9_-]{0,})'
        'openai-key	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})sk-([A-Za-z0-9]{32,}|[a-z_-]{0}[A-Z0-9][A-Za-z0-9_-]{31,}|[a-z_-]{1}[A-Z0-9][A-Za-z0-9_-]{30,}|[a-z_-]{2}[A-Z0-9][A-Za-z0-9_-]{29,}|[a-z_-]{3}[A-Z0-9][A-Za-z0-9_-]{28,}|[a-z_-]{4}[A-Z0-9][A-Za-z0-9_-]{27,}|[a-z_-]{5}[A-Z0-9][A-Za-z0-9_-]{26,}|[a-z_-]{6}[A-Z0-9][A-Za-z0-9_-]{25,}|[a-z_-]{7}[A-Z0-9][A-Za-z0-9_-]{24,}|[a-z_-]{8}[A-Z0-9][A-Za-z0-9_-]{23,}|[a-z_-]{9}[A-Z0-9][A-Za-z0-9_-]{22,}|[a-z_-]{10}[A-Z0-9][A-Za-z0-9_-]{21,}|[a-z_-]{11}[A-Z0-9][A-Za-z0-9_-]{20,}|[a-z_-]{12}[A-Z0-9][A-Za-z0-9_-]{19,}|[a-z_-]{13}[A-Z0-9][A-Za-z0-9_-]{18,}|[a-z_-]{14}[A-Z0-9][A-Za-z0-9_-]{17,}|[a-z_-]{15}[A-Z0-9][A-Za-z0-9_-]{16,}|[a-z_-]{16}[A-Z0-9][A-Za-z0-9_-]{15,}|[a-z_-]{17}[A-Z0-9][A-Za-z0-9_-]{14,}|[a-z_-]{18}[A-Z0-9][A-Za-z0-9_-]{13,}|[a-z_-]{19}[A-Z0-9][A-Za-z0-9_-]{12,})'
        'github-token	gh[pousr]_[A-Za-z0-9]{20,}'
        'github-token	github_pat_[A-Za-z0-9_]{20,}'
        'slack-token	xox[abprs]-[A-Za-z0-9-]{10,}'
        'aws-access-key	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})A(KIA|SIA)[0-9A-Z]{16}'
        'google-api-key	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})AIza[0-9A-Za-z_-]{35}([^0-9A-Za-z_-]|$)'
        'google-api-key	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})AQ\.[A-Za-z0-9_-]{30,}'
        'xai-key	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})xai-[A-Za-z0-9]{32,}'
        'huggingface-token	(^|[^A-Za-z0-9]|\[[0-9;]*m|\\([nrt]|u[0-9A-Fa-f]{4})|%[0-9A-Fa-f]{2})hf_[A-Za-z0-9]{30,}'
        'digitalocean-token	do[opr]_v1_[0-9a-f]{20,}'
        'private-network-key	tskey-([a-z]+-)?[A-Za-z0-9]{6,}-[A-Za-z0-9]{16,}'
        'langsmith-key	lsv2_(pt|sk)_[0-9a-f]{20,}'
        'age-secret-key	AGE-SECRET-KEY-(PQ-)?1[0-9A-Z]{20,}'
        'web-token	eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.'
        'private-key-header	-----BEGIN [A-Z0-9 ]*PRIVATE KEY( BLOCK)?-----'
    )
    for row in "${table[@]}"; do
        name=${row%%$'\t'*}
        pat=${row#*$'\t'}
        case "$skip" in *$'\n'"$name"$'\n'*) continue ;; esac
        printf '%s\t%s\n' "$pat" "$name"
    done
}

# Pure-shell check: returns 0 when TEXT holds one of the short beginnings of ff_credential_forms.
ff_credential_form_hint() {
    local LC_ALL=C
    case "$1" in
        *sk-*|*gh[pousr]_*|*github_pat_*|*xox[abprs]-*|*AKIA*|*ASIA*|*AIza*|*AQ.*|*xai-*|*hf_*|*do[opr]_v1_*|*tskey-*|*lsv2_*|*AGE-SECRET-KEY-*|*eyJ*|*'-----BEGIN '*)
            return 0 ;;
    esac
    return 1
}

# Search TEXT against built-in key FORM_ROWS (pattern\tname per line) in bytes and exact case.
# Runs one grep across all rows, then asks which row hit only on a match.
# Prints the first matching row's name and returns 0; 1 on no match; 2 on grep or pipe error.
ff_credential_form_match() {
    local text="$1" rows="$2" row pat name i w g
    local -a eargs=() fp=() fn=()
    while [ -n "$rows" ]; do
        case "$rows" in
            *$'\n'*) row=${rows%%$'\n'*}; rows=${rows#*$'\n'} ;;
            *) row=$rows; rows="" ;;
        esac
        case "$row" in *$'\t'*) ;; *) continue ;; esac
        pat=${row%%$'\t'*}
        name=${row#*$'\t'}
        [ -n "$pat" ] || continue
        eargs+=(-e "$pat")
        fp+=("$pat")
        fn+=("$name")
    done
    [ "${#fp[@]}" -gt 0 ] || return 1
    printf '%s\n' "$text" 2>/dev/null | LC_ALL=C grep -a -q -E "${eargs[@]}" 2>/dev/null
    w=${PIPESTATUS[0]} g=${PIPESTATUS[1]}
    [ "$g" -le 1 ] || return 2
    if [ "$w" -ne 0 ] && [ "$g" -ne 0 ]; then return 2; fi
    [ "$g" -eq 0 ] || return 1
    for ((i = 0; i < ${#fp[@]}; i++)); do
        printf '%s\n' "$text" 2>/dev/null | LC_ALL=C grep -a -q -E -e "${fp[i]}" 2>/dev/null
        w=${PIPESTATUS[0]} g=${PIPESTATUS[1]}
        [ "$g" -le 1 ] || return 2
        if [ "$w" -ne 0 ] && [ "$g" -ne 0 ]; then return 2; fi
        if [ "$g" -eq 0 ]; then
            printf '%s\n' "${fn[i]}"
            return 0
        fi
    done
    return 1
}

# Shared credential path exemptions for write guard and commit-check (tests, docs, env examples, node_modules).
# .env and .env.* (other than .env.example / .env.sample) are NOT exempt here: pre-write-validate adds them, commit-check scans them.
ff_credential_exempt() {
    local path="$1"
    case "$path" in /*) ;; *) path="/$path" ;; esac
    [[ "$path" =~ \.test\.(js|ts|py|go|rs)$ ]] || [[ "$path" =~ \.spec\.(js|ts)$ ]] || \
    [[ "$path" =~ _test\.go$ ]] || \
    [[ "$path" =~ /test_[^/]+\.py$ ]] || [[ "$path" =~ /[^/]+_test\.py$ ]] || \
    [[ "$path" =~ __tests__/ ]] || [[ "$path" =~ /tests?/ ]] || \
    [[ "$path" =~ \.md$ ]] || \
    [[ "$path" =~ \.env\.example$ ]] || [[ "$path" =~ \.env\.sample$ ]] || \
    [[ "$path" =~ node_modules/ ]]
}

# Returns 0 when ERE PATTERN contains an ASCII uppercase letter outside [...] bracket expressions.
ff_pattern_has_upper() {
    # Bytes: older shells sort small letters into [A-Z] in many locales.
    local LC_ALL=C
    local p="$1" i=0 len=${#1} in_br=0 br_start=0 ch next
    while [ "$i" -lt "$len" ]; do
        ch=${p:i:1}
        if [ "$in_br" -eq 0 ]; then
            if [ "$ch" = '\' ]; then
                i=$((i + 2))
                continue
            elif [ "$ch" = '[' ]; then
                in_br=1
                br_start=$((i + 1))
                if [ "$br_start" -lt "$len" ] && [ "${p:br_start:1}" = '^' ]; then
                    br_start=$((br_start + 1))
                fi
            else
                case "$ch" in [A-Z]) return 0 ;; esac
            fi
        else
            if [ "$ch" = '[' ] && [ $((i + 1)) -lt "$len" ]; then
                next=${p:$((i + 1)):1}
                if [ "$next" = ':' ] || [ "$next" = '.' ] || [ "$next" = '=' ]; then
                    i=$((i + 2))
                    while [ "$i" -lt "$len" ]; do
                        if [ "${p:i:1}" = "$next" ] && [ "${p:$((i + 1)):1}" = ']' ]; then
                            i=$((i + 1))
                            break
                        fi
                        i=$((i + 1))
                    done
                fi
            elif [ "$ch" = ']' ] && [ "$i" -gt "$br_start" ]; then
                in_br=0
            fi
        fi
        i=$((i + 1))
    done
    return 1
}

# Returns 0 when MATCH's value is one repeated char, a plain placeholder, or a bare variable reference.
ff_credential_is_placeholder() {
    local m="$1" dq='"' sq="'" more='*[!][:space:],;)}]*' quoted=0 head tail q val c _c
    local re_angle='^<[^<>]+>$'
    local re_mustache='^\$?\{\{[[:space:]]*[^{}[:space:]][^{}]*\}\}$'
    # A quote inside of a reference, {{ secrets['NAME'] }}, ends the match before the reference is closed.
    local re_open='^\$?\{\{[^{}]*$'
    local re_braces='^\$\{[A-Za-z_][A-Za-z0-9_]*\}$'
    local re_dollar='^\$[A-Za-z_][A-Za-z0-9_]*$'
    # The value stands between the last pair of quotes when nothing but closing signs follows it; else it is what
    # stands behind the first = or : after the quotes, or the whole text without one.
    val=$m
    if [[ "$m" == *[$dq$sq]* ]]; then
        head=${m%[$dq$sq]*}
        q=${m:${#head}:1}
        tail=${m:$((${#head} + 1))}
        if [[ "$tail" == $more ]]; then
            val=$tail
        elif [[ "$head" == *"$q"* ]]; then
            val=$head
            while [[ "$val" == *"$q"* ]]; do val=${val#*"$q"}; done
            quoted=1
        elif [[ "$head" == *[$dq$sq]* ]]; then
            # The match ends at the other kind of quote, inside of the value.
            val=${head#*[$dq$sq]}
            quoted=1
        else
            val=$head
        fi
    fi
    if [ "$quoted" -eq 0 ]; then
        case "$val" in *[:=]*) val=${val#*[:=]} ;; esac
        # npm writes //HOST/:_authToken=VALUE; an = with nothing but = behind it is the padding of base64.
        case "$val" in *=*[!=]*) val=${val#*=} ;; esac
        val=${val#"${val%%[![:space:]>]*}"}
        val=${val#[$dq$sq]}
        # A pattern that ends there says nothing about a value.
        [ -n "$val" ] || return 1
    fi
    [ -n "$val" ] || return 0
    # 1. One repeated character (O(1) short-circuit on first two chars)
    c=${val:0:1}
    if [ "${#val}" -ge 3 ] && [ "$c" = "${val:1:1}" ]; then
        case "$c" in
            '*'|'?'|'['|']'|'\') _c="\\$c" ;;
            *) _c="$c" ;;
        esac
        if [ -z "${val//$_c/}" ]; then
            return 0
        fi
    fi
    # 2. Plain placeholders (EXAMPLE, REPLACE_ME, CHANGE_ME, without underscore too, <...>)
    case "$val" in
        *[Ee][Xx][Aa][Mm][Pp][Ll][Ee]*|*[Rr][Ee][Pp][Ll][Aa][Cc][Ee]_[Mm][Ee]*|*[Rr][Ee][Pp][Ll][Aa][Cc][Ee][Mm][Ee]*|*[Cc][Hh][Aa][Nn][Gg][Ee]_[Mm][Ee]*|*[Cc][Hh][Aa][Nn][Gg][Ee][Mm][Ee]*)
            return 0 ;;
    esac
    if [[ "$val" =~ $re_angle ]]; then
        return 0
    fi
    # 3. Bare variable reference ({{ ... }}, ${NAME}, $NAME)
    if [[ "$val" =~ $re_mustache ]] || [[ "$val" =~ $re_open ]] || [[ "$val" =~ $re_braces ]] || [[ "$val" =~ $re_dollar ]]; then
        return 0
    fi
    return 1
}

# Search one LINE for a real credential match: ff_credential_line_match LINE PATTERN EXCLUDE [CASE_FLAG]
# Operates in bytes (LC_ALL=C). Tests exclusion and placeholders per match, advancing 1 byte past each
# left-out match's start so a dropped match never hides a second one. What then ends where an excluded match ended is
# the rest of that match (EST_KEY=... of TEST_KEY=...), not a second one.
# Returns 0 on kept match, 1 on no kept match, 2 on grep error for PATTERN, 3 on grep error for EXCLUDE.
ff_credential_line_match() {
    local LC_ALL=C
    local rest="$1" pat="$2" excl="${3:-}" flag=""
    if [ "$#" -ge 4 ]; then
        flag="$4"
    elif ! ff_pattern_has_upper "$pat"; then
        flag="-i"
    fi
    local hits first_hit off m rc w g behind excluded_behind=-1
    while [ -n "$rest" ]; do
        rc=0
        hits=$(
            printf '%s\n' "$rest" 2>/dev/null | LC_ALL=C grep -a -b -o $flag -E -e "$pat" 2>/dev/null
            local pw=${PIPESTATUS[0]} pg=${PIPESTATUS[1]}
            if [ "$pg" -gt 1 ] || [ "$pw" -ne 0 ]; then exit 2; fi
            exit "$pg"
        ) || rc=$?
        [ "$rc" -le 1 ] || return 2
        [ "$rc" -eq 0 ] || return 1
        first_hit=${hits%%$'\n'*}
        off=${first_hit%%:*}
        m=${first_hit#*:}
        behind=$((${#rest} - off - ${#m}))
        if [ "$behind" -eq "$excluded_behind" ]; then
            rest=${rest:$((off + 1))}
            continue
        fi
        if [ -n "$excl" ]; then
            printf '%s\n' "$m" 2>/dev/null | LC_ALL=C grep -a -q -i -E -e "$excl" 2>/dev/null
            w=${PIPESTATUS[0]} g=${PIPESTATUS[1]}
            if [ "$g" -gt 1 ] || { [ "$w" -ne 0 ] && [ "$g" -ne 0 ]; }; then return 3; fi
            if [ "$g" -eq 0 ]; then
                excluded_behind=$behind
                rest=${rest:$((off + 1))}
                continue
            fi
        fi
        if ff_credential_is_placeholder "$m"; then
            rest=${rest:$((off + 1))}
            continue
        fi
        return 0
    done
    return 1
}

# Read doc mappings as tab-separated: sourcePattern\tdocTarget
# Usage: while IFS=$'\t' read -r source doc; do ... done < <(ff_doc_mappings)
ff_doc_mappings() {
    if [ -f "$FF_CONFIG" ] && command -v jq &>/dev/null; then
        jq -r '.docMappings | to_entries[]? | [.key, .value] | join("\t")' "$FF_CONFIG" 2>/dev/null | tr -d '\r'
    fi
}

# Check if a file path matches any tracked directory
# Usage: if ff_is_tracked_file "src/main.js"; then ...
ff_is_tracked_file() {
    local filepath="$1"
    # Normalize: strip leading ./ for consistent prefix matching
    filepath="${filepath#./}"
    local tracked_dirs
    tracked_dirs=$(ff_config_array ".trackedDirectories")
    if [ -z "$tracked_dirs" ]; then
        # No tracked directories configured, track everything
        return 0
    fi
    while IFS= read -r dir; do
        # Normalize: strip leading ./ and treat empty/. as root (match all)
        dir="${dir#./}"
        if [ -z "$dir" ] || [ "$dir" = "." ]; then
            return 0
        fi
        if [[ "$filepath" == "$dir"* ]]; then
            return 0
        fi
    done <<< "$tracked_dirs"
    return 1
}

# Match test files, by the path from the project's root, using the same suffixes and directories as the credential check
ff_is_test_file() {
    local path="/$1"
    [[ "$path" =~ \.test\.(js|ts|py|go|rs)$ ]] || \
    [[ "$path" =~ \.spec\.(js|ts)$ ]] || \
    [[ "$path" =~ _test\.go$ ]] || \
    [[ "$path" =~ /test_[^/]+\.py$ ]] || \
    [[ "$path" =~ /[^/]+_test\.py$ ]] || \
    [[ "$path" =~ /__tests__/ ]] || \
    [[ "$path" =~ /tests?/ ]]
}

# ff_config_on KEY: for a switch that is on unless the project sets it to false. ff_config takes false for "not set".
ff_config_on() {
    local value
    value=$(jq -r "$1 | if . == null then true else . end" "$FF_CONFIG" 2>/dev/null)
    value=${value%$'\r'}
    case "$value" in ""|null|true) return 0 ;; esac
    return 1
}

# Check if a file should have ABOUTME headers based on config
# Usage: if ff_requires_header "src/main.js"; then ...
ff_requires_header() {
    local filepath="$1"
    ff_config_on ".fileHeaders.enabled" || return 1

    if ff_config_on ".fileHeaders.sourceOnly"; then
        if ! ff_is_tracked_file "$filepath"; then
            return 1
        fi
    fi

    # Check file extension
    local ext="${filepath##*.}"
    local extensions
    extensions=$(ff_config_array ".fileHeaders.fileExtensions")
    if [ -z "$extensions" ]; then
        return 1
    fi
    while IFS= read -r expected_ext; do
        # Strip leading dot for comparison
        expected_ext="${expected_ext#.}"
        if [ "$ext" = "$expected_ext" ]; then
            return 0
        fi
    done <<< "$extensions"
    return 1
}
