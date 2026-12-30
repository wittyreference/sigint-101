# ABOUTME: Serve-stale-while-revalidate helper for session-start check scripts.
# ABOUTME: Caller serves its own cached output; this kicks a detached, single-flight background refresh when stale.

# This is a sourced library, not an executable — no shebang, no `set`. It must
# not alter the caller's shell options. Source it, then call refresh_if_stale.
#
# The pattern it codifies (already proven in scripts/check-integration.sh): a
# session-start hook must never block on live network/CPU work. The CALLER emits
# whatever the previous run cached (in its own channel/format — stderr one-liner,
# stdout digest, etc.) so the session is interactive immediately. This helper
# owns only the other half: if the cache is past its TTL, spawn ONE detached
# background refresh that updates the cache for the NEXT session. Stale-but-
# instant beats fresh-but-blocking.
#
# Serving and revalidating are split deliberately: callers serve on different
# channels (session-start warnings go to stderr; digests to stdout), so a helper
# that printed for them would force the wrong channel on someone.

# Acquire a non-blocking, portable single-flight lock. mkdir is atomic on every
# Unix and works where flock is absent (macOS has no flock/setsid). Returns 0 to
# the winner, 1 to losers — so only one refresh runs even across concurrent
# sessions. Mirrors check-integration.sh acquire_lock/release_lock.
_ss_acquire_lock() {
    local lock_dir="$1"
    mkdir -p "$(dirname "$lock_dir")" 2>/dev/null || true
    if mkdir "$lock_dir" 2>/dev/null; then
        echo "$$" > "$lock_dir/pid" 2>/dev/null || true
        return 0
    fi
    return 1
}

_ss_release_lock() {
    local lock_dir="$1"
    [ -d "$lock_dir" ] && rm -rf "$lock_dir" 2>/dev/null || true
}

# True if $path exists and was last modified less than $ttl seconds ago. Reads a
# unix-epoch mtime via the portable stat shims used elsewhere in the repo
# (BSD `stat -f %m` vs GNU `stat -c %Y`). A missing path or unreadable mtime is
# treated as expired (return 1), so the refresh fires. Works on both files and
# directories (the lock dir reuses it for stale-lock reclamation).
_ss_fresh() {
    local path="$1" ttl="$2"
    [ -e "$path" ] || return 1
    local mtime now
    # GNU first: on Linux "stat -f" means the file system and prints text before it fails.
    mtime=$(stat -c '%Y' "$path" 2>/dev/null || stat -f '%m' "$path" 2>/dev/null || echo 0)
    [ "$mtime" -gt 0 ] 2>/dev/null || return 1
    now=$(date +%s)
    [ "$(( now - mtime ))" -lt "$ttl" ]
}

# refresh_if_stale <cache_file> <ttl_seconds> <lock_dir> <refresh_cmd...>
#
# If <cache_file> is fresher than <ttl_seconds>, do nothing (return 0 instantly).
# Otherwise spawn <refresh_cmd> in a fully detached background process (all fds
# redirected + disown, so it survives the hook's exit — macOS has no setsid) and
# return immediately. Single-flight via <lock_dir>: only the lock winner spawns;
# concurrent callers return without double-refreshing.
#
# The refresh command MUST write <cache_file> itself (temp-file + atomic rename)
# and is expected to be idempotent. This function never blocks on it and never
# prints — the caller is responsible for serving the cached content.
refresh_if_stale() {
    local cache_file="$1" ttl="$2" lock_dir="$3"
    shift 3
    # Remaining args are the refresh command + its args.

    # Fresh cache → nothing to do.
    if _ss_fresh "$cache_file" "$ttl"; then
        return 0
    fi

    # Stale or absent → refresh in the background, but only if we win the lock.
    # A stale lock from a crashed prior refresh would wedge this permanently, so
    # treat a lock dir older than the TTL as abandoned and reclaim it.
    if [ -d "$lock_dir" ] && ! _ss_fresh "$lock_dir" "$ttl"; then
        rm -rf "$lock_dir" 2>/dev/null || true
    fi

    if _ss_acquire_lock "$lock_dir"; then
        (
            trap '_ss_release_lock "$lock_dir"' EXIT
            "$@" >/dev/null 2>&1
        ) </dev/null >/dev/null 2>&1 &
        disown 2>/dev/null || true
    fi
    return 0
}
