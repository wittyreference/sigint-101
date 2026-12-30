#!/bin/bash
# ABOUTME: Shared bounded stdin reader for Claude Code hooks.
# ABOUTME: Reads non-TTY stdin with an idle limit (~3s) so an open pipe cannot hang a hook.

# read_hook_stdin [VAR_NAME]
#
# Reads non-TTY stdin into VAR_NAME (default: HOOK_INPUT) in the current shell so
# signal traps clean up the background reader and temporary file on TERM/INT.
# The limit is an idle limit (~3s with no new bytes), never a total-time limit,
# so large payloads that keep arriving are preserved intact.
#
# Returns 0 on success (including empty, closed or intentional idle stop)
# and non-zero if capturing stdin fails (e.g., temp-file write error such as
# ulimit -f / ENOSPC, unreadable temp file, or invalid stdin fd). On failure,
# VAR_NAME is set to the empty string so no partial data is treated as complete.
# Validating hooks must fail closed (exit 2) on a non-zero return; logging-only
# hooks may ignore it and continue.
read_hook_stdin() {
    local _READ_TARGET="${1:-HOOK_INPUT}"
    local _READ_BUF=""
    local _READ_STATUS=0

    # Duplicate to a different fd: <&0 alone can be a no-op on a closed fd.
    # A write-only fd duplicates successfully and must still pass the reader.
    if [ ! -e /dev/fd/0 ] && [ ! -L /dev/fd/0 ] && ! { : 9<&0; } 2>/dev/null; then
        exec </dev/null
    elif [ ! -t 0 ]; then
        # Bash read returns 1 for both EOF and I/O errors. Capture stderr
        # together with a length-prefixed result: a read diagnostic before
        # the length makes the result invalid. A final dot keeps trailing
        # newlines intact across command substitution.
        local LC_ALL=C _READ_LENGTH
        # A pipe may deliver less than 64 KiB per read. Require matching
        # input/output records and the exact byte count from GNU/BSD dd.
        # Stream data to fd 3 and append the count so trailing newlines
        # survive command substitution and the caller can detect NUL loss.
        _read_stdin_block() {
            local stats bytes
            stats=$(LC_ALL=C dd bs=65536 count=1 2>&1 >&3) || return 1
            bytes=${stats##*$'\n'}
            bytes=${bytes%% *}
            case "$stats" in
                "1+0 records in"$'\n'"1+0 records out"$'\n'*) [ "$bytes" = 65536 ] || return 1 ;;
                "0+1 records in"$'\n'"0+1 records out"$'\n'*) [ "$bytes" -gt 0 ] && [ "$bytes" -lt 65536 ] || return 1 ;;
                "0+0 records in"$'\n'"0+0 records out"$'\n'*) [ "$bytes" = 0 ] || return 1 ;;
                *) return 1 ;;
            esac
            printf ':%s' "$bytes"
        }

        _read_stdin_checked() {
            local byte chunk="" rc
            if [ "$1" = file ]; then
                # Read through EOF. A successful read found a NUL delimiter.
                rc=0
                IFS= read -r -d '' _READ_BUF || rc=$?
                [ "$rc" -eq 1 ] || return 1
            else
                local fast=0 block count
                if [ "${BASH_VERSINFO[0]}" -ge 4 ] && command -v dd >/dev/null 2>&1; then
                    fast=1
                fi
                # Only the first byte waits. Bash 3.2 stays on timed byte reads.
                while :; do
                    rc=0
                    IFS= read -r -d '' -n 1 -t 3 byte || rc=$?
                    case "$rc" in
                        0) [ -n "$byte" ] || return 1 ;; # Embedded NUL
                        1|142) break ;; # EOF or idle timeout
                        *) return 1 ;;
                    esac
                    chunk+="$byte"
                    if [ "$fast" -eq 1 ] && read -t 0; then
                        block=$(_read_stdin_block 3>&1) || return 1
                        count=${block##*:}
                        block=${block%:*}
                        [ "${#block}" = "$count" ] || return 1
                        chunk+="$block"
                    fi
                    if [ "${#chunk}" -ge 1024 ]; then
                        _READ_BUF+="$chunk"
                        chunk=""
                    fi
                done
                _READ_BUF+="$chunk"
            fi
            printf '%s:%s.' "${#_READ_BUF}" "$_READ_BUF"
        }

        # Bounded read: an open stdin that stops delivering must not hang the hook.
        # A background cat drains stdin into a temp file; the limit is an idle limit (~3s with
        # no new bytes), never a total-time limit, so data that keeps arriving is kept intact.
        _read_stdin_stop() {
            if [ -n "${_READ_PID:-}" ]; then
                kill "$_READ_PID" 2>/dev/null
                wait "$_READ_PID" 2>/dev/null
                _READ_PID=""
            fi
        }

        # Defer cancellation until both the filename and child PID are known.
        _READ_CANCEL=""
        _READ_PID=""
        _READ_TMP=""
        trap '_READ_CANCEL=143' TERM
        trap '_READ_CANCEL=130' INT
        _READ_TMP="$(mktemp 2>/dev/null)" || _READ_TMP=""
        if [ -n "$_READ_TMP" ]; then
            cat <&0 > "$_READ_TMP" 2>/dev/null &
            _READ_PID=$!
            trap '_read_stdin_stop; rm -f "$_READ_TMP"' EXIT
            trap 'exit 143' TERM
            trap 'exit 130' INT
            [ -z "$_READ_CANCEL" ] || exit "$_READ_CANCEL"
            _READ_SIZE=-1
            _READ_IDLE=0
            _READ_TIMED_OUT=0
            while kill -0 "$_READ_PID" 2>/dev/null; do
                if ! _READ_NOW=$(wc -c < "$_READ_TMP" 2>/dev/null); then
                    _READ_STATUS=1
                    break
                fi
                _READ_NOW="${_READ_NOW//[[:space:]]/}"
                if [ "$_READ_NOW" != "$_READ_SIZE" ]; then
                    _READ_SIZE="$_READ_NOW"
                    _READ_IDLE=0
                else
                    _READ_IDLE=$((_READ_IDLE + 1))
                    if [ "$_READ_IDLE" -ge 30 ]; then
                        _READ_TIMED_OUT=1
                        break
                    fi
                fi
                sleep 0.1
            done
            _READ_RC=0
            _READ_KILLED=0
            if [ "$_READ_TIMED_OUT" -eq 1 ] || [ "$_READ_STATUS" -ne 0 ]; then
                if kill "$_READ_PID" 2>/dev/null; then
                    _READ_KILLED=1
                fi
            fi
            wait "$_READ_PID" 2>/dev/null || _READ_RC=$?
            _READ_PID=""
            # Accept SIGTERM only when we stopped the reader ourselves.
            if [ "$_READ_RC" -ne 0 ] && ! { [ "$_READ_KILLED" -eq 1 ] && [ "$_READ_RC" -eq 143 ]; }; then
                _READ_STATUS=1
            fi
            if [ "$_READ_STATUS" -eq 0 ]; then
                # Check the completed file independently of the writer.
                if ! _READ_SIZE=$(wc -c < "$_READ_TMP") ||
                   ! _READ_BUF=$(_read_stdin_checked file < "$_READ_TMP" 2>&1); then
                    _READ_STATUS=1
                fi
                _READ_SIZE="${_READ_SIZE//[[:space:]]/}"
            fi
            rm -f "$_READ_TMP"
            trap - EXIT TERM INT
        else
            trap - TERM INT
            [ -z "$_READ_CANCEL" ] || exit "$_READ_CANCEL"
            _READ_BUF=$(_read_stdin_checked stdin 2>&1) || _READ_STATUS=1
        fi
        if [ "$_READ_STATUS" -eq 0 ]; then
            _READ_LENGTH=${_READ_BUF%%:*}
            _READ_BUF=${_READ_BUF#*:}
            _READ_BUF=${_READ_BUF%.}
            if [ "$_READ_LENGTH" != "${#_READ_BUF}" ] ||
               { [ -n "$_READ_TMP" ] && [ "$_READ_SIZE" != "$_READ_LENGTH" ]; }; then
                _READ_STATUS=1
            fi
        fi
        unset -f _read_stdin_block
        unset -f _read_stdin_checked
        unset -f _read_stdin_stop
        unset _READ_TMP _READ_PID _READ_SIZE _READ_IDLE _READ_NOW _READ_CANCEL _READ_TIMED_OUT _READ_KILLED _READ_RC
        # Detach consumed stdin so child hooks (e.g. flywheel-doc-check.sh) never
        # inherit an open idle pipe and wait for a second idle timeout.
        [ -r /dev/null ] && exec </dev/null
    fi

    [ "$_READ_STATUS" -eq 0 ] || _READ_BUF=""
    printf -v "$_READ_TARGET" '%s' "$_READ_BUF"
    return "$_READ_STATUS"
}
