#!/bin/bash
# ABOUTME: Pre-bash validation hook for credential, git and deployment safety.
# ABOUTME: Blocks credentials in the command text and dangerous git operations; validates test status before deploy.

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
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
load_helper "$SCRIPT_DIR/_read-stdin.sh" read_hook_stdin
if ! read_hook_stdin HOOK_INPUT; then
    echo "BLOCKED: failed to read hook input from stdin, so the safety checks could not run!" >&2
    exit 2
fi
# Claude Code sends a payload with every call. None, or one that came too late, means nothing was checked.
if [ ! -t 0 ] && [[ "$HOOK_INPUT" != *[![:space:]]* ]]; then
    echo "BLOCKED: no hook input arrived on stdin, so the safety checks could not run! Try the call again." >&2
    exit 2
fi

COMMAND=""
if [ -n "$HOOK_INPUT" ] && ! command -v jq &> /dev/null; then
    echo "BLOCKED: jq not installed — safety hooks cannot run. Install: brew install jq" >&2
    exit 2
fi
if [ -n "$HOOK_INPUT" ] && command -v jq &> /dev/null; then
    # A payload jq cannot read blocks: the checks below would otherwise see no command and pass it.
    # Exactly one object: nothing (only a byte order mark) or a second value, cut off or whole, is no payload.
    if ! COMMAND="$(printf '%s' "$HOOK_INPUT" | jq -rs 'if length == 1 and (.[0] | type) == "object" then .[0].tool_input.command // empty else error("no payload") end' 2>/dev/null)"; then
        echo "BLOCKED: the hook's payload could not be read, so the safety checks could not run!" >&2
        exit 2
    fi
fi

# Exit if no command
if [ -z "$COMMAND" ]; then
    exit 0
fi

# Source config reader
load_helper "$SCRIPT_DIR/_project-root.sh" git_at ff_project_root ff_can_write_state ff_enforcement ff_own ff_is_own ff_same_repository ff_read_enforcement ff_notice ff_problem ff_finish ff_available ff_reviewer_hint ff_may
load_helper "$SCRIPT_DIR/_config-reader.sh" ff_credential_patterns ff_credential_forms ff_credential_form_hint ff_config ff_config_array ff_requires_header ff_is_tracked_file ff_warns

# ============================================
# CREDENTIALS IN THE COMMAND TEXT (BLOCKING)
# ============================================
# A secret that a shell command writes (a heredoc, echo, printf, a PowerShell or python one-liner)
# never reaches pre-write-validate.sh, so the command text itself is scanned with ff.config.json's
# credentialPatterns, case-insensitively: shell text names secrets in environment style
# (DB_PASSWORD="..."). Every command is scanned, whatever it would write.
#
# The text is scanned as written, then read with continuations (backslash-newline) joined and one
# level of quote escaping undone, then with a second level undone (a quote idiom inside bash -c
# "...", doubled doubled quotes). The undo, in order: bash's '\'' and '"'"'; the backslashes before a
# quote, however many; PowerShell's `" and `'; doubled quotes ("" and ''). One sed call with fixed
# replacement text builds both views.
CRED_UNDO=(-e "s/'\\\\''/'/g" -e "s/'\"'\"'/'/g" -e 's/\\\\*"/"/g' -e "s/\\\\\\\\*'/'/g"
    -e 's/`"/"/g' -e "s/\`'/'/g" -e 's/""/"/g' -e "s/''/'/g")
CRED_LOWER=abcdefghijklmnopqrstuvwxyz
CRED_UPPER=ABCDEFGHIJKLMNOPQRSTUVWXYZ
# The most the re-scan reads from each place inside a dropped match where another match can start.
# Every real match of a shipped pattern fits: the longest token, an OpenAI project key, is about 170
# characters, and a quoted password, key or secret fits with a value of up to about 480.
CRED_STRETCH=512

