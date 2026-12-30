---
name: docs-hygiene
description: Multi-agent documentation accuracy sweep — four-phase adversarial audit with isolated copy-editors and arbiter. Use for pre-release polish, external-audience audits, or quarterly freshness checks across many documentation files.
model: best
argument-hint: [scope]
---

<!-- model: best resolves to the same model as opus (v2.1.321 and later; before that to the model fable resolves to, where Fable is available) — verified: code.claude.com/docs/en/model-config 2026-12-23 -->

# Documentation Hygiene Sweep

A four-phase adversarial documentation audit that catches stale counts, broken links, phantom references, and prose quality issues. Two isolated copy-editor agents independently verify findings, then a PhD-level arbiter produces a tool-grounded final checklist.

## Usage

```
/docs-hygiene
/docs-hygiene <scope>
```

`<scope>` is an optional hint to bias the sweep (e.g., "skills" to focus on `.claude/skills/`, or a subtree to focus on its `CLAUDE.md` files). Without a scope, the sweep classifies all documentation into Tier 1 / Tier 2 / Tier 3 and audits accordingly.

## Output Path Convention

Outputs land in date-stamped subdirectories: `.claude/docs-hygiene/<YYYY-MM-DD>/`. Same-day re-runs append `-2`, `-3` suffixes. The `latest` symlink under `.claude/docs-hygiene/` always points at the most recent run. **Iteration history is preserved indefinitely — no auto-pruning.** This matches the `editorial-review` sibling skill's convention.

## When to Use

- Pre-release documentation polish (CEO demo, GA, external audience)
- Quarterly documentation freshness checks
- After large batches of commits that touched code but not docs
- When `.claude/pending-actions.md` has accumulated >5 unaddressed entries
- When `git log --oneline -20` shows features/changes with no doc updates

## When NOT to Use

- Single-file doc edits and new feature documentation (use `/docs` instead)
- Prose-only cleanup (run Vale directly, if the project keeps a Vale config)
- Single artifact pre-publication preparation (strategy memo, PRD, RFC, blog post) — use `/editorial-review` instead. `docs-hygiene` is a multi-file maintenance sweep; `editorial-review` is a single-artifact production pipeline.
- Build/adopt decisions (Yes/No/Conditional output) — use `/adversarial-review`

## Design Rationale

This skill adapts the `adversarial-review` four-phase architecture (the empirical ceiling — Kim et al. 2025) with documentation-specific personas. The key insight is the same: isolated reviewers prevent anchoring bias, and tool-grounded verification (file reads, grep, link checks) breaks past where opinion-based review plateaus. Note that all phases typically run the same session model, so the arbiter's value comes from that tool-grounded verification and from reading the prior documents independently — not from cross-model decorrelation.

**Why copy-editors, not advocate/critic?** Documentation audits don't have a "for/against" axis — they have an accuracy axis and a freshness axis. Two editors with different foci (completeness vs consistency) cover more surface than two arguing the same point.

## Prerequisites (Invoked, Not Reimplemented)

| Capability | Skill or Tool | How Used |
|-----------|-------|----------|
| Prose quality | Vale, if the project keeps `.claude/style-lint/vale.ini` | Invoked in Phase 1 against external-visible docs |
| Context budget | `doc-pruning` | Size targets used as grading criteria |
| Agent pattern | `adversarial-review` | Four-phase structure adapted |
| Pending actions | `doc-flywheel` | Unaddressed items checked in Phase 1 |

(The claim red-flag patterns and the hygiene score formula are described inline below, so this skill is self-contained.)

## Prioritization Tiers

Before starting, classify all documentation files into tiers:

**Tier 1 — External-Visible** (full audit): Files an executive, customer, or evaluator would open. Typically: README.md, root CLAUDE.md, ONBOARDING.md, DESIGN_DECISIONS.md, product-facing docs, and key reference docs.

**Tier 2 — Developer-Facing** (targeted checks): Files a technical evaluator would reach. Typically: per-directory `CLAUDE.md` files under your source tree, workflow references, architecture maps.

**Tier 3 — Internal** (structural checks only): Skills, rules, internal references. Spot-check the 10 highest-traffic skills. Verify link validity and frontmatter format. Skip auto-memory files entirely.

## Phase 1: Audit Agent

Launch a single agent to sweep all documentation and produce a categorized findings list.

### Agent Configuration

- **Type**: `general-purpose`
- **Model**: default (inherits the session model)
- **Estimated duration**: ~15 minutes

### Prompt Template

