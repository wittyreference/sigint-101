#!/usr/bin/env bash
# ABOUTME: Own the immutable spec, failing run, review and waiver records for a change.
# ABOUTME: Apply the same source rules to local edits, commits and committed merge candidates.
set -Eeo pipefail
caller_locale=${LC_ALL-} locale_set=${LC_ALL+x}
caller_literal=${GIT_LITERAL_PATHSPECS-} literal_set=${GIT_LITERAL_PATHSPECS+x}
export LC_ALL=C GIT_LITERAL_PATHSPECS=1
report=false caller=false ready=false
next='git status'
block() {
    printf 'BLOCKED: %s\n%s\n' "${1//$'\n'/ }" "$next" >&2
    exit 2
}
next='command -v git'
command -v git >/dev/null || block 'git is missing'
next='command -v jq'
command -v jq >/dev/null || block 'jq is missing'
next='ls -ld "${TMPDIR:-/tmp}"'
tmp=$(mktemp -d 2>/dev/null) || block 'cannot create temporary directory'
unique= created=
cleanup() {
    if [ -n "$unique" ]; then rm -f "$unique"; fi
    if [ -n "$created" ]; then rmdir "$created" 2>/dev/null || :; fi
    rm -rf "$tmp"
}
trap cleanup EXIT
next='git status'
script=$(cd "$(dirname "$0")" && pwd)/${0##*/}
repo=.
args=()
while [ $# -gt 0 ]; do
    if [ "$1" = --repo ]; then
        [ $# -ge 2 ] || block 'missing repository'
        repo=$2
        shift 2
    else
        args+=("$1")
        shift
    fi
done
set -- "${args[@]}"
action=$1
shift || block 'missing command'
caller_dir=$PWD
cd "$repo" 2>/dev/null || block 'repository directory unavailable'
if [ "$action" = check ] && [ "$(git rev-parse --is-bare-repository 2>/dev/null)" = true ]; then
    root=$(git rev-parse --absolute-git-dir)
else
    root=$(git rev-parse --show-toplevel 2>/dev/null) || block 'no Git worktree'
fi
prefix=$(git rev-parse --show-prefix)
cd "$root"
printf -v ff 'bash %q --repo %q' "$script" "$root"
printf -v next 'vi %q' "$root/ff.config.json"
exec 3>&2 2>"$tmp/error"
# Keep plumbing diagnostics out of the two-line refusal.
refuse() {
    if $report; then
        printf 'Next: %s\n%s\n' "${1//$'\n'/ }" "$next"
        exit 0
    fi
    block "$1" 2>&3
}
trap 'if [ "$BASH_SUBSHELL" = 0 ]; then refuse "cannot complete $action: $(tail -n 1 "$tmp/error")"; fi' ERR
records=.ff/changes

resolve() { git rev-parse --verify --end-of-options "$1^{commit}"; }
if [ "$action" = check ]; then
    config='' base_ref='' head_ref=''
    printf -v given ' %q' "$@"
    while [ $# -gt 0 ]; do
        case "$1" in
            --review-by-caller) caller=true; shift; continue ;;
            --ready) ready=true; shift; continue ;;
            --config) config=$2 ;;
            --base) base_ref=$2 ;;
            --head) head_ref=$2 ;;
            *) refuse 'expected --base REF --head REF' ;;
        esac
        shift 2 || refuse 'missing argument'
    done
    if $caller && $ready; then
        printf -v next '%s check --ready --base %q --head %q' "$ff" "$base_ref" "$head_ref"
        refuse '--ready or --review-by-caller, not both'
    fi
    [ -n "$base_ref" ] && [ -n "$head_ref" ] &&
        base=$(resolve "$base_ref") && head=$(resolve "$head_ref") || refuse 'unknown base or head commit'
    if git cat-file -e "$base:ff.config.json" 2>/dev/null; then
        git show "$base:ff.config.json" >"$tmp/config" || refuse 'cannot read config at base'
    else
        next="$ff check --config FILE$given"
        [ -n "$config" ] || refuse 'missing config at base'
        [[ "$config" = /* ]] || config=$caller_dir/$config
        printf -v next 'ls -l %q' "$config"
        cat "$config" >"$tmp/config" || refuse 'missing external config'
    fi
else
    if ! head=$(resolve HEAD); then
        case "$action" in
            may-write|may-commit)
                history=$(git rev-list --all -n 1) || refuse 'cannot read history'
                [ -n "$history" ] || exit 0 ;;
        esac
        [ "$action" = may-write ] || refuse 'missing HEAD commit'
    fi
    cat ff.config.json >"$tmp/config" || refuse 'cannot read ff.config.json'
fi
cfg=$(jq -ces '
    def strings: type=="array" and all(.[]; type=="string" and length>0);
    if length!=1 then error("config") else .[0] end |
    select((.project.sourceDirectories|strings) and
      ((.testing.testFilePatterns // [])|strings) and
      (.testing.command|type=="string") and
      ([.pipeline.chorePaths,.pipeline.neverChore,.pipeline.guardPaths]|all(.[]; .==null or strings)) and
      (.pipeline.minFormat // 2|type=="number" and floor==.) and
      (.ownRepository|.==null or (type=="object" and (.sourceDirectories|strings) and
        (.address|type=="string" and test("^[^/]+/[^/]+/[^/]+$")))) and
      (.pipeline.redCommand|.==null or (type=="string" and test("\\S"))) and
      ([.pipeline.redTimeoutSeconds // 1800,.pipeline.qaTimeoutSeconds // 3600]|
        all(.[]; type=="number" and .>0 and floor==.)))' "$tmp/config") ||
    refuse 'invalid ff.config.json or testing command'
cmd=$(jq -r .testing.command <<<"$cfg")
[[ "$cmd" =~ [^[:space:]] ]] || refuse 'empty testing.command'
if [ "$action" = red ]; then cmd=$(jq -r '.pipeline.redCommand // .testing.command' <<<"$cfg"); fi
jq -r '.pipeline.chorePaths // [
    "*.[mM][dD]","**/LICENSE","**/LICENSE.txt","**/LICENSE-MIT","**/LICENSE-APACHE","**/LICENSE-BSD","**/LICENSE-GPL",
    "**/COPYING","**/NOTICE","*.png","*.jpg","*.jpeg","*.gif","*.webp","*.svg","*.ico","*.avif",
    "docs/*.txt","docs/*.rst","docs/*.markdown",".gitignore",".editorconfig"] | .[]' <<<"$cfg" >"$tmp/chore"
jq -r '.pipeline.neverChore[]?' <<<"$cfg" >"$tmp/never"
jq -r '.pipeline.guardPaths // [".claude/hooks/*",".claude/agents/ff-reviewer.md","*guard*","*sandbox*","*permission*","*network*","*install*",".claude/settings*","ff.config.json"] | .[]' <<<"$cfg" >"$tmp/guards"
next="$ff status"
limit=$(jq -r '.pipeline.redTimeoutSeconds // 1800' <<<"$cfg")
if [ "$action" = qa ]; then limit=$(jq -r '.pipeline.qaTimeoutSeconds // 3600' <<<"$cfg"); fi
jq -r '.project.sourceDirectories[]' <<<"$cfg" >"$tmp/dirs"
# A clone's own source folders (ff_own in _project-root.sh): for a project that says warn they count beside its own.
own=false
if jq -e '.pipeline.enforce == "warn"' <<<"$cfg" >/dev/null; then
    own_list=$(git rev-parse --git-path info/ff-sources)
    if [ -e "$own_list" ] || [ -L "$own_list" ]; then
        own=true
        [[ "$own_list" = /* ]] || own_list=$root/$own_list
        printf -v next 'ls -ld %q' "$own_list"
        [ -f "$own_list" ] && [ -r "$own_list" ] || refuse "cannot read this clone's list of source folders (info/ff-sources)"
        # The line break behind the last line may be missing.
        { cat "$own_list"; echo; } | tr -d '\r' | sed -e '/^[[:space:]]*#/d' -e '/^[[:space:]]*$/d' >>"$tmp/dirs"
        next="$ff status"
    fi
    # And the key ownRepository, in a clone of the repository that it names (ff_is_own).
    if jq -e '.ownRepository' <<<"$cfg" >/dev/null; then
        printf -v next 'ls -l %q' "${script%/*}/_project-root.sh"
        [ -r "${script%/*}/_project-root.sh" ] && source "${script%/*}/_project-root.sh" &&
            declare -F ff_is_own ff_same_repository >/dev/null || refuse 'cannot read _project-root.sh, or it is older than ff-change.sh'
        if ff_is_own "$root" "$cfg"; then
            own=true
            jq -r '.ownRepository.sourceDirectories[]' <<<"$cfg" >>"$tmp/dirs"
        fi
        next="$ff status"
    fi
fi
jq -r '.testing.testFilePatterns[]?' <<<"$cfg" >"$tmp/patterns"
relative() {
    local path=$1 parent tail=
    case "$path" in /*) ;; *) path=$root/$prefix$path ;; esac
    # Resolve existing parents physically before processing any remaining ..
    parent=${path%/*}
    path=${path##*/}
    while [ -n "$parent" ] && [ ! -d "$parent" ]; do
        [ ! -L "$parent" ] || refuse 'unresolved linked directory'
        tail=${parent##*/}/$tail
        parent=${parent%/*}
    done
    parent=$(cd -P "${parent:-/}" && pwd -P) || refuse 'cannot resolve parent'
    path=$parent/$tail$path
    case "$path" in
        "$root"/*) path=${path#"$root"/} ;;
        *) refuse 'path outside repository' ;;
    esac
    # A line break in a name must not end a line for awk.
    normalized=$(printf '%s' "$path" | tr '\n' '\001' | awk -F/ '{
        for(i=1;i<=NF;i++) if($i==".."){if(!n)exit 1;n--}
        else if($i!="" && $i!=".") a[++n]=$i
        for(i=1;i<=n;i++) printf "%s%s",(i==1?"":"/"),a[i]
    }' | tr '\001' '\n') || case $? in
        1) refuse 'path outside repository' ;;
        *) refuse 'awk could not read this path' ;;
    esac
    [ -n "$normalized" ] || refuse 'missing path'
}
matches() {
    local pattern
    while IFS= read -r pattern; do
        # shellcheck disable=SC2053 # Config entries are glob patterns.
        [[ "$1" = $pattern || "$1" = ${pattern#\*\*/} ]] && return 0
    done <"$2"
    return 1
}
# Whatever the case of the letters: some file systems, and a model, make no difference.
never_document() {
    local pattern
    case "/$1" in
        */.claude/*|*/.github/workflows/*) return 0 ;;
        # Instructions that a model carries out.
        */skills/*|*/agents/*|*/commands/*) return 0 ;;
    esac
    [[ "/$1" =~ /(claude|agents|gemini|skill)\.(md|markdown)$ ]] && return 0
    while IFS= read -r pattern; do
        # shellcheck disable=SC2053 # Config entries are glob patterns, at any depth.
        [[ "/$1" = */${pattern#\*\*/} ]] && return 0
    done <"$tmp/never"
    return 1
}
document() {
    local never=false
    shopt -s nocasematch
    if never_document "$1"; then never=true; fi
    shopt -u nocasematch
    ! $never && matches "$1" "$tmp/chore"
}
is_text() {
    case "$1" in *.[mM][dD]|*.[mM][aA][rR][kK][dD][oO][wW][nN]) return 0 ;; esac
    return 1
}
is_test() {
    local pattern
    # A text is no test, be it a document or instructions for a model.
    if is_text "$1"; then return 1; fi
    document "$1" && return 1
    case "/$1" in */__tests__/*|*/test/*|*/tests/*) return 0 ;; esac
    case "${1##*/}" in
        *.test.*|*.spec.*|*_test.go|test_*.py|*_test.py|*_spec.rb|*Test.java|*Tests.java) return 0 ;;
    esac
    while IFS= read -r pattern; do
        # A star also matches a slash, so the last part of a pattern is held against the file name, too.
        # shellcheck disable=SC2053 # Config entries are glob patterns.
        [[ "${1##*/}" = ${pattern##*/} ]] || continue
        # shellcheck disable=SC2053
        [[ "$1" = $pattern || "/$1" = */${pattern#\*\*/} && "$pattern" = \*\*/* || "$pattern" != */* ]] && return 0
    done <"$tmp/patterns"
    return 1
}
is_source() {
    local dir
    if is_text "$1"; then return 1; fi
    case "$1" in .ff/changes/*) return 1 ;; esac
    document "$1" && return 1
    is_test "$1" && return 1
    while IFS= read -r dir; do
        dir=${dir#./}
        [[ -z "$dir" || "$dir" = . || "$1" = "${dir%/}/"* ]] && return 0
    done <"$tmp/dirs"
    return 1
}
if [ "$action" = may-write ]; then
    [ $# = 1 ] || refuse 'missing path'
    relative "$1"
    if [ -f "$normalized" ] && [ ! -r "$normalized" ]; then refuse 'cannot read requested file'; fi
    is_source "$normalized" || exit 0
    [ -n "$head" ] || refuse 'missing HEAD commit'
fi
direct=false policy=
if [ "$action" = check ]; then
    next="git log --oneline --graph --all"
    M=$(git merge-base "$base" "$head") || refuse 'no merge base'
    policy=$cfg
else
    branch=$(git symbolic-ref -q --short HEAD || :)
    default=$(git symbolic-ref -q --short refs/remotes/origin/HEAD || :)
    base_name() {
        jq -r --arg default "${default#origin/}" '
            .project.baseBranch // .pipeline.baseBranch // .baseBranch //
            (if $default=="" then "main" else $default end)'
    }
    base_branch=$(base_name <<<"$cfg")
    merge=$(git rev-parse --git-path MERGE_HEAD)
    squash=$(git rev-parse --git-path SQUASH_MSG)
    if [ "$branch" = "$base_branch" ]; then
        case "$action" in
            may-write|may-commit)
                if [ ! -s "$merge" ] && [ ! -s "$squash" ]; then direct=true
                else exit 0; fi ;;
            status) ;;
            *) next='git switch -c feature'; refuse "direct $action on $branch is disabled" ;;
        esac
    fi
    next="git branch -a"
    M=
    for ref in "refs/heads/$base_branch" "refs/remotes/origin/$base_branch"; do
        candidate=$(git merge-base "$head" "$ref" 2>/dev/null) || continue
        distance=$(git rev-list --count "$candidate..$head")
        if [ -z "$M" ] || [ "$distance" -lt "$nearest" ] ||
           { [ "$distance" = "$nearest" ] && git merge-base --is-ancestor "$tip" "$ref"; }; then
            M=$candidate nearest=$distance tip=$ref
        fi
    done
    [ -n "$M" ] || refuse "no merge base with $base_branch (check project.baseBranch in ff.config.json)"
    next="$ff status"
    case "$action" in
        may-write|may-commit)
            if ! $direct && git cat-file -e "$tip:ff.config.json" 2>/dev/null; then
                policy=$(git show "$tip:ff.config.json" | jq -ce .) || refuse 'invalid base config'
                # A branch can name any other as its base, so the date counts only where that one calls itself the base.
                [ "$(base_name <<<"$policy")" = "$base_branch" ] || policy=
            fi ;;
    esac
fi
# The day of grace is for a project that says block itself.
if ! $own && [ -n "$policy" ] && jq -e '(.pipeline // {})|has("openUntil")' <<<"$policy" >/dev/null; then
    until_date=$(jq -r '.pipeline.openUntil | if type=="string" and length==10 then . else tojson end' <<<"$policy")
    [[ "$until_date" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] &&
        parsed=$(date -u -d "$until_date" +%F 2>/dev/null || date -ju -f %Y-%m-%d "$until_date" +%F) &&
        [ "$parsed" = "$until_date" ] || refuse "invalid pipeline.openUntil date: $until_date"
    if [[ ! "$until_date" < "$(date -u +%F)" ]]; then
        old=
        if git cat-file -e "$M:ff.config.json" 2>/dev/null; then
            old=$(git show "$M:ff.config.json" | jq -r '.pipeline.enforce') || refuse 'invalid merge base config'
        fi
        if [ "$old" != block ]; then
            if $caller || $ready; then echo "open until $until_date"; fi
            exit 0
        fi
    fi
fi

# The sentence in the plan of a fix that frees it from the red run.
none_line='(^|\n)Test:[ \t]*none, because[ \t]+\S'
if [ "$action" = status ] && [ "$1" = --counts ]; then
    git ls-tree -rz --name-only "$tip" -- "$records/" >"$tmp/history"
    waivers=0
    touch "$tmp/plans"
    while IFS= read -r -d '' file; do
        case "${file##*/}" in
            waiver-*.json) waivers=$((waivers+1)) ;;
            plan-*.json) git show "$tip:$file" | jq -c --arg folder "${file%/*}" '.+{folder:$folder}' >>"$tmp/plans" ;;
        esac
    done <"$tmp/history"
    jq -rs --arg none "$none_line" 'group_by(.folder)|map(max_by(.sequence)|select(.kind=="fix"))|
        "Fixes: \(length) Test: none: \(map(select(.text|test($none)))|length)"' "$tmp/plans"
    echo "Waivers: $waivers"
    exit 0
fi
# A folder may have become a link to another one that holds the same name.
behind_link() {
    local dir=$1
    while [[ "$dir" = */* ]]; do
        dir=${dir%/*}
        [ ! -L "$dir" ] || return 0
    done
    return 1
}
# Work with tree IDs so path handling, renames and file reads are identical
# during a local run and a check. Never stage anything in the caller's index.
snapshot() {
    local index path
    index=$(git rev-parse --git-path index) || return 1
    if [ -f "$index" ]; then cp -p "$index" "$tmp/index" || return 1; fi
    export GIT_INDEX_FILE="$tmp/index"
    # A staged path must be readable even if its stat data is unchanged.
    git diff --cached --ignore-submodules=none --name-only -z "$head" >"$tmp/staged" || return 1
    while IFS= read -r -d '' path; do
        if [ -f "$path" ] && [ ! -r "$path" ]; then return 1; fi
    done <"$tmp/staged"
    # Untracked embedded repositories end in /. Leave them out and let
    # scan inspect the modes of any gitlinks already in the index.
    git ls-files -z --modified --others --exclude-standard >"$tmp/paths" || return 1
    git diff --cached --name-only -z --diff-filter=U >"$tmp/conflicts" || return 1
    cat "$tmp/conflicts" >>"$tmp/paths" || return 1
    while IFS= read -r -d '' path; do
        case "$path" in */|.ff/.record.*) continue ;; esac
        if [ -f "$path" ] && [ ! -r "$path" ]; then
            # It matters for a record or a source file, see below.
            printf '%s\0' "$path" >>"$tmp/unreadable"
        elif { [ ! -e "$path" ] && [ ! -L "$path" ]; } || behind_link "$path"; then
            printf '%s\0' "$path" >>"$tmp/gone"
        elif [ -d "$path" ] && [ ! -L "$path" ] && [[ "$(git ls-files -s -- "$path")" != 160000* ]]; then
            printf '%s\0' "$path" >>"$tmp/gone"
        else
            printf '%s\0' "$path" >>"$tmp/present"
            # Git looks through a link: files it knew below that path are gone, though it does not say so.
            if [ -L "$path" ]; then git ls-files -z -- "$path/" >>"$tmp/gone" || return 1; fi
        fi
    done <"$tmp/paths"
    # What is gone leaves first: a file may have become a folder, or a folder a file.
    git update-index --force-remove -z --stdin <"$tmp/gone" &&
        git update-index --add --remove -z --stdin <"$tmp/present" &&
        git write-tree
}
tree=$head
if [ "$action" != check ]; then
    objects=$(git rev-parse --git-path objects)
    # In quotes, because a colon ends a path in the list of object folders.
    objects=${objects//\\/\\\\}
    objects=\"${objects//\"/\\\"}\"
    mkdir "$tmp/objects"
    touch "$tmp/unreadable" "$tmp/gone" "$tmp/present"
    # Scope the scratch object store to plumbing, including reads of the snapshot.
    # By its path: "command git" sets off the ERR trap of bash 3.2 even where the caller expects a failure.
    git_program=$(type -P git)
    git() {
        GIT_OBJECT_DIRECTORY="$tmp/objects" \
        GIT_ALTERNATE_OBJECT_DIRECTORIES="$objects${GIT_ALTERNATE_OBJECT_DIRECTORIES:+:$GIT_ALTERNATE_OBJECT_DIRECTORIES}" \
            "$git_program" "$@"
    }
    tree=$(snapshot) || refuse 'cannot read working tree'
    if [ -e "$records" ]; then
        printf -v next 'ls -lR %q' "$records"
        find "$records" -print >/dev/null || refuse "cannot read $records"
        while IFS= read -r -d '' path; do
            case "$path" in "$records"/*) refuse "cannot read $path" ;; esac
        done <"$tmp/unreadable"
        next="$ff status"
    fi
fi
exists() { git cat-file -e "$1:$2" 2>/dev/null; }
valid_spec() {
    git show "$1:$2" | awk '
        /^##[[:space:]]+Acceptance Criteria[[:space:]]*$/ {section=1;next}
        /^#[#]?[[:space:]]/ {section=0}
        section && /^[[:space:]]*([-*+]|[0-9]+[.)])[[:space:]]+/ {
            sub(/^[[:space:]]*([-*+]|[0-9]+[.)])[[:space:]]+(\[[ xX]\][[:space:]]*)?/, "")
            line=tolower($0)
            if (line ~ /[[:alnum:]\200-\377]/ && line !~ /^(criterion( [0-9]+)?[.[:space:]]*$|todo|tbd|placeholder|example|insert |add criterion|\[|<)/) ok=1
        }
        END {exit !ok}'
}
folder=
git ls-tree -z -d --name-only "$tree" -- "$records/" >"$tmp/folders"
while IFS= read -r -d '' dir; do
    if [ "$action" != check ] && [ -s "$merge" ] && exists MERGE_HEAD "$dir"; then continue; fi
    if ! exists "$M" "$dir"; then
        if [ -n "$folder" ]; then
            printf -v next 'git -C %q diff --name-only %s -- %s' "$root" "$M" "$records"
            refuse "multiple change folders ($folder and $dir)"
        fi
        folder=$dir
    fi
done <"$tmp/folders"
kind=none sequence=0 spec='' plan_sha='' skip_red=false instead=false
hasher=sha256sum
command -v sha256sum >/dev/null || hasher='shasum -a 256'
# Use the same shape checks for incoming records and the final copy.
cat >"$tmp/validate" <<'JQ'
def text: type=="string" and test("\\S");
def hash: type=="string" and test("^[a-f0-9]{64}$");
def decision: .verdict=="approved" or .verdict=="changes" or .verdict=="rejected";
def positive: type=="number" and floor==. and .>0;
def field($name): test("(^|\n)"+$name+":[ \\t]*[^\\s]");
select(length==1) | .[0] | select(
  (.sequence|positive) and
  (.by|type=="string" and test("^[A-Za-z0-9._-]+:[A-Za-z0-9._-]{1,80}\\z")) and
  (if $type=="plan" then (.text|text) and
    (if .kind=="feature" then (.text|length)>=200
     elif .kind=="fix" then .text as $t | all("Wrong","Cause","Change","Test","Risk"; . as $k | $t|field($k))
     else .kind=="chore" end)
   elif $type=="planreview" then decision and (.plan|hash) and (.keepsRed|type=="boolean")
   elif $type=="spec" then (.path|text)
   elif $type=="red" then (.command|text) and (.time|text) and
     (.exitCode|positive and .<126 and .!=124) and
     (.exitCode!=5 or (.command|contains("pytest")|not)) and
     (.command|contains("no test specified")|not) and
     (.sources|type=="object" and all(.[];type=="array" and all(.[]; type=="string")))
   elif $type=="qa" then (.command|text) and (.exitCode==0 or .exitCode==null) and (.tried|text) and (.code|hash)
   elif $type=="docs" then (.code|hash) and
     ((.reason|text) or (.changed|type=="array" and length>0 and all(.[];text)))
   elif $type=="review" then decision and (.digest|hash) and (.plan|hash)
   else (.by|startswith("person:")) and (.digest|hash) and (.reason|text and (test("[\r\n]")|not)) end)) | . + {record:$type}
JQ
validate() { jq -ces --arg type "$1" -f "$tmp/validate"; }
touch "$tmp/items"
if [ -n "$folder" ]; then
    git ls-tree -rz --name-only "$tree" -- "$folder/" >"$tmp/files"
    # The format first: a later one may have files and fields this script does not know.
    while IFS= read -r -d '' file; do
        case "$file" in "$folder"/plan-*.json) ;; *) continue ;; esac
        if git show "$tree:$file" | jq -e '.format|type=="number" and .!=2' >/dev/null 2>&1; then
            refuse 'unknown plan format, update the checker'
        fi
    done <"$tmp/files"
    while IFS= read -r -d '' file; do
        [ "${file%/*}" = "$folder" ] || refuse "nested record $file"
        name=${file##*/}
        type=${name%%-*}
        case "$type" in
            plan|planreview|spec|red|qa|docs|review|waiver) ;;
            *) refuse "unknown record $file" ;;
        esac
        [[ "$name" = "$type"-?*.json ]] || refuse "unknown record $file"
        printf -v next 'vi %q' "$root/$file"
        git show "$tree:$file" | validate "$type" >>"$tmp/items" || refuse "invalid $type record $file"
    done <"$tmp/files"
    printf -v next 'git -C %q log -- %q' "$root" "$folder"
fi
# An approval can explicitly carry red evidence across the plan and spec cutoff. A fix has none: its plan is read with
# the whole change, so every red run counts, and a verdict on its plan has no effect.
jq -s 'sort_by(.sequence) |
    (map(select(.record=="plan")) | last.kind) as $kind |
    (map(select(.record=="planreview")) | last) as $approval |
    (map(select(.record=="spec" or .record=="planreview" or .record=="plan")) | last.sequence // 0) as $cut |
    map(.eligible=(.record=="red" and
      ($kind=="fix" or .sequence>$cut or ($approval.keepsRed and $approval.verdict=="approved" and .sequence<$approval.sequence))))' \
    "$tmp/items" >"$tmp/log"
jq -e 'length==(unique_by(.sequence)|length)' "$tmp/log" >/dev/null || refuse 'duplicate sequence'
jq -c 'map(select(.record=="plan"))' "$tmp/log" >"$tmp/plans"
jq -e 'all(.[]; .format==2)' "$tmp/plans" >/dev/null || refuse 'unknown plan format, update the checker'
floor=$(jq '.pipeline.minFormat // 2' <<<"$cfg")
jq -e --argjson min "$floor" 'all(.[]; .format >= $min)' "$tmp/plans" >/dev/null || refuse "need plan format $floor"
jq -e 'map(.kind|if .=="feature" then 3 elif .=="fix" then 2 else 1 end) | .==sort' "$tmp/plans" >/dev/null ||
    refuse 'plan kind cannot decrease'
jq '(reduce .[] as $r ({}; .[$r.record]=$r | .last=$r)) as $latest | $latest + {ending:
    (map(select(($latest.plan.kind=="fix" and .record=="planreview")|not)) | last)}' "$tmp/log" >"$tmp/latest"
latest() { jq -r "$1" "$tmp/latest"; }
sequence=$(latest '.last.sequence // 0')
kind=$(latest '.plan.kind // "none"')
spec=$(latest '.spec.path // ""')
if [ "$kind" != none ]; then
    plan_sha=$(jq -j '.plan.text' "$tmp/latest" | $hasher | cut -d' ' -f1)
    if [ "$kind" = fix ] && jq -e --arg none "$none_line" '.plan.text|test($none)' "$tmp/latest" >/dev/null; then
        skip_red=true
        if jq -e '.plan.text|test("(^|\n)Instead:[ \\t]*\\S")' "$tmp/latest" >/dev/null; then instead=true; fi
    fi
fi
# Publish only complete files. A hard link cannot overwrite another writer.
publish() {
    local target
    # Some jq versions can exit successfully after a short write.
    jq --arg by "$by" --argjson seq "$((sequence+1))" '
        . + {sequence:$seq} + (if $by=="" then {} else {by:$by} end)' "$tmp/new" >"$tmp/complete"
    mv "$tmp/complete" "$tmp/new"
    validate "$1" <"$tmp/new" >/dev/null || refuse "invalid $1 record"
    if [ -z "$folder" ]; then
        slug=$(printf '%s' "${branch:-change}" | tr -cs '[:alnum:]_-' '-' | cut -c1-64)
        mkdir -p "$records"
        folder=$(mktemp -d "$records/$slug-XXXXXXXX")
        created=$folder
    fi
    unique=$(mktemp ".ff/.record.XXXXXXXX")
    target="$folder/$1-${unique##*.}.json"
    cat "$tmp/new" >"$unique"
    ln "$unique" "$target"
    created=
    echo "$target"
    exit 0
}
by='' keeps=false
case "$action" in
    plan|plan-verdict|spec|red|qa|docs|verdict|waive)
        args=()
        while [ $# -gt 0 ]; do
            case "$1" in
                --by) by=$2; shift 2 || refuse 'missing by' ;;
                --keeps-red) [ "$action" = plan-verdict ] || refuse 'unexpected flag'; keeps=true; shift ;;
                *) args+=("$1"); shift ;;
            esac
        done
        set -- "${args[@]}"
        if [ "$action" = waive ]; then
            next="$ff waive 'reason for exception' --by person:name"
            [[ "$by" =~ ^person:[A-Za-z0-9._-]{1,80}$ ]] || refuse 'expected --by person:NAME'
            [ $# = 1 ] && [[ "$1" =~ [^[:space:]] ]] || refuse 'missing waiver reason'
        else
            [[ "$by" =~ ^[A-Za-z0-9._-]+:[A-Za-z0-9._-]{1,80}$ ]] || refuse 'expected --by VENDOR:NAME'
        fi ;;
esac
if [ "$action" = plan ]; then
    next="$ff plan --feature plan.md --by vendor:name"
    [ $# = 2 ] && [[ "$1" =~ ^--(feature|fix|chore)$ ]] || refuse 'expected plan --feature|--fix|--chore FILE'
    case "$kind:$1" in feature:--fix|feature:--chore|fix:--chore) refuse 'plan kind cannot decrease' ;; esac
    input=$2
    [[ "$input" = /* ]] || input=$caller_dir/$input
    jq -Rs --arg kind "${1#--}" '{format:2,kind:$kind,text:.}' <"$input" >"$tmp/new" || refuse 'cannot read plan'
    publish plan
fi
need_change() {
    if [ "$kind" = none ]; then
        next="$ff plan --feature plan.md --by vendor:name"
        refuse 'missing plan'
    fi
}
require_plan() {
    need_change
    [ "$kind" = feature ] || return 0
    next="$ff plan-verdict approved --by vendor:name"
    jq -e --arg sha "$plan_sha" '.planreview.sequence>.plan.sequence and
        .planreview.verdict=="approved" and .planreview.plan==$sha' "$tmp/latest" >/dev/null ||
        refuse 'missing approved planreview (plan-verdict)'
}
require_spec() {
    require_plan
    if [ "$kind" = feature ]; then
        next="$ff spec spec.md --by vendor:name"
        jq -e '.spec.sequence>.planreview.sequence' "$tmp/latest" >/dev/null || refuse 'missing current spec'
        printf -v next 'vi %q' "$root/$spec"
        valid_spec "$1" "$spec" || refuse 'spec needs an Acceptance Criteria item'
    fi
}
# Takes a raw line of a diff, ":oldmode newmode oldhash newhash status"; a hash can hold the same digits.
submodule() { [[ "$1" = :160000\ * || "$1" = :??????\ 160000\ * ]]; }
# What the caller of a check holds against its own receipts.
answer() {
    echo "$plan_sha $kind"
    jq -r 'if .plan.kind=="feature" and .planreview and .planreview.sequence>.plan.sequence then "planreview \(.planreview.by)" else empty end' "$tmp/latest"
    jq -r 'map(select(.record=="red" or .record=="qa")|.by)|unique[]|"builder \(.)"' "$tmp/log"
}
# The records are left out, but which spec was reviewed is part of what was approved.
digests() {
    local modes path view=$head
    if [ "$action" = status ]; then view=$tree; fi
    GIT_LITERAL_PATHSPECS=0 git diff-tree -r -O/dev/null --ignore-submodules=none --raw -z --no-abbrev --no-renames "$M" "$view" -- . ':(exclude).ff/changes/**' >"$tmp/raw"
    : >"$tmp/code"
    : >"$tmp/documents"
    while IFS= read -r -d '' modes && IFS= read -r -d '' path; do
        # A submodule is code, whatever its name; the spec counts for the digest, but it guards nothing.
        if ! submodule "$modes" && document "$path"; then
            if [ "$path" != "$spec" ]; then printf '%s\0' "$path" >>"$tmp/documents"; continue; fi
        elif matches "$path" "$tmp/guards"; then guard_changed=true; fi
        printf '%s\0%s\0' "$modes" "$path" >>"$tmp/code"
    done <"$tmp/raw"
    if [ "$kind" = feature ]; then
        printf 'spec %s\n' "$spec" >>"$tmp/raw"
        printf 'spec %s\n' "$spec" >>"$tmp/code"
    fi
    hash=$($hasher <"$tmp/raw" | cut -d' ' -f1)
    code_hash=$($hasher <"$tmp/code" | cut -d' ' -f1)
}
require_instead() {
    if $skip_red && ! $instead; then
        next="$ff plan --fix plan.md --by vendor:name"
        refuse 'red exemption for guards requires Instead:'
    fi
}
clean() {
    next='git status'
    GIT_LITERAL_PATHSPECS=0 git --no-optional-locks status --porcelain -z --untracked-files=all --ignore-submodules=none -- . ':(exclude).ff/changes/**' >"$tmp/dirty"
    [ ! -s "$tmp/dirty" ] || refuse 'commit changes outside .ff/changes/ first'
}
case "$action" in
    plan-verdict)
        need_change
        [ "$kind" != chore ] && [ $# = 1 ] || refuse 'expected plan-verdict for feature or fix'
        jq -n --arg verdict "$1" --arg plan "$plan_sha" --argjson keepsRed "$keeps" \
            '{verdict:$verdict,plan:$plan,keepsRed:$keepsRed}' >"$tmp/new"
        publish planreview ;;
    spec)
        require_plan
        [ "$kind" = feature ] && [ $# = 1 ] || refuse 'expected spec PATH for feature'
        relative "$1"
        printf -v next 'vi %q' "$root/$normalized"
        valid_spec "$tree" "$normalized" || refuse 'spec needs an Acceptance Criteria item'
        jq -n --arg path "$normalized" '{path:$path}' >"$tmp/new"
        publish spec ;;
    status)
        printf 'Base %s\nChange %s (%s)\n' "$M" "${folder:-none}" "$kind"
        jq -r '"Red runs: \(map(select(.record=="red"))|length)\nWaivers: \(map(select(.record=="waiver"))|length)"' "$tmp/log"
        latest '"Review: " + (.review.verdict // "none")'
        report=true ;;
    red) require_spec "$tree"; [ "$kind" != chore ] && [ $# = 0 ] || refuse 'unexpected red arguments or chore' ;;
    waive)
        [ ! -e "$merge" ] && [ ! -e "$squash" ] || refuse 'merge in progress'
        clean ;;
    qa|docs|verdict) need_change; clean ;;
    may-write|may-commit|check) ;;
    *) refuse 'unknown command' ;;
esac
inline() {
    [[ "$2" = *.rs ]] && git show "$1:$2" | grep -F '#[cfg(test)]' >/dev/null
}
# A test carries the name of its source file, without the ending.
carries() {
    local name=${2##*/}
    if [ -n "${name%.*}" ]; then name=${name%.*}; fi
    [[ "${1##*/}" = *"$name"* ]]
}
# Keep scan's comparison and the comparison from the merge base identical.
raw_diff() {
    local args=(diff-tree -r "$1" "$2")
    if [ -z "$2" ]; then args=(diff --cached "$1"); fi
    GIT_LITERAL_PATHSPECS=0 git "${args[@]}" -z --raw --no-abbrev --ignore-submodules=none --find-renames=100% -- . ':(exclude).ff/changes/**'
}
# in_batches FUNCTION VIEW: gives it the paths on stdin, as many at a time as an argument list holds.
in_batches() {
    local call=$1 view=$2 path bytes=0 batch=()
    while IFS= read -r -d '' path; do
        batch+=("$path")
        bytes=$((bytes + ${#path} + 16))
        if [ "$bytes" -ge 32768 ]; then
            "$call" "$view" "${batch[@]}"
            batch=() bytes=0
        fi
    done
    if [ "$bytes" -gt 0 ]; then "$call" "$view" "${batch[@]}"; fi
}
# How these paths differ from the other side of the merge.
own_batch() {
    local args=(diff-tree -r MERGE_HEAD "$1")
    if [ -z "$1" ]; then args=(diff --cached MERGE_HEAD); fi
    shift
    git "${args[@]}" -z --raw --no-abbrev --no-renames --ignore-submodules=none -- "$@" >>"$tmp/own" ||
        refuse 'cannot read merge tests'
}
changed_tests() {
    local modes path after old new status entry
    : >"$list" || refuse 'cannot prepare test list'
    raw_diff "$M" "$1" >"$tmp/candidates" || refuse 'cannot compare tests'
    while IFS= read -r -d '' modes && IFS= read -r -d '' path; do
        read -r _ after old new status <<<"$modes"
        case "$status" in
            R*) IFS= read -r -d '' path; continue ;;
            A|M|T) ;;
            *) continue ;;
        esac
        [[ "$after" = 100??? && "$old" != "$new" ]] || continue
        is_test "$path" || continue
        # The snapshot resolves conflicts with the working copy, markers and all.
        if [ -s "$tmp/conflicts" ]; then
            while IFS= read -r -d '' entry; do
                [ "$entry" != "$path" ] || continue 2
            done <"$tmp/conflicts"
        fi
        printf '%s\0' "$path" >>"$list" || refuse 'cannot list changed tests'
    done <"$tmp/candidates"
    if [ -s "${merge-}" ]; then
        : >"$tmp/own" || refuse 'cannot prepare test list'
        in_batches own_batch "$1" <"$list"
        : >"$list" || refuse 'cannot prepare test list'
        # As above: what differs in its mode alone is still the other side's.
        while IFS= read -r -d '' modes && IFS= read -r -d '' path; do
            read -r _ after old new _ <<<"$modes"
            [[ "$after" = 100??? && "$old" != "$new" ]] || continue
            printf '%s\0' "$path" >>"$list" || refuse 'cannot list changed tests'
        done <"$tmp/own"
    fi
}
search_batch() {
    local view=${1:---cached}
    shift
    git grep --no-color --no-line-number --no-column -I -h -F -e "$mark" "$view" -- "$@" >>"$tmp/lines" ||
        [ "$?" = 1 ] || refuse 'cannot search changed tests'
}
mentions() {
    local list=$tmp/tests-${1:-index}
    if [ ! -f "$list" ]; then changed_tests "$1"; fi
    [ -s "$list" ] || return 1
    : >"$tmp/lines" || refuse 'cannot prepare test search'
    in_batches search_batch "$1" <"$list"
    MARK=$mark awk '
        BEGIN { m=ENVIRON["MARK"] }
        {
            start=1
            while ((i=index(substr($0,start),m))) {
                i+=start-1
                if ((i==1 || substr($0,i-1,1) !~ /[a-zA-Z0-9_.-]/) &&
                    substr($0,i+length(m),2) !~ /^\.?[a-zA-Z0-9_-]/) { print 1; exit }
                start=i+1
            }
        }' "$tmp/lines" >"$tmp/found" || refuse 'cannot check test text'
    [ -s "$tmp/found" ]
}
# A source file needs a test of its own, wherever the project keeps its tests.
matching() {
    local path list=$tmp/tree-${1:-index}
    if [ ! -f "$list" ]; then
        # Called in a condition, where a failure ends nothing by itself.
        if [ -n "$1" ]; then git ls-tree -rz --name-only "$1" >"$list"; else git ls-files -z >"$list"; fi ||
            refuse 'cannot list files'
    fi
    while IFS= read -r -d '' path; do
        if carries "$path" "$2" && is_test "$path"; then return 0; fi
    done <"$list"
    [[ "$2" != *$'\n'* ]] || return 1
    local name=${2##*/} dir=${2%/*} stem
    stem=${name%.*}
    if [[ "${stem:-$name}" = *[a-zA-Z0-9][_-][a-zA-Z0-9]* ]]; then mark=$name
    elif [[ "$2" = */* ]]; then mark=${dir##*/}/$name
    else return 1; fi
    mentions "$1"
}
test_way() {
    local dir='' name=${1##*/} test
    if [[ "$1" = */* ]]; then dir=${1%/*}/; fi
    case "$name" in
        *.py) test=test_$name ;;
        *.go) test=${name%.*}_test.go ;;
        *.rb) test=${name%.*}_spec.rb ;;
        *.java) test=${name%.*}Test.java ;;
        *.rs) dir=tests/ test=$name ;;
        *.*) test=${name%.*}.test.${name##*.} ;;
        *) dir=tests/ test=$name ;;
    esac
    printf -v next 'vi %q' "$root/$dir$test"
}
# A red run takes the union of index and worktree changes, including
# untracked files. For Rust keep both blob IDs to detect a later edit.
test_changed=false
touch "$tmp/sources"
# The hash of a path in a commit, a tree or, without one, the index; empty where it is not.
state() { git rev-parse -q --verify "$1:$2" 2>/dev/null || :; }
from_merge() { [ -s "$merge" ] && [ "$(state "$1" "$2")" = "$(state MERGE_HEAD "$2")" ]; }
guard_direct() {
    if $direct; then
        next='git switch -c feature'
        refuse "direct $action on $branch is disabled"
    fi
}
# What leads to a red run that counts: a new one, or the old one when a new plan is about the same behaviour.
red_way() {
    next="$ff red --by vendor:name"
    if jq -e 'any(.[]; .record=="red") and all(.[]; .eligible|not)' "$tmp/log" >/dev/null; then
        next="$ff plan-verdict approved --keeps-red --by vendor:name"
    fi
}
# A feature without a test has no red run to make. It is no fix, whose plan needs no approval.
no_test_way() {
    if [ "$kind" = feature ]; then
        next="$ff red --by vendor:name"
        refuse "$1; write a test that fails without this change and run red, or a person can waive it"
    fi
    next="$ff plan --fix plan.md --by vendor:name"
    refuse "$1; change a test first, or say in the plan 'Test: none, because ...' (for a guard 'Instead: ...', too)"
}
# A chore touches documents alone.
no_chore() {
    next="$ff plan --feature plan.md --by vendor:name"
    refuse "$1; it takes plan --feature for new behavior, plan --fix for a repair alone"
}
no_red_before() {
    local why=
    if jq -e 'any(.[]; .eligible)' "$tmp/log" >/dev/null; then
        if $3; then
            printf -v next 'vi %q' "$root/$2"
        elif [ "$(state "$1" "$2")" != "$(state "$M" "$2")" ]; then
            if exists "$M" "$2"; then printf -v next 'git -C %q diff %q -- %q' "$root" "$M" "$2"
            else printf -v next 'cat %q' "$root/$2"; fi
            why='; each one was made after the edit: take it back, run red, put it back'
        fi
    fi
    refuse "missing red run before editing $2$why"
}
source_rule() {
    local view=$1 path=$2 blob rust=false mark='' hint=''
    blob=
    if [ "$action" != may-write ] || exists "$view" "$path"; then
        blob=$(git rev-parse "$view:$path")
    fi
    if inline "$view" "$path"; then rust=true; fi
    if [ "$action" = red ]; then
        if $rust && [ -n "$view" ]; then test_changed=true; fi
        jq -cn --arg path "$path" --arg blob "$blob" '{path:$path,blob:$blob}' >>"$tmp/sources"
        return
    fi
    if [ -n "$blob" ] && from_merge "$view" "$path"; then return; fi
    guard_direct
    require_spec "$view"
    next="$ff red --by vendor:name"
    if [ "$kind" = chore ]; then
        document "$path" || no_chore "chore cannot change $path"
        return
    fi
    if matches "$path" "$tmp/guards"; then require_instead; fi
    # The plan of a fix that says "Test: none" covers a new file without a test, too.
    if $skip_red; then return; fi
    # A pre-write caller only knows the path. Require the block and a
    # subsequent edit when we can read the proposed Rust file at commit.
    if [ "$action" = may-write ] && [[ "$path" = *.rs ]]; then
        return
    fi
    if ! exists "$M" "$path" && ! $rust && ! matching "$view" "$path"; then
        test_way "$path"
        if [ -z "$view" ] && matching "$tree" "$path"; then hint='; stage the test, too'
        elif [ -n "$mark" ]; then hint="; a changed test that names $mark in its text counts, too"; fi
        refuse "missing matching test for $path$hint"
    fi
    red_way
    jq -e --arg path "$path" --arg blob "$blob" --argjson rust "$rust" '
        any(.[]; .eligible and
          (.sources[$path]==null or ($rust and (.sources[$path]|index($blob)==null))))' "$tmp/log" >/dev/null ||
        no_red_before "$view" "$path" "$rust"
}
# Source went or moved, and nothing else but its own tests and documents changed.
only_source_gone() {
    local path source
    [ -s "$tmp/gone-source" ] && $only_gone || return 1
    while IFS= read -r -d '' path; do
        while IFS= read -r -d '' source; do
            if carries "$path" "$source"; then continue 2; fi
        done <"$tmp/gone-source"
        return 1
    done <"$tmp/gone-tests"
}
source_exception() {
    printf '%s\0' "$1" >>"$tmp/gone-source"
    if [ "$action" = may-commit ] && ! { from_merge "$view" "$1" && from_merge "$view" "$2"; }; then
        if [ "$kind" = chore ]; then
            document "$1" || no_chore 'chore cannot move or delete source'
            document "$2" || no_chore 'chore cannot move source to a non-document'
        fi
        require_plan
    fi
}
scan() {
    local view=$1 status path old modes after from=$M
    if [ "$action" = may-commit ] && [ ! -s "$merge" ] && [ ! -s "$squash" ]; then from=$head; fi
    # An unmerged index has no tree. :path reads its resolved entries.
    raw_diff "$from" "$view" >"$tmp/diff"
    # Raw records start with :oldmode newmode and end with the status.
    while IFS= read -r -d '' modes && IFS= read -r -d '' path; do
        status=${modes##* }
        after=${modes#* }
        after=${after%% *}
        case "$status" in
            U) continue ;;
            R100)
                old=$path
                IFS= read -r -d '' path
                if is_test "$old" && is_test "$path"; then printf '%s\0' "$old" >>"$tmp/gone-tests"
                elif ! is_source "$old" && ! { document "$old" && document "$path"; }; then only_gone=false; fi
                if is_source "$old"; then
                    guard_direct
                    source_exception "$old" "$path"
                    # The old path differs from now on, even if a new file takes its place later.
                    if [ "$action" = red ]; then
                        jq -cn --arg path "$old" '{path:$path,blob:"deleted"}' >>"$tmp/sources"
                    fi
                    if is_source "$path"; then continue; fi
                fi ;;
        esac
        # A gitlink changes the source tree without adding testable code.
        if [ "$after" = 160000 ]; then status=D only_gone=false; fi
        if is_test "$path"; then
            case "$status" in
                D) printf '%s\0' "$path" >>"$tmp/gone-tests" ;;
                R100) ;;
                *) only_gone=false ;;
            esac
            if [ "$status" != D ] && [ -n "$view" ]; then test_changed=true; fi
        elif is_source "$path"; then
            if [ "$status" = D ]; then
                guard_direct
                source_exception "$path" "$path"
                [ "$action" = red ] || continue
                jq -cn --arg path "$path" '{path:$path,blob:"deleted"}' >>"$tmp/sources"
            elif [ "$action" != may-write ]; then
                only_gone=false
                source_rule "$view" "$path"
            fi
        elif submodule "$modes" || { [ "$path" != "$spec" ] && ! document "$path"; }; then
            only_gone=false
        fi
    done <"$tmp/diff"
}
# Unreadable is not unchanged.
if [ "$action" != check ]; then
    while IFS= read -r -d '' path; do
        is_source "$path" || continue
        printf -v next 'ls -l %q' "$root/$path"
        refuse "cannot read $path"
    done <"$tmp/unreadable"
fi
case "$action" in
    may-write)
        guard_direct
        scan "$tree"
        source_rule "$tree" "$normalized"
        exit 0 ;;
    red|may-commit)
        scan "$tree"
        # Read the real index without taking a write-tree lock. This also
        # works while another path is conflicted during a merge or rebase.
        if git diff --cached --ignore-submodules=none --quiet "$tree" --; then
            :
        else
            [ "$?" = 1 ] || refuse 'cannot compare index'
            scan ""
        fi
        if [ "$action" = may-commit ]; then exit 0; fi ;;
    check|qa|docs|verdict|waive|status)
        if $ready; then
            require_spec "$head"
            answer
            exit 0
        fi
        if [ "$action" = check ] && ! $caller && git diff --quiet --ignore-submodules=none "$M" "$head"; then exit 0; fi
        if [ "$action" = waive ] ||
           { { [ "$action" = check ] || [ "$action" = status ]; } && [ "$(latest .ending.record)" = waiver ]; }; then
            next='git status'
            view=$head
            if [ "$action" = status ]; then view=$tree; fi
            if GIT_LITERAL_PATHSPECS=0 git diff --quiet --ignore-submodules=none "$M" "$view" -- . ':(exclude).ff/changes/**'; then
                refuse 'nothing to waive'
            else
                [ "$?" = 1 ] || refuse 'cannot compare change'
            fi
        fi
        guard_changed=false
        digests
        if [ "$action" = waive ]; then
            jq -n --arg reason "$1" --arg digest "$hash" '{reason:$reason,digest:$digest}' >"$tmp/new"
            publish waiver
        fi
        # Like an approval, a waiver ends with the next record; a verdict on the plan of a fix is none that counts.
        if { [ "$action" = check ] || [ "$action" = status ]; } &&
           jq -e --arg hash "$hash" '.ending.record=="waiver" and .ending.digest==$hash' "$tmp/latest" >/dev/null; then
            if [ "$action" = status ]; then echo 'Waiver covers HEAD'; fi
            # The caller decides whose waiver it accepts.
            if $caller; then echo waiver; fi
            if [ "$action" = check ]; then latest '"waived by \(.ending.by): \(.ending.reason)"'; fi
            exit 0
        fi
        require_spec "$tree"
        if $guard_changed; then require_instead; fi
        if [ "$kind" = chore ] && [ -s "$tmp/code" ]; then
            no_chore 'chore includes a non-document path'
        fi
        only_gone=true
        : >"$tmp/gone-source"
        : >"$tmp/gone-tests"
        if [ "$action" = status ]; then scan "$tree"; else scan "$head"; fi
        # A guard may lie outside the source folders, where no file asks for its own red run.
        if { [ "$kind" = feature ] && ! only_source_gone; } || { $guard_changed && ! $skip_red; }; then
            red_way
            if ! jq -e 'any(.[]; .eligible)' "$tmp/log" >/dev/null; then
                if ! $test_changed; then no_test_way 'missing red run'; fi
                refuse 'missing red run'
            fi
        fi
        if [ "$action" = status ]; then clean; fi
        next="$ff qa --tried TEXT --by vendor:name"
        if [ "$action" != qa ]; then
            jq -e --arg code "$code_hash" '.qa.code==$code and
              (.qa.sequence > ([if .plan.kind=="fix" then .red else .plan,.planreview,.spec,.red end]|map(.sequence)|max))' "$tmp/latest" >/dev/null ||
                refuse 'missing current QA'
            next="$ff docs --by vendor:name"
            if [ ! -s "$tmp/documents" ]; then next="$ff docs --none REASON --by vendor:name"; fi
            if [ "$action" = docs ]; then
                if [ $# != 0 ]; then
                    [ $# = 2 ] && [ "$1" = --none ] && [[ "$2" =~ [^[:space:]] ]] ||
                        refuse 'expected docs [--none REASON]'
                fi
                if [ -s "$tmp/documents" ]; then
                    jq -Rs --arg code "$code_hash" '{changed:(split("\u0000")|map(select(length>0))),code:$code}' <"$tmp/documents" >"$tmp/new"
                else
                    [ $# = 2 ] && [ "$1" = --none ] || refuse 'docs needs --none REASON'
                    jq -n --arg code "$code_hash" --arg reason "$2" '{reason:$reason,code:$code}' >"$tmp/new"
                fi
                publish docs
            fi
            jq -e --arg code "$code_hash" --rawfile paths "$tmp/documents" '
                .docs.code==$code and .docs.sequence>.qa.sequence and
                (((.docs.changed // []) - ($paths|split("\u0000")))|length==0)' "$tmp/latest" >/dev/null ||
                refuse 'missing current docs'
            if [ "$action" = check ] && $caller; then answer; exit 0; fi
            next="$ff verdict approved --by vendor:name"
            if [ "$action" = verdict ]; then
                [ $# = 1 ] || refuse 'expected verdict approved|changes|rejected'
                jq -n --arg verdict "$1" --arg plan "$plan_sha" --arg digest "$hash" \
                    '{verdict:$verdict,plan:$plan,digest:$digest}' >"$tmp/new"
                publish review
            fi
            jq -e --arg hash "$hash" --arg sha "$plan_sha" '.ending.record=="review" and
                .ending.verdict=="approved" and .ending.digest==$hash and .ending.plan==$sha' "$tmp/latest" >/dev/null ||
                refuse 'missing current review approval'
            if [ "$action" = status ]; then echo 'Ready'; fi
            exit 0
        fi
        [ $# = 2 ] && [ "$1" = --tried ] && [[ "$2" =~ [^[:space:]] ]] || refuse 'QA needs --tried TEXT'
        tried=$2
        record_qa() {
            jq -n --arg command "$cmd" --arg tried "$tried" --arg code "$code_hash" \
                '{command:$command,tried:$tried,code:$code,exitCode:(if $command=="not run: no code changed" then null else 0 end)}' >"$tmp/new"
            publish qa
        }
        if [ ! -s "$tmp/code" ]; then cmd='not run: no code changed'; record_qa; fi ;;
esac

if [ "$action" = red ] || [ "$action" = qa ]; then
    next='git status --short'
    if [ "$action" = red ] && ! $test_changed; then
        if [ "$kind" = feature ] && [ -s "$tmp/sources" ]; then
            test_way "$(jq -rn 'input|.path' "$tmp/sources")"
            refuse 'no changed test since merge base'
        fi
        no_test_way 'no changed test since merge base'
    fi
    printf -v next 'vi %q' "$root/ff.config.json"
    [[ "$cmd" != *"no test specified"* ]] || refuse 'placeholder test command'
    # npm, pnpm and yarn at the top read this package.json; with a folder or a workspace named they read another.
    top_test='(^|[;&|])[[:space:]]*([A-Za-z_][A-Za-z0-9_]*=[^[:space:]]*[[:space:]]+)*(npm|pnpm|yarn)[[:space:]]+(run[[:space:]]+)?(test|t)($|[[:space:];&|])'
    elsewhere='(^|[;&|(])[[:space:]]*cd[[:space:]]|[[:space:]](--prefix|--workspaces?|-w|-ws|-C|--dir|--filter|-F|-r|--recursive|--cwd)($|[[:space:]=])'
    if [[ "$cmd" =~ $top_test ]] && ! [[ "$cmd" =~ $elsewhere ]]; then
        jq -e '.scripts.test | type=="string" and test("\\S") and (contains("no test specified")|not)' package.json >/dev/null ||
            refuse 'missing or placeholder test script in package.json'
    fi
    # Job control gives the test command its own process group on both
    # macOS and Linux. A timeout must also stop its descendants.
    stop_tests() {
        if [ -n "$runner" ]; then kill -KILL -- "-$runner" || :; fi
        if [ -n "$timer" ]; then
            kill -KILL -- "-$timer" || :
            wait "$timer" || :
        fi
    }
    runner= timer=
    trap 'stop_tests; cleanup' EXIT
    trap 'exit 1' HUP INT TERM
    set -m
    (
        if [ "$locale_set" ]; then export LC_ALL=$caller_locale; else unset LC_ALL; fi
        if [ "$literal_set" ]; then export GIT_LITERAL_PATHSPECS=$caller_literal; else unset GIT_LITERAL_PATHSPECS; fi
        exec bash -c "$cmd"
    ) </dev/null 2>&1 3>&- &
    runner=$!
    (
        set +m
        sleep "$limit" || :
        touch "$tmp/timeout"
        kill -KILL -- "-$runner" || :
    ) &
    timer=$!
    code=0
    wait "$runner" || code=$?
    stop_tests
    trap cleanup EXIT
    trap - HUP INT TERM
    set +m
    next="$ff red --by vendor:name"
    if [ "$action" = qa ]; then next="$ff qa --tried TEXT --by vendor:name"; fi
    [ ! -f "$tmp/timeout" ] || refuse "test timeout after $limit seconds"
    if [ "$action" = qa ]; then
        [ "$code" = 0 ] || refuse "QA failed ($code)"
        clean
        record_qa
    fi
    [ "$code" != 0 ] || refuse 'tests passed'
    [ "$code" != 124 ] || refuse 'test command timed out'
    [ "$code" -lt 126 ] || refuse "test command failed to run or received signal ($code)"
    if [ "$code" = 5 ] && [[ "$cmd" = *pytest* ]]; then refuse 'pytest collected no tests'; fi
    jq -s --arg command "$cmd" --argjson exitCode "$code" --arg time "$(date -u +%FT%TZ)" '
        {command:$command,exitCode:$exitCode,time:$time,
         sources:(reduce .[] as $s ({}; .[$s.path] += [$s.blob]))}' "$tmp/sources" >"$tmp/new"
    type=red
fi
publish "$type"
