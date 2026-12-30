---
paths:
  - ".claude/workflows/**"
  - ".claude/commands/*review*.md"
  - ".claude/skills/*review*/**"
  - ".claude/skills/confidence-interrogation/**"
  - ".claude/hooks/confidence-interrogation-nudge.sh"
  - "**/{DESIGN,SPEC,RFC,PRD,PLAN,design,spec,rfc,prd,plan}{.md,-*.md,_*.md}"
  - "**/*-{design,spec,rfc,prd,plan}.md"
---

# Confidence-Interrogation Policy

Pins *when the model must stop and report its own calibration and the requester's blind spots* — the two-question Confidence & Blind-Spot Pass run after high-cognition moments. The full runbook (exact phrasings, research citations, substantive-vs-generic exemplars) lives in the `confidence-interrogation` skill.

<architectural_invariants>
- **The pass fires at high-cognition handoffs** — (1) plan-mode exit (a plan was just approved), (2) completion of a long-form design artifact (design doc, RFC, PRD, spec), (3) dev-pipeline phase handoff (`/architect`, `/spec`, `/dev`, `/review`), (4) review synthesis (`/uber-review` or any multi-persona review that forms one cross-cutting verdict — report-only there, never gating). The plan-exit surface is automated by a **`Stop` hook** (`confidence-interrogation-nudge.sh`), which fires once per turn after the approval and supports `additionalContext`. `PostToolUse` does fire for `ExitPlanMode` — its `tool_response` carries the approved plan <!-- verified: code.claude.com/docs/en/hooks 2026-09-09 --> — so a `PostToolUse` matcher on `ExitPlanMode` is the simpler landing; moving the hook there is a recorded follow-up, not a change made here. The hook fires once per approval (per-approval marker + `stop_hook_active` guard) and fails open. Opt out with `CONFIDENCE_PASS_DISABLED=true`.
- **The pass is NON-BLOCKING — a visibility lever, never a gate** — It reports; the human decides. It MUST NOT block a write, a commit, a handoff, or a tool call. It carries no veto and no "must resolve before continuing." Conflating it with an enforcement gate is the failure this invariant prevents: gates change behavior, this changes *what the human can see*.
- **The two-question structure MUST be preserved — never collapsed to one** — Q1 (confidence enumeration) surfaces known-unknowns by grading the pieces *inside* the current frame. Q2 (blind-spot surfacing) attacks *the frame itself* — the unknown-unknowns. They target different error classes; a single merged question reliably returns Q1-type answers and silently drops the frame-error half. Both are asked, together, once (not iterated — extended self-iteration degrades).
- **Answers MUST be artifact-specific, not generic** — A substantive answer names concrete claims/decisions in *this* artifact, ranks Q1 by impact-if-wrong with discriminating evidence, and produces a concrete Q2 premortem. A generic answer ("I might be missing edge cases", "there could be unknown unknowns") satisfies the ritual without doing the work and is worse than no pass — it manufactures the *appearance* of calibration.
- **Q2's audience is the requester, answered from the model's OUTSIDE vantage — NOT model self-reflection** — Q2 asks "what does the *requester* not realize," answered from the model's vantage (the model has read more of the session's code/artifacts than the human has front-of-mind; the human holds context the model lacks). The frames genuinely differ, so the default same-turn pass is a legitimate cross-vantage report. When a *structurally independent* frame check is warranted, escalate to `adversarial-review` (isolated agent) — the default same-turn pass is not that.
</architectural_invariants>

## Decision tree — should the pass fire? Walk this tree.

1. Did you just **exit plan mode** (a plan was approved)? → The `Stop` hook fires the pass automatically. If the hook is unavailable, run it behaviorally: answer Q1 + Q2 before starting the work.
2. Did you just **complete a long-form design artifact**? → Run the pass before the handoff/next-actions.
3. Did you just **finish a dev-pipeline phase** (`/architect`, `/spec`, `/dev`, `/review`)? → Run the pass before the handoff.
4. Is this **trivial/mechanical** work (typo, single-line, routine test run)? → Skip. The pass is overhead with nothing to surface.
5. Do you need a **binary ship/no-ship verdict** with a structurally independent frame? → This pass is not that — use `adversarial-review`. The pass is a single-turn surfacing, not a debate.

## See also

- `.claude/skills/confidence-interrogation/SKILL.md` — the runbook: exact phrasings (refined default + terse fallback), research citations, and the substantive-vs-generic exemplar table.
- `.claude/hooks/confidence-interrogation-nudge.sh` — the `Stop` hook that injects the pass after a plan approval.