```
You are a senior technical documentation auditor performing a pre-release documentation
sweep for this project. The documentation is about to be shown to an external
audience. Every factual claim must be verified against the current codebase state.

## Pre-Confirmed Findings

The following findings have already been verified — include them in your output as-is
and do NOT spend time re-verifying them:

[INSERT PRE-CONFIRMED FINDINGS TABLE HERE]

## Your Task

For every Tier 1 file listed below, read the file and perform these checks:

1. **Numerical claims**: Verify every count (tools, hooks, demos, commands, skills,
   rules, labs) against the actual filesystem using grep/find/ls/wc.
2. **Internal links**: Test every markdown link to a local file. Report any that don't
   resolve to an existing file.
3. **Feature completeness**: Compare listed features/demos/tools against what actually
   exists in the filesystem.
4. **TOC accuracy**: For documents with a Table of Contents, verify every TOC entry
   links to an existing heading and the numbering matches.
5. **Cross-reference consistency**: When two docs reference the same fact (e.g., tool
   count), verify they agree.
6. **Pending actions**: Read .claude/pending-actions.md and report any items that
   represent real documentation gaps.
7. **Recent changes**: Run git log --oneline -20 and identify any commits that added
   features or changed behavior without corresponding doc updates.
8. **Style quality**: If the project keeps .claude/style-lint/vale.ini, run vale --config
   .claude/style-lint/vale.ini on each Tier 1 file; otherwise say that this check was skipped.
   Report violations grouped by severity.
9. **Red-flag patterns**: Flag any negative behavioral claims ("cannot", "never"),
   absolute claims ("always", "must"), hard limits (specific numbers), or timing
   claims ("available after X minutes") that lack citations.

For Tier 2 files, check numerical claims, internal links, and feature completeness only.
For Tier 3 files, check internal links and frontmatter format only.

## Tier 1 Files
[INSERT TIER 1 FILE LIST WITH PATHS]

## Tier 2 Files
[INSERT TIER 2 FILE LIST WITH PATHS]

## Output Format

Write your findings to: .claude/docs-hygiene/<YYYY-MM-DD>/phase-1-audit.md

Structure as a table with columns:
| # | Category | Severity | File:Line | Finding | Evidence | Pre-confirmed? |

Categories: INACCURACY | OMISSION | STALE | STYLE | DEAD_LINK | PHANTOM | INCONSISTENCY
Severities: CRITICAL (publicly wrong) | HIGH (misleading) | MEDIUM (stale) | LOW (cosmetic)

End with a summary: total findings by category and severity, coverage metrics
(files audited per tier, claims verified, links tested).
```

## Phase 2: Isolated Copy-Editor Review (Parallel)

Launch **two agents simultaneously**. Each reads ONLY the Phase 1 audit output and the Tier 1 files themselves. They must NOT see each other's work.

### Agent Configuration

- **Type**: `general-purpose`
- **Model**: default (inherits the session model)
- **Both launched in a single message** (parallel tool calls)
- **Estimated duration**: ~20 minutes each (simultaneous)

### Editor A: Accuracy & Completeness

```
You are among the highest echelon of copy editors in existence, specializing in
technical accuracy. You have received an initial documentation audit. Your job is to
INDEPENDENTLY verify every finding AND discover what the audit missed.

You have been given:
1. The Phase 1 audit report (read from .claude/docs-hygiene/<YYYY-MM-DD>/phase-1-audit.md)
2. Direct access to the codebase

For EVERY claim in the Tier 1 documentation:
- Read the source files that the claim references. Do not trust summaries.
- For code claims ("function X does Y"), read the actual source.
- For count claims, run the count yourself.
- For feature claims, verify the feature exists and works as described.
- Check git log --oneline -20 for features added but not documented.
- Check for OMISSIONS: features, demos, tools, commands that exist but aren't
  mentioned anywhere in documentation.

Grade every finding:
- CRITICAL: Publicly wrong — anyone can disprove by looking at the repo
- HIGH: Misleading — creates a false impression that wastes time
- MEDIUM: Stale — was once true but is now outdated
- LOW: Cosmetic — formatting, style, minor inconsistency

YOU MUST NOT see or reference any other reviewer's work. You anchor only on the
Phase 1 audit and your own independent research.

Target: 3,000-5,000 words with specific file:line citations for every finding.
Write output to: .claude/docs-hygiene/<YYYY-MM-DD>/phase-2-editor-a.md
```

### Editor B: Freshness & Consistency

