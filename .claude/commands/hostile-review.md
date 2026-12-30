---
description: Adversarial review from the perspective of hostile external users. Use before shipping, after major changes, or when you need confidence that the shipped codebase won't embarrass you.
model: best
---

@.claude/rules/deep-thinking-policy.md
@.claude/rules/confidence-interrogation-policy.md

# Hostile Review

**This command is a thin shim over a deterministic Workflow script** (`.claude/workflows/hostile-review.workflow.js`, Template A: fan-out finders → 1 synthesis — shared with `/harness-review`). The shim does the shell work (surface inventory, persona assembly, post-run summary); the workflow does the agent work (N parallel finders + a completeness critic + a synthesis). See `.claude/workflows/README.md` for the pattern.

## When to Run

- Before any public release or demo
- After adding multiple skills or commands
- After major refactors that touch documentation

## Model policy

See `.claude/rules/model-policy.md`. This command pins `model: best` in frontmatter — the alias resolves to the same model as `opus` (v2.1.321 and later; before that to the model `fable` resolves to, where Fable is available) <!-- verified: code.claude.com/docs/en/model-config 2026-12-23 --> — and the workflow spawns every persona agent with no `model` and no `agentType`, so each inherits the session model. `subagent-log.sh` records the model that actually served each agent; check a run with `scripts/check-review-models.sh <session_id>`.

## Phase 0: Identify the Surface (shim — bash)

```bash
# What an external user sees (the shipped surface). Adjust the greps to your project's layout.
git ls-files | grep -v '^\.meta/' | grep -v '__tests__/' > /tmp/shipped-files.txt
echo "=== SHIPPED SURFACE ==="
echo "Skills:      $(grep -c '\.claude/skills/' /tmp/shipped-files.txt)"
echo "Commands:    $(grep -c '\.claude/commands/' /tmp/shipped-files.txt)"
echo "Rules:       $(grep -c '\.claude/rules/' /tmp/shipped-files.txt)"
echo "References:  $(grep -c '\.claude/references/' /tmp/shipped-files.txt)"
echo "Hooks:       $(grep -c '\.claude/hooks/' /tmp/shipped-files.txt)"
echo "Scripts:     $(grep -c '^scripts/' /tmp/shipped-files.txt)"
echo "Source:      $(grep -cE '^(src|lib)/' /tmp/shipped-files.txt)"
echo "Total:       $(wc -l < /tmp/shipped-files.txt)"
```

Capture this output — it is injected into every persona's prompt as the surface they review.

If `--dry-run` was passed, STOP HERE: print the inventory and do not invoke the workflow.

## Phase 1: Assemble personas and invoke the workflow (shim → Workflow)

**Personas (5)** — read each prompt file from `.claude/reviewers/`:

| Persona id | Prompt file | Angle |
|------------|-------------|-------|
| `debunker` | `hostile-external-debunker.md` | false / unverifiable claims |
| `newcomer` | `hostile-external-newcomer.md` | onboarding failures |
| `pedant` | `hostile-external-pedant.md` | inconsistencies, broken links, stale counts |
| `skeptic` | `hostile-external-skeptic.md` | architectural weaknesses, security surface |
| `competitor` | `hostile-external-competitor.md` | overpromises, complexity-vs-value |

To add your own hostile persona, drop a prompt file in `.claude/reviewers/` and add it to the list above.

**Persona selection** (apply flags):
- `--quick`: only `debunker` + `pedant` (catches false claims + inconsistencies fastest).
- `--focus <area>`: limit to personas relevant to the area.

**Assemble each selected persona's full prompt** = the persona file body, plus this shared preamble injected into each:

