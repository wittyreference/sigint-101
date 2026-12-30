---
description: Parallel multi-persona code review. Use for architecture and code quality audits across the full repo with a synthesized cross-cutting report.
model: best
argument-hint: [scope-or-focus-area]
---

@.claude/rules/deep-thinking-policy.md
@.claude/rules/confidence-interrogation-policy.md

# Uber-Review

**This command is a thin shim over a deterministic Workflow script** (`.claude/workflows/uber-review.workflow.js`, **Template B**: `pipeline(reviewers, initial → critical → arbiter) → synthesis`). Each reviewer flows through all three stages independently, so a fast reviewer's arbiter completes while a slow reviewer is still on its initial pass — collapsing the naive 3-hard-barrier model (wait ALL initial → wait ALL critical → wait ALL arbiter) down to **1** (the final synthesis). See `.claude/workflows/README.md` for the pattern; Template A (`/hostile-review`) is the single-stage degenerate case of this.

Launch parallel expert reviews from multiple professional personas. Each reviewer gets the full repo and writes an independent assessment (initial); a peer challenges it (critical); a senior expert produces the definitive per-domain assessment (arbiter). Final synthesis is sourced from the arbiter reviews. Total: 3 × selected-reviewer-count reviews per run.

## Model policy

See `.claude/rules/model-policy.md`. This command pins `model: best` in frontmatter — the alias resolves to the same model as `opus` (v2.1.321 and later; before that to the model `fable` resolves to, where Fable is available) <!-- verified: code.claude.com/docs/en/model-config 2026-12-23 --> — and the workflow spawns every stage agent with no `model` and no `agentType`, so each inherits the session model. `subagent-log.sh` records the model that actually served each agent; check a run with `scripts/check-review-models.sh <session_id>`.

## Execution

### Phase 0: Identify the Surface (shim — bash)

Reviewers select what to read from *memory* of the codebase unless handed the tree as it actually is — so a reviewer misses newly-added files and grades a remembered surface. Inventory the code surface up front and inject it into every reviewer's prompt (Phase 2). Unlike `/hostile-review` (which reviews only the externally-visible *shipped* surface and excludes tests), `/uber-review` reviews *code quality*, so the inventory **includes tests** (test quality is in scope).

```bash
# The code surface reviewers grade (all tracked files; tests INCLUDED). Adjust greps to your layout.
git ls-files | grep -v '^\.meta/' > /tmp/uber-review-surface.txt
echo "=== CODE SURFACE ==="
echo "Source (src/lib):       $(grep -cE '^(src|lib)/' /tmp/uber-review-surface.txt)"
echo "Scripts (sh):           $(grep -cE '^scripts/.*\.sh$' /tmp/uber-review-surface.txt)"
echo "Hooks (sh):             $(grep -cE '^\.claude/hooks/[^_].*\.sh$' /tmp/uber-review-surface.txt)"
echo "Commands:               $(grep -c '^\.claude/commands/' /tmp/uber-review-surface.txt)"
echo "Skills:                 $(grep -c '^\.claude/skills/' /tmp/uber-review-surface.txt)"
echo "Rules:                  $(grep -c '^\.claude/rules/' /tmp/uber-review-surface.txt)"
echo "Tests:                  $(grep -cE '(\.test\.|\.spec\.|_test\.|__tests__/)' /tmp/uber-review-surface.txt)"
echo "Total tracked:          $(wc -l < /tmp/uber-review-surface.txt)"
```

Capture this output — it is injected into every reviewer's prompt as the surface they review. If `--focus` narrows the review, still inventory the whole tree (reviewers need to know what exists beyond the focus) and append the focus list in Phase 2.

### Phase 1: Initialize (shim)

