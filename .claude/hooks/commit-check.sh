#!/bin/bash
# ABOUTME: Commit-time checks as one script, called by pre-bash-validate.sh and git's prepare-commit-msg.
# ABOUTME: Checks symlinks, tests, coverage, local paths, staged credentials, meta-only hooks, and type checks (10 pass, 3 refuse).

# The environment as the caller gave it, for the project's own command.
CC_ENV=$(export -p)
# An exported SHELLOPTS can bring posix mode here, in which bash 3.2 has no <( ). The mode switch goes
# after the line above, because it takes POSIXLY_CORRECT out of the environment. The project's command gets the mode back.
case ":$SHELLOPTS:" in *:posix:*) CC_POSIX=yes ;; *) CC_POSIX= ;; esac
set +o posix
# Names and lines are bytes here. In a UTF-8 locale the shell takes the end of a line or of a name for a part of the
# broken character before it, and the line or the name is lost.
export LC_ALL=C
# Settings that a caller exports to every bash would end a check early or double the path below.
set +e
unset CDPATH
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# SHA-256 digests of previously shipped prepare-commit-msg stubs that install/uninstall may replace or remove.
SHIPPED_STUB_HASHES=(477fad7067b39838415bc11c81f6e159f59deb28df33da4ad7f5fadfeeb20a21)

# ============================================
# SHARED HELPERS
# ============================================

# coverage_gap METRIC TARGET CURRENT ALLOWED: prints the shortfall only when it exceeds the allowed hundredths of a point.
# "?" when a value is empty, because jq could not read it, or awk fails: the gate refuses then.
# Kept identical to coverage_gap in pre-bash-validate.sh (which still uses its copy in the deploy gate).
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

# Run git for internal queries without inherited pathspec modes.
# For diff, no setting of the user changes the answer: no external diff, textconv or color, whole paths, renames and
# moved lines found as by default, a submodule by its commit alone, only files over git's own limit taken for binary.
# A file marked -diff is read as well: the attributes come from an empty tree, and the user's own are left out. A git
# before 2.41 does not know the first and goes by the project's.
CC_NO_ATTR=""
cc_git() {
    if [ "${1:-}" = "diff" ]; then
        shift
        [ -n "$CC_NO_ATTR" ] || CC_NO_ATTR=$(git hash-object -t tree /dev/null 2>/dev/null) || return 128
        GIT_ATTR_SOURCE="$CC_NO_ATTR" GIT_ATTR_NOSYSTEM=1 env -u GIT_DIFF_OPTS -u GIT_LITERAL_PATHSPECS -u GIT_GLOB_PATHSPECS -u GIT_NOGLOB_PATHSPECS -u GIT_ICASE_PATHSPECS \
            git -c diff.relative=false -c diff.renames=true -c diff.renameLimit=1000 \
            -c diff.noprefix=false -c diff.mnemonicPrefix=false -c diff.interHunkContext=0 \
            -c core.bigFileThreshold=512m -c core.attributesFile=/dev/null diff --no-ext-diff --no-textconv --no-color \
            --diff-algorithm=default --submodule=short "$@"
    else
        env -u GIT_LITERAL_PATHSPECS -u GIT_GLOB_PATHSPECS -u GIT_NOGLOB_PATHSPECS -u GIT_ICASE_PATHSPECS \
            git "$@"
    fi
}

# cannot_judge WHAT [EXTRA_LINE...]
# Prints K14 wording. Guard and session exit 3 (unliftable); person logs unreadable (tier 1) and leaves out the rest.
cannot_judge() {
    local what="$1" line
    shift
    echo "" >&2
    echo "BLOCKED: this commit could not be judged: $what" >&2
    for line in "$@"; do
        echo "$line" >&2
    done
    echo "" >&2
    CANT_JUDGE=1
    if [ "$MODE" = "guard" ]; then
        exit 3
    fi
    if [ "$IS_SESSION" = true ]; then
        maybe_revert_hint
        exit 3
    fi
    EV_CHECK+=("unreadable")
    EV_TIER+=("1")
    EV_REASON+=("person")
    return 0
}

# Search TEXT with grep over a pipe (no here-string, no temporary file). It is read as bytes: in a UTF-8 locale grep
# leaves out a matching line that holds any other encoding.
# Sets CC_OUT to matching output; returns 0 match, 1 no match, 2 error (after calling cannot_judge).
cc_grep() {
    local text="$1" what="$2"
    shift 2
    local out="" rc=0
    out=$(
        { [ -z "$text" ] || printf '%s\n' "$text"; } 2>/dev/null | LC_ALL=C grep -a "$@" 2>/dev/null
        local w=${PIPESTATUS[0]} g=${PIPESTATUS[1]}
        if [ "$g" -gt 1 ] || [ "$w" -ne 0 ]; then
            exit 2
        fi
        exit "$g"
    ) || rc=$?
    CC_OUT="$out"
    if [ "$rc" -eq 0 ] || [ "$rc" -eq 1 ]; then
        return "$rc"
    fi
    cannot_judge "$what"
    return 2
}

# Load a helper from SCRIPT_DIR and verify its functions exist.
# On failure, calls cannot_judge naming the helper file and git checkout HEAD recovery from the project top folder.
load_cc_helper() {
    local name="$1"
    shift
    local file="$SCRIPT_DIR/$name"
    local rel=".claude/hooks/$name"
    if [ -f "$file" ] && [ -r "$file" ] && source "$file" 2>/dev/null && declare -F "$@" >/dev/null 2>&1; then
        return 0
    fi
    local top="${PROJECT_ROOT:-$(cd "$SCRIPT_DIR/../.." && pwd -P)}"
    if cc_git -C "$top" cat-file -e "HEAD:$rel" 2>/dev/null; then
        cannot_judge "helper $rel is missing, empty or damaged" \
            "In a terminal (or with the ! prefix), from $top:" \
            "  git status" \
            "  git diff HEAD -- $rel" \
            "  git checkout HEAD -- $rel"
    else
        cannot_judge "helper $rel is missing, empty or damaged" \
            "From $top, copy $rel from a feature-factory checkout (and run git add $rel if it was staged)."
    fi
    return 1
}

# Verify prerequisites in front of the project's checks: jq, helpers, and ff.config.json (when present).
preflight_project_checks() {
    if ! command -v jq >/dev/null 2>&1; then
        cannot_judge "jq is not installed"
        return 1
    fi
    load_cc_helper "_project-root.sh" git_at ff_project_root ff_can_write_state ff_may || return 1
    load_cc_helper "_config-reader.sh" ff_config ff_config_array ff_credential_patterns ff_credential_match ff_credential_forms ff_credential_exempt ff_pattern_has_upper ff_credential_line_match ff_requires_header ff_warns || return 1
    if [ "$MODE" = "hook" ]; then
        load_cc_helper "_meta-mode.sh" run_if_meta get_claude_dir || return 1
    fi
    local cfg="${FF_CONFIG:-$PROJECT_ROOT/ff.config.json}"
    if [ -e "$cfg" ] || [ -L "$cfg" ]; then
        if ! jq -es 'length == 1 and (.[0] | type) == "object"
            and (.[0].typeCheck == null or (.[0].typeCheck | type) == "object")
            and (.[0].project == null or (.[0].project | type) == "object")' "$cfg" >/dev/null 2>&1; then
            cannot_judge "ff.config.json is not readable JSON"
            return 1
        fi
    fi
    return 0
}

# cc_config KEY DEFAULT: like ff_config, but fails when jq cannot read a configuration that is there.
cc_config() {
    local value=""
    if [ -f "$FF_CONFIG" ]; then
        value=$(jq -r "$1 // empty" "$FF_CONFIG" 2>/dev/null) || return 1
        value=${value//$'\r'/}
        [ "$value" != "null" ] || value=""
    fi
    printf '%s\n' "${value:-$2}"
}

# run_project_cmd COMMAND GIT-VARIABLES: runs the project's command in its folder, in a shell of its own, with the
# caller's environment and none of this script's variables. In the hook git's own variables are left out, and the
# project is the worktree that commits.
run_project_cmd() {
    (
        # Positional, because the environment can hold any name.
        set -- "$1" "$2" "$PROJECT_ROOT" "$MODE" "$CC_ENV" "$CC_POSIX"
        # First out with what the helpers exported; what eval declares in a function would only cover it.
        unset $(compgen -e) 2>/dev/null
        eval "$5" 2>/dev/null
        if [ "$4" = "hook" ]; then
            unset $2 CLAUDE_LOGS_DIR
            export CLAUDE_PROJECT_DIR="$3"
        fi
        export PROJECT_ROOT="$3"
        # No saved line can set SHELLOPTS; an exported one follows the mode of this shell. A saved POSIXLY_CORRECT has set
        # the mode, and bash 3.2 would give it another value here.
        [ -z "$6" ] || shopt -qo posix || set -o posix
        cd "$3" && exec bash -c "$1"
    )
}

stream_sha256() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 | awk '{print $1}'
    else
        openssl dgst -sha256 | awk '{print $NF}'
    fi
}

# ============================================
# GIT OPERATION DETECTION (from trials/commit-hooks/one-hook.sh)
# ============================================

words() { # The words of process $1 into W. ps loses the borders between them, so EXACT is empty then.
    local w; W=() EXACT=yes
    if [ -n "${1:-}" ] && [ -r "/proc/$1/cmdline" ] && [ "${USE_PS:-}" != 1 ]; then
        while IFS= read -r -d '' w; do W+=("$w"); done <"/proc/$1/cmdline"
    elif [ -n "${1:-}" ]; then
        EXACT=; read -r -a W <<<"$(ps -ww -o args= -p "$1" 2>/dev/null)"
    fi
}

operation() { # What git does in process $1: its first word that is no option of git itself, into OP.
    local i=1; words "$1"; OP=
    case "${W[0]:-}" in */git|git|*/git.exe|git.exe) ;; *) return ;; esac
    # With options before it and no borders, a value can look like the command: "commit" anywhere is then a commit.
    if [ -z "$EXACT" ] && [[ "${W[1]:-}" == -* ]]; then
        case " ${W[*]} " in *" commit "*) OP=commit; return ;; esac
        for OP in "${W[@]}"; do case "$OP" in merge|pull|cherry-pick|revert|rebase|am) return ;; esac; done
        OP=; return
    fi
    while [ $i -lt ${#W[@]} ]; do
        case "${W[$i]}" in
            -C|-c|--git-dir|--work-tree|--namespace|--config-env|--attr-source) i=$((i+1)) ;;
            -*) ;;
            *) OP=${W[$i]}; return ;;
        esac
        i=$((i+1))
    done
}

# Whether one of the words in W is --continue. Git takes any beginning of an option that is clear, so --cont is --continue.
# Only a whole word counts: a message that speaks of "--config" does not, nor does git --config-env=....
continues() {
    local w
    for w in "${W[@]}"; do case "$w" in --con|--cont|--conti|--contin|--continu|--continue) return 0 ;; esac; done
    return 1
}