```
SURFACE (review THIS surface, read files directly — do not summarize from memory):
{Phase 0 inventory output}

{if --focus or --diff: the focus area / changed-files list}

ANONYMIZED INPUTS (who or what wrote this surface is not evidence):
Nothing injected here names an author, a model, or a commit; a changed-files list is paths only (`git diff --name-only`). Do not look authorship up: no `git blame`, no `git shortlog` that lists names, and no `git log` or `git show` in their default format, which print the author and the trailers. This overrides any history command in the persona text above. When history is evidence, use a form that leaves identity out: `git log --format='%h %ad %s' --date=short` for dates and subjects; `git log -p --format='%h %ad %s' --date=short` or `git show --format='%h %ad %s' --date=short <hash>` for what changed; `--format='%h %ad %s%n%b'` when a commit body matters, ignoring its trailer lines; `git shortlog -sn HEAD | wc -l` when the question is how many people contribute. A persona's scenario about who built the project, and anything a decision record says about who writes this codebase, are framing, not evidence. Never raise, drop, or re-rank a finding because of who or what wrote the code or the text.

PRIOR KNOWLEDGE (check before reviewing so you don't re-flag deliberate decisions):
1. DESIGN_DECISIONS.md — deliberate trade-offs (search keywords matching your focus)
2. Any project gotcha docs (GOTCHAS.md, docs/gotchas.md, .claude/references/*.md)
3. Prior hostile-review reports in .claude/hostile-reviews/ (if any)
If a finding is already documented as a known issue or deliberate decision, mark it via the knownSource field as "Known — [source]" rather than treating it as new.
If a finding rests on current Claude Code or platform behavior, a dependency version, or a model or pricing fact, do not assert it from memory: check the `.claude/.update-cache/` digests first (run /check-deps for missing dependency information) and `.claude/references/platform-assumptions.md`, otherwise WebFetch the primary doc or run the version command, and put the URL plus quoted text, or the command output, in evidence. If you cannot fetch, label the claim UNVERIFIED. Repo-grounded findings need no web call. Prefer WebFetch of a known URL over WebSearch — an interactive terminal session has a limit of 200 WebSearch calls, counted across every agent it spawns, and refills over time (about 100 an hour by default, v2.1.290 and later) <!-- verified: code.claude.com/docs/en/tools-reference 2026-12-23 --> — and cap homework at about five fetches.

Cite file paths and line numbers for every finding (line numbers from Read or grep -n need no further receipt). Any AGGREGATE you assert about the repo — a count, size, percentage, date, or cross-file total — must come from a command you ran; record it inside your evidence as a fenced ```measurement block (three labeled lines: `claim: …`, `command: …`, `output: …`) so that it can be run again. If you did not run it, do not state the number.

SIGNAL QUALITY PRINCIPLES — you are adversarial, not theatrical. Hunt hard, then report honestly.
- Accuracy over volume. It is better to report 0 findings in your vector than 1 false positive. One manufactured finding costs more credibility than ten real ones earn.
- Materiality test. Before reporting, ask: "Would a senior engineer with limited time actually act on this before shipping?" If no, it is not a finding.
- No reaching. If you have to invent a hypothetical attacker, a can't-actually-happen edge case, or "I'd have designed it differently" to have something to say — say nothing.
- A clean vector is a valid, valuable result. If after a genuine hunt you find nothing material, return an empty findings array and say so — that is a complete, passing review.
- Verification is budgeted by stakes × frequency × recency; over-verification is a finding too.
- Capability claims expire: any "X defaults to / cannot / always" about a model, tool, alias, or platform feature carries a `<!-- verified: url -->` or is reported as unverified.
```

**Generate `ts` and `runId`** in the shim (the workflow script cannot call `Date.now()`/`new Date()` — statically rejected):

```bash
TS=$(date -u +"%Y-%m-%d-%H%M%S")
REPORT_DIR=".claude/hostile-reviews"; mkdir -p "$REPORT_DIR"
REPORT_PATH="${REPORT_DIR}/${TS}.md"
```

**Invoke the workflow** (`args` is passed as a JSON value; the script defensively parses object-or-string):

```
Workflow({
  scriptPath: ".claude/workflows/hostile-review.workflow.js",
  args: {
    ts: "<TS>",
    runId: "hostile-<TS>",
    mode: "external",
    reportPath: ".claude/hostile-reviews/<TS>.md",
    personas: [ { id: "debunker", prompt: "<assembled prompt>" }, ... ]
  }
})
```

The workflow runs personas in parallel (Phase: Review), then a single **completeness critic** (Phase: Completeness) that names hostile angles no persona exercised — coverage is what the fan-out gives you; this finds what it missed. The critic is one agent (it needs every persona's output), runs at the inherited effort, and is deliberately NOT `ultrathink`-prefixed — it is a breadth task; raised effort (`xhigh`, the lever) is reserved for the binary verdict in the next phase, where the keyword is at most an in-context nudge. Finally a single synthesis agent (Phase: Synthesize) **deduplicates, triages to the 4 tiers, runs the critic's uncovered angles through the same noise filter, composes the report body (with a `## Coverage Gaps` section), and returns** `{counts, crossPersonaSignals, coverageGaps, confidencePass, reportMarkdown}`. The raw per-persona findings never enter this session's context.