1. **Generate run ID**: `YYYY-MM-DD-HHMMSS`, plus `TS`/`reportPath` for the synthesis write. (The workflow script can't call `Date.now()` — statically rejected — so the shim generates these and passes them in `args`.) **Output dir default** (when `--output-dir` is not given): `.claude/review-reports/`. `mkdir -p` it before writing.
2. **Read the reviewer registry**: `.claude/reviewers/mode-config.json` — it lists the candidate personas (`modes.external.personas.always`), the id→file map (`reviewerFiles`), and the id→domain map (`domainDescriptions`).
3. **Select reviewers** (parse `--reviewers` / `--all-reviewers`; else default = the full `external` candidate pool). Validate each against `reviewerFiles`. The persona prompt files are READ, not re-extracted — see Phase 2.
4. **Parse `--phases`** (default `initial,critical,arbiter`), `--focus`, `--output-dir`, `--resume`.

### Phase 2: Assemble reviewers and invoke the workflow (shim → Workflow)

For each selected reviewer, read its `<reviewerFile>` prompt file from `.claude/reviewers/<reviewerFile>` (the `reviewerFiles` value from `mode-config.json`). Assemble its **initial-stage prompt** = the prompt file body + the SURFACE block (below, with its ANONYMIZED INPUTS, PRIOR KNOWLEDGE and SIGNAL QUALITY parts) + any `--focus` text. Build the reviewer descriptor `{ id, domain, initialPrompt }` where `domain` is the `domainDescriptions` entry (injected into the critical + arbiter stage prompts the workflow builds).

**SURFACE block** (Phase 0 output, injected verbatim into each reviewer's initial prompt):

```
SURFACE (review THIS surface, read files directly — do not summarize from memory):
{Phase 0 CODE SURFACE inventory output}

{if --focus or --diff: the focus area / changed-files list}

ANONYMIZED INPUTS (who or what wrote this surface is not evidence):
Nothing injected here names an author, a model, or a commit; a changed-files list is paths only (`git diff --name-only`). Do not look authorship up: no `git blame`, no `git shortlog` that lists names, and no `git log` or `git show` in their default format, which print the author and the trailers. This overrides any history command in the persona text above. When history is evidence, use a form that leaves identity out: `git log --format='%h %ad %s' --date=short` for dates and subjects; `git log -p --format='%h %ad %s' --date=short` or `git show --format='%h %ad %s' --date=short <hash>` for what changed; `--format='%h %ad %s%n%b'` when a commit body matters, ignoring its trailer lines; `git shortlog -sn HEAD | wc -l` when the question is how many people contribute. A persona's scenario about who built the project, and anything a decision record says about who writes this codebase, are framing, not evidence. Never raise, drop, or re-rank a finding because of who or what wrote the code or the text.

PRIOR KNOWLEDGE (check before reviewing so you don't re-flag deliberate decisions):
1. DESIGN_DECISIONS.md — deliberate trade-offs (search keywords matching your domain)
2. Any project gotcha docs (GOTCHAS.md, docs/gotchas.md, .claude/references/*.md)
If a finding is already documented as a known issue or deliberate decision, treat it as known rather than new.
If a finding rests on current Claude Code or platform behavior, a dependency version, or a model or pricing fact, do not assert it from memory: check the `.claude/.update-cache/` digests first (run /check-deps for missing dependency information) and `.claude/references/platform-assumptions.md`, otherwise WebFetch the primary doc or run the version command, and put the URL plus quoted text, or the command output, in evidence. If you cannot fetch, label the claim UNVERIFIED. Repo-grounded findings need no web call. Prefer WebFetch of a known URL over WebSearch — an interactive terminal session has a limit of 200 WebSearch calls, counted across every agent it spawns, and refills over time (about 100 an hour by default, v2.1.290 and later) <!-- verified: code.claude.com/docs/en/tools-reference 2026-12-23 --> — and cap homework at about five fetches.

SIGNAL QUALITY: accuracy over volume; materiality before reporting; no reaching; a clean vector (nothing material found) is a valid, valuable result — do not manufacture findings to fill a report.
- Cite file paths and line numbers for every finding (line numbers from Read or grep -n need no further receipt). Any AGGREGATE you assert about the repo — a count, size, percentage, date, or cross-file total — must come from a command you ran; record it inside your evidence as a fenced ```measurement block (three labeled lines: `claim: …`, `command: …`, `output: …`) so that it can be run again. If you did not run it, do not state the number.
- Verification is budgeted by stakes × frequency × recency; over-verification is a finding too.
- Capability claims expire: any "X defaults to / cannot / always" about a model, tool, alias, or platform feature carries a `<!-- verified: url -->` or is reported as unverified.
```

**`--resume` precomputed assembly:** if `--resume {run-id}` is set, before invoking, read the persisted `<output-dir>/{run-id}/<id>-<stage>.md` artifacts; for each reviewer with a stored last-stage result, build a `precomputed` entry `{ id, stage, result }`. Pass these in `args.precomputed` so the script excludes those reviewers from the live run and merges them back before synthesis.

```
Workflow({
  scriptPath: ".claude/workflows/uber-review.workflow.js",
  args: {
    ts: "<TS>", runId: "<run-id>", reportPath: "<output-dir>/<run-id>/synthesis.md",
    phases: ["initial","critical","arbiter"],   // from --phases (default all three)
    precomputed: [ /* {id, stage, result} from --resume, else [] */ ],
    reviewers: [ { id: "anthropic", domain: "Claude Code platform internals...", initialPrompt: "<assembled>" }, ... ]
  }
})
```

The script composes its stage list from `args.phases`: one stage runs the reviewers via `parallel()`, two or three via `pipeline()` (each reviewer flows the stages independently). The single synthesis agent (Phase: Synthesize) sources from the **last completed stage** — arbiter if it ran, else critical, else initial. It returns `{ scorecard, consensusFindings, confidencePass, reportMarkdown, reviewerArtifacts }`.

### Phase 3: Write the synthesis report (shim owns the write)

Bulk reviewer output never re-enters the orchestrator: the workflow returns a scorecard and consensus findings as its compact fields and two acknowledged large fields, `reportMarkdown` and `reviewerArtifacts`, which the shim writes to disk. The synthesis agent does NOT write the file — it returns `reportMarkdown`. The shim writes it to `reportPath` (`<output-dir>/<run-id>/synthesis.md`). Agent-side writes are subject to the session's write constraints (plan mode, a pre-write hook, permission mode), so the shim owns every file write. If `reportMarkdown` is empty, that's a hard error — surface it.

Then check the file references and list the recorded measurements (an observer, never a gate):

```bash
node scripts/verify-claims.js "<output-dir>/<run-id>/synthesis.md" --mode report --measurements --emit
```

It runs none of the recorded commands: a project's guards see only the `node` line, not what a report tells it to run. Run each `[TO-RUN]` command yourself, one Bash call each, and only if it does nothing but read. If its output differs from the recorded one, put the real one into the block and `[CORRECTED: agent said …, got …]` in front of the finding's heading.

Carry the CORRECTED references and headings and the UNMEASURED line into the summary phase.

The synthesis also returns `reviewerArtifacts` (one `{id, stage, review}` per reviewer). The shim writes each to `<output-dir>/<run-id>/<id>-<stage>.md`. This persists the per-reviewer stage outputs so a later `--resume {run-id}` can read them back as `precomputed` and continue from where a prior run died.

### Phase 3b: Emit the Confidence & Blind-Spot Pass event (shim — bash, post-workflow)

The synthesis returned `confidencePass` ({q1, q2}); the report renders it. Emit the measurement event (report-only, never a gate — `.claude/rules/confidence-interrogation-policy.md`):

```bash
source .claude/hooks/_emit-event.sh
EMIT_SESSION_ID="${CLAUDE_CODE_SESSION_ID:-unknown}"
# Set DC=true if answering Q1/Q2 changed the artifact/plan/verdict (false if not); WC = word count of your Q1+Q2 answer.
# Leave either unset and its field is omitted — an unmeasured value is never recorded as false/0.
emit_event "confidence_pass" "$(jq -nc --arg dc "${DC:-}" --arg wc "${WC:-}" '{surface:"uber-review-synthesis", has_q1:true, has_q2:true} + (if $dc != "" then {decision_changed: (($dc|ascii_downcase) == "true")} else {} end) + (if ($wc|test("^[0-9]+$")) then {word_count: ($wc|tonumber)} else {} end)')"
```

### Phase 4: Summary

Print: reviewers run, phases completed, total review count (e.g. "15 reviews: 5 initial + 5 critical + 5 arbiter"), the scorecard table, top 3 consensus findings, the CORRECTED references and headings, the UNMEASURED line, and the synthesis report path.

## Arguments

<user_request>
$ARGUMENTS
</user_request>

- `--reviewers <id,...>` — explicit reviewer list (overrides the default pool)
- `--all-reviewers` — entire candidate pool from `mode-config.json`
- `--focus "..."` — focus area appended to each reviewer's initial prompt
- `--output-dir PATH` — report directory (default: `.claude/review-reports/`)
- `--phases initial,critical,arbiter` — which stages to run (default all three)
- `--resume {run-id}` — resume a prior run across sessions: the shim reads the persisted `<output-dir>/{run-id}/<id>-<stage>.md` artifacts, passes the already-completed reviewers as `args.precomputed`, and the script runs only the remaining stages for the remaining reviewers (continue-from-death).

## Reviewer registry

The reviewer ids, their prompt files, and their domain descriptions all live in `.claude/reviewers/mode-config.json`. To add a reviewer: drop a prompt file in `.claude/reviewers/`, add an id→file entry to `reviewerFiles`, an id→domain entry to `domainDescriptions`, and the id to a mode's persona list. The shim reads these; the workflow never touches the filesystem.
