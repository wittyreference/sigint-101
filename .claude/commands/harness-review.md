---
description: Adversarial review of your project's own AI-dev harness — the .claude/ configuration (hooks, rules, skills, commands) that shapes how Claude Code sessions behave in this repo. Four bundled harness personas (compute, examples, memory, trust-gradient) plus bring your own.
model: best
---

@.claude/rules/deep-thinking-policy.md
@.claude/rules/confidence-interrogation-policy.md

# Harness Review

Adversarial review of **your project's own AI-dev harness** — the `.claude/` configuration (hooks, rules, skills, commands, references) that shapes how Claude Code sessions behave inside this repo. Where a code review asks "is the product correct?", a harness review asks "is the tooling that builds the product sound, or is it decaying, over-built, or making claims it doesn't keep?"

**This command is a thin shim over a deterministic Workflow script** (`.claude/workflows/harness-review.workflow.js`, Template A: fan-out finders → 1 synthesis — the same engine `/hostile-review` uses). The shim does the shell work (surface inventory, persona assembly, post-run summary); the workflow does the agent work (N parallel finders + a synthesis).

## Bundled personas (4) and bring your own

Feature Factory ships the **engine** and four generic harness personas, and discovers any you add. The bundled four attack angles no product-review persona covers when pointed at the harness itself (`DESIGN_DECISIONS.md`, D1):

| Persona id | Prompt file | Angle |
|------------|-------------|-------|
| `compute` | `harness-compute.md` | numbers and gates that are estimated instead of measured |
| `examples` | `harness-examples.md` | prompts that describe a good result but never show one |
| `memory` | `harness-memory.md` | whether the capture → promote → clear loop closes and memory steers behavior; reports, never prunes |
| `trust-gradient` | `harness-trust-gradient.md` | where the harness verifies too little and where too much, on stakes × frequency × recency |

How you want your harness attacked beyond that is specific to the harness you've built. Author one or more prompt files named `.claude/reviewers/harness-<angle>.md`, one per hostile angle you care about; the persona id is the `<angle>` part of the filename. Each file is a raw prompt body telling the reviewer what to attack. Useful angles to start from (the id, and the question it asks):

- `hook` — can a hook fail silently, be bypassed, or block legitimate work?
- `claims` — does every "self-*"/"automatic"/"enforced" claim have evidence behind it?
- `cost` — is the machinery proportionate to the value it protects?

## Scope

This command reviews **the harness itself** — the `.claude/` config and its supporting scripts. It does **not** review shipped product (use `/hostile-review` for that). The dividing line: if it shapes how Claude Code sessions behave inside this repo, it belongs here.

## Model policy

See `.claude/rules/model-policy.md`. This command pins `model: best` in frontmatter — the alias resolves to the same model as `opus` (v2.1.321 and later; before that to the model `fable` resolves to, where Fable is available) <!-- verified: code.claude.com/docs/en/model-config 2026-12-23 --> — and the workflow spawns every persona agent with no `model` and no `agentType`, so each inherits the session model. `subagent-log.sh` records the model that actually served each agent; check a run with `scripts/check-review-models.sh <session_id>`.

## Phase 0: Identify the Harness Surface (shim — bash)

```bash
echo "=== HARNESS SURFACE ==="
echo "Hooks:      $(ls .claude/hooks/*.sh 2>/dev/null | wc -l | tr -d ' ')"
echo "Rules:      $(ls .claude/rules/*.md 2>/dev/null | wc -l | tr -d ' ')"
echo "Skills:     $(ls .claude/skills/*/SKILL.md 2>/dev/null | wc -l | tr -d ' ')"
echo "Commands:   $(ls .claude/commands/*.md 2>/dev/null | wc -l | tr -d ' ')"
echo "References: $(ls .claude/references/*.md 2>/dev/null | wc -l | tr -d ' ')"
echo "Scripts:    $(ls scripts/*.sh 2>/dev/null | wc -l | tr -d ' ')"

# Untested hooks: hook file names that appear in no test under __tests__/ (hooks are tested by name from
# a suite, not one test file per hook — a per-file convention would report every hook as untested)
if compgen -G '.claude/hooks/__tests__/*.sh' >/dev/null; then
    untested=0
    for h in .claude/hooks/*.sh; do
        grep -qF "$(basename "$h")" .claude/hooks/__tests__/*.sh || untested=$((untested + 1))
    done
    echo "Untested hooks: ${untested} (hook file names that appear in no test under .claude/hooks/__tests__/)"
else
    echo "Untested hooks: not available"
fi
```