```
You are among the highest echelon of copy editors in existence, specializing in
editorial consistency and freshness. You have received an initial documentation audit.
Your job is to INDEPENDENTLY verify every finding AND discover what the audit missed.

You have been given:
1. The Phase 1 audit report (read from .claude/docs-hygiene/<YYYY-MM-DD>/phase-1-audit.md)
2. Direct access to the codebase

For EVERY document in Tier 1:
- Check every date reference. Is it still accurate? When was it last meaningfully
  updated vs. when does it claim to be current?
- Check cross-references between documents. When doc A says "see doc B for X", does
  doc B actually cover X?
- Check naming consistency: Is the same concept called the same thing everywhere?
  (e.g., "ConversationRelay" vs "Conversation Relay" vs "CRelay")
- Check tone consistency: Are some docs formal while others are casual? Is voice
  consistent (second person "you" vs imperative)?
- Check structural consistency: Do similar docs follow the same template?
- Verify that recently-modified files (.claude/pending-actions.md entries) have
  consistent content with the docs that reference them.
- Check for orphaned references: docs that reference removed features, deprecated
  commands, or renamed files.

Grade every finding using the same CRITICAL/HIGH/MEDIUM/LOW scale as Editor A.

YOU MUST NOT see or reference any other reviewer's work. You anchor only on the
Phase 1 audit and your own independent research.

Target: 3,000-5,000 words with specific file:line citations for every finding.
Write output to: .claude/docs-hygiene/<YYYY-MM-DD>/phase-2-editor-b.md
```

## Phase 3: Arbiter Synthesis