# Hint for a revert or cherry-pick refused with nothing open (e.g. ps reading a branch named 'commit').
maybe_revert_hint() {
    [ "$MODE" = "hook" ] || return 0
    case "$GIT_W" in
        *" revert "*|*" cherry-pick "*)
            if [ -z "$GIT_EXACT" ] && [[ "$GIT_W1" == -* ]] &&
                [ ! -e "$(cc_git rev-parse --git-path REVERT_HEAD 2>/dev/null)" ] &&
                [ ! -e "$(cc_git rev-parse --git-path CHERRY_PICK_HEAD 2>/dev/null)" ] &&
                [ ! -d "$(cc_git rev-parse --git-path sequencer 2>/dev/null)" ]; then
                echo "If this was a revert or cherry-pick, no operation is open and the change is left staged." >&2
                echo "Review with git status and git diff --staged before taking anything back." >&2
                echo "" >&2
            fi
            ;;
    esac
}

# cc_cut_notice TEXT: the last 15 lines of TEXT, at most 2000 bytes, for every notice of this script.
cc_cut_notice() {
    local text="$1"
    if [ -n "$text" ]; then
        text=$(printf '%s\n' "$text" | tail -n 15)
        if [ "${#text}" -gt 2000 ]; then
            text=${text:$((${#text} - 1997))}
            # Counted in bytes: the rest of a letter that the cut went through goes as well.
            while [[ "$text" == [$'\200'-$'\277']* ]]; do text=${text#?}; done
            text="...$text"
        fi
    fi
    printf '%s' "$text"
}

# cc_guard_lift CHECK TIER SKIP_VAR SUMMARY: notices to stderr+stdout and logs bypass_used immediately.
cc_guard_lift() {
    local check="$1" tier="$2" skip_var="$3" summary="$4" notice_msg="" head_sha="" ev_payload=""
    summary=$(cc_cut_notice "$summary")
    notice_msg="$skip_var let this through: $summary"
    printf '%s\n' "$notice_msg" >&2
    printf '%s\n' "$notice_msg"
    head_sha=$(cc_git rev-parse --verify HEAD 2>/dev/null || echo "unborn")
    EMIT_SESSION_ID="$GUARD_SESSION_ID"
    if ! declare -F emit_event >/dev/null 2>&1; then
        [ ! -f "$SCRIPT_DIR/_emit-event.sh" ] || source "$SCRIPT_DIR/_emit-event.sh" 2>/dev/null
    fi
    ev_payload=$(jq -nc \
        --arg check "$check" \
        --argjson tier "$tier" \
        --arg head "$head_sha" \
        --arg reason "$skip_var" \
        '{check:$check, tier:$tier, head:$head, reason:$reason, mechanism:$reason, caller:"guard"}' 2>/dev/null) || ev_payload=""
    if [ -z "$ev_payload" ] || ! emit_event "bypass_used" "$ev_payload" 2>/dev/null; then
        echo "commit-check: could not log bypass_used event for $check (tier $tier, reason $skip_var)." >&2
    fi
}

# Share prefix/environment precedence between notices and the existing bypass path.
cc_skipped() {
    local skip_var=$1 skip_val=""
    case "$skip_var" in
        SKIP_PATH_CHECK)
            if [ "$OV_PATH_SET" -eq 1 ]; then skip_val="$OV_PATH"; else skip_val="${SKIP_PATH_CHECK:-}"; fi ;;
        SKIP_CREDENTIAL_SCAN)
            if [ "$OV_CRED_SET" -eq 1 ]; then skip_val="$OV_CRED"; else skip_val="${SKIP_CREDENTIAL_SCAN:-}"; fi ;;
        SKIP_META_HOOK_CHECK)
            if [ "$OV_META_SET" -eq 1 ]; then skip_val="$OV_META"; else skip_val="${SKIP_META_HOOK_CHECK:-}"; fi ;;
        SKIP_TSC_CHECK)
            if [ "$OV_TSC_SET" -eq 1 ]; then skip_val="$OV_TSC"; else skip_val="${SKIP_TSC_CHECK:-}"; fi ;;
        SKIP_COVERAGE_CHECK)
            skip_val="${SKIP_COVERAGE_CHECK:-}" ;;
    esac
    [ "$skip_val" = true ]
}

cc_notice() {
    printf '%s\n' "$1" >&2
    if [ "$MODE" = guard ]; then printf '%s\n' "$1"; fi
}

# A project notice is neither a refusal nor a bypass. Decide before either is reported.
cc_warn() {
    local key=$1 skip=$2 summary=$3
    if cc_skipped "$skip"; then return 1; fi
    ff_warns "$CC_ROOT" "$key" || return 1
    cc_notice "Notice: $summary"
}

# handle_finding CHECK TIER SKIP_VAR [SUMMARY]
# In guard mode: exits 3 unless SKIP_VAR=true (in which case it notices and logs immediately).
# In hook mode: refuses session (exit 3) unless tier 2 with SKIP_VAR=true; tells person and queues event.
handle_finding() {
    local check="$1" tier="$2" skip_var="$3" summary="${4:-}" skip_val=false
    if cc_skipped "$skip_var"; then skip_val=true; fi
    if [ "$MODE" = "guard" ]; then
        if [ -n "$skip_var" ] && [ "$skip_val" = "true" ]; then
            cc_guard_lift "$check" "$tier" "$skip_var" "$summary"
            return 0
        fi
        exit 3
    fi
    if [ "$IS_SESSION" = true ]; then
        if [ "$tier" -eq 2 ] && [ -n "$skip_var" ] && [ "$skip_val" = "true" ]; then
            EV_CHECK+=("$check")
            EV_TIER+=("$tier")
            EV_REASON+=("$skip_var")
            return 0
        fi
        maybe_revert_hint
        exit 3
    fi
    # Person: always told and let through, logged with variable or "person".
    EV_CHECK+=("$check")
    EV_TIER+=("$tier")
    if [ "$tier" -eq 2 ] && [ -n "$skip_var" ] && [ "$skip_val" = "true" ]; then
        EV_REASON+=("$skip_var")
    else
        EV_REASON+=("person")
    fi
    return 0
}

