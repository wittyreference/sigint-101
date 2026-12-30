---
paths:
  - ".claude/workflows/**"
  - ".claude/commands/*review*.md"
  - ".claude/skills/*review*/**"
---

# Deep-Thinking Policy

Pins the *thinking-depth* levers — how hard the model reasons, independent of which model reasons. Set these deliberately for judgment-heavy work (reviews, validation, design). Thinking depth and model choice are independent levers.

<architectural_invariants>
- **Reviews & validation raise the effort level at synthesis; `ultrathink` in a prompt text is a nudge, not the lever.** The arbiter / verdict-formation / synthesis step is where depth pays, and the lever that buys it is the effort level: `agent({ effort: 'xhigh' })` on the synthesis call of a workflow (the `agent()` option per the workflow-authoring reference), `effort:` in a skill's frontmatter, or the session setting. `ultrathink` adds an in-context instruction on that turn; typed at the terminal prompt (v2.1.311 and later), in VS Code's chat box or in a local session of the desktop app's Code tab (v2.1.316 and later) it can also raise the turn to `xhigh`, but for the prompt text of a workflow or subagent the docs state no such raise — so keep it there as a harmless prefix at the verdict step, never as the mechanism; `think` / `think hard` / `think more` are passed through as ordinary prompt text. `high` is the floor for this work, not the ceiling, and it has to be SET: the model's own default is `medium` on Fable 5.2, Opus 5.5 and later, Sonnet 5.5 and later, and Haiku 5.5 (`xhigh` on Opus 4.7, `high` on the other models with effort levels). `max` is documented as prone to overthinking. Tier depth by role — `low` on mechanical stages, `xhigh` on the seat that rules, never scattered across every coverage persona — and move a tier only on observed evidence (a verdict that flips on re-run, a spot-check that fails), not on suspicion. <!-- verified: code.claude.com/docs/en/model-config 2026-12-23 -->
- **Sustained complex work should raise the session effort level.** For multi-hour review / validation / design sessions, set a higher effort level rather than relying on per-turn keywords. Manual thinking-token budgets are deprecated in favor of effort levels on recent models. Reserve `xhigh` for the seat that rules; treat `max` as test-before-adopting — the docs flag it as prone to overthinking.
- **Thinking depth and agent fan-out are independent levers.** Use both, neither, or one — don't substitute. A judge panel of N doesn't replace raised effort at synthesis; raised effort doesn't replace the coverage that fan-out provides.
- **Output styles are presentation, not depth.** An output style modifies the system prompt (how the model communicates), not how hard it reasons. NEVER swap output style as a stand-in for `ultrathink` or higher effort — track them as orthogonal concerns.
</architectural_invariants>

## Decision tree — reaching for deep thinking? Walk this tree.

1. Is the depth need a **single-turn surprise** (one prompt, unusual reasoning load)? → Type `ultrathink` in the prompt (an in-context nudge that can also raise the turn to `xhigh`), or — inside a workflow — set `effort` on that one `agent()` call. Don't change the session effort.
2. Is the depth need **sustained across a multi-hour session** (review marathon, validation sweep, design drafting)? → Raise the session effort level.
3. Is the **approach itself uncertain** (multi-file change, unfamiliar codebase, non-obvious tradeoffs)? → Enter plan mode. Orthogonal to thinking depth — you can be in plan mode AND want `ultrathink` on a particular synthesis turn.
4. Are you about to spawn **>5 parallel finders**? → Use a structured workflow (structured progress, schema-validated returns, resumability, budget tracking), not an ad-hoc agent loop. A fan-out that calls another vendor's CLI or API spends that vendor's subscription quota or metered API spend only against a budget line recorded in the run's plan, with the expected turns stated up front (`.claude/rules/model-policy.md`).
5. Are you **verifying a binary verdict** (real bug / not; ship / hold; valid / invalid)? → Judge panel: 3 perspective-diverse skeptics (e.g. correctness / materiality / evidence-quality lenses), majority vote. NOT 3 identical refuters — diversity catches different failure modes than redundancy. Aggregation must preserve the minority: a judge-panel report carries each dissenting verdict verbatim and logs per-judge agreement. Judges receive anonymized inputs (no author, model, or commit attribution). Same-family judges are a self-consistency ensemble, not independent votes — never report unanimity as certainty.

## Quick reference

| Where | Correct lever |
|-------|---------------|
| Single-turn surprise / one-off escalation | `ultrathink` typed at the prompt, or per-call `effort` |
| Sustained complex work (review, validation, design) | Raise session effort level |
| Unknown approach, multi-file change, unfamiliar codebase | Plan mode |
| >5 parallel finders | Structured workflow, not an ad-hoc agent loop |
| Verifying a binary verdict | Judge panel + perspective-diverse skeptics; dissent printed verbatim, inputs anonymized |
| Output styles | Presentation only — NOT a depth lever |