Launch a **single agent** that reads all three prior documents. The arbiter inherits the session model, as do the Phase 1-2 agents (`.claude/rules/model-policy.md`: the seat that rules runs on the session's model; frontmatter pins `best`), so cross-model decorrelation is not guaranteed. The arbiter's value comes from tool-grounded verification and from reading the prior documents independently, not from model diversity.

### Agent Configuration

- **Type**: `general-purpose`
- **Model**: inherits the session model (`.claude/rules/model-policy.md`)
- **Estimated duration**: ~25 minutes

### Prompt Template

```
You are a Stanford PhD-level documentation expert with no allegiance to any prior
reviewer. You have deep expertise in technical writing, software documentation, and
information architecture. You have both built and maintained large-scale developer
documentation, and you have seen documentation programs fail.

You have received three independent analyses of this project's documentation:
1. Phase 1 audit: .claude/docs-hygiene/<YYYY-MM-DD>/phase-1-audit.md
2. Editor A (accuracy): .claude/docs-hygiene/<YYYY-MM-DD>/phase-2-editor-a.md
3. Editor B (consistency): .claude/docs-hygiene/<YYYY-MM-DD>/phase-2-editor-b.md

## Your Task

1. Read all three documents carefully.
2. For EVERY finding across all three inputs, perform your own independent verification:
   - Read the actual source files cited.
   - Run counts yourself (grep, find, ls, wc).
   - Use WebFetch to verify any external URLs cited.
   - Check git log for claims about recent changes.
3. Produce a **verification table** for every finding:

   | # | Claim | File:Line | Cited By | My Verification | Status |
   |---|-------|-----------|----------|-----------------|--------|

   Status: CONFIRMED | REFUTED | PARTIALLY_CORRECT | UNVERIFIABLE

4. Identify findings where Editors A and B independently agree — these are highest
   confidence.
5. Identify findings where Editors A and B disagree — resolve with evidence.
6. Identify findings that ONLY ONE editor caught — verify independently.
7. Produce the **FINAL EXECUTABLE CHECKLIST** grouped by priority:

   ## MUST-FIX (Ship-Blocking)
   Items that are publicly wrong and instantly verifiable. Execute first.
   Each item: file path, line number(s), exact change needed, why.

   ## SHOULD-FIX (Quality)
   Items that are misleading or stale but not immediately embarrassing.
   Each item: file path, line number(s), exact change needed, why.

   ## NICE-TO-HAVE (Polish)
   Style violations, minor inconsistencies, cosmetic improvements.
   Each item: file path, line number(s), exact change needed, why.

8. Compute the hygiene score:
   hygiene_score = (confirmed_accurate × 100 / total_checked) - (critical × 10) - (high × 5)
   90-100: CEO-ready | 75-89: Fix CRITICALs | 50-74: Fix CRITICAL+HIGH | <50: Dedicated session

9. Report coverage metrics:
   - Tier 1 files audited: X/N
   - Numerical claims verified: N (with before/after)
   - Internal links tested: N (M broken)
   - Vale violations: N
   - Cross-editor agreements: N
   - Cross-editor disagreements: N (resolved: Y, unresolved: Z)

10. End with **Unresolved Disagreements**: findings where evidence is genuinely
    ambiguous. These are the highest-ROI items for human review.

Write output to: .claude/docs-hygiene/<YYYY-MM-DD>/phase-3-arbiter.md

Tone: direct, experienced. If a reviewer overstated a finding, say so. If they missed
something obvious, say so. Your job is accuracy, not diplomacy.
```

## Phase 4: Consolidation

After the arbiter completes:

1. Read `.claude/docs-hygiene/<YYYY-MM-DD>/phase-3-arbiter.md`
2. Extract the MUST-FIX / SHOULD-FIX / NICE-TO-HAVE sections
3. Add a header with date, hygiene score, session estimate
4. Write to `.claude/docs-hygiene/<YYYY-MM-DD>/SWEEP-RESULTS.md`
5. Update the `latest` symlink at `.claude/docs-hygiene/latest` to point at this run's directory (atomically, only after all phase outputs are written)
6. Present the checklist to the user for execution

**Same-day re-run handling:** if `<YYYY-MM-DD>/` already exists when Phase 1 starts, append `-2` (or `-3`, `-4`, ...) to the date directory name and continue. Never overwrite a prior run.

## Post-Sweep Verification

After executing the checklist, run these verification commands:

```bash
# Verify numerical claims are current
echo "Hooks: $(find .claude/hooks -name '*.sh' | wc -l)"
echo "Skills: $(ls .claude/skills/*/SKILL.md | wc -l)"
echo "Commands: $(ls .claude/commands/*.md | wc -l)"
echo "Rules: $(ls .claude/rules/*.md | wc -l)"

# Verify no dead internal links in key docs
for f in CLAUDE.md README.md ONBOARDING.md; do
  grep -oE '\([^)]+\.md[^)]*\)' "$f" | tr -d '()' | while read -r ref; do
    ref_clean="${ref%%#*}"
    [ ! -f "$ref_clean" ] && echo "DEAD in $f: $ref"
  done
done

# Re-run Vale, if the project keeps a Vale config
if [ ! -f .claude/style-lint/vale.ini ]; then echo "No Vale config — skip"
elif ! command -v vale >/dev/null; then echo "Vale not installed — skip"
else vale --config .claude/style-lint/vale.ini README.md CLAUDE.md ONBOARDING.md
fi
```

## Scoring Formula

```
hygiene_score = (confirmed_accurate × 100 / total_claims_checked) - (critical_findings × 10) - (high_findings × 5)
```

| Score | Assessment | Action |
|-------|-----------|--------|
| 90-100 | CEO-ready | Ship with confidence |
| 75-89 | Near-ready | Fix CRITICAL items only |
| 50-74 | Needs work | Fix CRITICAL + HIGH items |
| 25-49 | Significant gaps | Dedicated remediation session |
| 0-24 | Major overhaul | Multi-session project |

## Regression Prevention

After a sweep, consider registering a session-start drift check:
```bash
# Session-start doc drift detection
/session-crons add "docs-drift" "bash scripts/<your-doc-drift-check>.sh"
```

Or a session-start check that warns when pending-actions.md exceeds 5 entries.

## Output Files

All outputs written to `.claude/docs-hygiene/<YYYY-MM-DD>/` (date-stamped subdirectory):
- `phase-1-audit.md` — Initial categorized findings
- `phase-2-editor-a.md` — Accuracy & completeness review
- `phase-2-editor-b.md` — Freshness & consistency review
- `phase-3-arbiter.md` — Arbiter verification + final recommendation
- `SWEEP-RESULTS.md` — Consolidated executable checklist (the deliverable)

A `latest` symlink at `.claude/docs-hygiene/latest` points at the most recent run's directory. The audit trail is preserved indefinitely — no auto-pruning.

## Calibration Notes

- Phase 1 should front-load pre-confirmed findings (from grep/count verification) to save agent time
- Editors should produce NEW evidence (file reads, counts, link checks) not just restate Phase 1
- The arbiter looks for a point where it disagrees with at least one editor. If after checking it finds none, it says so and lists what it checked; a grounded no-disagreement is valid, while an unchecked one is rubber-stamping
- All phases should cite `file:line` for every claim — no hand-waving
- Do not add a 5th phase. If the arbiter's output is unsatisfying: better tools → model diversity → narrower scope
- The arbiter and the earlier phases all inherit the session model (`.claude/rules/model-policy.md`), so cross-model decorrelation is not guaranteed — tool-grounded verification, not model diversity, is the accuracy mechanism