# ============================================
# SYMLINK LEAK PREVENTION (BLOCKING)
# ============================================
# Refuses any added or changed symlink (new mode 120000) named node_modules or dist,
# matched by git check-ignore --no-index, or pointing outside the repository or to a
# gitignored path. Emits a notice for targets that go through another link in the index
# or are not held by the index. Tracked links not in this commit pass.
check_symlinks() {
    local repo_top="" rt_rc=0 meta path rest newmode newoid base saw_end=0 ci_rc=0 ci_err
    local block_reason="" blocked_lines="" blocked_paths="" note_lines=""
    local target="" target_rc=0 has_trailing_slash=0 rem="" piece="" has_more=0 went_outside=0
    local pdir="" ppart="" depth=0 cur_path="" resolved="" check_target=""
    local wp="" qp="" dup=0 i=0 through_link=0 in_index=0 in_submodule=0
    local ls_saw_end=0 ls_rec="" ls_mode="" ls_path="" block_summary=""
    local -a stack=() way_paths=() q_paths=() q_specs=()

    repo_top=$(cc_git rev-parse --show-toplevel 2>/dev/null) || rt_rc=$?
    if [ "$rt_rc" -ne 0 ] || [ -z "$repo_top" ]; then
        cannot_judge "could not determine repository top level (git rev-parse --show-toplevel)"
        return 0
    fi

    CC_ROOT=$repo_top
    while IFS= read -r -d '' meta; do
        if [ "$meta" = "END" ]; then
            saw_end=1
            break
        fi
        IFS= read -r -d '' path || break
        rest=${meta#* }
        newmode=${rest%% *}
        [ "$newmode" = "120000" ] || continue
        rest=${rest#* }
        rest=${rest#* }
        newoid=${rest%% *}

        base=${path##*/}
        block_reason=""
        if [ "$base" = "node_modules" ] || [ "$base" = "dist" ]; then
            block_reason="named $base"
        else
            ci_rc=0
            ci_err=$(LC_ALL=C cc_git -C "$repo_top" check-ignore --no-index -q -- "./$path" 2>&1) || ci_rc=$?
            # Rules that git cannot read are only a warning to it, and the answer is then "not ignored".
            case "$ci_err" in *"unable to access"*) ci_rc=128 ;; esac
            if [ "$ci_rc" -eq 0 ]; then
                block_reason="ignored by git"
            elif [ "$ci_rc" -ne 1 ]; then
                cannot_judge "git check-ignore failed for $path"
                return 0
            fi
        fi

        if [ -z "$block_reason" ]; then
            target_rc=0
            target=$(cc_git cat-file blob "$newoid" 2>/dev/null && printf x) || target_rc=$?
            if [ -z "$newoid" ] || [ "$target_rc" -ne 0 ]; then
                cannot_judge "could not read target of staged symlink $path (git cat-file)"
                return 0
            fi
            target=${target%x}

            if [[ "$target" == /* ]]; then
                block_reason="absolute target"
            else
                has_trailing_slash=0
                case "$target" in */) has_trailing_slash=1 ;; esac

                stack=()
                depth=0
                if [[ "$path" == */* ]]; then
                    pdir=${path%/*}
                    while true; do
                        case "$pdir" in
                            */*)
                                ppart=${pdir%%/*}
                                pdir=${pdir#*/}
                                stack[$depth]="$ppart"
                                depth=$((depth + 1))
                                ;;
                            *)
                                if [ -n "$pdir" ]; then
                                    stack[$depth]="$pdir"
                                    depth=$((depth + 1))
                                fi
                                break
                                ;;
                        esac
                    done
                fi

                rem="$target"
                went_outside=0
                way_paths=()
                while true; do
                    case "$rem" in
                        */*)
                            piece=${rem%%/*}
                            rem=${rem#*/}
                            has_more=1
                            ;;
                        *)
                            piece="$rem"
                            rem=""
                            has_more=0
                            ;;
                    esac
                    if [ -z "$piece" ] || [ "$piece" = "." ]; then
                        :
                    elif [ "$piece" = ".." ]; then
                        if [ "$depth" -eq 0 ]; then
                            went_outside=1
                            break
                        fi
                        depth=$((depth - 1))
                    else
                        stack[$depth]="$piece"
                        depth=$((depth + 1))
                        if [ "$has_more" -eq 1 ]; then
                            cur_path="${stack[0]}"
                            for ((i = 1; i < depth; i++)); do
                                cur_path="${cur_path}/${stack[$i]}"
                            done
                            way_paths+=("$cur_path")
                        fi
                    fi
                    [ "$has_more" -eq 1 ] || break
                done

                # A link on the way leads somewhere else than its text says, so the index is asked before "outside" counts.
                resolved=""
                if [ "$went_outside" -eq 0 ] && [ "$depth" -gt 0 ]; then
                    resolved="${stack[0]}"
                    for ((i = 1; i < depth; i++)); do
                        resolved="${resolved}/${stack[$i]}"
                    done
                fi

                q_paths=()
                for wp in ${way_paths[@]+"${way_paths[@]}"}; do
                    dup=0
                    for qp in ${q_paths[@]+"${q_paths[@]}"}; do
                        [ "$qp" = "$wp" ] && { dup=1; break; }
                    done
                    [ "$dup" -eq 1 ] || q_paths+=("$wp")
                done
                if [ -n "$resolved" ]; then
                    dup=0
                    for qp in ${q_paths[@]+"${q_paths[@]}"}; do
                        [ "$qp" = "$resolved" ] && { dup=1; break; }
                    done
                    [ "$dup" -eq 1 ] || q_paths+=("$resolved")
                fi

                through_link=0
                in_index=0
                in_submodule=0
                if [ "${#q_paths[@]}" -gt 0 ]; then
                    q_specs=()
                    for qp in "${q_paths[@]}"; do
                        q_specs+=(":(top,literal)$qp")
                    done
                    ls_saw_end=0
                    while IFS= read -r -d '' ls_rec; do
                        if [ "$ls_rec" = "END" ]; then
                            ls_saw_end=1
                            break
                        fi
                        ls_mode=${ls_rec%% *}
                        ls_path=${ls_rec#*$'\t'}
                        if [ "$ls_mode" = "120000" ]; then
                            for wp in ${way_paths[@]+"${way_paths[@]}"}; do
                                if [ "$ls_path" = "$wp" ]; then
                                    through_link=1
                                    break
                                fi
                            done
                        fi
                        if [ -n "$resolved" ]; then
                            if [ "$ls_mode" = "160000" ]; then
                                if [ "$ls_path" = "$resolved" ]; then
                                    in_submodule=1
                                else
                                    case "$resolved" in
                                        "$ls_path"/*) in_submodule=1 ;;
                                    esac
                                fi
                            fi
                            if [ "$ls_path" = "$resolved" ]; then
                                if [ "$has_trailing_slash" -eq 0 ] || [ "$ls_mode" = "160000" ]; then
                                    in_index=1
                                fi
                            else
                                case "$ls_path" in
                                    "$resolved"/*) in_index=1 ;;
                                esac
                            fi
                        fi
                    done < <(cc_git ls-files --full-name --stage -z -- "${q_specs[@]}" 2>/dev/null && printf 'END\0')

                    if [ "$ls_saw_end" -ne 1 ]; then
                        cannot_judge "could not check index for target of staged symlink $path (git ls-files)"
                        return 0
                    fi
                fi

                if [ "$through_link" -eq 1 ]; then
                    note_lines="${note_lines}  ${path} (target goes through another link in the index)"$'\n'
                elif [ "$went_outside" -eq 1 ]; then
                    block_reason="points outside the repository"
                elif [ -z "$resolved" ] || [ "$in_index" -eq 1 ] || [ "$in_submodule" -eq 1 ]; then
                    :
                else
                    check_target="$resolved"
                    [ "$has_trailing_slash" -eq 0 ] || check_target="${resolved}/"
                    ci_rc=0
                    ci_err=$(LC_ALL=C cc_git -C "$repo_top" check-ignore --no-index -q -- "./$check_target" 2>&1) || ci_rc=$?
                    case "$ci_err" in *"unable to access"*) ci_rc=128 ;; esac
                    if [ "$ci_rc" -eq 0 ]; then
                        block_reason="target is ignored by git"
                    elif [ "$ci_rc" -eq 1 ]; then
                        note_lines="${note_lines}  ${path} (target is not in the index)"$'\n'
                    else
                        cannot_judge "git check-ignore failed for target of staged symlink $path"
                        return 0
                    fi
                fi
            fi
        fi

        if [ -n "$block_reason" ]; then
            blocked_lines="${blocked_lines}  ${path} (${block_reason})"$'\n'
            printf -v block_summary ' %q' "$path"
            blocked_paths="$blocked_paths$block_summary"
        fi
    done < <(cc_git diff --cached --no-renames --diff-filter=d --raw --no-abbrev -z 2>/dev/null && printf 'END\0')

    if [ "$saw_end" -ne 1 ]; then
        cannot_judge "could not list staged files (git diff --cached --raw)"
        return 0
    fi

    if [ -n "$blocked_lines" ]; then
        if [ "$LINKS_ONLY" = true ]; then
            PROJECT_ROOT=$repo_top
            preflight_project_checks || return 0
        fi
        block_summary="Staged symlinks:"$'\n'"${blocked_lines%$'\n'}"
        if cc_warn privatePaths "" "$block_summary"; then
            if [ -n "$note_lines" ]; then
                cc_notice "Notice: Staged symlinks:"$'\n'"${note_lines%$'\n'}"
            fi
            return 0
        fi
        echo "" >&2
        echo "BLOCKED: Staged symlinks:" >&2
        printf '%s' "$blocked_lines" >&2
        echo "" >&2
        echo "Fix, from the top folder: git --literal-pathspecs reset -q --$blocked_paths" >&2
        echo "" >&2
        if [ -n "$note_lines" ]; then
            if [ "$MODE" = "hook" ] && [ "$IS_SESSION" != true ]; then
                cc_notice "Notice: Staged symlinks:"$'\n'"${note_lines%$'\n'}"
            else
                printf 'Notice: Staged symlinks:\n%s\n' "${note_lines%$'\n'}" >&2
            fi
        fi
        handle_finding symlink 1 ""
    elif [ -n "$note_lines" ]; then
        cc_notice "Notice: Staged symlinks:"$'\n'"${note_lines%$'\n'}"
    fi
    return 0
}

# Parse one unified -U0 staged diff stream into hunk arrays and bare added lines (no prefixes).
# Arguments: ONLY_MODE (0|1) ONLY_MASK FILE_BASE [EXTRA_GIT_DIFF_ARGS...]
cc_parse_diff() {
    local only_mode="$1" only_mask="$2" file_base="$3"
    shift 3
    local raw="" rc=0
    raw=$(
        cc_git diff --cached -U0 --src-prefix=a/ --dst-prefix=b/ "$@" 2>/dev/null |
        LC_ALL=C awk -v only_mode="$only_mode" -v only_mask="$only_mask" -v out_base="$CC_DIFF_OUT_N" -v file_base="$file_base" '
            BEGIN {
                file_idx = 0; prev_hdr = ""; prev_del = 0; in_hunk = 0; cur_want = 0
                hunk_n = 0; out_n = 0
            }
            in_hunk && !/^[+\\-]/ { in_hunk = 0 }
            !in_hunk && /^diff --git / {
                if (prev_del && $0 == prev_hdr) { prev_del = 0 }
                else { file_idx++; prev_hdr = $0; prev_del = 0 }
                next
            }
            !in_hunk && /^deleted file mode / { prev_del = 1; next }
            !in_hunk && /^@@ -[0-9]+(,[0-9]+)? \+[0-9]+(,[0-9]+)? @@/ {
                s = $0
                sub(/^@@ -[0-9]+(,[0-9]+)? \+/, "", s)
                sub(/ @@.*$/, "", s)
                if (index(s, ",") > 0) {
                    split(s, p, ",")
                    lno = p[1] + 0; cnt = p[2] + 0
                } else {
                    lno = s + 0; cnt = 1
                }
                in_hunk = 1
                if (cnt > 0 && (!only_mode || substr(only_mask, file_idx, 1) == "1")) {
                    cur_want = 1
                    hunk_n++
                    h_out[hunk_n] = out_base + out_n + 1
                    h_cnt[hunk_n] = 0
                    h_file[hunk_n] = file_base + file_idx
                    h_line[hunk_n] = lno
                } else {
                    cur_want = 0
                }
                next
            }
            in_hunk && /^\+/ {
                if (cur_want) {
                    line = substr($0, 2)
                    sub(/\r$/, "", line)
                    out_n++
                    lines[out_n] = line
                    h_cnt[hunk_n]++
                }
                next
            }
            END {
                size = 0
                for (i = 1; i <= hunk_n; i++) {
                    h[i] = " " h_out[i] ":" h_cnt[i] ":" h_file[i] ":" h_line[i]
                    size += length(h[i])
                }
                print out_n " " size
                for (i = 1; i <= hunk_n; i++)
                    printf "%s", h[i]
                print ""
                for (i = 1; i <= out_n; i++)
                    print lines[i]
                printf "x"
            }'
        local g_rc=${PIPESTATUS[0]} a_rc=${PIPESTATUS[1]}
        [ "$g_rc" -eq 0 ] && [ "$a_rc" -eq 0 ] || exit 1
    ) || rc=$?
    if [ "$rc" -ne 0 ]; then
        return 1
    fi
    raw=${raw%x}
    # The first line says how many lines follow and how long the list of hunks is, which is cut by its length:
    # a pattern looks at the whole rest from every place, a minute for 10,000 hunks.
    local hdr=${raw%%$'\n'*}
    raw=${raw#*$'\n'}
    local added_cnt=${hdr%% *} hdr_size=${hdr#* }
    CC_HUNKS="$CC_HUNKS${raw:0:$hdr_size}"
    raw=${raw:$((hdr_size + 1))}
    if [ "$added_cnt" -gt 0 ]; then
        raw=${raw%$'\n'}
        if [ "$CC_DIFF_OUT_N" -eq 0 ]; then
            CC_DIFF_LINES="$raw"
        else
            CC_DIFF_LINES="${CC_DIFF_LINES}"$'\n'"$raw"
        fi
        CC_DIFF_OUT_N=$((CC_DIFF_OUT_N + added_cnt))
    fi
    return 0
}

# Look up 1-based output line number $1 in CC_H_* arrays; sets CC_LK_FILE_IDX and CC_LK_FILE_LINE.
cc_lookup_hunk() {
    # The list is split at the first look, by the shell in one go: a commit without a finding does without it.
    if [ -n "$CC_HUNKS" ]; then
        local IFS=' ' htok _r
        for htok in $CC_HUNKS; do
            CC_H_OUT+=("${htok%%:*}"); _r=${htok#*:}
            CC_H_CNT+=("${_r%%:*}"); _r=${_r#*:}
            CC_H_FILE+=("${_r%%:*}")
            CC_H_LINE+=("${_r#*:}")
        done
        CC_HUNKS=""
    fi
    local target="$1" lo=0 hi=$((${#CC_H_OUT[@]} - 1)) mid h_start h_end
    CC_LK_FILE_IDX=0
    CC_LK_FILE_LINE=0
    while [ "$lo" -le "$hi" ]; do
        mid=$(((lo + hi) / 2))
        h_start=${CC_H_OUT[$mid]}
        h_end=$((h_start + CC_H_CNT[$mid] - 1))
        if [ "$target" -lt "$h_start" ]; then
            hi=$((mid - 1))
        elif [ "$target" -gt "$h_end" ]; then
            lo=$((mid + 1))
        else
            CC_LK_FILE_IDX=${CC_H_FILE[$mid]}
            CC_LK_FILE_LINE=$((CC_H_LINE[$mid] + target - h_start))
            return 0
        fi
    done
    return 1
}

# Read all staged added lines once (for .meta/, local paths, and staged credentials).
# Names come from --numstat -z; files git marks '-' are inspected in the index (NUL in first 8000 bytes => binary,
# else re-diffed whole commit with --text for those files only).
read_staged_diff() {
    CC_FILES=("")
    CC_EXEMPT=(1)
    CC_HUNKS=""
    CC_H_OUT=()
    CC_H_CNT=()
    CC_H_FILE=()
    CC_H_LINE=()
    CC_DIFF_LINES=""
    CC_DIFF_OUT_N=0
    CC_ANY_NONEXEMPT=0

    local -a text_retry=()
    local saw_end=0 rec added rest deleted path _old idx_entry idx_rc nul_cnt nul_rc
    while IFS= read -r -d '' rec; do
        if [ "$rec" = "END" ]; then
            saw_end=1
            break
        fi
        added=${rec%%$'\t'*}
        rest=${rec#*$'\t'}
        deleted=${rest%%$'\t'*}
        path=${rest#*$'\t'}
        if [ -z "$path" ]; then
            IFS= read -r -d '' _old || break
            IFS= read -r -d '' path || break
        fi
        CC_FILES+=("$path")
        if ff_credential_exempt "$path"; then
            CC_EXEMPT+=(1)
        else
            CC_EXEMPT+=(0)
            CC_ANY_NONEXEMPT=1
        fi
        if [ "$added" = "-" ]; then
            idx_rc=0
            idx_entry=$(
                set -o pipefail
                cc_git ls-files -z --full-name --stage -- ":(top,literal)$path" 2>/dev/null | tr '\0' '\n'
            ) || idx_rc=$?
            if [ "$idx_rc" -ne 0 ]; then
                cannot_judge "could not check index for $path (git ls-files)"
                return 1
            fi
            [ "${idx_entry#*$'\t'}" = "$path" ] || continue
            case "$idx_entry" in 160000*) continue ;; esac
            nul_rc=0
            nul_cnt=$(
                cc_git cat-file blob ":0:$path" 2>/dev/null | head -c 8000 | LC_ALL=C tr -dc '\000' | wc -c | tr -d ' '
                local g_rc=${PIPESTATUS[0]} t_rc=${PIPESTATUS[2]} w_rc=${PIPESTATUS[3]}
                if [ "$g_rc" -ne 0 ] && [ "$g_rc" -ne 141 ]; then exit 2; fi
                [ "$t_rc" -eq 0 ] && [ "$w_rc" -eq 0 ] || exit 2
            ) || nul_rc=$?
            if [ "$nul_rc" -ne 0 ]; then
                cannot_judge "could not inspect staged blob for $path"
                return 1
            fi
            if [ "${nul_cnt:-0}" -eq 0 ]; then
                text_retry+=("$path")
            fi
        fi
    done < <(cc_git diff --cached --numstat -z 2>/dev/null && printf 'END\0')

    if [ "$saw_end" -ne 1 ]; then
        cannot_judge "could not read staged diff (git diff --cached --numstat)"
        return 1
    fi
    [ "${#CC_FILES[@]}" -gt 1 ] || return 0

    if ! cc_parse_diff 0 "" 0; then
        cannot_judge "could not read staged diff (git diff --cached)"
        return 1
    fi

    if [ "${#text_retry[@]}" -gt 0 ]; then
        local file_base=$((${#CC_FILES[@]} - 1)) mask="" rp want
        saw_end=0
        while IFS= read -r -d '' rec; do
            if [ "$rec" = "END" ]; then
                saw_end=1
                break
            fi
            added=${rec%%$'\t'*}
            rest=${rec#*$'\t'}
            deleted=${rest%%$'\t'*}
            path=${rest#*$'\t'}
            if [ -z "$path" ]; then
                IFS= read -r -d '' _old || break
                IFS= read -r -d '' path || break
            fi
            CC_FILES+=("$path")
            if ff_credential_exempt "$path"; then
                CC_EXEMPT+=(1)
            else
                CC_EXEMPT+=(0)
                CC_ANY_NONEXEMPT=1
            fi
            want=0
            for rp in "${text_retry[@]}"; do
                if [ "$rp" = "$path" ]; then
                    want=1
                    break
                fi
            done
            mask="${mask}${want}"
        done < <(cc_git diff --cached --text --numstat -z 2>/dev/null && printf 'END\0')
        if [ "$saw_end" -ne 1 ]; then
            cannot_judge "could not read staged text diff (git diff --cached --text --numstat)"
            return 1
        fi
        if ! cc_parse_diff 1 "$mask" "$file_base" --text; then
            cannot_judge "could not read staged text diff (git diff --cached --text)"
            return 1
        fi
    fi
    return 0
}

# Check staged added lines of non-exempt files against credentialPatterns from staged ff.config.json
# (or folder ff.config.json when absent from index or a symlink in the index).
check_staged_credentials() {
    local idx_entry="" idx_rc=0 cfg="${FF_CONFIG:-$PROJECT_ROOT/ff.config.json}"
    local tmp_cfg="" cred_patterns="" pat_rc=0
    idx_entry=$(
        set -o pipefail
        cc_git ls-files -z --full-name --stage -- ":(top,literal)ff.config.json" 2>/dev/null | tr '\0' '\n'
    ) || idx_rc=$?
    if [ "$idx_rc" -ne 0 ]; then
        cannot_judge "could not check index for ff.config.json (git ls-files)"
        return 0
    fi

    if [ "${idx_entry#*$'\t'}" = "ff.config.json" ]; then
        case "$idx_entry" in
            120000*)
                if [ ! -f "$cfg" ] || [ ! -r "$cfg" ] || ! jq -es 'length == 1 and (.[0] | type) == "object"' "$cfg" >/dev/null 2>&1; then
                    cannot_judge "ff.config.json is a link in the index whose target cannot be read"
                    return 0
                fi
                cred_patterns=$(set -o pipefail; FF_CONFIG="$cfg" ff_credential_patterns) || pat_rc=$?
                if [ "$pat_rc" -ne 0 ]; then
                    cannot_judge "ff.config.json has invalid credentialPatterns"
                    return 0
                fi
                ;;
            *)
                tmp_cfg=$(mktemp 2>/dev/null) || { cannot_judge "could not create temporary file for staged ff.config.json"; return 0; }
                if ! cc_git cat-file blob ":ff.config.json" >"$tmp_cfg" 2>/dev/null; then
                    rm -f "$tmp_cfg"
                    cannot_judge "could not read staged ff.config.json from the index"
                    return 0
                fi
                if ! jq -es 'length == 1 and (.[0] | type) == "object"' "$tmp_cfg" >/dev/null 2>&1; then
                    rm -f "$tmp_cfg"
                    cannot_judge "staged ff.config.json is not readable JSON"
                    return 0
                fi
                cred_patterns=$(set -o pipefail; FF_CONFIG="$tmp_cfg" ff_credential_patterns) || pat_rc=$?
                rm -f "$tmp_cfg"
                if [ "$pat_rc" -ne 0 ]; then
                    cannot_judge "staged ff.config.json has invalid credentialPatterns"
                    return 0
                fi
                ;;
        esac
    elif [ -f "$cfg" ]; then
        cred_patterns=$(set -o pipefail; FF_CONFIG="$cfg" ff_credential_patterns) || pat_rc=$?
        if [ "$pat_rc" -ne 0 ]; then
            cannot_judge "ff.config.json has invalid credentialPatterns"
            return 0
        fi
    fi

    local -a pp=() pn=() px=() pf=() ci_args=() cs_args=() all_pat_args=() all_excl_args=()
    local row pat rest name excl flag n=0
    if [ -n "$cred_patterns" ]; then
        while IFS= read -r row; do
            [ -n "$row" ] || continue
            pat=${row%%$'\t'*}
            [ -n "$pat" ] || continue
            rest=${row#*$'\t'}
            name=${rest%%$'\t'*}
            excl=${rest#*$'\t'}
            if ff_pattern_has_upper "$pat"; then
                flag=""
                cs_args+=(-e "$pat")
            else
                flag="-i"
                ci_args+=(-e "$pat")
            fi
            pp+=("$pat"); pn+=("$name"); px+=("$excl"); pf+=("$flag")
            all_pat_args+=(-e "$pat")
            [ -z "$excl" ] || all_excl_args+=(-e "$excl")
            n=$((n + 1))
        done < <(printf '%s\n' "$cred_patterns")
    fi

    # Pre-validate all project patterns and exclusions on empty text first (catches invalid regex even without hits or with SKIP).
    if [ "$n" -gt 0 ]; then
        local vrc=0
        printf '' | LC_ALL=C grep -a -q -E "${all_pat_args[@]}" 2>/dev/null || vrc=$?
        if [ "$vrc" -gt 1 ]; then
            cannot_judge "grep -E rejected a pattern in credentialPatterns"
            return 0
        fi
        if [ "${#all_excl_args[@]}" -gt 0 ]; then
            vrc=0
            printf '' | LC_ALL=C grep -a -q -i -E "${all_excl_args[@]}" 2>/dev/null || vrc=$?
            if [ "$vrc" -gt 1 ]; then
                cannot_judge "grep -E rejected an exclusion in credentialPatterns"
                return 0
            fi
        fi
    fi

    [ "$CC_ANY_NONEXEMPT" -eq 1 ] && [ -n "$CC_DIFF_LINES" ] || return 0

    local i pat_hits hit out_lno line_text mrc f_entry grc=0 f_seq=0
    local marked_seen=$'\n' finding_seen=$'\n' form_names_seen=$'\n'
    local form_name_cnt=0 first_form_name=""
    local -a marked_recs=() finding_recs=()

    if [ "$n" -gt 0 ]; then
        # Whole-text pre-scan (1 grep for case-insensitive patterns, 1 for case-sensitive patterns).
        local ci_hit=0 cs_hit=0
        if [ "${#ci_args[@]}" -gt 0 ]; then
            cc_grep "$CC_DIFF_LINES" "grep failed while checking staged credentials" -c -i -E "${ci_args[@]}"
            grc=$?
            [ "$grc" -ne 2 ] || return 0
            [ "$grc" -ne 0 ] || ci_hit=1
        fi
        if [ "${#cs_args[@]}" -gt 0 ]; then
            cc_grep "$CC_DIFF_LINES" "grep failed while checking staged credentials" -c -E "${cs_args[@]}"
            grc=$?
            [ "$grc" -ne 2 ] || return 0
            [ "$grc" -ne 0 ] || cs_hit=1
        fi

        # Line-by-line lookup only for pattern group(s) with a candidate hit.
        if [ "$ci_hit" -ne 0 ] || [ "$cs_hit" -ne 0 ]; then
            for ((i = 0; i < n; i++)); do
                if [ -n "${pf[$i]}" ] && [ "$ci_hit" -eq 0 ]; then continue; fi
                if [ -z "${pf[$i]}" ] && [ "$cs_hit" -eq 0 ]; then continue; fi
                if [ -n "${pf[$i]}" ]; then
                    cc_grep "$CC_DIFF_LINES" "grep failed while checking credential pattern '${pn[$i]}'" -n -i -E -e "${pp[$i]}"
                else
                    cc_grep "$CC_DIFF_LINES" "grep failed while checking credential pattern '${pn[$i]}'" -n -E -e "${pp[$i]}"
                fi
                grc=$?
                [ "$grc" -ne 2 ] || return 0
                [ "$grc" -eq 0 ] || continue
                pat_hits="$CC_OUT"
                while IFS= read -r hit; do
                    [ -n "$hit" ] || continue
                    out_lno=${hit%%:*}
                    line_text=${hit#*:}
                    cc_lookup_hunk "$out_lno" || continue
                    [ "${CC_EXEMPT[$CC_LK_FILE_IDX]}" -eq 0 ] || continue
                    mrc=0
                    ff_credential_line_match "$line_text" "${pp[$i]}" "${px[$i]}" "${pf[$i]}" || mrc=$?
                    if [ "$mrc" -ge 2 ]; then
                        cannot_judge "grep failed while checking credential pattern '${pn[$i]}'"
                        return 0
                    fi
                    [ "$mrc" -eq 0 ] || continue
                    case "$line_text" in
                        *ff-allow-credential*)
                            case "$marked_seen" in *$'\n'"$out_lno"$'\n'*) continue ;; esac
                            marked_seen="${marked_seen}${out_lno}"$'\n'
                            marked_recs+=("${out_lno}"$'\t'"${CC_FILES[$CC_LK_FILE_IDX]}:${CC_LK_FILE_LINE}")
                            ;;
                        *)
                            f_entry="${out_lno}:${pn[$i]}"
                            case "$finding_seen" in *$'\n'"$f_entry"$'\n'*) continue ;; esac
                            finding_seen="${finding_seen}${f_entry}"$'\n'
                            f_seq=$((f_seq + 1))
                            finding_recs+=("${out_lno}"$'\t'"${f_seq}"$'\t'"${pn[$i]}"$'\t'"${CC_FILES[$CC_LK_FILE_IDX]}:${CC_LK_FILE_LINE}")
                            ;;
                    esac
                done < <(printf '%s\n' "$pat_hits")
            done
        fi
    fi

    # Built-in key forms (after the project's rows, skipping names the project defines; exact case in bytes).
    local form_rows=""
    form_rows=$(ff_credential_forms "$cred_patterns")
    if [ -n "$form_rows" ]; then
        local -a fp=() fn=() f_args=()
        while IFS= read -r row; do
            [ -n "$row" ] || continue
            pat=${row%%$'\t'*}
            [ -n "$pat" ] || continue
            name=${row#*$'\t'}
            fp+=("$pat"); fn+=("$name")
            f_args+=(-e "$pat")
        done < <(printf '%s\n' "$form_rows")
        if [ "${#fp[@]}" -gt 0 ]; then
            cc_grep "$CC_DIFF_LINES" "grep failed while checking staged credentials" -n -E "${f_args[@]}"
            grc=$?
            [ "$grc" -ne 2 ] || return 0
            if [ "$grc" -eq 0 ]; then
                pat_hits="$CC_OUT"
                # Only the rows that hit somewhere in the text are tried on each line, in the order of the table.
                local -a live=()
                for ((i = 0; i < ${#fp[@]}; i++)); do
                    cc_grep "$CC_DIFF_LINES" "grep failed while checking credential pattern '${fn[$i]}'" -c -E -e "${fp[$i]}"
                    grc=$?
                    [ "$grc" -ne 2 ] || return 0
                    [ "$grc" -ne 0 ] || live+=("$i")
                done
                while IFS= read -r hit; do
                    [ -n "$hit" ] || continue
                    out_lno=${hit%%:*}
                    line_text=${hit#*:}
                    cc_lookup_hunk "$out_lno" || continue
                    [ "${CC_EXEMPT[$CC_LK_FILE_IDX]}" -eq 0 ] || continue
                    for i in ${live[@]+"${live[@]}"}; do
                        mrc=0
                        ff_credential_line_match "$line_text" "${fp[$i]}" "" "" || mrc=$?
                        if [ "$mrc" -ge 2 ]; then
                            cannot_judge "grep failed while checking credential pattern '${fn[$i]}'"
                            return 0
                        fi
                        [ "$mrc" -eq 0 ] || continue
                        case "$line_text" in
                            *ff-allow-credential*)
                                case "$marked_seen" in *$'\n'"$out_lno"$'\n'*) ;;
                                    *)
                                        marked_seen="${marked_seen}${out_lno}"$'\n'
                                        marked_recs+=("${out_lno}"$'\t'"${CC_FILES[$CC_LK_FILE_IDX]}:${CC_LK_FILE_LINE}")
                                        ;;
                                esac
                                ;;
                            *)
                                f_entry="${out_lno}:${fn[$i]}"
                                case "$finding_seen" in *$'\n'"$f_entry"$'\n'*) ;;
                                    *)
                                        finding_seen="${finding_seen}${f_entry}"$'\n'
                                        f_seq=$((f_seq + 1))
                                        finding_recs+=("${out_lno}"$'\t'"${f_seq}"$'\t'"${fn[$i]}"$'\t'"${CC_FILES[$CC_LK_FILE_IDX]}:${CC_LK_FILE_LINE}")
                                        case "$form_names_seen" in
                                            *$'\n'"${fn[$i]}"$'\n'*) ;;
                                            *)
                                                form_names_seen="${form_names_seen}${fn[$i]}"$'\n'
                                                form_name_cnt=$((form_name_cnt + 1))
                                                [ -n "$first_form_name" ] || first_form_name="${fn[$i]}"
                                                ;;
                                        esac
                                        ;;
                                esac
                                ;;
                        esac
                        break
                    done
                done < <(printf '%s\n' "$pat_hits")
            fi
        fi
    fi

    # Emit one stderr line and one event per ff-allow-credential marked line.
    if [ "${#marked_recs[@]}" -gt 0 ]; then
        local mrec mloc
        while IFS= read -r mrec; do
            [ -n "$mrec" ] || continue
            mloc=${mrec#*$'\t'}
            echo "ff-allow-credential: $mloc" >&2
            if [ "$MODE" = "hook" ]; then
                EV_CHECK+=("credential")
                EV_TIER+=("2")
                EV_REASON+=("ff-allow-credential")
            fi
        done < <(printf '%s\n' "${marked_recs[@]}" | LC_ALL=C sort -n -t $'\t' -k1,1)
    fi

    if [ "${#finding_recs[@]}" -gt 0 ]; then
        echo "" >&2
        echo "BLOCKED: Possible credential in staged changes" >&2
        echo "" >&2
        local total_places=0 shown=0 frec flno _r fname floc cur_lno="" cur_loc="" cur_names="" cred_summary="Possible credential in staged changes:"
        while IFS= read -r frec; do
            [ -n "$frec" ] || continue
            flno=${frec%%$'\t'*}
            _r=${frec#*$'\t'}
            _r=${_r#*$'\t'}
            fname=${_r%%$'\t'*}
            floc=${_r#*$'\t'}
            if [ "$flno" = "$cur_lno" ]; then
                cur_names="${cur_names}, ${fname}"
            else
                if [ -n "$cur_lno" ]; then
                    total_places=$((total_places + 1))
                    if [ "$shown" -lt 10 ]; then
                        echo "  ${cur_loc} (${cur_names})" >&2
                        cred_summary="$cred_summary"$'\n'"  ${cur_loc} (${cur_names})"
                        shown=$((shown + 1))
                    fi
                fi
                cur_lno="$flno"
                cur_loc="$floc"
                cur_names="$fname"
            fi
        done < <(printf '%s\n' "${finding_recs[@]}" | LC_ALL=C sort -n -t $'\t' -k1,1 -k2,2)
        if [ -n "$cur_lno" ]; then
            total_places=$((total_places + 1))
            if [ "$shown" -lt 10 ]; then
                echo "  ${cur_loc} (${cur_names})" >&2
                cred_summary="$cred_summary"$'\n'"  ${cur_loc} (${cur_names})"
                shown=$((shown + 1))
            fi
        fi
        if [ "$total_places" -gt 10 ]; then
            echo "  ... and $((total_places - 10)) more" >&2
            cred_summary="$cred_summary"$'\n'"  ... and $((total_places - 10)) more"
        fi
        echo "" >&2
        echo "Use environment variables instead of hardcoded credentials." >&2
        echo "For a single false positive, add ff-allow-credential on that line (e.g. in a comment)." >&2
        echo "Override for this commit: SKIP_CREDENTIAL_SCAN=true git commit ..." >&2
        if [ "$form_name_cnt" -eq 1 ]; then
            echo "A row named '$first_form_name' in credentialPatterns of ff.config.json takes this form's place." >&2
        elif [ "$form_name_cnt" -gt 1 ]; then
            echo "A row of that name in credentialPatterns of ff.config.json takes the form's place." >&2
        fi
        echo "" >&2
        handle_finding credential 2 SKIP_CREDENTIAL_SCAN "$cred_summary"
    fi
    return 0
}

# ============================================
# PROJECT COMMIT-TIME CHECKS
# ============================================

run_project_checks() {
    local rc=0

    # ============================================
    # EPHEMERAL BRANCH WARNING
    # ============================================
    # Warn when committing to branches that look like validation/headless runs.
    # These branches should not accumulate feature work — commit to main instead.
    local current_branch
    current_branch=$(cc_git symbolic-ref --short -q HEAD || echo "")
    case "$current_branch" in
        validation-*|headless-*|uber-val-*|fresh-install-*)
            echo "" >&2
            echo "EPHEMERAL BRANCH: $current_branch" >&2
            echo "" >&2
            echo "You are committing to what looks like a validation/test branch." >&2
            echo "If this is feature work, switch to main first:" >&2
            echo "" >&2
            echo "  git stash && git checkout main && git stash pop" >&2
            echo "" >&2
            echo "If this commit is intentionally on this branch, proceed." >&2
            echo "" >&2
            ;;
    esac

    # ============================================
    # COVERAGE REGRESSION GUARDRAIL (BLOCKING)
    # ============================================
    # Prevents agents from deleting tests or reducing coverage.
    # Two checks: (1) test file deletion detection (instant, always runs),
    # (2) coverage baseline comparison (instant, runs if baseline exists).
    # A report or baseline that cannot be read cannot be judged.
    local baseline_file="$PROJECT_ROOT/.coverage-baseline.json"
    local current_coverage="$PROJECT_ROOT/coverage/coverage-summary.json" coverage_file

    # Always check both; in guard mode exported SKIP_COVERAGE_CHECK=true tells, logs, and passes.
    # In hook mode a session cannot lift tier 1.
    # Check 1: Detect test file deletions in staged changes
    local deleted_names="" dn_rc=0 deleted_tests="" deleted_count
    deleted_names=$(cc_git diff --cached --name-only --diff-filter=D 2>/dev/null) || dn_rc=$?
    if [ "$dn_rc" -ne 0 ]; then
        cannot_judge "could not list deleted staged files (git diff --cached --diff-filter=D)"
        return 0
    fi
    cc_grep "$deleted_names" "grep failed while checking deleted tests" -E '(\.(test|spec)\.(js|ts|py)|(^"?|/)test_[^/]+\.py|(^"?|/)[^/"][^/]*_test\.py)"?$'
    rc=$?
    [ "$rc" -ne 2 ] || return 0
    if [ "$rc" -eq 0 ]; then
        deleted_tests="$CC_OUT"
        deleted_count=$(printf '%s\n' "$deleted_tests" | wc -l | tr -d ' ')
        local deleted_summary="$deleted_count test file(s) being deleted:"$'\n'"$(printf '%s\n' "$deleted_tests" | head -10)"
        if ! cc_warn qualityChecks SKIP_COVERAGE_CHECK "$deleted_summary"; then
            echo "" >&2
            echo "BLOCKED: $deleted_count test file(s) being deleted" >&2
            echo "" >&2
            printf '%s\n' "$deleted_tests" | head -10 >&2
            echo "" >&2
            echo "Test files should not be deleted without explicit approval." >&2
            if [ "$MODE" = "hook" ]; then
                echo "SKIP_COVERAGE_CHECK is ignored in a session; a person makes this commit in a terminal." >&2
            elif [ "$INLINE_SKIP_COVERAGE" = true ]; then
                echo "SKIP_COVERAGE_CHECK has no effect in front of the command; a person makes this commit in a terminal." >&2
            else
                echo "A person makes this commit in a terminal." >&2
            fi
            echo "" >&2
            handle_finding deleted_tests 1 SKIP_COVERAGE_CHECK "$deleted_summary"
        fi
    fi

    # Check 2: Coverage baseline regression (if both baseline and report exist)
    if [ -f "$baseline_file" ] && [ -d "${current_coverage%/*}" ] && [ ! -x "${current_coverage%/*}" ]; then
        if [ "$MODE" = "guard" ] && [ "${SKIP_COVERAGE_CHECK:-}" = "true" ]; then
            cc_guard_lift coverage 1 SKIP_COVERAGE_CHECK "${current_coverage%/*} could not be entered: give this user access or remove it"
        else
            cannot_judge "${current_coverage%/*} could not be entered: give this user access or remove it"
            return 0
        fi
    elif [ -f "$baseline_file" ] && [ -f "$current_coverage" ]; then
        local cov_unreadable=""
        for coverage_file in "$baseline_file" "$current_coverage"; do
            if ! jq -es 'length == 1 and (.[0] | type) == "object"' "$coverage_file" >/dev/null 2>&1; then
                cov_unreadable="$coverage_file could not be read: make it again or remove it"
                break
            fi
        done
        if [ -n "$cov_unreadable" ]; then
            if [ "$MODE" = "guard" ] && [ "${SKIP_COVERAGE_CHECK:-}" = "true" ]; then
                cc_guard_lift coverage 1 SKIP_COVERAGE_CHECK "$cov_unreadable"
            else
                cannot_judge "$cov_unreadable"
                return 0
            fi
        else
            # Compare each metric -- block if any drops more than 2%
            local regression_found=false regression_details="" unreadable_details="" metric baseline_val current_val drop b_rc c_rc
            for metric in statements branches functions lines; do
                b_rc=0; c_rc=0
                baseline_val=$(jq -r ".coverage.$metric // 0" "$baseline_file" 2>/dev/null) || b_rc=$?
                current_val=$(jq -r ".total.$metric.pct // 0" "$current_coverage" 2>/dev/null) || c_rc=$?
                baseline_val=${baseline_val%$'\r'}
                current_val=${current_val%$'\r'}
                if [ "$b_rc" -ne 0 ] || [ "$c_rc" -ne 0 ]; then
                    unreadable_details="${unreadable_details}  $metric: could not be read\n"
                    continue
                fi
                drop=$(coverage_gap "$metric" "$baseline_val" "$current_val" 200)
                if [ "$drop" = "?" ]; then
                    unreadable_details="${unreadable_details}  $metric: ${current_val}% (was ${baseline_val}%, comparison failed)\n"
                elif [ -n "$drop" ]; then
                    regression_found=true
                    regression_details="${regression_details}  $metric: ${current_val}% (was ${baseline_val}%, dropped ${drop}%)\n"
                fi
            done
            if [ -n "$unreadable_details" ]; then
                if [ "$MODE" = "guard" ] && [ "${SKIP_COVERAGE_CHECK:-}" = "true" ]; then
                    cc_guard_lift coverage 1 SKIP_COVERAGE_CHECK "coverage comparison could not be read or completed:"$'\n'"$(printf "%b" "$unreadable_details")"
                else
                    cannot_judge "coverage comparison could not be read or completed" "$(printf "%b" "$unreadable_details")"
                    return 0
                fi
            elif [ "$regression_found" = true ]; then
                local regression_summary="Coverage regression detected (>2% drop):"$'\n'"$(printf "%b" "$regression_details")"
                if ! cc_warn qualityChecks SKIP_COVERAGE_CHECK "$regression_summary"; then
                    echo "" >&2
                    echo "BLOCKED: Coverage regression detected (>2% drop)" >&2
                    echo "" >&2
                    printf "%b" "$regression_details" >&2
                    echo "" >&2
                    echo "Add tests to restore coverage before committing." >&2
                    echo "To update baseline: ./scripts/save-coverage-baseline.sh" >&2
                    if [ "$MODE" = "hook" ]; then
                        echo "SKIP_COVERAGE_CHECK is ignored in a session; a person makes this commit in a terminal." >&2
                    elif [ "$INLINE_SKIP_COVERAGE" = true ]; then
                        echo "SKIP_COVERAGE_CHECK has no effect in front of the command; a person makes this commit in a terminal." >&2
                    else
                        echo "A person makes this commit in a terminal." >&2
                    fi
                    echo "" >&2
                    handle_finding coverage_regression 1 SKIP_COVERAGE_CHECK "$regression_summary"
                fi
            fi
        fi
    fi

    # Read the staged diff once for .meta/, local paths, and staged credentials.
    read_staged_diff || return 0

    # ============================================
    # META REFERENCE LEAKAGE WARNING
    # ============================================
    # Warn if staged files contain .meta/ references (potential leakage)
    # The names of the files count as well as the added lines.
    cc_grep "$(printf '%s\n' "${CC_FILES[@]}")"$'\n'"$CC_DIFF_LINES" "grep failed while checking .meta/ references" -E '\.meta/'
    rc=$?
    [ "$rc" -ne 2 ] || return 0
    if [ "$rc" -eq 0 ]; then
        echo "" >&2
        echo "WARNING: Staged changes reference .meta/" >&2
        echo "" >&2
        echo "This may indicate meta-development content leaking into shipped code." >&2
        echo "Review with: git diff --staged | grep '.meta/'" >&2
        echo "" >&2
        echo "If this is intentional documentation about the separation, proceed." >&2
        echo "" >&2
    fi

    # ============================================
    # LOCAL PATH LEAKAGE CHECK (BLOCKING)
    # ============================================
    # Block commits that ship hardcoded local directory paths.
    # Prints only file and line (never the line text, which may hold a credential).
    local local_path_hits="" lp_hit lp_places="" lp_n=0
    cc_grep "$CC_DIFF_LINES" "grep failed while checking local paths" -nE '/Users/[a-zA-Z0-9_.-]+/(workspaces|Desktop|Documents|Downloads|Library|Projects|repos|src|code|dev)/|/home/[a-zA-Z0-9_.-]+/(workspaces|Desktop|Documents|Downloads|Projects|repos|src|code|dev)/'
    rc=$?
    [ "$rc" -ne 2 ] || return 0
    if [ "$rc" -eq 0 ]; then
        local_path_hits="$CC_OUT"
        while IFS= read -r lp_hit; do
            [ -n "$lp_hit" ] || continue
            lp_n=$((lp_n + 1))
            if [ "$lp_n" -le 10 ] && cc_lookup_hunk "${lp_hit%%:*}"; then
                lp_places="${lp_places}  ${CC_FILES[$CC_LK_FILE_IDX]}:${CC_LK_FILE_LINE}"$'\n'
            fi
        done < <(printf '%s\n' "$local_path_hits")
    fi
    if [ -n "$lp_places" ]; then
        local lp_summary="Hardcoded local paths in staged changes:"$'\n'"${lp_places%$'\n'}"
        [ "$lp_n" -le 10 ] || lp_summary="$lp_summary"$'\n'"  ... and $((lp_n - 10)) more"
        if ! cc_warn privatePaths SKIP_PATH_CHECK "$lp_summary"; then
            echo "" >&2
            echo "BLOCKED: Hardcoded local paths in staged changes" >&2
            echo "" >&2
            echo "These paths won't work for other users:" >&2
            printf '%s' "$lp_places" >&2
            [ "$lp_n" -le 10 ] || echo "  ... and $((lp_n - 10)) more" >&2
            echo "" >&2
            echo "Use dynamic alternatives:" >&2
            echo '  $HOME, $PROJECT_ROOT, $(git rev-parse --show-toplevel)' >&2
            echo '  $(pwd), relative paths, or $(dirname "$0")' >&2
            echo "" >&2
            echo "Override: SKIP_PATH_CHECK=true git commit ..." >&2
            echo "" >&2
            handle_finding local_path 2 SKIP_PATH_CHECK "$lp_summary"
        fi
    fi

    # ============================================
    # STAGED CREDENTIAL CHECK (BLOCKING)
    # ============================================
    check_staged_credentials
    [ "$CANT_JUDGE" -eq 0 ] || return 0

    # Capture staged filenames once for both the registration check and the type check.
    local staged_names="" sn_rc=0
    staged_names=$(cc_git diff --cached --name-only 2>/dev/null) || sn_rc=$?
    if [ "$sn_rc" -ne 0 ]; then
        cannot_judge "could not list staged filenames (git diff --cached --name-only)"
        return 0
    fi

    # ============================================
    # META-ONLY HOOK REGISTRATION CHECK (BLOCKING)
    # ============================================
    # Block commits that register meta-only scripts as shipped hooks.
    # A meta-only script exits immediately when CLAUDE_META_MODE != true,
    # meaning it does nothing for fresh-clone users — dead code in settings.json.
    # Reads each registered script from the git index, not from the working tree.
    cc_grep "$staged_names" "grep failed while checking settings.json" -F '.claude/settings.json'
    rc=$?
    [ "$rc" -ne 2 ] || return 0
    if [ "$rc" -eq 0 ]; then
        local settings_diff="" sfd_rc=0 new_hook_files="" meta_only_hooks=""
        local hook_file hook_names in_idx idx_rc hook_content show_rc rest hook_head line_n
        settings_diff=$(cc_git diff --cached --text -- ':(top).claude/settings.json' 2>/dev/null) || sfd_rc=$?
        if [ "$sfd_rc" -ne 0 ]; then
            cannot_judge "could not read staged settings.json diff (git diff --cached -- :(top).claude/settings.json)"
            return 0
        fi
        cc_grep "$settings_diff" "grep failed while reading settings.json diff" -E '^\+.*\.sh"'
        rc=$?
        [ "$rc" -ne 2 ] || return 0
        if [ "$rc" -eq 0 ]; then
            # The words of these lines that end in .sh, by their bare names: they are looked up in .claude/hooks itself, a
            # script in a folder below it is not seen. = : and , stand in a name or between two, so both are asked for.
            new_hook_files=$(
                set -o pipefail; export LC_ALL=C
                words=$(printf '%s\n' "$CC_OUT" | tr '[:space:]"'"'"'\\;&|()<>{}$`*?' '\n') || exit 1
                { printf '%s\n' "$words"; printf '%s\n' "$words" | tr '=:,' '\n'; } |
                    sed -n -e '/[.]sh$/!d' -e 's|.*/||' -e p | sort -u
            ) || new_hook_files=""
            if [ -z "$new_hook_files" ]; then
                cannot_judge "sort failed while reading settings.json diff"
                return 0
            fi
        fi

        if [ -n "$new_hook_files" ]; then
            # Name by name, without the shell's own patterns.
            hook_names="$new_hook_files"$'\n'
            while [ -n "$hook_names" ]; do
                hook_file=${hook_names%%$'\n'*}
                hook_names=${hook_names#*$'\n'}
                # Confirm presence in the index before reading; skip if not in the index. The name is taken as it is,
                # not as a pattern, and only the entry itself counts: a folder of that name lists what lies in it.
                idx_rc=0
                # With -z git writes the name as it is, without its quotes.
                in_idx=$(
                    set -o pipefail
                    cc_git ls-files -z --full-name --stage -- ":(top,literal).claude/hooks/$hook_file" 2>/dev/null |
                        tr '\0' '\n'
                ) || idx_rc=$?
                if [ "$idx_rc" -ne 0 ]; then
                    cannot_judge "could not check index for .claude/hooks/$hook_file (git ls-files)"
                    return 0
                fi
                [ "${in_idx#*$'\t'}" = ".claude/hooks/$hook_file" ] || continue

                show_rc=0
                case "$in_idx" in
                    # The index holds only where a link points, so the script behind it is read in the folder.
                    120000*) [ -e "$PROJECT_ROOT/.claude/hooks/$hook_file" ] || continue
                        hook_content=$(cat "$PROJECT_ROOT/.claude/hooks/$hook_file" 2>/dev/null) || show_rc=$? ;;
                    *) hook_content=$(cc_git show ":.claude/hooks/$hook_file" 2>/dev/null) || show_rc=$? ;;
                esac
                if [ "$show_rc" -ne 0 ]; then
                    cannot_judge "could not read .claude/hooks/$hook_file"
                    return 0
                fi

                # Join the first 20 lines to match a meta-mode-only guard:
                #   if [ "$CLAUDE_META_MODE" != "true" ]; then exit 0; fi
                rest="$hook_content"$'\n'
                hook_head=""
                line_n=0
                while [ -n "$rest" ] && [ "$line_n" -lt 20 ]; do
                    hook_head="${hook_head}${rest%%$'\n'*} "
                    rest=${rest#*$'\n'}
                    line_n=$((line_n + 1))
                done

                cc_grep "$hook_head" "grep failed while checking $hook_file for meta-only guard" -E 'CLAUDE_META_MODE.*!=.*true.*exit 0'
                rc=$?
                [ "$rc" -ne 2 ] || return 0
                if [ "$rc" -eq 0 ]; then
                    meta_only_hooks="${meta_only_hooks}  -> ${hook_file} (exits when not in meta-mode)\n"
                fi
            done

            if [ -n "$meta_only_hooks" ]; then
                echo "" >&2
                echo "BLOCKED: Meta-only script registered as a shipped hook" >&2
                echo "" >&2
                printf "%b" "$meta_only_hooks" >&2
                echo "" >&2
                echo "Scripts that exit 0 outside meta-mode do nothing for" >&2
                echo "fresh-clone users. Don't register them in settings.json." >&2
                echo "" >&2
                echo "Override: SKIP_META_HOOK_CHECK=true git commit ..." >&2
                echo "" >&2
                handle_finding meta_hook 2 SKIP_META_HOOK_CHECK "Meta-only script registered as a shipped hook:"$'\n'"$(printf "%b" "$meta_only_hooks")"
            fi
        fi
    fi

    # ============================================
    # TYPE CHECK (BLOCKING when configured or built-in tsc 'error TS'; NOTICE for other built-in failures)
    # ============================================
    # Runs the language-appropriate type check for staged source files.
    # Configured .typeCheck.command in ff.config.json decides by exit status alone (blocking; override: SKIP_TSC_CHECK=true).
    # Built-in defaults: TypeScript (tsc) blocks on 'error TS' and notifies on other failures;
    # Go (go vet), Python (mypy), and Rust (cargo check) emit a notice on failure and never block.
    local type_check_cmd project_lang type_check_source="" type_check_out type_check_exit
    type_check_cmd=$(cc_config ".typeCheck.command" "") && project_lang=$(cc_config ".project.language" "javascript") || {
        cannot_judge "ff.config.json could not be read"
        return 0
    }

    # Tell configured commands apart from built-in defaults by where they came from, not by their text.
    if [ -n "$type_check_cmd" ]; then
        type_check_source="config"
    else
        case "$project_lang" in
            javascript|typescript)
                # Only run tsc if there are staged .ts/.tsx files and a tsconfig.json
                cc_grep "$staged_names" "grep failed while checking staged TypeScript files" -E '\.(ts|tsx)"?$'
                rc=$?; [ "$rc" -ne 2 ] || return 0
                if [ "$rc" -eq 0 ] && [ -f "$PROJECT_ROOT/tsconfig.json" ] && command -v npx &>/dev/null; then
                    type_check_cmd="npx tsc --noEmit"
                    type_check_source="builtin-tsc"
                fi
                ;;
            go)
                cc_grep "$staged_names" "grep failed while checking staged Go files" -E '\.go"?$'
                rc=$?; [ "$rc" -ne 2 ] || return 0
                if [ "$rc" -eq 0 ] && command -v go &>/dev/null; then
                    type_check_cmd="go vet ./..."
                    type_check_source="builtin"
                fi
                ;;
            python)
                cc_grep "$staged_names" "grep failed while checking staged Python files" -E '\.py"?$'
                rc=$?; [ "$rc" -ne 2 ] || return 0
                if [ "$rc" -eq 0 ] && command -v mypy &>/dev/null; then
                    type_check_cmd="mypy ."
                    type_check_source="builtin"
                fi
                ;;
            rust)
                cc_grep "$staged_names" "grep failed while checking staged Rust files" -E '\.rs"?$'
                rc=$?; [ "$rc" -ne 2 ] || return 0
                if [ "$rc" -eq 0 ] && command -v cargo &>/dev/null; then
                    type_check_cmd="cargo check"
                    type_check_source="builtin"
                fi
                ;;
        esac
    fi

    if [ -n "$type_check_cmd" ]; then
        local local_vars="" lv_rc=0
        if [ "$MODE" = "hook" ]; then
            local_vars=$(cc_git rev-parse --local-env-vars 2>/dev/null) || lv_rc=$?
            if [ "$lv_rc" -ne 0 ] || [ -z "$local_vars" ]; then
                cannot_judge "could not list git local environment variables (git rev-parse --local-env-vars)"
                return 0
            fi
        fi
        type_check_exit=0
        # The x keeps blank lines at the end of the output, which $( ) would drop: they count among the last 15.
        type_check_out=$(
            check_rc=0
            run_project_cmd "$type_check_cmd" "$local_vars" 2>&1 || check_rc=$?
            printf x
            exit "$check_rc"
        ) || type_check_exit=$?
        type_check_out=${type_check_out%x}
        type_check_out=${type_check_out%$'\n'}

        local type_check_blocked=false type_check_notice=false
        case "$type_check_source" in
            config)
                if [ "$type_check_exit" -ne 0 ]; then
                    type_check_blocked=true
                fi
                ;;
            builtin-tsc)
                cc_grep "$type_check_out" "grep failed while checking type check output" -F 'error TS'
                rc=$?
                [ "$rc" -ne 2 ] || return 0
                if [ "$rc" -eq 0 ]; then
                    type_check_blocked=true
                elif [ "$type_check_exit" -ne 0 ]; then
                    type_check_notice=true
                fi
                ;;
            builtin)
                if [ "$type_check_exit" -ne 0 ]; then
                    type_check_notice=true
                fi
                ;;
        esac

        if [ "$type_check_blocked" = true ]; then
            local tc_summary="" tc_shown=""
            if [ "$type_check_source" = "config" ]; then
                tc_summary="Type check failed (typeCheck.command in ff.config.json, status $type_check_exit)"
            else
                tc_summary="Type check failed ($type_check_cmd, status $type_check_exit)"
            fi
            if [ -n "$type_check_out" ]; then
                if [ "$type_check_source" = "builtin-tsc" ]; then
                    tc_shown=$(printf '%s\n' "$type_check_out" | head -15)
                else
                    tc_shown=$(printf '%s\n' "$type_check_out" | tail -n 15)
                fi
                tc_summary="$tc_summary"$'\n'"$tc_shown"
            fi
            # A command that could not start (126, 127) has found nothing, so the project's key does not lift it.
            case "$type_check_exit" in
                126|127) ;;
                *) cc_warn qualityChecks SKIP_TSC_CHECK "$tc_summary" && return 0 ;;
            esac
            echo "" >&2
            echo "BLOCKED: $tc_summary" >&2
            echo "" >&2
            echo "Fix type errors before committing." >&2
            echo "Override: SKIP_TSC_CHECK=true git commit ..." >&2
            echo "" >&2
            handle_finding type_check 2 SKIP_TSC_CHECK "$tc_summary"
        elif [ "$type_check_notice" = true ]; then
            local notice_out="" notice_msg=""
            notice_out=$(cc_cut_notice "$type_check_out")
            notice_msg="Notice: Built-in type check ($type_check_cmd) exited with status $type_check_exit (non-blocking)."
            if [ -n "$notice_out" ]; then
                notice_msg="$notice_msg"$'\n'"$notice_out"
            fi
            notice_msg="$notice_msg"$'\n'"To make it block commits, set typeCheck.command in ff.config.json (with any options the project needs)."
            cc_notice "$notice_msg"
        fi
    fi
}

