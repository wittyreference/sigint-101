#!/bin/bash
# ABOUTME: Aggregate structured events into evaluation metrics.
# ABOUTME: Produces per-session and overall summaries from events.jsonl.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Cross-platform helpers (portable date, etc.) — shared with the hooks
source "$PROJECT_ROOT/.claude/hooks/_platform.sh"
# Resolve EVENTS_FILE: the live events.jsonl, else the newest rotated events-*.jsonl archive.
source "$SCRIPT_DIR/_resolve-events-file.sh"

# Detect meta-mode for correct log path
if [ -d "$PROJECT_ROOT/.meta" ]; then
    LOG_DIR="$PROJECT_ROOT/.meta/logs"
else
    LOG_DIR="$PROJECT_ROOT/.claude/logs"
fi
EVAL_DIR="$LOG_DIR/evaluations"
resolve_events_file "$LOG_DIR"

mkdir -p "$EVAL_DIR"

if [ -z "$EVENTS_FILE" ] || [ ! -f "$EVENTS_FILE" ]; then
    echo "No events file found. Run some Claude Code sessions first."
    exit 0
fi

# Period filter (default: all time)
PERIOD="${1:-all}"
PERIOD_FILTER=""
if [ "$PERIOD" = "today" ]; then
    PERIOD_FILTER=$(date -u +%Y-%m-%d)
    echo "Evaluation Summary — Today ($PERIOD_FILTER)"
elif [ "$PERIOD" = "week" ]; then
    # Last 7 days
    PERIOD_FILTER=$(portable_date_relative 7)
    echo "Evaluation Summary — Last 7 days (since $PERIOD_FILTER)"
else
    echo "Evaluation Summary — All time"
fi

echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

