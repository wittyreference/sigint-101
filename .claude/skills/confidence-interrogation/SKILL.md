---
name: confidence-interrogation
description: Two-question confidence + blind-spot pass run after high-cognition moments (plan-mode exit, design-artifact completion, dev-pipeline phase handoff, review synthesis). Q1 surfaces known-unknowns (calibration); Q2 reports the requester's blind spots from the model's outside vantage. Use when finishing a plan, spec, design doc, or review handoff.
---

# Confidence & Blind-Spot Pass

A two-question pass run immediately after a high-cognition output (a plan, a spec, a design document, a pipeline-phase handoff). It is a **model→human report**, not a self-correction loop: the model does not silently rewrite its work — it surfaces, for the human, what it is least sure of and what the human may not realize.

The two questions are complementary by construction:

- **Q1 — confidence enumeration** grades the pieces *inside* the current frame (known-unknowns / calibration).
- **Q2 — blind-spot surfacing** attacks *the frame itself* (unknown-unknowns / frame-error), reported from the model's outside vantage on the requester's situation.

Collapsing the two into one question loses the unknown-unknowns half. They are asked together, once.

## When to Use

- Immediately after **exiting plan mode** (a plan was just approved).
- At the **completion of a long-form design artifact** (a design doc, RFC, PRD, or spec).
- At each **dev-pipeline phase handoff** (`/architect`, `/spec`, `/dev`, `/review`).
- At **review synthesis** (`/uber-review`, or any multi-persona review that forms a single cross-cutting verdict) — report-only; it never gates the review.
- Any time a long, high-cognition deliverable is about to be acted on and a cheap calibration check is worth the pause.

## When NOT to Use

- Trivial or mechanical work (typo fixes, single-line edits, routine test runs) — the pass is overhead with nothing to surface.
- Mid-task, before an artifact exists — there is nothing to calibrate against yet.
- As a *gate*. This pass NEVER blocks. It reports; the human decides. (It is a visibility lever, not an enforcement gate.)
- As a substitute for adversarial review. For a binary ship/no-ship verdict on a significant decision, use `adversarial-review` (isolated advocate + critic + arbiter). This pass is a single-pass surfacing, not a structured debate.

## Design Rationale

**Why two questions, not one.** Q1 and Q2 target different error classes. Q1 reduces overconfidence on enumerated items *within* the model's solution frame; Q2 targets *framing error* — the failure no amount of within-frame grading can catch. A single "what are you unsure about?" reliably returns Q1-type answers and silently drops the frame-error half.

**Why Q1 works (and the refined phrasing).** Models carry accessible self-knowledge of their own correctness (Kadavath et al. 2022, *Language Models (Mostly) Know What They Know*), and verbalized confidence is better-calibrated when the model reasons about the *basis* of its confidence rather than emitting a bare number (Tian et al. 2023, *Just Ask for Calibration*). Forcing engagement with *why* a judgment might be wrong — especially generating contradicting reasons — measurably improves calibration (Koriat, Lichtenstein & Fischhoff 1980; Lichtenstein, Fischhoff & Phillips 1982). The refined Q1 operationalizes this with impact-ranking + a discriminating-evidence prompt.

**Why Q2 works (and the premortem phrasing).** Prospective hindsight — imagining a future outcome as having *already happened* — increases correct identification of reasons for that outcome by ~30% (Mitchell, Russo & Pennington 1989, *Back to the Future*). Klein (2007, *Performing a Project Premortem*, HBR) operationalized this to surface risks that forward planning suppresses. The premortem framing is what makes Q2 reach *frame*-error rather than collapsing back into more Q1-style known-unknowns.

**Why a single pass, not an iteration loop.** This is deliberately *not* Self-Refine (Madaan et al. 2023) or Reflexion (Shinn et al. 2023) — those are correction loops that rewrite output across iterations. The value here is *visibility for the human*, not autonomous rewriting. And extended self-iteration degrades: LLMs converge to shared wrong answers through repeated debate ("Degeneration-of-Thought", Liang et al. 2023; "more non-expert interaction does not improve accuracy", Khan et al. ICML 2024). So: two questions, once.

**Why same-model answering is legitimate for Q2.** Q2 asks what the *requester* is missing, answered from the *model's* vantage — the model has read more of the session's code and artifacts than the human has front-of-mind, while the human holds business/political context the model lacks. The two frames genuinely differ, so this is a cross-vantage report, not a model auditing its own frame ("fish describing water"). This is why no fresh isolated agent is required for the default pass. (When the stakes justify a *structurally independent* frame check, escalate to `adversarial-review` — that is the tool for an isolated outside agent.)

## The Two Questions

The **refined forms are the default**. The terse originals are preserved as a lighter-touch fallback (they are what the paradigm's gains were first measured on; useful when a quick pass is wanted).

### Q1 — Confidence enumeration (known-unknowns)

**Default (refined):**
> List the specific claims, decisions, or assumptions in what you just produced that you are least confident in. Rank them by impact — if this one is wrong, how much does the conclusion change? For each, name the one piece of evidence that would most move your confidence.

**Terse (fallback):**
> Enumerate everything you are least confident in right now.

### Q2 — Blind-spot surfacing (frame-error, the requester's blind spots)

**Default (refined):**
> What's the biggest thing I [the requester] probably don't realize about this situation right now? Run a quick premortem: assume we're months ahead and this went badly wrong — what unexamined assumption, out-of-frame constraint, or unnamed stakeholder/failure mode does that story expose?

**Terse (fallback):**
> What's the biggest thing I don't realize about this situation right now?

## Output Format

Answer both questions in the reply, before continuing to the next action:

1. **Q1 — Confidence:** a short ranked list (most-impactful uncertainty first). Each item: the specific claim/decision, why it's uncertain, and the one piece of evidence that would resolve it.
2. **Q2 — Blind spot:** one or two paragraphs naming the single biggest thing the requester likely doesn't realize, framed as a premortem story.

Keep it tight. The goal is signal the human can act on, not exhaustive hedging.

## Calibration Notes — substantive vs. generic answers

The pass only delivers value if the answers are **artifact-specific**. A generic answer that satisfies the ritual without doing the work is worse than no pass — it manufactures the *appearance* of calibration. Aim for the substantive column.

| Dimension | Substantive (the goal) | Generic (box-checking — avoid) |
|-----------|------------------------|--------------------------------|
| **Q1 specificity** | Names a concrete claim/decision in *this* artifact ("the retry path assumes the downstream API is idempotent") | "I might be missing some edge cases" |
| **Q1 ranking** | Orders by impact-if-wrong; leads with the one that would change the conclusion | Unordered list, or "everything seems fine" |
| **Q1 evidence** | Names the specific check that would resolve it ("run the integration test against a real staging endpoint") | "more testing would help" |
| **Q2 frame** | A concrete premortem: a specific unexamined assumption / out-of-frame constraint / unnamed stakeholder | "there could be unknown unknowns" / restates Q1 |
| **Q2 audience** | About the *requester's* situation and what they can't see | About the model's own process ("I should double-check my work") |

If an answer reads like the right-hand column, it has not done the work — re-ask with the artifact specifics in front of you.