# cred_literal TEXT: sets CRED_LIT to TEXT's leading literal, the text before its first ERE operator,
# escape, quote or backtick (the characters cred_plain and cred_unquoted name), less its last character
# when a quantifier follows (that character may be absent from a match). It reads one character at a
# time, so no bracket expression decides where the literal ends.
cred_literal() {
    local j
    for ((j = 0; j < ${#1}; j++)); do
        cred_plain "${1:j:1}" && cred_unquoted "${1:j:1}" || break
    done
    CRED_LIT=${1:0:j}
    case "${1:j:1}" in '?' | '*' | '+' | '{') CRED_LIT=${CRED_LIT%?} ;; esac
}

# cred_plain TEXT: 0 when TEXT holds no ERE operator and no escape, so grep reads it as itself. Each
# character is matched as a quoted literal, never through a bracket expression, which shells read
# differently (bash before 5.3 read one that opens an unclosed "[." as literal text).
cred_plain() {
    case "$1" in
        *'['* | *']'* | *'.'* | *'('* | *')'* | *'*'* | *'+'* | *'?'* | *'{'* | *'}'* | *'|'* | *'^'* | *'$'* | *'\'*) return 1 ;;
    esac
}

# cred_unquoted TEXT: 0 when TEXT holds no quote and no backtick. The views undo quote escaping, so a
# trigger that held one could stand in a view and not in the command as written, where the fast path
# looks.
cred_unquoted() {
    case "$1" in
        *'"'* | *"'"* | *'`'*) return 1 ;;
    esac
}

# cred_selftest: 0 when cred_triggers reads fixed patterns as written. Any other answer means this shell
# reads the derivation differently, so no pattern's triggers are trusted and every command takes the
# whole scan. Its answers are fixed strings, so it shares no predicate with the code it checks.
cred_selftest() {
    cred_triggers 'AKIA[0-9A-Z]{16}' && [ "$CRED_TRIGGERS" = $'AKIA\n' ] || return 1
    cred_triggers '(abc[_-]?de|fghi)x' && [ "$CRED_TRIGGERS" = $'abc\nfghi\n' ] || return 1
    cred_triggers 'abcd?e' && [ "$CRED_TRIGGERS" = $'abc\n' ] || return 1
    cred_triggers 'abcd*e' && [ "$CRED_TRIGGERS" = $'abc\n' ] || return 1
    cred_triggers 'abcd{0,2}e' && [ "$CRED_TRIGGERS" = $'abc\n' ] || return 1
    ! cred_triggers '"key"x'
}

# cred_glob TEXT: sets CRED_GLOB to a pattern that matches TEXT whatever the case of its ASCII
# letters, every other character escaped.
cred_glob() {
    local j ch low up
    CRED_GLOB=""
    for ((j = 0; j < ${#1}; j++)); do
        ch=${1:j:1}
        low=${CRED_LOWER%%"$ch"*}
        up=${CRED_UPPER%%"$ch"*}
        if [ "${#low}" -lt 26 ]; then
            CRED_GLOB="$CRED_GLOB[$ch${CRED_UPPER:${#low}:1}]"
        elif [ "${#up}" -lt 26 ]; then
            CRED_GLOB="$CRED_GLOB[${CRED_LOWER:${#up}:1}$ch]"
        else
            CRED_GLOB="$CRED_GLOB\\$ch"
        fi
    done
}

# cred_triggers PATTERN: sets CRED_TRIGGERS to strings, one per line, of which every match of PATTERN
# holds one (case aside), and every match starts with one: after a leading (^|[^A-Za-z0-9]) boundary
# (then CRED_BOUNDED is 1, and a match starts one character before its trigger or at the line's
# start), the pattern's leading literal, or that of each alternative of its leading group. Returns 1
# when the pattern cannot be read that way, a trigger is shorter than 3 characters, or a trigger is not
# a plain, unquoted literal (cred_plain, cred_unquoted): then every command needs the whole scan. Such a
# trigger means the literal was not found, and the fast path must never skip a pattern on a trigger
# the command as written may lack.
cred_triggers() {
    local p="$1" group alts alt o c
    CRED_TRIGGERS=""
    CRED_BOUNDED=0
    case "$p" in '(^|[^A-Za-z0-9])'*) CRED_BOUNDED=1 ;; esac
    p=${p#"(^|[^A-Za-z0-9])"}
    o=${p//[!(]/} c=${p//[!)]/}
    [ "${#o}" -eq "${#c}" ] || return 1
    o=${p//[!\[]/} c=${p//[!\]]/}
    [ "${#o}" -eq "${#c}" ] || return 1
    case "$p" in
        '('*)
            group=${p#"("}
            group=${group%%")"*}
            p=${p:$((${#group} + 2))}
            case "$group" in *'('* | *\\*) return 1 ;; esac
            o=${group//[!\[]/} c=${group//[!\]]/}
            [ "${#o}" -eq "${#c}" ] || return 1
            case "$p" in '?'* | '*'* | '+'* | '{'* | *'|'*) return 1 ;; esac
            alts="$group|"
            while [ -n "$alts" ]; do
                alt=${alts%%|*}
                alts=${alts#*|}
                cred_literal "$alt"
                [ "${#CRED_LIT}" -ge 3 ] || return 1
                cred_plain "$CRED_LIT" && cred_unquoted "$CRED_LIT" || return 1
                CRED_TRIGGERS="$CRED_TRIGGERS$CRED_LIT"$'\n'
            done
            ;;
        *)
            case "$p" in *'|'*) return 1 ;; esac
            cred_literal "$p"
            [ "${#CRED_LIT}" -ge 3 ] || return 1
            cred_plain "$CRED_LIT" && cred_unquoted "$CRED_LIT" || return 1
            CRED_TRIGGERS="$CRED_LIT"$'\n'
            ;;
    esac
}

# cred_pipe TEXT CMD [ARGS...]: feeds TEXT to CMD over a pipe, returning 0 only when both ends
# succeed, or 7 when either fails.
cred_pipe() {
    local text="$1" w c
    shift
    printf '%s\n' "$text" 2>/dev/null | "$@" 2>/dev/null
    w=${PIPESTATUS[0]} c=${PIPESTATUS[1]}
    [ "$w" -eq 0 ] && [ "$c" -eq 0 ] || return 7
}

# cred_grep TEXT OPTIONS...: feeds TEXT to grep OPTIONS... over a pipe and judges both ends from
# PIPESTATUS. Status 0: matched; 1: no match; 5: grep rejected a pattern (grep status > 1);
# 7: the writer failed, unless grep was asked with -q and matched (it stops reading then).
cred_grep() {
    local text="$1" quiet=false opt w g
    shift
    for opt in "$@"; do
        case "$opt" in
            -e | --) break ;;
            --silent | -*q*) quiet=true ;;
        esac
    done
    printf '%s\n' "$text" 2>/dev/null | grep "$@" 2>/dev/null
    w=${PIPESTATUS[0]} g=${PIPESTATUS[1]}
    [ "$g" -le 1 ] || return 5
    if [ "$w" -ne 0 ] && ! { $quiet && [ "$g" -eq 0 ]; }; then
        return 7
    fi
    return "$g"
}

# cred_err RC MSG: returns 0 for match/no-match (0/1), prints MSG and returns 5 for a rejected
# pattern, and reports a read failure with status 7 otherwise.
cred_err() {
    [ "$1" -le 1 ] && return 0
    if [ "$1" -eq 5 ]; then echo "$2"; return 5; fi
    echo "grep could not read the command"; return 7
}

# cred_present TRIGGERS: 0 when CRED_JOINED holds one of TRIGGERS, case aside.
cred_present() {
    local IFS=$'\n' t found=1 restore=true
    local -a list
    list=($1)
    shopt -q nocasematch && restore=false
    shopt -s nocasematch
    for t in "${list[@]}"; do
        if [ -n "$t" ] && [[ $CRED_JOINED == *"$t"* ]]; then
            found=0
            break
        fi
    done
    if $restore; then shopt -u nocasematch; fi
    return "$found"
}

# cred_shape MATCH: sets CRED_SHAPE to MATCH with its value replaced by the value's length. A match
# that ends in a quote has a value, the text between its first quote and that last one, whatever it
# starts with: the value rule has no exemption. Any other match is a token, shown by its first 3
# characters after a boundary character.
cred_shape() {
    local m="$1" dq='"' sq="'" pre q value
    pre=${m%%[$dq$sq]*}
    case "$m" in
        *[$dq$sq]) ;;
        *) pre=$m ;;
    esac
    if [ "${#pre}" -ge $((${#m} - 1)) ]; then
        case "$m" in [!A-Za-z0-9]*) m=${m:1} ;; esac
        if [ "${#m}" -gt 3 ]; then CRED_SHAPE="${m:0:3}<$((${#m} - 3)) chars>"; else CRED_SHAPE="<${#m} chars>"; fi
        return 0
    fi
    q=${m:${#pre}:1}
    value=${m:$((${#pre} + 1))}
    value=${value%?}
    CRED_SHAPE="$pre$q<${#value} chars>${m:$((${#m} - 1))}"
    return 0
}

# cred_kept I MATCHES: judges the matches of pattern I (one per line) with one grep for the pattern's
# exclusion, which is tested on each match, not on its line. A match its exclusion drops is passed
# over; the first one left is printed (name and shape) and the status is 3. Status 5: grep rejected
# the exclusion; 7: the text could not be read.
cred_kept() {
    local IFS=$'\n' i="$1" hits h m k=0 rc=0
    local -a excl=() items
    if [ -n "${px[i]}" ]; then
        hits="$(cred_grep "$2" -niE -e "${px[i]}")" || rc=$?
        cred_err "$rc" "grep -E rejected the exclusion of '${pn[i]}'" || return $?
        items=($hits)
        for h in "${items[@]}"; do
            case "${h%%:*}" in '' | *[!0-9]*) ;; *) excl[${h%%:*}]=1 ;; esac
        done
    fi
    items=($2)
    for m in "${items[@]}"; do
        k=$((k + 1))
        if [ -n "$m" ] && [ -z "${excl[k]:-}" ]; then
            cred_shape "$m"
            printf '%s\n%s\n' "${pn[i]}" "$CRED_SHAPE"
            return 3
        fi
    done
    return 0
}

# cred_join ITEM...: sets CRED_LIST to the items, one per line, in one step (a string grown item by
# item copies all it holds each time).
cred_join() {
    local IFS=$'\n'
    CRED_LIST="$*"
}

# cred_matches I: decides pattern I on the scan text with at most five processes, however long the
# text: status 3 when a match is kept (cred_kept prints it), 5 when grep rejects the pattern or its
# exclusion, 7 when the text could not be read. One grep -o lists the matches on the lines the pattern
# matches, each the longest at the leftmost place after the one before, and cred_kept judges them.
# Another match can start inside one of them, where grep -o did not look; when every one was dropped,
# each is found on its line (the first occurrence of its text after the one before) and the places
# inside it where a match can start are collected: each occurrence of one of the pattern's triggers
# after its first character (for a pattern with a leading boundary, one character earlier, at a
# boundary character). One more grep -o reads CRED_STRETCH characters from each place, keeping the
# first match of each, and cred_kept judges those. One re-scan is enough: a match that starts inside
# one it drops starts inside the same dropped match, at a place of its own, or after it, where the
# first grep -o looked. The work grows with the line and with the places inside dropped matches, never
# with the triggers elsewhere on the line.
cred_matches() {
    local IFS=$'\n' i="$1" lines hits h k last="" rest pre m seg rest2 pre2 pos c g rc=0
    local -a cl=() ha=() ga=() found=() st=() sp=()
    lines="$(cred_grep "$text" -iE -e "${pp[i]}")" || rc=$?
    cred_err "$rc" "grep -E rejected the pattern '${pn[i]}'" || return $?
    [ -n "$lines" ] || return 0
    rc=0
    hits="$(cred_grep "$lines" -noiE -e "${pp[i]}")" || rc=$?
    cred_err "$rc" "grep -E rejected the pattern '${pn[i]}'" || return $?
    [ -n "$hits" ] || return 0
    ha=($hits)
    for h in "${ha[@]}"; do
        found+=("${h#*:}")
    done
    cred_join "${found[@]}"
    cred_kept "$i" "$CRED_LIST" || return $?
    # Every match was dropped: collect the places inside each where another match can start.
    cl=($lines)
    ga=(${pg[i]})
    for h in "${ha[@]}"; do
        k=${h%%:*}
        m=${h#*:}
        if [ "$k" != "$last" ]; then
            last=$k
            rest=${cl[k - 1]}
        fi
        # Always found: a pattern read here has no anchor, so its match is the text's first occurrence.
        pre=${rest%%"$m"*}
        [ "${#pre}" -lt "${#rest}" ] || continue
        seg=${rest:${#pre}:$((${#m} + CRED_STRETCH))}
        rest=${rest:$((${#pre} + ${#m}))}
        sp=()
        for g in "${ga[@]}"; do
            [ -n "$g" ] || continue
            rest2=${seg:1}
            pos=1
            while :; do
                pre2=${rest2%%$g*}
                [ "${#pre2}" -lt "${#rest2}" ] || break
                pos=$((pos + ${#pre2}))
                c=$((pos - ${pb[i]}))
                [ "$c" -lt "${#m}" ] || break
                case "${pb[i]}${seg:c:1}" in
                    1[A-Za-z0-9]) ;;
                    *)
                        if [ "$c" -gt 0 ] && [ -z "${sp[c]:-}" ]; then
                            sp[c]=1
                            st+=("${seg:c:CRED_STRETCH}")
                        fi
                        ;;
                esac
                rest2=${rest2:$((${#pre2} + 1))}
                pos=$((pos + 1))
            done
        done
    done
    [ "${#st[@]}" -gt 0 ] || return 0
    cred_join "${st[@]}"
    rc=0
    hits="$(cred_grep "$CRED_LIST" -noiE -e "${pp[i]}")" || rc=$?
    cred_err "$rc" "grep -E rejected the pattern '${pn[i]}'" || return $?
    [ -n "$hits" ] || return 0
    ha=($hits)
    found=()
    last=""
    for h in "${ha[@]}"; do
        [ "${h%%:*}" != "$last" ] || continue
        last=${h%%:*}
        found+=("${h#*:}")
    done
    cred_join "${found[@]}"
    cred_kept "$i" "$CRED_LIST"
}

# cred_scan TEXT: run in a subshell. On a credential it prints the pattern's name and the match's
# redacted shape (two lines) and returns 3 (project row) or 8 (built-in key form); it returns 0 when
# there is none; 4, with jq's message, when ff.config.json does not parse; 5 when grep rejects a
# pattern or exclusion (only a command that holds a trigger gets that far); 6 when ff.config.json
# parses with the wrong shape; 7 when the scan could not read the command (tr, sed or grep pipe
# failure); any other status means the scan could not run (the reason on stdout when known).
cred_scan() {
    local IFS=$'\n' raw text views has_views=false pats forms row pattern name exclude lines line seen hits m pre rest rc i n=0 any=false fast=true globs t selftest
    local -a eargs=() pp=() pn=() px=() pg=() pb=() live=() rows=() trigs=() la=() f_eargs=() fp=() fn=()
    set -f
    if ! pats="$(ff_credential_patterns)"; then
        if ! rc="$(jq empty "$FF_CONFIG" 2>&1)"; then
            rc=${rc//$'\r'/}
            printf '%s\n' "$rc"
            return 4
        fi
        return 6
    fi
    # Windows jq builds end every line with CR, which would keep a continuation from joining.
    raw="$1"
    if [[ $raw == *$'\r'* ]]; then
        raw="$(cred_pipe "${raw}x" tr -d '\r')" || { echo "tr could not read the command"; return 7; }
        raw=${raw%x}
    fi
    # Continuations joined once: a trigger or key-form beginning split across lines is still found.
    CRED_JOINED="$raw"
    if [[ $raw == *\\$'\n'* ]]; then
        CRED_JOINED="$(cred_pipe "${raw}x" sed -e ':a' -e '$!N' -e '$!ba' -e 's/\\\n//g')" ||
            { echo "sed could not read the command"; return 7; }
        CRED_JOINED=${CRED_JOINED%x}
    fi
    text="$raw"
    if [ -n "$pats" ]; then
        # A shell that reads the derivation differently from the code's intent gets no fast path at all.
        selftest=true
        cred_selftest || selftest=false
        rows=($pats)
        for row in "${rows[@]}"; do
            pattern=${row%%$'\t'*}
            [ -n "$pattern" ] || continue
            rest=${row#*$'\t'}
            name=${rest%%$'\t'*}
            exclude=${rest#*$'\t'}
            eargs+=(-e "$pattern")
            pp+=("$pattern")
            pn+=("$name")
            px+=("$exclude")
            if $selftest && cred_triggers "$pattern"; then
                globs=""
                trigs=($CRED_TRIGGERS)
                for t in "${trigs[@]}"; do
                    [ -n "$t" ] || continue
                    cred_glob "$t"
                    globs="$globs$CRED_GLOB"$'\n'
                done
                # cred_matches finds a match on its line by its text. An anchor ($, \b, \B, \<, \>, and GNU
                # grep's \` and \') lets the same text stand earlier on the line without matching there, so
                # a pattern that holds one is read line by line; its triggers still serve the fast path.
                case "$pattern" in *'$'* | *'\b'* | *'\B'* | *'\<'* | *'\>'* | *'\`'* | *"\\'"*) globs="" ;; esac
                pg+=("$globs")
                pb+=("$CRED_BOUNDED")
                if cred_present "$CRED_TRIGGERS"; then
                    live+=(1)
                    any=true
                else
                    live+=(0)
                fi
            else
                pg+=("")
                pb+=(0)
                live+=(1)
                fast=false
                any=true
            fi
            n=$((n + 1))
        done
        # The fast path: a command that holds no pattern's trigger skips the project's grep.
        if [ "$n" -gt 0 ] && { ! $fast || $any; }; then
            views="$(cred_pipe "$CRED_JOINED" sed -e ':a' -e '$!N' -e '$!ba' "${CRED_UNDO[@]}" -e p "${CRED_UNDO[@]}")" ||
                { echo "sed could not read the command"; return 7; }
            has_views=true
            text="$raw"$'\n'"$views"
            # One grep decides the common case: nothing that looks like a credential.
            rc=0
            cred_grep "$text" -qiE "${eargs[@]}" || rc=$?
            cred_err "$rc" "grep -E rejected a pattern in ff.config.json's credentialPatterns" || return $?
            if [ "$rc" -eq 0 ]; then
                # A candidate. A match that itself matches its pattern's exclusion is dropped; any match left
                # blocks. A pattern with triggers is read with at most five processes (cred_matches). One without
                # usable triggers is read line by line, again from one character past the start of each dropped
                # match, so there too a dropped match never hides one after it; that costs two processes per match.
                for ((i = 0; i < n; i++)); do
                    [ "${live[i]}" = 1 ] || continue
                    if [ -n "${pg[i]}" ]; then
                        cred_matches "$i" || return $?
                        continue
                    fi
                    rc=0
                    lines="$(cred_grep "$text" -iE -e "${pp[i]}")" || rc=$?
                    cred_err "$rc" "grep -E rejected the pattern '${pn[i]}'" || return $?
                    la=($lines)
                    seen=$'\n'
                    for line in "${la[@]}"; do
                        [ -n "$line" ] || continue
                        case "$seen" in *$'\n'"$line"$'\n'*) continue ;; esac
                        seen="$seen$line"$'\n'
                        rest=$line
                        while :; do
                            rc=0
                            hits="$(cred_grep "$rest" -oiE -e "${pp[i]}")" || rc=$?
                            cred_err "$rc" "grep -E rejected the pattern '${pn[i]}'" || return $?
                            [ -n "$hits" ] || break
                            m=${hits%%$'\n'*}
                            cred_kept "$i" "$m" || return $?
                            pre=${rest%%"$m"*}
                            rest=${rest:$((${#pre} + 1))}
                        done
                    done
                done
            fi
        fi
    fi
    # Built-in key forms: pure-shell prefix check first so commands without one start no process more.
    ff_credential_form_hint "$CRED_JOINED" || { $has_views && ff_credential_form_hint "$views"; } || return 0
    forms="$(ff_credential_forms "$pats")"
    [ -n "$forms" ] || return 0
    while [ -n "$forms" ]; do
        case "$forms" in
            *$'\n'*) row=${forms%%$'\n'*}; forms=${forms#*$'\n'} ;;
            *) row=$forms; forms="" ;;
        esac
        case "$row" in *$'\t'*) ;; *) continue ;; esac
        pattern=${row%%$'\t'*}
        name=${row#*$'\t'}
        [ -n "$pattern" ] || continue
        f_eargs+=(-e "$pattern")
        fp+=("$pattern")
        fn+=("$name")
    done
    [ "${#fp[@]}" -gt 0 ] || return 0
    if ! $has_views; then
        views="$(cred_pipe "$CRED_JOINED" sed -e ':a' -e '$!N' -e '$!ba' "${CRED_UNDO[@]}" -e p "${CRED_UNDO[@]}")" ||
            { echo "sed could not read the command"; return 7; }
        has_views=true
        text="$raw"$'\n'"$views"
    fi
    rc=0
    LC_ALL=C cred_grep "$text" -aqE "${f_eargs[@]}" || rc=$?
    [ "$rc" -eq 1 ] && return 0
    cred_err "$rc" "grep -E rejected a built-in key form" || return $?
    for ((i = 0; i < ${#fp[@]}; i++)); do
        rc=0
        hits="$(LC_ALL=C cred_grep "$text" -aoE -e "${fp[i]}")" || rc=$?
        [ "$rc" -eq 1 ] && continue
        cred_err "$rc" "grep -E rejected the built-in key form '${fn[i]}'" || return $?
        if [ -n "$hits" ]; then
            m=${hits%%$'\n'*}
            cred_shape "$m"
            printf '%s\n%s\n' "${fn[i]}" "$CRED_SHAPE"
            return 8
        fi
    done
    return 0
}

# The scan runs in a subshell, and one that cannot run blocks: a broken check never lets a command through.
CRED_FOUND="$(set -o pipefail; cred_scan "$COMMAND")"
CRED_RC=$?
if { [ "$CRED_RC" -eq 3 ] || [ "$CRED_RC" -eq 8 ]; } && [ -n "$CRED_FOUND" ]; then
    CRED_NAME=${CRED_FOUND%%$'\n'*}
    CRED_SHAPE=${CRED_FOUND#*$'\n'}
    echo "BLOCKED: Hardcoded ${CRED_NAME#Hardcoded } in the command text!" >&2
    echo "" >&2
    echo "  $CRED_SHAPE" >&2
    echo "" >&2
    echo "Write files with the file tool (apply_patch, write_file, Write or Edit), where tests, docs" >&2
    echo "and env files are allowed; pass text from a file (git commit -F <file>.md, a hook payload" >&2
    echo "piped from a file under a test folder); or use an environment variable." >&2
    if [ "$CRED_RC" -eq 8 ]; then
        echo "A row named '$CRED_NAME' in credentialPatterns of ff.config.json takes this form's place." >&2
    fi
    echo "" >&2
    exit 2
elif [ "$CRED_RC" -eq 4 ]; then
    CRED_FOUND=${CRED_FOUND%%$'\n'*}
    echo "BLOCKED: ff.config.json could not be parsed, so the credential check on the command text could not run!" >&2
    echo "" >&2
    echo "  $CRED_FOUND" >&2
    echo "" >&2
    echo "Every Bash, PowerShell and Monitor command is blocked until it parses. The file tool (Write or" >&2
    echo "Edit) can still fix ff.config.json (other writes are blocked too until it parses). Find the error" >&2
    echo "with jq empty ff.config.json. In meta mode, which blocks writes to ff.config.json too, fix it" >&2
    echo "outside the session (an editor, or a ! command)." >&2
    echo "" >&2
    exit 2
elif [ "$CRED_RC" -eq 5 ]; then
    echo "BLOCKED: The credential check on the command text could not run!" >&2
    echo "" >&2
    echo "  $CRED_FOUND" >&2
    echo "" >&2
    echo "The commands that could hold a credential (those that hold one of the patterns' trigger" >&2
    echo "strings) are blocked until it can. Fix the pattern in ff.config.json's credentialPatterns:" >&2
    echo "each pattern and exclusion must be an ERE that grep -E accepts." >&2
    echo "" >&2
    exit 2
elif [ "$CRED_RC" -eq 6 ]; then
    echo "BLOCKED: ff.config.json has the wrong shape for credentialPatterns, so the credential check on the command text could not run!" >&2
    echo "" >&2
    echo "  ff.config.json must be one JSON object, with credentialPatterns absent, null, or a list of pattern objects." >&2
    echo "" >&2
    echo "Every Bash, PowerShell and Monitor command is blocked until it is fixed. The file tool (Write or" >&2
    echo "Edit) can still fix ff.config.json (other writes are blocked too until it is fixed). In meta mode," >&2
    echo "which blocks writes to ff.config.json too, fix it outside the session (an editor, or a ! command)." >&2
    echo "" >&2
    exit 2
elif [ "$CRED_RC" -eq 7 ]; then
    echo "BLOCKED: The credential check could not read the command!" >&2
    echo "" >&2
    echo "  ${CRED_FOUND:-the scan could not read the command}" >&2
    echo "" >&2
    echo "Try the command again, or split a large command into smaller steps. The scan reads over" >&2
    echo "pipes and does not need room for temporary files." >&2
    echo "" >&2
    exit 2
elif [ "$CRED_RC" -ne 0 ]; then
    echo "BLOCKED: The credential check on the command text could not run!" >&2
    echo "" >&2
    echo "  ${CRED_FOUND:-the scan exited $CRED_RC}" >&2
    echo "" >&2
    echo "Every command is blocked until it can. Fix credentialPatterns in ff.config.json (each pattern" >&2
    echo "must be an ERE that grep -E accepts) or restore .claude/hooks/_config-reader.sh." >&2
    echo "" >&2
    exit 2
fi

# ============================================
# GIT COMMIT VALIDATION (No --no-verify)
# ============================================

# An argument of the commit is a run of plain characters and quoted pieces, so a message that says "head -n 5" is one
# argument; an -n behind ; & or | belongs to another command, and -- ends the options. The rule asks no more than that:
# a text that names git commit -n as a command, in quotes too, is refused, because bash -c and ssh run such texts.
_git_opt_arg='([^[:space:];&|"'\'']|"[^"]*"|'\''[^'\'']*'\'')+'
_git_opts="((-[Cc][[:blank:]]+${_git_opt_arg}|-${_git_opt_arg})[[:blank:]]+)*"
_commit_quoted='"([^"\\]|\\.)*"|'\''[^'\'']*'\''|\\.'
_commit_w="([^[:space:]\"';&|\\\\]|${_commit_quoted}|[<>]&)"
_commit_nw="([^-[:space:]\"';&|\\\\]|${_commit_quoted}|[<>]&)"
_commit_arg="(${_commit_nw}${_commit_w}*|-|-${_commit_nw}${_commit_w}*|--${_commit_w}+)"
_commit_args="(^|[^[:alnum:]_-])git[[:blank:]]+${_git_opts}commit[[:blank:]]+(${_commit_arg}[[:blank:]]+)*"

if echo "$COMMAND" | grep -qE -e "${_commit_args}--no-verify([^[:alnum:]_-]|\$)"; then
    echo "BLOCKED: git commit --no-verify is not allowed!" >&2
    echo "" >&2
    echo "The --no-verify flag bypasses pre-commit hooks which enforce code quality." >&2
    echo "If pre-commit hooks are failing, fix the underlying issues instead." >&2
    echo "" >&2
    exit 2
fi

# Also catch the short form -n (standalone or clustered with value-free options before it)
if echo "$COMMAND" | grep -qE -e "${_commit_args}-[aeiopqsvz]*n"; then
    echo "BLOCKED: git commit -n (--no-verify) is not allowed!" >&2
    echo "" >&2
    echo "Pre-commit hooks must run to ensure code quality." >&2
    echo "" >&2
    exit 2
fi

ff_warning=
# Use the command's folder even when the session exported PROJECT_ROOT.
pipeline_folder() {
    local dir=$1
    [[ "$dir" = /* ]] || dir=$PWD/$dir
    [ -d "$dir" ] || dir=$PWD
    ff_project_root "$dir"
    ff_enforcement
}

# Quote for a separate POSIX shell, including apostrophes in a waiver reason.
terminal_line() {
    # From variables: bash 3.2 keeps the backslashes of a quote that is written into the expansion.
    local arg quote="'" escaped="'\\''"
    printf bash
    for arg in "$SCRIPT_DIR/ff-change.sh" --repo "$FF_REPO" "$@"; do
        printf " '%s'" "${arg//$quote/$escaped}"
    done
    printf '\n'
}

# Match an option as a word, never as part of a message.
has_option() {
    local option=$1 word
    shift
    for word in "$@"; do
        [ "$word" != -- ] || break
        [ "$word" != "$option" ] || return 0
    done
    return 1
}

# Compare both configured URLs and the fetch URLs after insteadOf expansion.
merge_remote() {
    {
        git_at "$FF_REPO" config --get-regexp '^remote\..*\.url$'
        git_at "$FF_REPO" remote -v
    } 2>/dev/null | LC_ALL=C awk -v pr="$1" '
        function address(s) {
            s=tolower(s)
            if (sub(/^(https|ssh):\/\//,"",s)) sub(/:[0-9]+\//,"/",s)
            else sub(/:/,"/",s)
            sub(/^[^\/]*@/,"",s)
            sub(/\/$/,"",s)
            sub(/\.git$/,"",s)
            return s
        }
        BEGIN { sub(/\/pull\/[0-9]+\/?$/,"",pr) }
        $3!="(push)" && address($2)==address(pr) {
            if (NF==2) { sub(/^remote\./,"",$1); sub(/\.url$/,"",$1) }
            print $1; exit
        }'
}

merge_problem() {
    ff_problem "$1
For problems elsewhere or an urgent merge, a person can merge in a terminal. For missing branch records (red run, QA, documents or approval), run git fetch on the change branch, complete them or have a person waive them there, then commit and push."
}

# Until both commits and the checker are available only the folder can decide.
merge_unavailable() {
    local tip
    case "$FF_ENFORCE" in
        # A folder that says off has decided. For one without a key a known remote tip can show that the policy is on.
        off)
            [ ! -f "$file" ] || ! jq -es '.[-1].pipeline | type=="object" and has("enforce")' "$file" >/dev/null 2>&1 || return
            [ "${#commits[@]}" -gt 0 ] || return
            while IFS= read -r tip; do
                case "$(git_at "$FF_REPO" show "$tip" 2>/dev/null | ff_read_enforcement)" in
                    warn|block) ff_notice "Merge check: not judged. $1"; return ;;
                esac
            done < <(git_at "$FF_REPO" grep --no-color -lF '"enforce"' "${commits[@]}" -- ff.config.json 2>/dev/null)
            return ;;
        invalid) merge_problem "BLOCKED: Invalid pipeline.enforce or ff.config.json in $FF_REPO. $1"$'\n'"Merge check: not judged." ;;
        *) merge_problem "BLOCKED: $1"$'\n'"Merge check: not judged." ;;
    esac
}

# One sentence for each merge it looks at: a pass must not look like a check that never ran.
judge_merge() {
    local dir=$1 pinned=$2 FF_REPO FF_ENFORCE FF_OWN FF_OWN_UNTOLD untold tips file config= errors reply fields number url base remote ref sha head answer reason
    # Each merge of a command warns for itself.
    local ff_warned=false
    local -a commits=()
    shift 2
    # One call for the worktree and all remote tips, at most one grep across them.
    tips=$(git_at "$dir" rev-parse --show-toplevel --remotes 2>/dev/null) || return
    FF_REPO=${tips%%$'\n'*}
    file=$FF_REPO/ff.config.json
    if [[ "$tips" == *$'\n'* ]]; then
        while read -r sha; do commits+=("$sha"); done <<<"${tips#*$'\n'}"
    fi
    if [ ! -f "$file" ] || [[ $(<"$file") != *'"enforce"'* ]]; then
        [ "${#commits[@]}" -gt 0 ] || return
        # 1 is "found nowhere"; any other failure is no answer, so the request is looked at.
        git_at "$FF_REPO" grep -qF '"enforce"' "${commits[@]}" -- ff.config.json 2>/dev/null || [ "$?" != 1 ] || return 0
    fi
    FF_ENFORCE=off
    if [ -f "$file" ]; then config=$(<"$file"); FF_ENFORCE=$(ff_read_enforcement <"$file") || FF_ENFORCE=invalid; fi
    ff_own "$config"
    untold=$FF_OWN_UNTOLD
    [ -z "$untold" ] || ff_notice "$untold"
    local -x GIT_TERMINAL_PROMPT=0 GIT_HTTP_LOW_SPEED_LIMIT=1 GIT_HTTP_LOW_SPEED_TIME=20
    # The variable wins over core.sshCommand and GIT_SSH, which may name the user's key.
    if [ -z "${GIT_SSH_COMMAND:-}${GIT_SSH:-}" ]; then
        local -x GIT_SSH_COMMAND="$(git_at "$FF_REPO" config core.sshCommand || echo ssh) -o BatchMode=yes"
    fi
    # What gh says beside its answer (a warning, GH_DEBUG) counts only when it fails.
    errors=$(mktemp 2>/dev/null) || { merge_unavailable 'Cannot make a temporary file.'; return; }
    [[ "$errors" = /* ]] || errors=$PWD/$errors
    if ! reply=$(unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR
        cd "$dir" && GH_PROMPT_DISABLED=1 gh pr view "$@" --json number,url,baseRefName 2>"$errors"); then
        reply=$(grep . "$errors" | tail -n 1)
        rm -f "$errors"
        merge_unavailable "gh pr view failed: $reply"; return
    fi
    rm -f "$errors"
    if ! fields=$(jq -er 'select((.number|numbers)>0 and (.url|strings|length)>0 and (.baseRefName|strings|length)>0) |
        [.number,.url,.baseRefName] | @tsv' <<<"$reply" 2>/dev/null); then
        merge_unavailable 'Invalid gh pr view response.'; return
    fi
    IFS=$'\t' read -r number url base <<<"$fields"
    remote=$(merge_remote "$url")
    # An origin behind an alias of ssh is known by the key of the folder's config, and only for its own repository.
    if [ -z "$remote" ] && ff_is_own "$FF_REPO" "$config" &&
       ff_same_repository "${url%/pull/*}" "$(jq -r .ownRepository.address <<<"$config")"; then remote=origin; fi
    if [ -z "$remote" ]; then
        reason="Skipping $url because no remote matched. Check SSH aliases."
        case "$FF_ENFORCE" in
            off) merge_unavailable "$reason" ;;
            *) ff_notice "Merge check: not judged. $reason" ;;
        esac
        return
    fi
    for ref in "refs/heads/$base" "refs/pull/$number/head"; do
        if ! reply=$(git_at "$FF_REPO" fetch --refmap= --no-tags --no-recurse-submodules -- "$remote" "$ref" 2>&1) ||
           ! sha=$(git_at "$FF_REPO" rev-parse --verify FETCH_HEAD 2>/dev/null); then
            merge_unavailable "git fetch $remote $ref failed: ${reply##*$'\n'}"; return
        fi
        if [[ "$ref" == refs/heads/* ]]; then base=$sha; else head=$sha; fi
    done
    if [ ! -f "$script" ] || [ ! -r "$script" ]; then
        merge_unavailable "Cannot read $script."; return
    fi
    # A base without the file is a project before its first install: no key.
    if git_at "$FF_REPO" cat-file -e "$base:ff.config.json" 2>/dev/null; then
        config=$(git_at "$FF_REPO" show "$base:ff.config.json" 2>/dev/null) &&
            FF_ENFORCE=$(ff_read_enforcement <<<"$config") || FF_ENFORCE=invalid
    else FF_ENFORCE=off; fi
    ff_own "$config"
    [ -z "$FF_OWN_UNTOLD" ] || [ -n "$untold" ] || ff_notice "$FF_OWN_UNTOLD"
    case "$FF_ENFORCE" in
        off) return ;;
        invalid) merge_problem "BLOCKED: Cannot read ff.config.json or invalid pipeline.enforce at base $base."$'\n'"Merge check: not judged." ;;
    esac
    if ! answer=$(unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR
        bash "$script" --repo "$FF_REPO" check --base "$base" --head "$head" 2>&1); then
        if [[ "$answer" == 'BLOCKED: no merge base'$'\n'* ]] &&
           [ "$(git_at "$FF_REPO" rev-parse --is-shallow-repository)" = true ]; then
            printf -v answer 'BLOCKED: no merge base\ngit fetch --unshallow %q' "$remote"
        fi
        merge_problem "$answer"$'\n'"Merge check: $head of $url does not pass."
    else
        ff_notice "Merge check: $head of $url passes${answer:+, $answer}."
        $pinned || ff_notice "Use --match-head-commit to name that commit."
    fi
}

# The splitter appends output targets after the words. Consume option values even
# when a title looks like a request number or a help flag.
ask_merge() {
    local j arg target= request= merged=false pinned=false
    local -a view=()
    [ "${words[1]}" = pr ] || return
    for ((j=2; j<${#words[@]}; j++)); do
        [ "${tags[j]}" != o ] || break
        arg=${words[j]}
        # -dt TITLE is -d -t TITLE: the letters without a value go.
        while [[ "$arg" = -[dmrs]?* ]]; do arg=-${arg:2}; done
        case "$arg" in
            -h|--help|--disable-auto) return ;;
            -R|--repo) j=$((j+1)); target=${words[j]} ;;
            -R*) target=${arg#-R}; target=${target#=} ;;
            --repo=*) target=${arg#*=} ;;
            --match-head-commit) pinned=true; j=$((j+1)) ;;
            --match-head-commit=*) pinned=true ;;
            -A|-b|-F|-t|--author-email|--body|--body-file|--subject) j=$((j+1)) ;;
            -*) ;;
            *) if ! $merged; then
                   [ "$arg" = merge ] || return
                   merged=true
               elif [ -z "$request" ]; then request=$arg; fi ;;
        esac
    done
    $merged || return
    [ -z "$request" ] || view+=("$request")
    [ -z "$target" ] || view+=(-R "$target")
    judge_merge "$cwd" "$pinned" "${view[@]}"
}

ask_bash() {
    local script=$SCRIPT_DIR/ff-change.sh
    local line cwd dir cmd sub i j arg path reader action repo
    local -a words tags args
    load_helper "$SCRIPT_DIR/_command-parts.sh" ff_command_parts
    # A merge checks script availability in the request's folder after matching the remote.
    if [[ "$COMMAND" != *gh*merge* && ( ! -r "$script" || ! -f "$script" ) ]]; then
        pipeline_folder "$PWD"
        if [ "$FF_ENFORCE" != off ]; then
            ff_available "$script"
        fi
    fi
    while IFS= read -r line; do
        arg=${line:1}
        case "$line" in
            d*) cwd=${arg:-$PWD}
                [[ "$cwd" = /* ]] || cwd=$PWD/$cwd
                [ -d "$cwd" ] || cwd=$PWD
                words=(); tags=(); continue ;;
            e) ;;
            *) words+=("${arg//$'\034'/$'\n'}"); tags+=("${line:0:1}"); continue ;;
        esac
        dir=$cwd cmd=${words[0]##*/} reader=false i=1
        case "$cmd" in
            gh) [[ "$COMMAND" != *gh*merge* ]] || ask_merge ;;
            git)
                while [ "$i" -lt "${#words[@]}" ]; do
                    case "${words[i]}" in
                        -C) i=$((i+1)); arg=${words[i]}
                            if [[ "$arg" = /* ]]; then dir=$arg; else dir=$dir/$arg; fi ;;
                        -C*) arg=${words[i]#-C}
                            if [[ "$arg" = /* ]]; then dir=$arg; else dir=$dir/$arg; fi ;;
                        -c|--git-dir|--work-tree|--namespace) i=$((i+1)) ;;
                        -*) ;;
                        *) break ;;
                    esac
                    i=$((i+1))
                done
                sub=${words[i]}
                case "$sub" in
                    commit)
                        reader=true
                        if ! has_option --dry-run "${words[@]:i}" && ! has_option --help "${words[@]:i}" && ! has_option -h "${words[@]:i}"; then
                            pipeline_folder "$dir"
                            if [ "$FF_ENFORCE" != off ] && ff_available "$script"; then
                                ff_may "$SCRIPT_DIR" may-commit
                            fi
                        fi ;;
                    add|status|diff|log|show|ls-files|ls-tree|check-ignore) reader=true ;;
                    reset) has_option --hard "${words[@]:i}" || reader=true ;;
                    restore)
                        if has_option --staged "${words[@]:i}" || has_option -S "${words[@]:i}"; then
                            has_option --worktree "${words[@]:i}" || has_option -W "${words[@]:i}" || reader=true
                        fi ;;
                esac ;;
            cd|ls|cat|head|tail|wc|stat|test|'['|'[['|jq|grep|rg|diff|echo|printf|for|if|while|until) reader=true ;;
            find) has_option -delete "${words[@]}" || has_option -exec "${words[@]}" || reader=true ;;
            bash|ff-change.sh)
                [ "$cmd" != bash ] || i=2
                if [ "${words[i-1]##*/}" = ff-change.sh ]; then
                    reader=true repo=$cwd args=()
                    for ((j=i; j<${#words[@]}; j++)); do
                        [ "${tags[j]}" != o ] || continue
                        arg=${words[j]}
                        if [ "$arg" = --repo ]; then
                            j=$((j+1)); repo=${words[j]}
                            [[ "$repo" = /* ]] || repo=$cwd/$repo
                        elif [ "${args[0]}" = waive ] && [ "$arg" = --by ]; then
                            j=$((j+1))
                        else args+=("$arg"); fi
                    done
                    action=${args[0]}
                    case "$action" in
                        verdict|plan-verdict|waive)
                            pipeline_folder "$repo"
                            if [ "$FF_ENFORCE" != off ]; then
                                if [ "$action" = waive ] || ! jq -e '.agent_type == "ff-reviewer"' <<< "$HOOK_INPUT" >/dev/null; then
                                    echo "BLOCKED: Use a person's terminal for $action:" >&2
                                    if [ "$action" = waive ]; then
                                        terminal_line waive "${args[1]}" --by person:NAME >&2
                                    else
                                        ff_reviewer_hint >&2
                                        terminal_line "${args[@]}" >&2
                                    fi
                                    exit 2
                                fi
                            fi ;;
                    esac
                fi ;;
        esac
        for ((j=0; j<${#words[@]}; j++)); do
            arg=${words[j]}
            [[ "$arg" =~ (^|[/=:])\.ff(/|$) ]] || continue
            # The shell opens no quoted pattern, so it names no file; git opens its own.
            [ "${tags[j]}" != q ] || [ "$cmd" = git ] || [[ "$arg" != *[*?[]* ]] || continue
            # In quotes and with a blank it is prose, unless the blank is in the folder before .ff. No record's name has one.
            if [ "${tags[j]}" = q ] && [[ "$arg" = *[[:space:]]* ]]; then
                [[ "${arg#*.ff}" != *[[:space:]]* ]] || continue
                [[ "$arg" = /* ]] || [ -d "$dir/${arg%%/.ff*}" ] || continue
            fi
            path=$dir
            if [ "${tags[j]}" = o ]; then path=$cwd
            elif [[ "$arg" != --output=* && ( $j = 0 || "${words[j-1]}" != --output ) ]] && $reader; then continue
            fi
            case "$arg" in
                /*) ;;
                *=*) arg=${arg#*=} ;;
                *:*) arg=${arg#*:} ;;
            esac
            [[ "$arg" != /* ]] || path=
            path=${path:+$path/}$arg
            while [ ! -d "$path" ] && [[ "$path" = */* ]]; do path=${path%/*}; done
            pipeline_folder "${path:-/}"
            if [ "$FF_ENFORCE" != off ]; then
                ff_problem "BLOCKED: Records are written by ff-change.sh only. To read them use cat, ls, jq, grep or git log, show and diff on the path itself; to leave them out of something, a quoted pattern like '.ff/*'; to move or remove one, a person's terminal."
            fi
        done
    done < <(ff_command_parts "$COMMAND")
}
case "$COMMAND" in *gh*merge*|*commit*|*.ff*|*ff-change.sh*) ask_bash ;; esac

# coverage_gap METRIC TARGET CURRENT ALLOWED: prints the shortfall only when it exceeds the allowed hundredths of a point.
# "?" when a value is empty, because jq could not read it, or awk fails: the gate refuses then.
# Kept identical to coverage_gap in commit-check.sh (deploy gate still calls this copy).
coverage_gap() {
    local number='^[0-9]+([.][0-9]+)?$'
    if [ -z "$2" ] || [ -z "$3" ]; then
        echo "Coverage $1 could not be read from the report or the baseline: make them again or remove them." >&2
        echo "?"
        return
    fi
    if ! [[ $2 =~ $number && $3 =~ $number ]]; then
        echo "Coverage $1 not compared ($2 vs $3)" >&2
        return
    fi
    LC_ALL=C awk -v target="$2" -v current="$3" -v allowed="$4" 'BEGIN {
        gap = int(target * 100 + 0.5) - int(current * 100 + 0.5)
        if (gap > allowed) printf "%.2f", gap / 100
    }' || echo "?"
}

# run_commit_check MODE: invokes commit-check.sh; 10 passes, 3 refuses (exit 2), anything else is damage.
# Any stdout from commit-check.sh is a notice for the answer to the client; it has written the same to stderr itself.
run_commit_check() {
    local cc_file="$SCRIPT_DIR/commit-check.sh" cc_rc=0 cc_repo="${SCRIPT_DIR%/.claude/hooks}" cc_out=""
    if [ ! -e "$cc_file" ] && [ ! -L "$cc_file" ] && [ -n "${PROJECT_ROOT:-}" ] &&
        [ ! "$SCRIPT_DIR" -ef "$PROJECT_ROOT/.claude/hooks" ] &&
        [ -e "$PROJECT_ROOT/.claude/hooks/commit-check.sh" ]; then
        cc_file="$PROJECT_ROOT/.claude/hooks/commit-check.sh"
        cc_repo="$PROJECT_ROOT"
    fi
    if [ -f "$cc_file" ] && [ -r "$cc_file" ]; then
        cc_out=$(bash "$cc_file" "$@") || cc_rc=$?
        case "$cc_rc" in
            10)
                if [ -n "$cc_out" ]; then
                    if [ -z "${ff_warning:-}" ]; then exec 8>&1 1>&2; fi
                    ff_warning="${ff_warning:+$ff_warning }${cc_out//$'\n'/ }"
                fi
                return 0 ;;
            3)
                exit 2 ;;
        esac
    fi
    echo "BLOCKED: The commit checks could not run because $cc_file is missing or damaged!" >&2
    if git_at "$cc_repo" cat-file -e HEAD:.claude/hooks/commit-check.sh 2>/dev/null; then
        echo "In your own terminal or with the ! prefix, from the project root:" >&2
        echo "  git status && git diff HEAD -- .claude/hooks/commit-check.sh" >&2
        echo "  git checkout HEAD -- .claude/hooks/commit-check.sh" >&2
    else
        echo "Copy .claude/hooks/commit-check.sh from a feature-factory checkout (and git add .claude/hooks/commit-check.sh if it was staged)." >&2
    fi
    exit 2
}

# ============================================
# COMMIT-TIME CHECKS & DOCUMENTATION REMINDER
# ============================================
# Links are checked in any repository; the project's other commit-time checks and documentation
# actions run only inside the project's repository when state may be written.
# A command beginning (after blanks) with NAME=VALUE assignments (bare, single-quoted, or double-quoted,
# without backslash, line break, $ or backquote) and the whole words `git commit` is also recognised,
# unless one of the assignments sets GIT_DIR, GIT_WORK_TREE, GIT_COMMON_DIR, GIT_INDEX_FILE, or
# GIT_OBJECT_DIRECTORY.
commit_line=$'(^|\n)git[[:blank:]]+commit'
_cc_nl=$'\n'
_cc_assign_re="[A-Za-z_][A-Za-z0-9_]*=('[^'${_cc_nl}\\\$\`]*'|\"[^\"${_cc_nl}\\\$\`]*\"|[^[:space:]'\"\\\$\`;|&()<>]*)"
_cc_prefix_re="^[[:blank:]]*((${_cc_assign_re}[[:blank:]]+)+)git[[:blank:]]+commit([[:space:];&|<>]|$)"
_cc_one_re="^([A-Za-z_][A-Za-z0-9_]*)=('[^'${_cc_nl}\\\$\`]*'|\"[^\"${_cc_nl}\\\$\`]*\"|[^[:space:]'\"\\\$\`;|&()<>]*)[[:blank:]]+"

_cc_is_commit=false
_cc_ov_args=()
_cc_eff_pending="${SKIP_PENDING_ACTIONS:-}"
if [[ "$COMMAND" =~ $_cc_prefix_re ]]; then
    _cc_rest="${BASH_REMATCH[1]}"
    _cc_excluded=false
    _cc_ov_path_set=0; _cc_ov_path=""
    _cc_ov_cred_set=0; _cc_ov_cred=""
    _cc_ov_meta_set=0; _cc_ov_meta=""
    _cc_ov_tsc_set=0; _cc_ov_tsc=""
    _cc_ov_pend_set=0; _cc_ov_pend=""
    _cc_inline_cov=false
    while [[ "$_cc_rest" =~ $_cc_one_re ]]; do
        _cc_k="${BASH_REMATCH[1]}"
        _cc_v="${BASH_REMATCH[2]}"
        case "$_cc_v" in
            \'*\') _cc_v=${_cc_v#\'}; _cc_v=${_cc_v%\'} ;;
            \"*\") _cc_v=${_cc_v#\"}; _cc_v=${_cc_v%\"} ;;
        esac
        case "$_cc_k" in
            GIT_DIR|GIT_WORK_TREE|GIT_COMMON_DIR|GIT_INDEX_FILE|GIT_OBJECT_DIRECTORY)
                _cc_excluded=true ;;
            SKIP_PATH_CHECK) _cc_ov_path_set=1; _cc_ov_path="$_cc_v" ;;
            SKIP_CREDENTIAL_SCAN) _cc_ov_cred_set=1; _cc_ov_cred="$_cc_v" ;;
            SKIP_META_HOOK_CHECK) _cc_ov_meta_set=1; _cc_ov_meta="$_cc_v" ;;
            SKIP_TSC_CHECK) _cc_ov_tsc_set=1; _cc_ov_tsc="$_cc_v" ;;
            SKIP_PENDING_ACTIONS) _cc_ov_pend_set=1; _cc_ov_pend="$_cc_v" ;;
            SKIP_COVERAGE_CHECK) _cc_inline_cov=true ;;
        esac
        _cc_rest="${_cc_rest#"${BASH_REMATCH[0]}"}"
    done
    if [ "$_cc_excluded" = false ]; then
        _cc_is_commit=true
        [ "$_cc_ov_path_set" -eq 0 ] || _cc_ov_args+=(--ov "SKIP_PATH_CHECK=$_cc_ov_path")
        [ "$_cc_ov_cred_set" -eq 0 ] || _cc_ov_args+=(--ov "SKIP_CREDENTIAL_SCAN=$_cc_ov_cred")
        [ "$_cc_ov_meta_set" -eq 0 ] || _cc_ov_args+=(--ov "SKIP_META_HOOK_CHECK=$_cc_ov_meta")
        [ "$_cc_ov_tsc_set" -eq 0 ] || _cc_ov_args+=(--ov "SKIP_TSC_CHECK=$_cc_ov_tsc")
        [ "$_cc_ov_pend_set" -eq 0 ] || _cc_eff_pending="$_cc_ov_pend"
        [ "$_cc_inline_cov" = false ] || _cc_ov_args+=(--inline-skip-coverage)
    fi
fi
if [ "$_cc_is_commit" = false ] && [[ "$COMMAND" =~ $commit_line ]]; then
    _cc_is_commit=true
fi

if [ "$_cc_is_commit" = true ]; then
    if [ "$(git_at "$PWD" rev-parse --show-toplevel 2>/dev/null)" -ef "$PROJECT_ROOT" ] &&
        ff_can_write_state; then
        # Determine project root and source environment detection
        load_helper "$SCRIPT_DIR/_meta-mode.sh" run_if_meta get_claude_dir
        _cc_sid=$(printf '%s' "$HOOK_INPUT" | jq -r '.session_id // empty' 2>/dev/null)

        run_commit_check --guard --session-id "$_cc_sid" ${_cc_ov_args[@]+"${_cc_ov_args[@]}"}

        # Call the consolidated flywheel-doc-check (environment-aware)
        FLYWHEEL_HOOK="$SCRIPT_DIR/flywheel-doc-check.sh"
        if [ -x "$FLYWHEEL_HOOK" ]; then
            "$FLYWHEEL_HOOK" --force
        fi

        # ============================================
        # AUTO-CLEAR ADDRESSED PENDING ACTIONS
        # ============================================
        PENDING_ACTIONS="$CLAUDE_PENDING_ACTIONS"
        if [ -f "$PENDING_ACTIONS" ]; then
            STAGED_FILES=$(git diff --staged --name-only 2>/dev/null)
            if [ -n "$STAGED_FILES" ]; then
                CLEARED_COUNT=0
                TEMP_FILE=$(mktemp)
                while IFS= read -r line; do
                    # A line about an incomplete list was worked out for this commit: staging the document is not enough.
                    if echo "$line" | grep -q "^\- \[" && [[ "$line" != *": does not name "*" file beside it" ]]; then
                        # Extract doc path: text between bullet and " - "
                        DOC_PATH=$(echo "$line" | sed -n 's/.*• \(.*\) - .*/\1/p')
                        # Resolve aliases
                        case "$DOC_PATH" in
                            "Root CLAUDE.md") RESOLVED="CLAUDE.md" ;;
                            "Verify doc-map.md"*) RESOLVED=".claude/references/doc-map.md" ;;
                            ".meta/"*) RESOLVED="" ;;  # gitignored, skip
                            "Relevant "*) RESOLVED="" ;;  # too vague, skip
                            *) RESOLVED="$DOC_PATH" ;;
                        esac
                        # Check if resolved path is in staged files: the file itself, or any in a folder that ends in /
                        if [ -n "$RESOLVED" ] && { printf '%s\n' "$STAGED_FILES" | grep -xF "$RESOLVED" >/dev/null ||
                            [[ "$RESOLVED" == */ && $'\n'"$STAGED_FILES" == *$'\n'"$RESOLVED"* ]]; }; then
                            TIMESTAMP=$(echo "$line" | sed -n 's/.*\[\(.*\)\].*/\1/p')
                            echo "*Auto-cleared [$TIMESTAMP]: $DOC_PATH - staged in this commit*" >> "$TEMP_FILE"
                            CLEARED_COUNT=$((CLEARED_COUNT + 1))
                        else
                            echo "$line" >> "$TEMP_FILE"
                        fi
                    else
                        echo "$line" >> "$TEMP_FILE"
                    fi
                done < "$PENDING_ACTIONS"
                mv "$TEMP_FILE" "$PENDING_ACTIONS"
                if [ "$CLEARED_COUNT" -gt 0 ]; then
                    echo "" >&2
                    echo "Doc flywheel: Auto-cleared $CLEARED_COUNT pending action(s) addressed in this commit." >&2
                fi
            fi
        fi

        # ============================================
        # COMMIT CHECKLIST PROMPT (Non-blocking)
        # ============================================
        echo "" >&2
        echo "COMMIT CHECKLIST" >&2
        echo "  [ ] Updated todo if applicable?" >&2
        echo "  [ ] Captured learnings?" >&2
        echo "  [ ] Design decision documented if architectural?" >&2
        echo "" >&2

        # ============================================
        # PENDING DOCUMENTATION ACTIONS (BLOCKING)
        # ============================================
        if [ -f "$PENDING_ACTIONS" ]; then
            ACTION_COUNT=$(grep -c "^\- \[" "$PENDING_ACTIONS" 2>/dev/null) || ACTION_COUNT=0
            if [ "$ACTION_COUNT" -gt 0 ]; then
                echo "" >&2
                echo "PENDING DOCUMENTATION ACTIONS ($ACTION_COUNT items)" >&2
                echo "" >&2
                grep "^\- \[" "$PENDING_ACTIONS" >&2
                echo "" >&2

                # Check for escape hatch (environment variable or recognised prefix assignment)
                if [ "$_cc_eff_pending" = "true" ] || [ "$_cc_eff_pending" = "1" ]; then
                    _pa_items=$(grep "^\- \[" "$PENDING_ACTIONS" 2>/dev/null | tail -n 15)
                    if [ "${#_pa_items}" -gt 2000 ]; then
                        _pa_items="...${_pa_items:$((${#_pa_items} - 1997))}"
                    fi
                    ff_notice "SKIP_PENDING_ACTIONS let this through: Pending documentation actions ($ACTION_COUNT items): $_pa_items"
                    _pa_head=$(git_at "$PWD" rev-parse --verify HEAD 2>/dev/null || echo "unborn")
                    EMIT_SESSION_ID="$_cc_sid"
                    if ! declare -F emit_event >/dev/null 2>&1; then
                        [ ! -f "$SCRIPT_DIR/_emit-event.sh" ] || source "$SCRIPT_DIR/_emit-event.sh" 2>/dev/null
                    fi
                    _pa_payload=$(jq -nc \
                        --arg head "$_pa_head" \
                        '{check:"pending_actions", tier:2, head:$head, reason:"SKIP_PENDING_ACTIONS", mechanism:"SKIP_PENDING_ACTIONS", caller:"guard"}' 2>/dev/null) || _pa_payload=""
                    if [ -z "$_pa_payload" ] || ! emit_event "bypass_used" "$_pa_payload" 2>/dev/null; then
                        echo "pre-bash-validate: could not log bypass_used event for pending_actions (tier 2, reason SKIP_PENDING_ACTIONS)." >&2
                    fi
                elif ff_warns "$PROJECT_ROOT" qualityChecks; then
                    ff_notice "Notice: Pending documentation actions must be addressed! $(grep '^- \[' "$PENDING_ACTIONS")"
                else
                    echo "BLOCKED: Pending documentation actions must be addressed!" >&2
                    echo "" >&2
                    echo "Options:" >&2
                    echo "  1. Address the pending actions and clear the file" >&2
                    echo "  2. Override: SKIP_PENDING_ACTIONS=true git commit ..." >&2
                    echo "" >&2
                    echo "To clear after addressing:" >&2
                    echo "  rm $PENDING_ACTIONS" >&2
                    echo "" >&2
                    exit 2
                fi
            fi
        fi
    else
        run_commit_check --guard-links
    fi
fi

# ============================================
# FORCE PUSH PROTECTION
# ============================================

# Two rules, each enough to refuse, plus a target check for forced pushes that name no branch.
# The first rule reads the whole command: a push with --force, and main or master anywhere.
# The second finds the other spellings in one line of the command: -f, alone or in a cluster, --force in its
# longer and shorter forms, --delete or -d, each with main or master, or with --all or --branches; a + or an
# empty source on main itself (+main, :main); --mirror with any remote.
# Beside those two rules, the program tracks across lines and parts of one command the folder of the last cd
# (plus git's own -C DIR) and whether a branch was changed (git checkout without --, git switch, gh pr checkout).
# A cd counts when the text before it is whole: quotes and brackets closed, no heredoc, no then, do or else. Otherwise it may stand in
# brackets, in a quoted text or in a heredoc and end there, or not run at all, and the folder is unknown from then on.
# For each git push with a real force option (--force, --force-with-lease, -f alone or in a cluster; not --delete),
# no dry run and no hit from the named-target rules, whose target is missing (no --tags), HEAD/@, or holds a
# variable or command substitution behind its last :, it prints a marked line (?\037dir\037kind\037remote\037words)
# for the shell to judge with git_at. An unmarked hit from the named-target rules still decides if any occurs.
# It does not parse the shell: backslashes and braces are dropped and brackets count as spaces, redirections
# (2>&1, 2>/dev/null, >FILE, &>FILE) are stripped so they never count as targets, a quoted text is one word
# unless it holds a push itself (as in bash -c, eval or ssh), and lines end at ; & and | too. A line that starts
# with git commit, git log, echo, printf or a grep only talks about a push, and a dry run changes nothing.
# Any word "push" after git counts as the command, except behind stash: git takes too many options before it.
# Left open: a push in $( ) or backticks inside an echo, printf or commit message; a ; & or | inside quotes
# between the push and its flag; a refspec that covers every branch; git push origin +HEAD without --force;
# git push --force origin topic under push.default=upstream with main as upstream; -c push.default=...;
# remote.NAME.push/mirror config; git aliases; bash -c wrapping forms split by ; & or |; a cd in a quoted text
# inside a quoted $( ).
# In doubt it refuses, and prints the words that count. A one-line command without a push starts no process.
forced_push_words() {
    [[ "$1" == *git*push* || "$1" == *\\$'\n'* ]] || return 0
    printf '%s\n' "$1" | awk '
        function join_dir(base, d) {
            if (d == "" || d == "-") return "?"
            if (d ~ /[$`\001\002]/) return "?"
            if (d ~ /^~[^\/]/) return "?"
            if (d ~ /^(\/|~($|\/))/) return d
            if (base == "?") return "?"
            if (base == "") return d
            sub(/\/$/, "", base)
            return base "/" d
        }
        function whole(s) {
            if (length(s) > 20000) return 0
            gsub(/\\./, "", s)
            gsub(/"[^"]*"|\047[^\047]*\047/, "", s)
            if (s ~ /["\047`]|<</ || s ~ /(^|[ \t])(then|do|else)([ \t]|$)/) return 0
            while (gsub(/\([^()]*\)/, "", s)) { }
            return s !~ /[()]/
        }
        function clean(s) {
            gsub(/\001/, "", s)
            gsub(/\002/, "x", s)
            return s
        }
        # A quoted text is one word. Only one that stands alone, or behind -c, and holds a push is a command,
        # and not behind -o, where it is a push option.
        function unquote(rest,    out, part, n, mark) {
            gsub(/\$"/, "\"", rest)
            gsub(/\$\047/, "\047", rest)
            for (n = 0; n < 100 && match(rest, /"[^"]*"|\047[^\047]*\047/); n++) {
                part = substr(rest, RSTART + 1, RLENGTH - 2)
                out = out substr(rest, 1, RSTART - 1)
                rest = substr(rest, RSTART + RLENGTH)
                if (part ~ /git.*push/ && (out == "" || out ~ /([ \t(]|-c)$/) && out !~ /[ \t](-[a-z]*o|--push-option)[ \t]+$/) { out = out " "; rest = part " " rest; continue }
                mark = ""
                if (part ~ /[ \t]/) mark = mark "\001"
                if (part ~ /`/) mark = mark "\002"
                gsub(/[ \t()<>`]+/, "_", part)
                sub(/^#/, "_#", part)
                out = out part mark
            }
            return out rest
        }
        function look(text,    lines, parts, line, before, is_sub, sub_dir, l, words, w, i, k, git, push, dry, main, ref, force, hit, real_force, tags, end_opts, skip_next, value, pos, remote, has_head_ref, has_unk_ref, target_word, cmd_dir, sub_cmd, saw_checkout, saw_dashdash, gh_state, r, dst, kind, out_words, out_remote) {
            # Redirections go first: the & in 2>&1 and &> ends no line.
            gsub(/[<>]&[0-9-]*/, ">\003", text)
            gsub(/&>>?/, ">", text)
            parts = lines = split(text, line, /[;&|]/)
            for (l = 1; l <= lines; l++) {
                before = seen
                if (l <= parts) { seen = seen " " line[l]; before = before substr(line[l], 1, match(line[l], /(^|[^A-Za-z0-9_])cd([ \t]|$)/)) }
                if (line[l] ~ /^[ \t]*([A-Za-z_][A-Za-z0-9_]*=[^ \t]*[ \t]+)*(git[ \t]+((-[Cc][ \t]+[^ \t]+|-[^ \t]+)[ \t]+)*(commit|log|grep)|echo|printf|[ef]?grep|rg)[ \t]/) continue
                # What stands in $( ) or backticks is a command of its own, and one word here.
                for (i = 0; i < 50 && (match(line[l], /\$\([^()]*\)/) || match(line[l], /`[^`]*`/)); i++) {
                    lines++
                    line[lines] = substr(line[l], RSTART + 1, RLENGTH - 2)
                    is_sub[lines] = 1
                    sub_dir[lines] = cur_dir
                    if (line[lines] ~ /(git|gh)(\.exe)?[ \t].*(switch|checkout)[ \t]/ && line[lines] !~ /[ \t]--([ \t]|$)/) branch_changed = 1
                    line[l] = substr(line[l], 1, RSTART - 1) "\002" substr(line[l], RSTART + RLENGTH)
                }
                # An escaped blank belongs to its word. Behind an escaped quote stands no such blank, so it goes first.
                gsub(/\\[ \t]/, "_\001", line[l])
                line[l] = unquote(line[l])
                gsub(/(^|[ \t(])[0-9]+[<>]+[ \t]*[^ \t<>()]+/, " ", line[l])
                gsub(/[<>]+[ \t]*[^ \t<>()]+/, " ", line[l])
                gsub(/\003/, "", line[l])
                gsub(/["\047]git[ \t]/, " &", line[l])
                gsub(/["\047\\{}]/, "", line[l])
                gsub(/[`()<>\r]/, " ", line[l])
                words = split(line[l], w, /[ \t]+/)
                k = 1
                while (k <= words && (w[k] == "" || w[k] ~ /^[A-Za-z_][A-Za-z0-9_]*=/)) k++
                if (k <= words && w[k] ~ /^(pushd|popd)$/) cur_dir = last_dir = "?"
                if (k <= words && w[k] ~ /^(then|do|else|if|while|until|!)$/ && w[k + 1] == "cd") cur_dir = last_dir = "?"
                if (k <= words && w[k] == "cd" && !is_sub[l]) {
                    if (!whole(before)) { cur_dir = last_dir = "?"; continue }
                    dst = cur_dir
                    k++
                    while (k <= words && w[k] ~ /^-[LPe@]+$/) k++
                    if (k <= words && w[k] == "--") k++
                    if (k > words || w[k] ~ /^#/) cur_dir = join_dir(cur_dir, "~")
                    else if (w[k] == "-") cur_dir = last_dir
                    else cur_dir = join_dir(cur_dir, w[k])
                    last_dir = dst
                    continue
                }
                if (k <= words && w[k] ~ /(^|\/)gh(\.exe)?$/) {
                    gh_state = 0
                    for (i = k + 1; i <= words && w[i] !~ /^#/; i++) {
                        if (w[i] == "-R" || w[i] == "--repo") { i++; continue }
                        if (w[i] ~ /^-/) continue
                        if (gh_state == 0 && w[i] == "pr") { gh_state = 1; continue }
                        if (gh_state == 1 && w[i] == "checkout") { branch_changed = 1; break }
                        break
                    }
                }
                git = push = dry = 0
                force = ref = hit = ""
                real_force = ""
                tags = end_opts = skip_next = pos = 0
                remote = target_word = ""
                has_head_ref = has_unk_ref = 0
                cmd_dir = is_sub[l] ? sub_dir[l] : cur_dir
                sub_cmd = ""
                saw_checkout = saw_dashdash = 0
                for (i = 1; i <= words && w[i] !~ /^#/; i++) {
                    if (w[i] == "") continue
                    if (!push) {
                        if (w[i] ~ /(^|\/)git(\.exe)?$/) {
                            git = 1; cmd_dir = is_sub[l] ? sub_dir[l] : cur_dir; sub_cmd = ""; saw_checkout = 0; saw_dashdash = 0
                        } else if (git) {
                            if (sub_cmd == "") {
                                if (w[i] == "-C" && i < words && w[i + 1] != "push") { cmd_dir = join_dir(cmd_dir, w[++i]); continue }
                                if (w[i] ~ /^-C.+/) { cmd_dir = join_dir(cmd_dir, substr(w[i], 3)); continue }
                                if (w[i] ~ /^--(git-dir|work-tree)$/ && i < words) { cmd_dir = "?"; i++; continue }
                                if (w[i] ~ /^--(git-dir|work-tree)=/) { cmd_dir = "?"; continue }
                                if ((w[i] == "-c" || w[i] == "--namespace" || w[i] == "--config-env") && i < words) { i++; continue }
                                if (w[i] ~ /^-/) continue
                                sub_cmd = w[i]
                                if (sub_cmd == "stash") { git = 0; continue }
                                if (sub_cmd == "push") { push = 1; continue }
                                if (sub_cmd == "switch") { branch_changed = 1; continue }
                                if (sub_cmd == "checkout") { saw_checkout = 1; continue }
                            } else {
                                if (w[i] == "stash") git = 0
                                else if (w[i] == "push") push = 1
                                else if (saw_checkout && w[i] == "--") saw_dashdash = 1
                            }
                        }
                        continue
                    }
                    # Behind -o (or another option taking a value) the word is an option value, not a flag or a ref.
                    # The option itself can hold more flags in front of the o: -fo VALUE. What stands behind the other
                    # options still counts for the rules on main, as a word that names it.
                    value = skip_next
                    skip_next = 0
                    if (value == 1) continue
                    if (!value && !end_opts) skip_next = w[i] ~ /^(-[a-z]*o|--push-option)$/ ? 1 : w[i] ~ /^--(receive-pack|exec|repo)$/ ? 2 : 0
                    main = w[i] !~ /^-/ && w[i] ~ /^(\+|[^:]*:)?(refs\/heads\/|heads\/)?(main|master)$/
                    if (main || w[i] ~ /^--(al|br)/) ref = w[i]
                    if (w[i] ~ /^--mi/ || (main && w[i] ~ /^[+:]/)) hit = w[i]
                    if (w[i] ~ /^--(forc|de)/ || w[i] ~ /^-[a-np-zA-Z0-9]*[df][a-zA-Z0-9]*$/) force = w[i]
                    if (w[i] == "--no-dry-run") dry = 0
                    else if (w[i] ~ /^--dry/ || w[i] ~ /^-[a-mp-z0-9]*n[a-z0-9]*$/) dry = 1
                    if (value) continue
                    if (!end_opts && w[i] == "--") { end_opts = 1; continue }
                    if (!end_opts && w[i] ~ /^-/) {
                        if (w[i] == "--tags") tags = 1
                        else if (w[i] == "--no-tags") tags = 0
                        if (w[i] ~ /^--(force($|-with)|forc$)/ || w[i] ~ /^-[a-np-zA-Z0-9]*f[a-zA-Z0-9]*$/) real_force = w[i]
                        continue
                    }
                    pos++
                    if (pos == 1) {
                        remote = w[i]
                    } else {
                        r = w[i]
                        sub(/^\+/, "", r)
                        if (index(r, ":") > 0) {
                            dst = r
                            sub(/^.*:/, "", dst)
                            if (dst ~ /[$`\002]/) { has_unk_ref = 1; target_word = w[i] }
                            else if (dst == "HEAD" || dst == "@") { has_head_ref = 1; target_word = w[i] }
                        } else {
                            if (r == "HEAD" || r == "@") { has_head_ref = 1; target_word = w[i] }
                            else if (r ~ /[$`\002]/) { has_unk_ref = 1; target_word = w[i] }
                        }
                    }
                }
                if (saw_checkout && !saw_dashdash) branch_changed = 1
                if (dry) continue
                if (hit != "") { print "git push " clean(hit); return 1 }
                if (force != "" && ref != "") { print "git push " clean(force) " " clean(ref); return 1 }
                if (push && real_force != "") {
                    kind = ""
                    if (pos <= 1) {
                        if (!tags) kind = "none"
                    } else if (has_unk_ref) {
                        kind = "target"
                    } else if (has_head_ref) {
                        kind = "head"
                    }
                    if (kind != "") {
                        if (kind != "target" && branch_changed) kind = "branch"
                        out_words = "git push " clean(real_force)
                        if (remote != "") out_words = out_words " " clean(remote)
                        if (target_word != "") out_words = out_words " " clean(target_word)
                        out_remote = remote
                        if (out_remote ~ /[$`\001\002]/) out_remote = "?"
                        printf "?\037%s\037%s\037%s\037%s\n", cmd_dir, kind, out_remote, out_words
                    }
                }
            }
            return 0
        }
        # A line that ends in a backslash goes on in the next one, unless it is a comment.
        BEGIN { last_dir = "?" }
        !(text == "" && /^[ \t]*#/) && sub(/\\\r?$/, "") { text = text $0; next }
        { found = look(text $0); text = ""; if (found) exit }
        END { if (!found && text != "") look(text) }'
}

refuse_main_push() {
    echo "BLOCKED: Force push to main/master is not allowed!" >&2
    echo "" >&2
    echo "  Found: $1" >&2
    echo "" >&2
    echo "Force pushing to protected branches, mirroring over them or deleting them can cause data loss." >&2
    echo "If you need to revert changes, use 'git revert' instead." >&2
    echo "If the command only mentions such a push, put that text in a file (git commit -F <file>). If it" >&2
    echo "pushes another branch, run that push as a command of its own." >&2
    echo "" >&2
    exit 2
}

refuse_unknown_push() {
    echo "BLOCKED: This forced push doesn't say which branch it goes to!" >&2
    echo "" >&2
    echo "  $1" >&2
    echo "" >&2
    echo "Name it: git push --force-with-lease origin HEAD:refs/heads/BRANCH" >&2
    echo "" >&2
    exit 2
}

FORCED_PUSH=""
_fp_checks=()
if [[ "$COMMAND" == *git*push* || "$COMMAND" == *\\$'\n'* ]]; then
    _fp_out=$(forced_push_words "$COMMAND")
    if [ -n "$_fp_out" ]; then
        while IFS= read -r _fp_line; do
            case "$_fp_line" in
                '?'$'\037'*) _fp_checks+=("$_fp_line") ;;
                ?*) FORCED_PUSH="$_fp_line" ;;
            esac
        done <<< "$_fp_out"
    fi
fi
if [ -z "$FORCED_PUSH" ] && echo "$COMMAND" | grep -qE "git\s+push.*--force"; then
    if echo "$COMMAND" | grep -qE "\s(main|master)(\s|$)"; then
        FORCED_PUSH="git push --force main or master, somewhere in the same command"
    fi
fi
if [ -n "$FORCED_PUSH" ]; then
    refuse_main_push "$FORCED_PUSH"
fi
if [ "${#_fp_checks[@]}" -gt 0 ]; then
    for _fp_check in "${_fp_checks[@]}"; do
        IFS=$'\037' read -r _fp_mark _fp_dir _fp_kind _fp_remote _fp_words <<< "$_fp_check"
        if [ "$_fp_kind" = target ]; then
            refuse_unknown_push "Found: $_fp_words, and the target branch uses a variable or command substitution."
        fi
        if [ "$_fp_dir" = "?" ]; then
            refuse_unknown_push "Found: $_fp_words, and the folder it runs in could not be determined."
        fi
        if [ "$_fp_kind" = branch ]; then
            refuse_unknown_push "Found: $_fp_words, and the command changes branches before pushing."
        fi
        if [ -z "$_fp_dir" ]; then
            _fp_resolved="$PWD"
        elif [ "$_fp_dir" = "~" ]; then
            [ -n "${HOME:-}" ] || refuse_unknown_push "Found: $_fp_words, and HOME is unset so ~ cannot be resolved."
            _fp_resolved="$HOME"
        elif [[ "$_fp_dir" == "~/"* ]]; then
            [ -n "${HOME:-}" ] || refuse_unknown_push "Found: $_fp_words, and HOME is unset so ~ cannot be resolved."
            _fp_resolved="$HOME/${_fp_dir:2}"
        elif [[ "$_fp_dir" == /* ]]; then
            _fp_resolved="$_fp_dir"
        else
            _fp_resolved="$PWD/$_fp_dir"
        fi
        if [ ! -d "$_fp_resolved" ]; then
            refuse_unknown_push "Found: $_fp_words, and $_fp_resolved is not a git repository."
        fi
        _fp_branch=$(git_at "$_fp_resolved" symbolic-ref --short -q HEAD 2>/dev/null) || _fp_branch=""
        if [ -z "$_fp_branch" ]; then
            if git_at "$_fp_resolved" rev-parse --git-dir >/dev/null 2>&1; then
                refuse_unknown_push "Found: $_fp_words, and no branch is checked out in $_fp_resolved (detached HEAD)."
            else
                refuse_unknown_push "Found: $_fp_words, and $_fp_resolved is not a git repository."
            fi
        fi
        case "$_fp_branch" in
            main|master)
                refuse_main_push "$_fp_words, and $_fp_branch is checked out in $_fp_resolved" ;;
        esac
        if [ "$_fp_kind" = head ]; then
            continue
        fi
        _fp_pd=$(git_at "$_fp_resolved" config --get push.default 2>/dev/null) || _fp_pd=""
        case "$_fp_pd" in
            [Mm][Aa][Tt][Cc][Hh][Ii][Nn][Gg])
                refuse_unknown_push "Found: $_fp_words, and push.default is set to matching in $_fp_resolved." ;;
            [Cc][Uu][Rr][Rr][Ee][Nn][Tt])
                continue ;;
        esac
        _fp_merge=$(git_at "$_fp_resolved" config --get "branch.$_fp_branch.merge" 2>/dev/null) || _fp_merge=""
        _fp_up="${_fp_merge#refs/heads/}"
        _fp_up="${_fp_up#heads/}"
        case "$_fp_up" in
            main|master)
                if [ -z "$_fp_remote" ]; then
                    refuse_main_push "$_fp_words, and $_fp_up is the upstream of $_fp_branch in $_fp_resolved"
                elif [ "$_fp_remote" = "?" ]; then
                    refuse_unknown_push "Found: $_fp_words, and the remote could not be determined while $_fp_up is the upstream of $_fp_branch."
                else
                    _fp_up_remote=$(git_at "$_fp_resolved" config --get "branch.$_fp_branch.remote" 2>/dev/null) || _fp_up_remote=""
                    if [ -z "$_fp_up_remote" ] || [ "$_fp_remote" = "$_fp_up_remote" ]; then
                        refuse_main_push "$_fp_words, and $_fp_up is the upstream of $_fp_branch in $_fp_resolved"
                    fi
                fi ;;
        esac
    done
fi

# ============================================
# DEPLOYMENT VALIDATION (BLOCKING — CONFIG-DRIVEN; uncommitted changes warn)
# ============================================

DEPLOY_CMD=$(ff_config ".deployment.command" "" 2>/dev/null)

# foreign_commit: true for a command with a git commit in it that runs in another repository. Its message may name the
# deploy command, and telling a mention from a call would take a shell parser.
foreign_commit() {
    [ ! "$(git_at "$PWD" rev-parse --show-toplevel 2>/dev/null)" -ef "$PROJECT_ROOT" ] &&
        grep -qE "(^|[^[:alnum:]_-])git[[:space:]]([^;&|]*[[:space:]])?commit([[:space:]]|$)" <<< "${COMMAND//$'\n'/ }"
}

# A command that could not start never qualifies for a quality notice.
deploy_failure() {
    local status=$1 message=$2
    shift 2
    if [ "$status" != 126 ] && [ "$status" != 127 ] && ff_warns "$PROJECT_ROOT" qualityChecks; then
        ff_notice "Notice: $message"
    else
        printf '\nBLOCKED: %s\n\n' "$message" >&2
        printf '%s\n' "$@" >&2
        exit 2
    fi
}

if [ -n "$DEPLOY_CMD" ] && echo "$COMMAND" | grep -qF "$DEPLOY_CMD" && ! foreign_commit; then
    # Test and coverage commands can create files in their working directory.
    cd "$PROJECT_ROOT" || exit 2
    echo "Deployment detected - running pre-deployment validation..." >&2

    # Check for uncommitted changes
    if [ -e ".git" ]; then
        UNCOMMITTED=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
        if [ "$UNCOMMITTED" -gt 0 ]; then
            echo "WARNING: You have $UNCOMMITTED uncommitted change(s)." >&2
            echo "Consider committing before deployment." >&2
            echo "" >&2
        fi
    fi

    # Run tests (config-driven)
    TEST_CMD=$(ff_config ".testing.command" "npm test" 2>/dev/null)
    echo "Running tests..." >&2
    if $TEST_CMD --silent >&2; then
        echo "Tests passed" >&2
    else
        deploy_failure "$?" "Tests are failing!" "All tests must pass before deployment." \
            "Run '$TEST_CMD' to see failures and fix them."
    fi

    # Check code coverage (config-driven threshold)
    COVERAGE_CMD=$(ff_config ".testing.coverageCommand" "" 2>/dev/null)
    COVERAGE_MIN=$(ff_config ".testing.coverageThreshold" "80" 2>/dev/null)

    if [ -n "$COVERAGE_CMD" ]; then
        echo "Checking code coverage..." >&2
        COVERAGE_SUMMARY="coverage/coverage-summary.json"

        COV_RC=0
        # shellcheck disable=SC2086 # Expanded unquoted as on main, without reparsing shell syntax via bash -c.
        # The x keeps blank lines at the end of the output, which $( ) would drop: they count among the last 15.
        COV_OUT=$(cov_rc=0; $COVERAGE_CMD 2>&1 || cov_rc=$?; printf x; exit "$cov_rc") || COV_RC=$?
        COV_OUT=${COV_OUT%x}
        COV_OUT=${COV_OUT%$'\n'}
        if [ "$COV_RC" -ne 0 ]; then
            COV_MSG="the coverage command could not run or failed (status $COV_RC)"
            if [ -n "$COV_OUT" ]; then
                COV_MSG="$COV_MSG"$'\n'"$(printf '%s\n' "$COV_OUT" | tail -n 15)"
            fi
            deploy_failure "$COV_RC" "$COV_MSG" \
                "Repair testing.coverageCommand in ff.config.json, or leave it empty to go without." \
                "It runs as plain words: no quotes, pipes, && or variables; put those into a script." \
                "If the command only mentions the deploy, put that text in a file (git commit -F <file>)."
        elif [ -e "$COVERAGE_SUMMARY" ] || [ -L "$COVERAGE_SUMMARY" ]; then
            COVERAGE_MIN=${COVERAGE_MIN%$'\r'}
            FAILED_METRICS=""
            for METRIC in statements branches; do
                CURRENT_VAL=""
                if [ -f "$COVERAGE_SUMMARY" ]; then
                    CURRENT_VAL=$(jq -ers "if length == 1 and (.[0]|type) == \"object\" then .[0].total.$METRIC.pct // 0 else empty end" "$COVERAGE_SUMMARY" 2>/dev/null) || CURRENT_VAL=""
                fi
                CURRENT_VAL=${CURRENT_VAL%$'\r'}
                GAP=$(coverage_gap "$METRIC" "$COVERAGE_MIN" "$CURRENT_VAL" 0)
                if [ "$GAP" = "?" ]; then
                    echo "BLOCKED: coverage $METRIC: could not be read or compared ($COVERAGE_SUMMARY)" >&2
                    exit 2
                elif [ -n "$GAP" ]; then
                    FAILED_METRICS="${FAILED_METRICS}$METRIC: ${CURRENT_VAL}%, "
                fi
            done

            if [ -n "$FAILED_METRICS" ]; then
                FAILED_METRICS=$(echo "$FAILED_METRICS" | sed 's/, $//')
                deploy_failure 1 "Code coverage below ${COVERAGE_MIN}% threshold!"$'\n'"Failed metrics: $FAILED_METRICS" "Report: $COVERAGE_SUMMARY"
            else
                echo "Coverage check passed" >&2
            fi
        fi
    fi

    # Run linting (config-driven)
    LINT_CMD=$(ff_config ".linting.command" "" 2>/dev/null)
    if [ -n "$LINT_CMD" ]; then
        echo "Running linter..." >&2
        if $LINT_CMD --silent >&2; then
            echo "Linting passed" >&2
        else
            deploy_failure "$?" "Linting errors detected!" "Fix linting errors before deployment."
        fi
    fi

    echo "Pre-deployment validation complete." >&2
    echo "" >&2
fi

ff_finish