# ============================================
# GIT HOOK STUB & INSTALLER (install / uninstall / status)
# ============================================

# Bash invoked as sh overwrites the caller's POSIXLY_CORRECT before the stub can pass it on.
emit_stub() {
    cat <<'STUBEOF'
#!/bin/bash
# ABOUTME: Feature Factory git hook stub (prepare-commit-msg) calling .claude/hooks/commit-check.sh.
# ABOUTME: 10 passes, 3 refuses a session; anything else (and 3 for a person) is damage (refuses sessions, tells people).
# $1 is the top folder. No variables: what the project exports has to reach its type check as it is.
set -- "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"
if [ ! -e "$1/.claude/hooks/commit-check.sh" ] && [ ! -L "$1/.claude/hooks/commit-check.sh" ]; then
    if ! git cat-file -e HEAD:.claude/hooks/commit-check.sh 2>/dev/null; then
        echo "commit-check: .claude/hooks/commit-check.sh is not on this branch; skipping commit checks." >&2
        exit 0
    fi
    echo "BLOCKED: .claude/hooks/commit-check.sh is missing." >&2
else
    if [ -f "$1/.claude/hooks/commit-check.sh" ] && [ -r "$1/.claude/hooks/commit-check.sh" ]; then
        # The check returns 10 on success, even when the caller exports errexit.
        set -- "$1" 0
        bash "$1/.claude/hooks/commit-check.sh" --hook "$PPID" || set -- "$1" "$?"
    else
        set -- "$1" 126
    fi
    [ "$2" != 10 ] || exit 0
    [ "$2" != 3 ] || [ "${CLAUDECODE:-}" != 1 ] || exit 1
    echo "BLOCKED: .claude/hooks/commit-check.sh is damaged (exit $2)." >&2
fi
if git cat-file -e HEAD:.claude/hooks/commit-check.sh 2>/dev/null; then
    echo "In a terminal (or with the ! prefix), from $1:" >&2
    echo "  git status" >&2
    echo "  git diff HEAD -- .claude/hooks/commit-check.sh" >&2
    echo "  git checkout HEAD -- .claude/hooks/commit-check.sh" >&2
else
    echo "From $1, copy .claude/hooks/commit-check.sh from a feature-factory checkout (and run git add .claude/hooks/commit-check.sh if it was staged)." >&2
fi
[ "${CLAUDECODE:-}" != 1 ]
STUBEOF
}