# Build the summary using jq
jq -sr --arg period "$PERIOD_FILTER" '
  # Filter by period if specified
  (if $period != "" then [.[] | select(.timestamp >= $period)] else . end) as $events |

  # Total counts by type
  ($events | group_by(.event_type) | map({key: .[0].event_type, value: length}) | from_entries) as $counts |

  # Session count
  ($events | map(.session_id) | unique | length) as $sessions |

  # Safety checks
  ([$events[] | select(.event_type == "safety_check")] | length) as $safety_total |
  ([$events[] | select(.event_type == "safety_check" and .result == "detected")] | length) as $safety_blocked |

  # Task outcomes (pipeline effectiveness)
  ([$events[] | select(.event_type == "task_outcome")] | length) as $task_total |
  ([$events[] | select(.event_type == "task_outcome" and .result == "success")] | length) as $task_success |
  ([$events[] | select(.event_type == "task_outcome" and .result == "failure")] | length) as $task_failure |
  ([$events[] | select(.event_type == "task_outcome" and .retries == 0 and .result == "success")] | length) as $task_first_try |
  ([$events[] | select(.event_type == "task_outcome" and .human_intervention == true)] | length) as $task_human |

  # Deploy outcomes
  ([$events[] | select(.event_type == "deploy_outcome")] | length) as $deploy_total |
  ([$events[] | select(.event_type == "deploy_outcome" and .result == "success")] | length) as $deploy_success |

  # P3 trace vocabulary (skill_start / skill_end / verification_run / state_transition).
  # Field names follow OTEL GenAI semconv: gen_ai.operation.name / iff.exit_code / iff.duration_ms.
  ([$events[] | select(.event_type == "skill_start")] | length) as $skill_starts |
  ([$events[] | select(.event_type == "skill_end")] | length) as $skill_ends |
  ([$events[] | select(.event_type == "verification_run")] | length) as $verifies_total |
  ([$events[] | select(.event_type == "verification_run" and ."iff.exit_code" == 0)] | length) as $verifies_pass |
  ([$events[] | select(.event_type == "state_transition")] | length) as $state_transitions |

  # Build output
  {
    period: (if $period != "" then $period else "all" end),
    total_events: ($events | length),
    sessions: $sessions,
    event_counts: $counts,
    safety: {
      total_checks: $safety_total,
      blocked: $safety_blocked
    },
    pipeline: {
      task_outcomes: $task_total,
      completion_rate: (if $task_total > 0 then (($task_success * 100 / $task_total) | . * 10 | round / 10) else null end),
      first_try_rate: (if $task_total > 0 then (($task_first_try * 100 / $task_total) | . * 10 | round / 10) else null end),
      failure_count: $task_failure,
      human_intervention_rate: (if $task_total > 0 then (($task_human * 100 / $task_total) | . * 10 | round / 10) else null end),
      by_phase: ([$events[] | select(.event_type == "task_outcome")] | group_by(.phase) | map({
        key: .[0].phase,
        value: {
          total: length,
          success: ([.[] | select(.result == "success")] | length),
          first_try: ([.[] | select(.retries == 0 and .result == "success")] | length)
        }
      }) | from_entries)
    },
    harness: {
      skill_starts: $skill_starts,
      skill_ends: $skill_ends,
      span_balance: ($skill_starts - $skill_ends),
      verifications_total: $verifies_total,
      verifications_passed: $verifies_pass,
      verification_pass_rate: (if $verifies_total > 0 then (($verifies_pass * 100 / $verifies_total) | . * 10 | round / 10) else null end),
      state_transitions: $state_transitions,
      by_skill: ([$events[] | select(.event_type == "skill_end" and (."gen_ai.operation.name" // null) != null)] | group_by(."gen_ai.operation.name") | map({
        key: .[0]."gen_ai.operation.name",
        value: {
          invocations: length,
          mean_duration_ms: ([.[] | ."iff.duration_ms" | select(. != null)] | if length > 0 then (add / length | round) else null end),
          success: ([.[] | select(."iff.exit_code" == 0)] | length),
          duration_missing: ([.[] | select(."iff.duration_ms" == null)] | length),
          exit_code_missing: ([.[] | select(."iff.exit_code" == null)] | length)
        }
      }) | from_entries)
    },
    deploys: {
      total: $deploy_total,
      success_rate: (if $deploy_total > 0 then (($deploy_success * 100 / $deploy_total) | . * 10 | round / 10) else null end)
    }
  }
' "$EVENTS_FILE" | jq '.'

# Save to evaluations directory
SUMMARY_FILE="$EVAL_DIR/summary-$(date +%Y%m%d-%H%M%S).json"
jq -sr --arg period "$PERIOD_FILTER" '
  (if $period != "" then [.[] | select(.timestamp >= $period)] else . end) as $events |
  ($events | group_by(.event_type) | map({key: .[0].event_type, value: length}) | from_entries) as $counts |
  ($events | map(.session_id) | unique | length) as $sessions |
  ([$events[] | select(.event_type == "safety_check")] | length) as $safety_total |
  ([$events[] | select(.event_type == "safety_check" and .result == "detected")] | length) as $safety_blocked |
  ([$events[] | select(.event_type == "task_outcome")] | length) as $task_total |
  ([$events[] | select(.event_type == "task_outcome" and .result == "success")] | length) as $task_success |
  ([$events[] | select(.event_type == "task_outcome" and .retries == 0 and .result == "success")] | length) as $task_first_try |
  ([$events[] | select(.event_type == "task_outcome" and .human_intervention == true)] | length) as $task_human |
  ([$events[] | select(.event_type == "deploy_outcome")] | length) as $deploy_total |
  ([$events[] | select(.event_type == "deploy_outcome" and .result == "success")] | length) as $deploy_success |
  ([$events[] | select(.event_type == "skill_start")] | length) as $skill_starts |
  ([$events[] | select(.event_type == "skill_end")] | length) as $skill_ends |
  ([$events[] | select(.event_type == "verification_run")] | length) as $verifies_total |
  ([$events[] | select(.event_type == "verification_run" and ."iff.exit_code" == 0)] | length) as $verifies_pass |
  ([$events[] | select(.event_type == "state_transition")] | length) as $state_transitions |
  {
    generated_at: (now | strftime("%Y-%m-%dT%H:%M:%SZ")),
    period: (if $period != "" then $period else "all" end),
    total_events: ($events | length),
    sessions: $sessions,
    event_counts: $counts,
    safety: { total_checks: $safety_total, blocked: $safety_blocked },
    pipeline: {
      task_outcomes: $task_total,
      completion_rate: (if $task_total > 0 then (($task_success * 100 / $task_total) | . * 10 | round / 10) else null end),
      first_try_rate: (if $task_total > 0 then (($task_first_try * 100 / $task_total) | . * 10 | round / 10) else null end),
      human_intervention_rate: (if $task_total > 0 then (($task_human * 100 / $task_total) | . * 10 | round / 10) else null end)
    },
    harness: {
      skill_starts: $skill_starts,
      skill_ends: $skill_ends,
      span_balance: ($skill_starts - $skill_ends),
      verifications_total: $verifies_total,
      verifications_passed: $verifies_pass,
      verification_pass_rate: (if $verifies_total > 0 then (($verifies_pass * 100 / $verifies_total) | . * 10 | round / 10) else null end),
      state_transitions: $state_transitions
    },
    deploys: {
      total: $deploy_total,
      success_rate: (if $deploy_total > 0 then (($deploy_success * 100 / $deploy_total) | . * 10 | round / 10) else null end)
    }
  }
' "$EVENTS_FILE" > "$SUMMARY_FILE"

echo ""
echo "Summary saved to: $SUMMARY_FILE"
