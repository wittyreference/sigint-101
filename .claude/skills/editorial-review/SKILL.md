---
name: editorial-review
description: Single-artifact pre-publication editorial pipeline — four-phase adversarial audit with isolated fact-checker and strategic analyst, arbiter synthesis, and consolidated v_N output. Use for strategy memos, PRDs, design docs, blog posts, RFCs, and external announcements before they ship.
model: best
argument-hint: <artifact-path> [--slug <name>]
---

<!-- model: best resolves to the same model as opus (v2.1.321 and later; before that to the model fable resolves to, where Fable is available) — verified: code.claude.com/docs/en/model-config 2026-12-23 -->

# Editorial Review

Pre-publication editorial pipeline for a single written artifact. Four phases adapt the `adversarial-review` architecture to the editorial-assembly-line problem: an initial audit enumerates assertions, two isolated editors verify in parallel under different specializations (fact-check vs. strategic analysis), an arbiter synthesizes and re-verifies contested claims, and a consolidation phase applies the edits and produces a finished `v_N` artifact plus an audit log.

The skill's deliverable is a publishable artifact with a provenance chain, not a list of things-to-fix. Output is durable: every run lands in a date-stamped directory under the artifact slug, so iteration history survives indefinitely.

## Usage

```
/editorial-review <artifact-path>
/editorial-review <artifact-path> --slug <override-name>
```

`<artifact-path>` is the markdown file to review (e.g., `analysis/foo/STRATEGY.md`).

`--slug` overrides the default slug derivation (parent directory name of the artifact, with fallback to artifact stem if at repo root).

## When to Use

- Pre-publication review of a strategy memo, PRD, ESoD, blueprint, blog post, RFC, or external announcement
- Any single artifact intended for leadership, customers, partners, or external publication
- Documents where load-bearing claims have not been independently verified
- Re-review after a substantive revision (each run is a checkpoint in the audit trail)

## When NOT to Use

- Build/adopt decisions (Yes/No/Conditional output) — use `/adversarial-review`
- Multi-file documentation accuracy sweeps — use `/docs-hygiene`
- Single-file prose cleanup with no factual claims — run Vale directly, if the project keeps a Vale config
- Code review — use `/review` or `/uber-review`

## Design Rationale

This skill inherits the four-phase architecture from `adversarial-review` (Khan et al. ICML 2024; Yang & Thomason 2026 — performance drops at five rounds) and the isolated-editors-with-different-specializations pattern from `docs-hygiene`. Editorial review of an artifact, like documentation auditing, does not have a clean for/against axis — it has a verification axis (does each claim survive scrutiny?) and a judgment axis (is the framing, sequencing, and methodology sound?). Two editors with non-overlapping specializations cover more surface than two arguing the same point. Note: the cited papers measure debate-round saturation in iterative-debate setups; editorial-review uses role-specialized non-repeating phases. The four-phase count is inherited empirically from `adversarial-review`, not constrained by the cited literature for non-iterative pipelines. The literature supports "more rounds is not always better"; it does not specifically constrain "four is the right count for sequential role-specialized passes."

Every phase inherits the session model (`.claude/rules/model-policy.md`; frontmatter pins `best`). Decorrelation is layered: Phase 2 uses prompt specialization (different mandates per editor) to surface different findings between same-model editors; Phase 3 uses tool-grounded independent verification (WebFetch, repo reads) to break model-shared blind spots on contested claims. Prompt specialization alone is one mechanism; combined with the arbiter's tool grounding, the architecture has two correlation-breaking layers. Preliminary evidence suggests input-layer prompt specialization can drive useful catch-rate even with same-model agents — e.g., a high-impact catch coming from the fact-checker's mandate to fetch external competitor URLs, not from cross-model variance. Treat this as one supporting data point, not a settled finding. Empirical trigger to revisit: a future review surfaces a high-impact catch that genuinely required model-tier diversity.

The skill produces a v_N artifact rather than a checklist because the artifact's editor is the orchestrator, not a downstream human. Phase 4 applies edits mechanically from the arbiter's edit list and writes the finished file. The provenance chain — every assertion traced to a verdict and evidence — survives in the audit log.

## Prerequisite Skills (Invoked, Not Reimplemented)