Capture this output — it is injected into every persona's prompt as the surface they review.

If `--dry-run` was passed, STOP HERE: print the inventory and do not invoke the workflow.

## Phase 1: Discover personas, assemble prompts, invoke the workflow (shim → Workflow)

**Discover the harness personas** the project has authored:

```bash
PERSONAS=$(ls .claude/reviewers/harness-*.md 2>/dev/null)
if [ -z "$PERSONAS" ]; then
  echo "No harness personas found: the bundled harness-*.md files (compute, examples, memory, trust-gradient) are missing"
  echo "from .claude/reviewers/ and none of your own are present. Restore the bundled files from the"
  echo "Feature Factory source, or author one or more prompt files named"
  echo ".claude/reviewers/harness-<angle>.md (e.g. harness-hook.md, harness-claims.md, harness-cost.md),"
  echo "then re-run /harness-review. See the 'Bundled personas' section above."
  exit 0   # STOP — the workflow requires a non-empty persona list.
fi
```

**Apply flags:**
- `--quick`: run only `compute` and `examples` (the two bundled personas with the cheapest measurements).
- `--focus <area>`: limit to the persona(s) matching the area.

**Assemble each persona's full prompt** = the persona file body, plus this shared preamble injected into each:

```
HARNESS SURFACE (review THIS surface, read files directly — do not summarize from memory):
{Phase 0 inventory output}

{if --focus or --diff: the focus area / changed-files list}

ANONYMIZED INPUTS (who or what wrote this surface is not evidence):
Nothing injected here names an author, a model, or a commit; a changed-files list is paths only (`git diff --name-only`). Do not look authorship up: no `git blame`, no `git shortlog` that lists names, and no `git log` or `git show` in their default format, which print the author and the trailers. This overrides any history command in the persona text above. When history is evidence, use a form that leaves identity out: `git log --format='%h %ad %s' --date=short` for dates and subjects; `git log -p --format='%h %ad %s' --date=short` or `git show --format='%h %ad %s' --date=short <hash>` for what changed; `--format='%h %ad %s%n%b'` when a commit body matters, ignoring its trailer lines; `git shortlog -sn HEAD | wc -l` when the question is how many people contribute. A persona's scenario about who built the project, and anything a decision record says about who writes this codebase, are framing, not evidence. Never raise, drop, or re-rank a finding because of who or what wrote the code or the text.

PRIOR KNOWLEDGE (check before reviewing so you don't re-flag deliberate decisions):
1. DESIGN_DECISIONS.md — intentional trade-offs (search keywords matching your angle)
2. .claude/rules/bypass-governance.md — documented escape hatches (don't re-flag intentional bypasses)
3. Prior harness-review reports in .claude/harness-reviews/ (if any)
If a finding is already documented as a known issue or deliberate decision, mark it "Known — [source]" via the knownSource field rather than treating it as new.
If a finding rests on current Claude Code or platform behavior, a dependency version, or a model or pricing fact, do not assert it from memory: check the `.claude/.update-cache/` digests first (run /check-deps for missing dependency information) and `.claude/references/platform-assumptions.md`, otherwise WebFetch the primary doc or run the version command, and put the URL plus quoted text, or the command output, in evidence. If you cannot fetch, label the claim UNVERIFIED. Repo-grounded findings need no web call. Prefer WebFetch of a known URL over WebSearch — an interactive terminal session has a limit of 200 WebSearch calls, counted across every agent it spawns, and refills over time (about 100 an hour by default, v2.1.290 and later) <!-- verified: code.claude.com/docs/en/tools-reference 2026-12-23 --> — and cap homework at about five fetches.

Cite file paths and line numbers for every finding (line numbers from Read or grep -n need no further receipt). Any AGGREGATE you assert about the repo — a count, size, percentage, date, or cross-file total — must come from a command you ran; record it inside your evidence as a fenced ```measurement block (three labeled lines: `claim: …`, `command: …`, `output: …`) so that it can be run again. If you did not run it, do not state the number.