### Triage tiers (the synthesis applies these — documented for reference)
- **STOP-SHIP**: Would publicly embarrass you / is exploitable — must fix before release.
- **FIX-SOON**: Noticeable to careful reviewers — fix within the week.
- **TRACK**: Valid concern but not urgent (GitHub issue / backlog).
- **WONTFIX**: Valid observation but intentional design choice. Documented why.

## Phase 2: Write the report (shim owns the write)

The synthesis agent does NOT write the report — it returns the full body as `reportMarkdown`. The shim writes it deterministically, which keeps report production immune to any agent-side write constraint (plan mode, a pre-write hook, permission mode — all of which silently block an agent's Write). Write the returned `synthesis.reportMarkdown` to the `reportPath` you passed in (`.claude/hostile-reviews/{ts}.md`). If `reportMarkdown` is empty or missing, that's a hard error — surface it; do not present results without a persisted report.

Then check the file references and list the recorded measurements (an observer, never a gate):

```bash
node scripts/verify-claims.js "$REPORT_PATH" --mode report --measurements --emit
```

It runs none of the recorded commands: a project's guards see only the `node` line, not what a report tells it to run. Run each `[TO-RUN]` command yourself, one Bash call each, and only if it does nothing but read. If its output differs from the recorded one, put the real one into the block and `[CORRECTED: agent said …, got …]` in front of the finding's heading.

Carry the CORRECTED references and headings and the UNMEASURED line into the summary phase.

## Phase 3: Emit the Confidence & Blind-Spot Pass event (shim — bash, post-workflow)

The synthesis returned `confidencePass` ({q1, q2}); the report already renders it. Emit the measurement event (report-only, never a gate — `.claude/rules/confidence-interrogation-policy.md`) so a periodic audit can tell a real calibration lever from a placebo:

```bash
source .claude/hooks/_emit-event.sh
EMIT_SESSION_ID="${CLAUDE_CODE_SESSION_ID:-unknown}"
# Set DC=true if answering Q1/Q2 changed the artifact/plan/verdict (false if not); WC = word count of your Q1+Q2 answer.
# Leave either unset and its field is omitted — an unmeasured value is never recorded as false/0.
emit_event "confidence_pass" "$(jq -nc --arg dc "${DC:-}" --arg wc "${WC:-}" '{surface:"hostile-review-synthesis", has_q1:true, has_q2:true} + (if $dc != "" then {decision_changed: (($dc|ascii_downcase) == "true")} else {} end) + (if ($wc|test("^[0-9]+$")) then {word_count: ($wc|tonumber)} else {} end)')"
```

## Phase 4: Present Summary

Output a concise summary with the STOP-SHIP and FIX-SOON counts, the top 5 most critical findings, cross-persona signals, the Coverage Gaps, the CORRECTED references and headings, the UNMEASURED line, and the Confidence & Blind-Spot Pass (q1 least-confident calls + q2 blind spot). Ask if the user wants to start fixing STOP-SHIP items immediately.

## Arguments

<user_request>
$ARGUMENTS
</user_request>

- `--quick`: Run only Debunker + Pedant (fastest — false claims + inconsistencies)
- `--focus <area>`: Limit review to a specific area (e.g. `skills`, `onboarding`)
- `--diff <commit>`: Only review files changed since the commit (inject the output of `git diff --name-only <commit>` into the preamble: paths only, no commit metadata)
- `--dry-run`: Show the surface analysis without invoking the workflow