cli_inspect() {
    local proj_dir top hp hp_rc=0 hooks_rel cur_hash got_hash h
    proj_dir=$(cd "$SCRIPT_DIR/../.." && pwd -P)
    CLI_STATE=""
    CLI_REASON=""
    CLI_HOOK_DIR=""
    CLI_HOOK_FILE=""

    top=$(git -C "$proj_dir" rev-parse --show-toplevel 2>/dev/null || echo "")
    if [ -z "$top" ]; then
        CLI_STATE=blocked
        CLI_REASON="not a git repository"
        return 0
    fi
    if [ ! "$proj_dir" -ef "$top" ]; then
        CLI_STATE=blocked
        CLI_REASON="project ($proj_dir) is not the top folder of its git repository ($top)"
        return 0
    fi
    # GIT_CONFIG sends "git config" alone to another file. 1 is git's answer for a key that is not set.
    hp=$(env -u GIT_CONFIG git -C "$proj_dir" config --get core.hooksPath 2>/dev/null) || hp_rc=$?
    if [ "$hp_rc" -gt 1 ]; then
        CLI_STATE=blocked
        CLI_REASON="git could not say whether core.hooksPath is set (git config, exit $hp_rc)"
        return 0
    fi
    if [ "$hp_rc" -eq 0 ]; then
        CLI_STATE=blocked
        CLI_REASON="core.hooksPath is set (${hp:-<empty>}); leaving hooks untouched"
        return 0
    fi

    hooks_rel=$(git -C "$proj_dir" rev-parse --git-path hooks 2>/dev/null || echo "")
    if [ -z "$hooks_rel" ]; then
        CLI_STATE=blocked
        CLI_REASON="could not resolve hooks directory"
        return 0
    fi
    case "$hooks_rel" in
        /*) CLI_HOOK_DIR="$hooks_rel" ;;
        *)  CLI_HOOK_DIR="$proj_dir/$hooks_rel" ;;
    esac
    CLI_HOOK_FILE="$CLI_HOOK_DIR/prepare-commit-msg"

    if [ -L "$CLI_HOOK_FILE" ]; then
        CLI_STATE=blocked
        CLI_REASON="$CLI_HOOK_FILE is a symlink (not ours)"
        return 0
    fi
    if [ ! -e "$CLI_HOOK_FILE" ]; then
        CLI_STATE=off
        CLI_REASON="not installed"
        return 0
    fi
    if [ ! -f "$CLI_HOOK_FILE" ]; then
        CLI_STATE=blocked
        CLI_REASON="$CLI_HOOK_FILE exists and is not a regular file"
        return 0
    fi

    cur_hash=$(emit_stub | stream_sha256)
    got_hash=""
    # An empty file is nobody's stub, and its digest is also that of a stub that could not be generated.
    if [ -r "$CLI_HOOK_FILE" ] && [ -s "$CLI_HOOK_FILE" ]; then
        got_hash=$(stream_sha256 < "$CLI_HOOK_FILE")
    fi
    if [ -n "$got_hash" ] && [ "$got_hash" = "$cur_hash" ]; then
        if [ -x "$CLI_HOOK_FILE" ]; then
            CLI_STATE=on
            CLI_REASON="installed"
        else
            CLI_STATE=ours_nox
            CLI_REASON="$CLI_HOOK_FILE is ours but not executable"
        fi
        return 0
    fi
    for h in ${SHIPPED_STUB_HASHES[@]+"${SHIPPED_STUB_HASHES[@]}"}; do
        if [ -n "$got_hash" ] && [ "$got_hash" = "$h" ]; then
            CLI_STATE=ours_old
            CLI_REASON="older shipped version"
            return 0
        fi
    done
    if [ -r "$CLI_HOOK_FILE" ] && grep -F 'Feature Factory git hook stub (prepare-commit-msg)' "$CLI_HOOK_FILE" >/dev/null 2>&1; then
        CLI_STATE=blocked
        CLI_REASON="$CLI_HOOK_FILE is an edited copy of the Feature Factory hook"
    else
        CLI_STATE=blocked
        CLI_REASON="$CLI_HOOK_FILE already exists and is not ours"
    fi
}

cmd_install() {
    cli_inspect
    case "$CLI_STATE" in
        off|on|ours_old|ours_nox)
            # Whatever the umask, git has to be able to run it for this user.
            umask u=rwx
            mkdir -p "$CLI_HOOK_DIR" || exit 1
            emit_stub > "$CLI_HOOK_FILE" || exit 1
            chmod +x "$CLI_HOOK_FILE" || exit 1
            echo "on: $CLI_HOOK_FILE"
            exit 0
            ;;
        *)
            echo "Cannot install: $CLI_REASON" >&2
            exit 1
            ;;
    esac
}

cmd_uninstall() {
    cli_inspect
    case "$CLI_STATE" in
        on|ours_old|ours_nox)
            rm -f "$CLI_HOOK_FILE" || exit 1
            echo "off: $CLI_HOOK_FILE"
            exit 0
            ;;
        off)
            echo "off: $CLI_HOOK_FILE"
            exit 0
            ;;
        *)
            echo "Cannot uninstall: $CLI_REASON" >&2
            exit 1
            ;;
    esac
}

cmd_status() {
    cli_inspect
    case "$CLI_STATE" in
        on) echo "on" ;;
        ours_old) echo "on (older shipped version; run install to update)" ;;
        off) echo "off" ;;
        *) echo "blocked: $CLI_REASON" ;;
    esac
    exit 0
}

# What git's hook does: judges the commit whose git process is $2. It runs in a subshell of the entry point below, so an
# exit in here ends the judgement alone.
run_hook() {
    MODE=hook
    [ "${CLAUDECODE:-}" = "1" ] && IS_SESSION=true
    GIT_PID="${2:-}"
    PASS_OP=false
    operation "$GIT_PID"
    GIT_W=" ${W[*]} "
    GIT_EXACT="$EXACT"
    GIT_W1="${W[1]:-}"
    [ "$OP" != merge ] || ! continues || OP=commit-by-merge
    case "$OP" in
        merge|pull|cherry-pick|revert|rebase|am) PASS_OP=true ;;
        commit)
            parent_pid=$(ps -o ppid= -p "$GIT_PID" 2>/dev/null | tr -d ' ')
            if [ -n "$parent_pid" ]; then
                operation "$parent_pid"
                if [[ "$OP" = rebase || "$OP" = cherry-pick || "$OP" = revert ]]; then
                    continues || PASS_OP=true
                fi
            fi
            ;;
    esac

    if [ "$PASS_OP" = false ]; then
        # Always judge the committing worktree, ignoring inherited PROJECT_ROOT/CLAUDE_LOGS_DIR.
        WORKTREE_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
        unset PROJECT_ROOT CLAUDE_LOGS_DIR CLAUDE_META_MODE CLAUDE_META_DIR \
              CLAUDE_PENDING_ACTIONS CLAUDE_LEARNINGS CLAUDE_PLANS_DIR CLAUDE_LEARNING_DIR
        export PROJECT_ROOT="$WORKTREE_ROOT"
        export CLAUDE_PROJECT_DIR="$WORKTREE_ROOT"

        if preflight_project_checks; then
            check_symlinks
            if [ "$CANT_JUDGE" -eq 0 ]; then
                run_project_checks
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

        # Emit one structured event per finding that went through (never commit text).
        if [ "${#EV_CHECK[@]}" -gt 0 ]; then
            head_sha=$(cc_git rev-parse --verify HEAD 2>/dev/null || echo "unborn")
            # The process number tells this commit's events from an earlier one's that git gave up after the hook.
            EMIT_SESSION_ID="git-hook-$$"
            source "$SCRIPT_DIR/_emit-event.sh" 2>/dev/null
            for ((idx = 0; idx < ${#EV_CHECK[@]}; idx++)); do
                ev_payload=$(jq -nc \
                    --arg check "${EV_CHECK[$idx]}" \
                    --argjson tier "${EV_TIER[$idx]}" \
                    --arg head "$head_sha" \
                    --arg reason "${EV_REASON[$idx]}" \
                    '{check:$check, tier:$tier, head:$head, reason:$reason, mechanism:$reason}' 2>/dev/null) || ev_payload=""
                if [ -z "$ev_payload" ] || ! emit_event "bypass_used" "$ev_payload" 2>/dev/null; then
                    echo "commit-check: could not log bypass_used event for ${EV_CHECK[$idx]} (tier ${EV_TIER[$idx]}, reason ${EV_REASON[$idx]})." >&2
                fi
            done
        fi
    fi
    return 0
}

# ============================================
# ENTRYPOINT
# ============================================

MODE=""
LINKS_ONLY=false
IS_SESSION=false
CANT_JUDGE=0
CC_OUT=""
EV_CHECK=()
EV_TIER=()
EV_REASON=()
GIT_W=""
GIT_EXACT=""
GIT_W1=""
GUARD_SESSION_ID=""
INLINE_SKIP_COVERAGE=false
OV_PATH_SET=0
OV_PATH=""
OV_CRED_SET=0
OV_CRED=""
OV_META_SET=0
OV_META=""
OV_TSC_SET=0
OV_TSC=""

case "${1:-}" in
    install) cmd_install ;;
    uninstall) cmd_uninstall ;;
    status) cmd_status ;;
    --guard-links)
        LINKS_ONLY=true
        MODE=guard
        # A folder that is no repository, or no working tree, has nothing to judge.
        if wt_out=$(cc_git rev-parse --is-inside-work-tree 2>/dev/null); then
            [ "$wt_out" != true ] || check_symlinks
        elif [[ "$(LC_ALL=C cc_git rev-parse --is-inside-work-tree 2>&1)" != *"not a git repository"* ]]; then
            cannot_judge "git rev-parse --is-inside-work-tree failed"
        fi
        ;;
    --guard)
        MODE=guard
        shift
        while [ $# -gt 0 ]; do
            case "$1" in
                --session-id)
                    GUARD_SESSION_ID="${2:-}"
                    shift 2 || break ;;
                --inline-skip-coverage)
                    INLINE_SKIP_COVERAGE=true
                    shift ;;
                --ov)
                    case "${2:-}" in
                        SKIP_PATH_CHECK=*) OV_PATH_SET=1; OV_PATH="${2#*=}" ;;
                        SKIP_CREDENTIAL_SCAN=*) OV_CRED_SET=1; OV_CRED="${2#*=}" ;;
                        SKIP_META_HOOK_CHECK=*) OV_META_SET=1; OV_META="${2#*=}" ;;
                        SKIP_TSC_CHECK=*) OV_TSC_SET=1; OV_TSC="${2#*=}" ;;
                    esac
                    shift 2 || break ;;
                *) shift ;;
            esac
        done
        preflight_project_checks
        check_symlinks
        run_project_checks
        ;;
    --hook)
        # Whoever reads git's output may be gone (git commit ... 2>&1 | head -1), and a line written then ends the writer
        # by SIGPIPE. So the text is collected and printed once, in a subshell whose end changes nothing: the exit code is
        # the judgement's alone. No trap on PIPE: the pipelines in here count on it.
        hook_rc=0
        hook_text=$(run_hook "$@" 2>&1) || hook_rc=$?
        [ -z "$hook_text" ] || (printf '%s\n' "$hook_text" >&2)
        [ "$hook_rc" -eq 0 ] || exit "$hook_rc"
        ;;
    *)
        echo "Usage: $(basename "$0") {install|uninstall|status|--guard|--guard-links|--hook PID}" >&2
        exit 2
        ;;
esac

exit 10