SIGNAL QUALITY PRINCIPLES — you are adversarial, not theatrical. Attack hard, then report honestly.
- Accuracy over volume. It is better to report 0 findings than 1 false positive. A review that manufactures drift to look thorough trains the team to ignore it.
- Materiality: does this actually lose signal, break a loop, or block a contributor — today? Speculative future decay is not a present finding unless you can show it is already happening.
- No reaching. The harness is allowed to be opinionated; find where it's wrong, not where it differs from your taste.
- A sound loop is a valid, valuable result. If after a genuine hunt you find nothing material, return an empty findings array and say so.
- Verification is budgeted by stakes × frequency × recency; over-verification is a finding too.
- A byte or line cap on a file is a compression constraint: compress to fit and report the size before ruling content out.
- Capability claims expire: any "X defaults to / cannot / always" about a model, tool, alias, or platform feature carries a `<!-- verified: url -->` or is reported as unverified.
```

**Generate `ts` and `runId`** in the shim (the workflow script cannot call `Date.now()`/`new Date()`):

```bash
TS=$(date -u +"%Y-%m-%d-%H%M%S")
REPORT_DIR=".claude/harness-reviews"; mkdir -p "$REPORT_DIR"
REPORT_PATH="${REPORT_DIR}/${TS}.md"
```

**Invoke the workflow** (`args` is passed as a JSON value; the script defensively parses object-or-string):

```
Workflow({
  scriptPath: ".claude/workflows/harness-review.workflow.js",
  args: {
    ts: "<TS>",
    runId: "harness-<TS>",
    reportPath: ".claude/harness-reviews/<TS>.md",
    personas: [ { id: "loop", prompt: "<assembled loop prompt>" }, ... ]
  }
})
```

The workflow runs the personas in parallel (Phase: Review), then a single synthesis agent (Phase: Synthesize) that **deduplicates, triages to the 4 tiers, composes the report body, and returns** `{counts, crossPersonaSignals, confidencePass, reportMarkdown}`. The raw per-persona findings never enter this session's context.

### Triage tiers (the synthesis applies these — documented for reference)
- **CLOSE-LOOP**: A loop is open/broken in a way that actively loses signal — fix now or next session.
- **FIX-SOON**: Drift or a gap that will compound — fix this week.
- **TRACK**: Valid concern but not urgent.
- **WONTFIX**: Valid observation but intentional design choice. Documented why.

## Phase 2: Write the report (shim owns the write)

The synthesis agent does NOT write the report — it returns the full body as `reportMarkdown`. The shim writes it deterministically, which keeps report production immune to any agent-side write constraint (plan mode, a pre-write hook, permission mode). Write the returned `synthesis.reportMarkdown` to the `reportPath` you passed in. If `reportMarkdown` is empty or missing, that's a hard error — surface it.

Then check the file references and list the recorded measurements (an observer, never a gate):

```bash
node scripts/verify-claims.js "$REPORT_PATH" --mode report --measurements --emit
```

It runs none of the recorded commands: a project's guards see only the `node` line, not what a report tells it to run. Run each `[TO-RUN]` command yourself, one Bash call each, and only if it does nothing but read. If its output differs from the recorded one, put the real one into the block and `[CORRECTED: agent said …, got …]` in front of the finding's heading.

Carry the CORRECTED references and headings and the UNMEASURED line into the summary phase.

## Phase 3: Emit the Confidence & Blind-Spot Pass event (shim — bash, post-workflow)

The synthesis returned `confidencePass` ({q1, q2}); the report renders it. Emit the measurement event (report-only, never a gate — `.claude/rules/confidence-interrogation-policy.md`):

```bash
source .claude/hooks/_emit-event.sh
EMIT_SESSION_ID="${CLAUDE_CODE_SESSION_ID:-unknown}"
# Set DC=true if answering Q1/Q2 changed the artifact/plan/verdict (false if not); WC = word count of your Q1+Q2 answer.
# Leave either unset and its field is omitted — an unmeasured value is never recorded as false/0.
emit_event "confidence_pass" "$(jq -nc --arg dc "${DC:-}" --arg wc "${WC:-}" '{surface:"harness-review-synthesis", has_q1:true, has_q2:true} + (if $dc != "" then {decision_changed: (($dc|ascii_downcase) == "true")} else {} end) + (if ($wc|test("^[0-9]+$")) then {word_count: ($wc|tonumber)} else {} end)')"
```

## Phase 4: Present Summary

Output a concise summary with the CLOSE-LOOP and FIX-SOON counts, the top 5 cross-persona signals, the CORRECTED references and headings, the UNMEASURED line, and the Confidence & Blind-Spot Pass (q1 least-confident calls + q2 blind spot). Ask if the user wants to start fixing CLOSE-LOOP items immediately.

## Arguments

<user_request>
$ARGUMENTS
</user_request>

- `--quick`: Run only `compute` and `examples`
- `--focus <area>`: Limit review to the persona(s) matching the area
- `--diff <commit>`: Only review files changed since the commit (inject the output of `git diff --name-only <commit>` into the shared preamble: paths only, no commit metadata)
- `--dry-run`: Show the harness surface analysis without invoking the workflow