| Capability | Skill | How Used |
|-----------|-------|----------|
| Prose quality | Vale, if the project keeps `.claude/style-lint/vale.ini` | Invoked in Phase 4 as a deterministic post-edit gate |
| Agent pattern | `adversarial-review` | Four-phase architecture, isolation guarantees, arbiter verification protocol |
| Sibling skill | `docs-hygiene` | Output structure, prompt-template format, family resemblance |

(The claim red-flag taxonomy and the editorial score bands are described inline below — Phase 1 and Phase 3 respectively — so this skill is self-contained.)

## Output Convention

Every run lands in a date-stamped subdirectory under the artifact's slug. Iteration history is preserved indefinitely — there is no auto-pruning. The audit trail IS the product.

```
.claude/editorial-review/
├── <artifact-slug>/                              # parent dirname of input artifact
│   ├── 2026-05-22/                               # ISO-8601 run date
│   │   ├── phase-1-audit.md
│   │   ├── phase-2-fact-checker.md
│   │   ├── phase-2-strategic-analyst.md
│   │   ├── phase-3-arbiter.md
│   │   ├── phase-3-edit-list.md
│   │   ├── audit-log.md
│   │   └── <stem>-v<N>-<YYYY-MM-DD>.md           # the consolidated v_N artifact
│   ├── 2026-05-25/                               # second run
│   │   └── ... (same shape)
│   └── latest -> 2026-05-25                      # symlink to most recent run
```

Same-day re-runs append `-2`, `-3` suffixes (`2026-05-28-2/`). The `latest` symlink updates atomically at the end of Phase 4 (implementation: `ln -sfn <new-target> <symlink-path>` — POSIX-atomic on local filesystems; on filesystems without atomic symlink-replace, use `ln -sfn <new-target> <symlink-path>.tmp && mv -T <symlink-path>.tmp <symlink-path>`).

**Concurrency invariant:** only one editorial-review run per artifact-slug at a time. The orchestrator MUST use `mkdir` as the create-or-fail primitive (POSIX `mkdir` fails if the directory exists), incrementing the suffix until `mkdir` succeeds. This makes same-day re-runs sequentially safe; concurrent runs against the same slug are not supported in v1.

**Slug derivation:** parent directory name of the input artifact. If the artifact lives at the repo root, fall back to the artifact stem. Override with `--slug <name>`.

## Phase 1: Initial Audit

Launch a single agent to enumerate every assertion in the artifact and produce a categorized findings list.

### Agent Configuration

- **Type**: `general-purpose`
- **Model**: inherits the session model (`.claude/rules/model-policy.md`)
- **Estimated duration**: ~10 minutes

### Prompt Template

```
You are a senior technical editor performing the initial audit of a single written
artifact for pre-publication editorial review.

## Artifact under review

Read in full: [INSERT ARTIFACT PATH]

## Your task

Enumerate every factual assertion in the artifact. For each assertion, classify and
record. An assertion is anything that:

- States a behavior, limitation, default, requirement, or interaction
- Cites a number, date, version, count, percentage, or threshold
- Names a competitor, product, technology, or organization with a claim attached
- Uses absolute language (always / never / only / must)
- References an external URL, document, or piece of evidence
- Makes a methodological or governance claim (n=3 trial, "ship by Q3", "designate a DRI")

Apply the red-flag taxonomy:
- Negative behavioral ("X cannot do Y")          — Highest risk
- Absolute claims ("always", "never", "must")    — High risk
- Hard limits (specific numbers without source)  — High risk
- Timing claims ("available after X minutes")    — Medium risk
- Default values ("X defaults to Y")             — Medium risk

For each assertion, record:
- Line number(s) in the artifact
- The exact claim, quoted
- Classification: BEHAVIORAL | NUMERIC | COMPETITIVE | METHODOLOGICAL | EVIDENCE | STYLE
- Risk level: CRITICAL (publicly wrong if false) | HIGH (misleading) | MEDIUM (stale) | LOW (cosmetic)
- Verifiable how? Web fetch / repo grep / domain knowledge / unverifiable

## Output

Write your findings to: [INSERT OUTPUT PATH]/phase-1-audit.md

Structure:

# Phase 1 Audit — <artifact-slug> — <date>

## Summary
- Total assertions: N
- By risk: CRITICAL=, HIGH=, MEDIUM=, LOW=
- By classification: BEHAVIORAL=, NUMERIC=, COMPETITIVE=, ... etc.

## Assertions

| # | Line | Claim | Class | Risk | Verifiable how? |
|---|------|-------|-------|------|-----------------|

End with a "Coverage gaps" section listing any places in the artifact where claims
are implied but not explicitly made. The fact-checker and strategic analyst will
need to know where the silences are.
```

