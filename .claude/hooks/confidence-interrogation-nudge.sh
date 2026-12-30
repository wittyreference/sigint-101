#!/bin/bash
# ABOUTME: Stop hook — after a plan is approved (ExitPlanMode), inject the two-question Confidence & Blind-Spot Pass.
# ABOUTME: Bound to Stop (fires once per turn after the approval, supports additionalContext); PostToolUse also fires for ExitPlanMode, a simpler landing recorded as a follow-up. Sole-JSON stdout; once per approval; fail-open; opt-out CONFIDENCE_PASS_DISABLED.

# ============================================
# PARSE STOP-EVENT INPUT FROM STDIN
# ============================================
# Claude Code passes Stop-event JSON on stdin: {transcript_path, stop_hook_active,
# session_id, ...}. Read via the `read` builtin (not `cat`) so stdin capture never
# depends on PATH — a masked PATH must still reach the fail-open guards below.
_CI_INPUT=""
if [ ! -t 0 ]; then
    _CI_INPUT="$(IFS= read -r -d '' _ci_all 2>/dev/null; printf '%s' "$_ci_all")"
fi

# No jq → cannot parse the transcript → fail-open (the nudge is best-effort).
command -v jq >/dev/null 2>&1 || exit 0
[ -n "$_CI_INPUT" ] || exit 0

# ============================================
# OPT-OUT — dedicated kill-switch. This pass is for whoever is doing the
# high-cognition work, so it always fires; the only suppression is this env var.
# ============================================
[ "${CONFIDENCE_PASS_DISABLED:-}" = "true" ] && exit 0

# ============================================
# RE-FIRE GUARD 1 — stop_hook_active. When Claude continues *because* a Stop hook
# fed it context, the next Stop carries stop_hook_active=true. Bail immediately so
# we never loop (Claude Code force-overrides a Stop hook after 8 consecutive
# continuations; we must not contribute to that count).
# ============================================
_CI_STOP_ACTIVE="$(printf '%s' "$_CI_INPUT" | jq -r '.stop_hook_active // false' 2>/dev/null)"
[ "$_CI_STOP_ACTIVE" = "true" ] && exit 0

_CI_TRANSCRIPT="$(printf '%s' "$_CI_INPUT" | jq -r '.transcript_path // empty' 2>/dev/null)"
{ [ -n "$_CI_TRANSCRIPT" ] && [ -f "$_CI_TRANSCRIPT" ]; } || exit 0

_CI_SESSION_ID="$(printf '%s' "$_CI_INPUT" | jq -r '.session_id // empty' 2>/dev/null)"
# Sanitize the session id before it is ever used as a marker filename: keep only
# [A-Za-z0-9_-] so a crafted value (e.g. "../../x") can't escape .sessions/.
_CI_SESSION_ID="${_CI_SESSION_ID//[^A-Za-z0-9_-]/}"
[ -n "$_CI_SESSION_ID" ] || exit 0

# ============================================
# DETECT A FRESH PLAN APPROVAL in the transcript.
# An ExitPlanMode approval is a tool_result whose tool_use_id matches an
# ExitPlanMode tool_use AND whose content STARTS WITH the positive sentinel
# "User has approved your plan." — that sentinel (NOT the absence of a rejection
# string) is the discriminator. Key on the tool_result of a SPECIFIC tool_use_id;
# do NOT blind-grep the transcript: the plan BODY text contains "approved"/
# "rejected" and would false-match. content may be a plain string OR an array of
# blocks — concatenate every block's .text so a non-text block (e.g. image) in
# front of the text doesn't hide the sentinel. Each transcript line is one JSON
# object (JSONL); slurp with -s. Take the most recent approved tool_use_id.
# ============================================
_CI_APPROVED_ID="$(jq -rs '
  (map(.. | objects | select(.type? == "tool_use" and .name? == "ExitPlanMode") | .id)) as $planids
  | (map(.. | objects
        | select(.type? == "tool_result" and (.tool_use_id? != null)
                 and ((.content // "")
                      | if type == "array" then (map(.text? // "") | join("")) else tostring end
                      | startswith("User has approved your plan."))
        ) | .tool_use_id)) as $approved
  | [ $planids[] | select(. as $p | $approved | index($p)) ]
  | last // empty
' "$_CI_TRANSCRIPT" 2>/dev/null)"

[ -n "$_CI_APPROVED_ID" ] || exit 0   # no approved plan in this transcript → nothing to do

# ============================================
# RE-FIRE GUARD 2 — per-approval marker keyed on the ExitPlanMode tool_use_id.
# Inject exactly once per distinct approval, never per turn.
# ============================================
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/_meta-mode.sh" 2>/dev/null
ff_can_write_state || exit 0

_CI_SAFE_ID="${_CI_APPROVED_ID//[^A-Za-z0-9_-]/}"
_CI_SESSION_BASE="$(dirname "${CLAUDE_PENDING_ACTIONS:-$PROJECT_ROOT/.claude/pending-actions.md}")"
_CI_SESSIONS_DIR="$_CI_SESSION_BASE/.sessions"
_CI_MARKER="$_CI_SESSIONS_DIR/${_CI_SESSION_ID}.confidence-planexit-${_CI_SAFE_ID}"
mkdir -p "$_CI_SESSIONS_DIR" 2>/dev/null
[ -f "$_CI_MARKER" ] && exit 0           # already nudged for this approval
touch "$_CI_MARKER" 2>/dev/null          # set before emit (best-effort; at-most-once intent)

# ============================================
# SIDE EFFECT (OFF stdout) — measurement event. Best-effort; never touches stdout.
# ============================================
# shellcheck source=/dev/null
if source "$SCRIPT_DIR/_emit-event.sh" 2>/dev/null; then
    EMIT_SESSION_ID="$_CI_SESSION_ID"
    emit_event "confidence_pass" "$(jq -nc '{surface:"plan-exit", has_q1:true, has_q2:true}')" >/dev/null 2>&1
fi

# ============================================
# SOLE STDOUT — the two-question pass as Stop additionalContext. At most ONE JSON
# object on stdout, nothing else (plain text mixed in won't parse → nudge dropped).
# No decision:"block" — we ADD context for the next turn, not force-continue.
# ============================================
read -r -d '' _CI_NUDGE <<'NUDGE'
A plan was just approved. Before starting the work, run the Confidence & Blind-Spot Pass (see the confidence-interrogation skill). Answer BOTH in your next reply, with artifact-specific detail (not generic hedges):

1. Confidence (known-unknowns): List the specific claims, decisions, or assumptions in the plan you just produced that you are least confident in. Rank them by impact — if this one is wrong, how much does the conclusion change? For each, name the one piece of evidence that would most move your confidence.

2. Blind spot (frame-error): What's the biggest thing I (the requester) probably don't realize about this situation right now? Run a quick premortem: assume we're months ahead and this went badly wrong — what unexamined assumption, out-of-frame constraint, or unnamed stakeholder/failure mode does that story expose?
NUDGE

jq -nc --arg ctx "$_CI_NUDGE" '{hookSpecificOutput:{hookEventName:"Stop",additionalContext:$ctx}}'
exit 0