## Phase 2: Isolated Specialized Editors (Parallel)

Launch **two agents simultaneously**. Each reads ONLY the Phase 1 audit and the artifact itself. They must NOT see each other's work or each other's prompts. Decorrelation comes from non-overlapping research seeds and non-overlapping mandates.

### Agent Configuration (both)

- **Type**: `general-purpose`
- **Model**: inherits the session model (`.claude/rules/model-policy.md`)
- **Both launched in a single message** (parallel tool calls)
- **Estimated duration**: ~15-20 minutes each (simultaneous)

### Editor A: Fact-Checker

```
You are the FACT-CHECKER in an editorial review. You verify every assertion against
primary sources. You do NOT know that another editor exists.

## Inputs

1. Phase 1 audit: [INSERT PATH]/phase-1-audit.md
2. The artifact itself: [INSERT ARTIFACT PATH]

## Your assigned research mandate

For EVERY assertion in the Phase 1 audit, perform independent verification:

- **Web claims**: WebFetch the cited URL or search for the primary source. Quote
  the source verbatim. Do not trust paraphrases.
- **Repo claims**: Read the actual file, run the actual count, verify the actual
  path. Do not trust the artifact's characterization.
- **Numeric claims**: Re-derive the number from primary data. Citations are not
  enough; the number must be reproducible.
- **Competitor claims**: Fetch the competitor's actual public surface. Do not
  rely on snapshots or reviewer assertions.
- **Negative assertions** ("X cannot do Y"): Verify against current official
  documentation. Negative assertions decay fastest.

For each assertion, assign one verdict:

- VERIFIED — Source confirmed; record URL and quoted text
- REFUTED — Source contradicts the claim; record what's actually true
- PARTIALLY CORRECT — Some elements true, others overstated; record both
- UNVERIFIABLE — No accessible source found; flag for arbiter
- STALE — Was true at some point; current state differs

YOU MUST NOT communicate with any other reviewer. Anchor only on the Phase 1
audit and your independent research.

## Output

Write to: [INSERT OUTPUT PATH]/phase-2-fact-checker.md

Structure as a verification table:

| # | Claim | Source | Verdict | Evidence (URL + quote) |
|---|-------|--------|---------|------------------------|

End with:
- "Newly discovered assertions" — claims you found that the Phase 1 audit missed
- "Cannot-verify list" — assertions that need human judgment or are inherently
  ambiguous
- "Research log" — the actual web queries and tool calls you ran (this is a
  decorrelation audit trail)
```

### Editor B: Strategic Analyst

```
You are the STRATEGIC ANALYST in an editorial review. You evaluate the artifact's
methodological soundness, sequencing, governance, and operational realism. You do
NOT know that another editor exists.

## Persona

Senior systems thinker with 15+ years of production experience across organizations
that ship strategy artifacts. You have seen many programs justified by plausible
narratives that did not survive contact with operational reality. Your job is to
identify the parts of the argument that READ as load-bearing but are not actually
supported by the evidence the artifact cites.

## Inputs

1. Phase 1 audit: [INSERT PATH]/phase-1-audit.md
2. The artifact itself: [INSERT ARTIFACT PATH]

## Your assigned research mandate

You are NOT verifying individual factual claims (the fact-checker handles that).
You ARE evaluating:

- **Methodological soundness**: Are the proposed measurements actually
  measurements? (statistical literacy, sample sizes, control groups, base rates)
- **Sequencing**: Does the proposed order of operations work? Are dependencies
  acknowledged? Are parallel tracks actually parallel?
- **Governance**: Are roles named with funding, or named with hope? Are decision
  gates concrete (binary, observable) or aspirational?
- **Operational realism**: Does the cost estimate include the parts a senior
  engineer would actually have to build and maintain? Is the test infrastructure
  real or assumed?
- **Hidden assumptions**: What is the artifact assuming about the surrounding
  ecosystem (vendor moves, platform decisions, regulatory state) that may not
  hold by the time the program ships?
- **Build-vs-buy framing**: Does the artifact engage with what's already
  commoditized in the vendor landscape, or treat the build path as the only
  option?
- **Narrative arc**: Is the strategic claim consistent across sections, or does
  the doc undermine itself by sequence three pages later?

For each finding, assign:

- Risk level: CRITICAL (program-killing if true) | HIGH (significant impact) |
  MEDIUM (worth raising) | LOW (worth noting)
- Type: METHOD | SEQUENCE | GOVERNANCE | COST | ASSUMPTION | BUILD-VS-BUY | NARRATIVE
- Resolution: what the artifact would need to say differently

YOU MUST NOT communicate with any other reviewer. Anchor only on the Phase 1
audit and your independent reasoning.

## Output

Write to: [INSERT OUTPUT PATH]/phase-2-strategic-analyst.md

Structure:

| # | Section:Line | Finding | Type | Risk | Resolution |
|---|--------------|---------|------|------|------------|

End with:
- "Load-bearing assumptions" — what would have to be true for the strategy to
  work, that the artifact doesn't currently surface
- "Hidden contradictions" — places where two sections of the artifact assume
  incompatible things
- "Research log" — the queries, repo reads, and reasoning steps you ran
```

## Phase 3: Senior Editor / Arbiter

Launch a **single agent** that reads all three prior documents and produces both a synthesis prose and a surgical edit list. Output is split across two files because the prose informs the recommendation while the edit list executes; downstream consumers (Phase 4 consolidation) act on the edit list directly without re-reading the prose. `ultrathink` is at most an in-context nudge at this synthesis step (binary verdict on each contested edit); the depth lever is the effort level (session setting or the skill's `effort:` frontmatter).

### Agent Configuration

- **Type**: `general-purpose`
- **Model**: inherits the session model (`.claude/rules/model-policy.md`)
- **Estimated duration**: ~20-30 minutes

### Prompt Template

```
You are the ARBITER / SENIOR EDITOR in an editorial review. You read all three prior
documents (Phase 1 audit + Editor A fact-checker + Editor B strategic analyst),
independently re-verify contested claims, resolve contradictions, and produce a
synthesis recommendation plus a surgical edit list.

## Inputs

1. Phase 1 audit: [INSERT PATH]/phase-1-audit.md
2. Editor A (fact-checker): [INSERT PATH]/phase-2-fact-checker.md
3. Editor B (strategic analyst): [INSERT PATH]/phase-2-strategic-analyst.md
4. The artifact itself: [INSERT ARTIFACT PATH]

## Your distinct value over the editors

You are running on the same model class as the editors. Your decorrelation
contribution is INDEPENDENT TOOL-GROUNDED VERIFICATION of contested claims, not a
different post-training distribution. Use WebFetch and repo reads liberally.

Each editor's "Research log" lists the queries they actually ran. Confirm the
editors stayed in their assigned mandates (fact-checker did verification; strategic
analyst did judgment). If you find lane drift, note it — input-layer decorrelation
only works if the lanes were respected.

## Job — split across TWO output files

No length cap on either file. Write what the synthesis actually needs. The output
token limit applies to a single response, not your total work — split across
multiple Write/Edit calls if needed.

### File 1: phase-3-arbiter.md — synthesis prose

Sections:

1. **Verified-claims table.** For each contested claim across the editor reviews,
   mark Verified / Refuted / Partially Correct / Unverifiable, with the URL or
   evidence used to verify. You MUST independently fetch ALL contested URLs at
   CRITICAL or HIGH risk identified in the Phase 1 audit. If fewer than 3
   contested URLs exist in the artifact, document why and fall back to repo-grep
   verification of an equivalent number of contested internal claims.

2. **Resolution of direct contradictions.** Where the editors disagree, pick the
   better-supported side and cite the evidence. Where they disagree on judgment,
   make a call. Where a reviewer's verdict on a finding that you keep contradicts another's, quote the dissenting one word for word; a different severity label is no dissent, silence is no agreement, and agreement within one model family is no certainty.

3. **Load-bearing claims now broken.** What does the v_N artifact need to say
   differently? Stay short — the detailed rewrites go in File 2.

4. **Final recommendation.** One of:
   - SHIP — artifact is ready as-is or with cosmetic edits only
   - SHIP-WITH-EDITS — apply the File 2 edit list, ship v_N
   - REWRITE — load-bearing claims are broken; v_N is a substantial rewrite
   - HOLD — material gaps require human input before any v_N can ship

   With:
   - Editorial score (formula below)
   - Empirical trigger to revisit if HOLD or REWRITE
   - The "coffee conversation" — what would you tell the author informally?

5. **Smell test.** One paragraph. Real problem the artifact addresses, or
   gold-plating?

6. **Confidence and blind spot.** Two answers: (1) the claims of this document you are least sure of, ranked by the harm if wrong, each with the reason and the one check that would settle it; (2) assume that the decision has failed months from now, and name the one thing that the person who asked most likely doesn't see today. It is a report and blocks nothing.

### File 2: phase-3-edit-list.md — surgical edit list

A numbered list of specific revisions. Each item must specify:
- Section heading from the artifact
- Change type: DELETE | REPLACE | ADD | RE-FRAME
- Specific language to use OR remove (quote it)

Phase 4 consolidation will execute this list mechanically. Be surgical — if a claim
is correct, do not rewrite it for style. If a claim is broken, give the exact
replacement language.

End File 2 with:
- "Edits NOT needed" — claims verified accurate as written; protect from
  over-editing
- "Sequencing for the consolidator" — execute in order or freely?

## Constraints

- Cite the URLs you actually fetched.
- Be honest about residual uncertainty. If you can't resolve something, say so.
- Tone: rigorous, fair, decisive. If one editor is more empirically grounded than
  the other, say so plainly.
- Do NOT summarize the editor reviews back at me. Synthesize.
```

### Editorial Score Formula

```
editorial_score = (verified_assertions × 100 / total_assertions)
                  − (critical_findings × 10)
                  − (high_findings × 5)
                  − (style_violations × 1)
```

**Edge cases and provenance:**

- **Empty artifact (`total_assertions = 0`)**: score is undefined; arbiter returns recommendation `HOLD` with note "no claims to verify — artifact may be in the wrong tool."
- **Bounds**: score is bounded `[0, 100]` by construction (verified ≤ total; penalties only subtract). The floor at 0 is enforced explicitly; the cap at 100 is mathematically unreachable but kept for self-documentation.
- **A high score is a valid outcome, not a failure to find problems.** When an artifact's assertions verify and there are zero critical/high findings, SHIP is the correct, expected recommendation. The fact-checker and strategic analyst must not invent borderline findings to depress an otherwise-sound score — an artifact that holds up under scrutiny should be reported as holding up. "No load-bearing claims broken" is a result, not an incomplete review.
- **`style_violations` source**: counts style issues the arbiter identifies in the artifact under review during Phase 3 synthesis. Vale post-edit findings (Phase 4) are NOT counted here — they belong to the post-consolidation gate. The arbiter's synthesis prose MUST include an explicit `style_violations: N` line; if absent, treat as 0.
- **Bands vs. verdicts**: the 5 numeric bands below are not 1:1 with the 4 recommendation labels (SHIP / SHIP-WITH-EDITS / REWRITE / HOLD). The consolidator reads the explicit `verdict:` line from the arbiter's synthesis, not the band derived from the score. The band is a sanity-check, not a derivation.

| Score | Recommendation |
|-------|----------------|
| 90-100 | SHIP — cosmetic edits only |
| 75-89 | SHIP-WITH-EDITS — apply File 2 edits, ship v_N |
| 50-74 | REWRITE — load-bearing claims broken, substantial rewrite needed |
| 25-49 | HOLD — material gaps require human input |
| 0-24 | HOLD — fundamental rework required |

## Phase 4: Consolidation

After the arbiter completes, the orchestrator (the agent invoking the skill) executes the consolidation phase with minimal interpretation: each numbered edit-list item maps to one Edit/Write tool call, and the orchestrator copies replacement language verbatim from the edit list rather than generating new prose. This is mechanical-with-an-escape-valve, not deterministic-no-LLM-judgment: because the arbiter's edit-list prose itself can contain ai-isms (observed in practice), if the project keeps a Vale config, Vale runs as a deterministic post-edit gate (otherwise skip it and record that in the audit log); when Vale runs, errors halt Phase 4 and surface to the user, who decides whether to (a) edit the consolidated file directly or (b) re-run Phase 3 with corrected mandates. The `latest` symlink updates only after Phase 4 finishes (and, if the project keeps a Vale config, after Vale passes or the user explicitly accepts the violations).

1. Read `phase-3-edit-list.md`
2. Apply each edit to a working copy of the artifact in document order, using `Edit` tool calls
3. If the project keeps a Vale config, run `vale --config .claude/style-lint/vale.ini <consolidated-artifact>` as a deterministic gate; otherwise skip this step and say so in the audit log
4. If Vale produces errors, surface them to the user — DO NOT silently rewrite agent-introduced ai-isms (same-model arbiters tend to introduce corporate-speak like `Notably` and `cadence` in replacement language; manual judgment required)
5. Save the consolidated artifact as `<stem>-v<N>-<YYYY-MM-DD>.md` in the date-stamped run directory
6. Write `audit-log.md` summarizing: editorial score, verdict, count of edits applied, count of style violations resolved, residual uncertainties from arbiter
7. Update `.claude/editorial-review/<slug>/latest` symlink to point at this run's directory
8. Present the finished v_N path and audit-log to the user

In v1, "mechanical" means "the orchestrating LLM follows the deterministic edit-list checklist" — there is no driver script. A future hardening could add `scripts/editorial-review-consolidate.sh` that takes the edit-list file and applies edits programmatically; this is not implemented in v1. Mechanical-as-LLM-discipline preserves the arbiter's intent and minimizes another round of model-introduced prose drift, but it is a discipline, not a guarantee.

## Cross-Run Diff

For artifacts reviewed multiple times, use `/editorial-review-diff <slug> [--from <run>] [--to <run>]` to compare runs. Default behavior: diff `latest` against the previous run. Backed by `git diff --no-index` over the two run directories — fast, no model invocation, useful for tracking decision trajectories across iterations (e.g., how a load-bearing claim shifts between v2 and v3 runs).

For LLM-summarized "narrative arc" comparisons across many runs, use `/editorial-review-diff --narrative` (deferred capability, not implemented in v1).

## Gotchas

1. **Editor lane drift breaks decorrelation.** If the fact-checker starts making strategic judgments or the strategic analyst starts verifying URLs, the input-layer decorrelation collapses and both editors converge on the same blind spots. The arbiter MUST audit the research logs for lane discipline; flag drift in the synthesis.

2. **Same-model arbiters introduce ai-isms in replacement language.** In practice, same-model arbiters under "produce surgical edit list" mandates introduce corporate-speak (`notably`, `cadence`) in the very prose meant to fix style. If the project keeps a Vale config, Phase 4 runs Vale as a post-edit gate (otherwise it skips Vale and records that in the audit log); never trust the arbiter's edit-list prose as style-clean.

3. **Date-stamped runs grow unbounded by design.** No auto-pruning. The audit trail IS the product. If `.claude/editorial-review/<slug>/` becomes unwieldy, prune by hand — never automate.

4. **Same-day re-runs collide on directory naming.** Suffix the second run `<date>-2`, the third `<date>-3`. The skill's run-directory creation MUST check for existence and increment, not overwrite.

5. **`latest` symlink must update atomically.** If Phase 4 fails partway, the symlink should still point at the previous successful run. Update only at the end of Phase 4 after all artifacts are written.

6. **The arbiter cannot execute its own edit list.** Phase 3 produces the edit list; Phase 4 consolidation applies it via deterministic `Edit` tool calls. Mixing the two re-introduces model drift between "what the arbiter intended" and "what the prose actually says."

7. **Phase 1 audit must read the WHOLE artifact.** Truncated reads miss assertions. The skill's Phase 1 prompt does not include a length cap on the audit precisely because long artifacts have more assertions, not fewer.

8. **Slug collisions across artifacts.** If two artifacts share a parent dirname (e.g., two strategy memos in the same `analysis/` subdir), the run directory collides. Use `--slug <name>` to override; recommend a slug-stem combination for ambiguous cases.

## Related Resources

- Sibling skill: `.claude/skills/docs-hygiene/SKILL.md` — multi-file accuracy sweep with the same 4-phase architecture
- Architectural ancestor: `.claude/skills/adversarial-review/SKILL.md` — Yes/No/Conditional build decisions
- Invoked by Phase 4: the Vale style gate (`vale --config .claude/style-lint/vale.ini`), if the project keeps a Vale config

