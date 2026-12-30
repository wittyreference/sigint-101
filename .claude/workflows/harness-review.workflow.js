// ABOUTME: Workflow script for /harness-review — Template A (fan-out finders -> 1 synthesis).
// ABOUTME: Replaces prose-instructed 6-agent fan-out with a deterministic, resumable workflow.
//
// REUSABLE TEMPLATE A: "fan-out + synthesize". Any review command whose personas are
// independent until a final synthesis (hostile-review, harness-review) copies this skeleton
// and changes only the schemas + the synthesis instruction. uber-review is Template B
// (pipeline initial->critical->arbiter) — the multi-stage generalization of this.
//
// MODEL POLICY: see .claude/rules/model-policy.md. This script omits model/agentType on every agent()
// so each inherits the session model; the command shim pins `best`. A helper that sets either option
// carries `// model-policy: helper` on that line (TC-DRIFT-05); subagent-log.sh records the served model.

export const meta = {
  name: 'harness-review',
  description: 'Adversarial harness review — N personas attack in parallel, 1 synthesis triages',
  phases: [
    { title: 'Review', detail: 'each persona reviews the harness surface independently' },
    { title: 'Synthesize', detail: 'dedup, triage to 4 tiers, write report, return compact summary' },
  ],
}

// args arrives as the JSON value the shim passed (workflow reference); an earlier harness build stringified it, so the string branch stays as a guard.
// Defensive parse before ANY property access, or every a.foo is silently undefined.
const a = typeof args === 'string' ? JSON.parse(args) : args

// Per-finder output contract. severity is a FREE STRING because personas keep their native
// vocab verbatim (BROKEN-LOOP / SILENT-FAIL / VAPORWARE / DANGLING-REFERENCE / ...). The
// 4-tier triage (CLOSE-LOOP/FIX-SOON/TRACK/WONTFIX) is the SYNTHESIS's job, exactly as the
// prose Phase 2 "Severity Triage" did.
const FINDINGS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['persona', 'findings'],
  properties: {
    persona: { type: 'string', description: 'the persona name, e.g. "Loop Auditor"' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['severity', 'title', 'evidence', 'whyItMatters', 'fix'],
        properties: {
          severity: { type: 'string', description: "the persona's native severity label for this finding" },
          title: { type: 'string', description: 'one-sentence statement of the finding' },
          evidence: { type: 'string', description: 'file paths + line numbers / counts / dates' },
          whyItMatters: { type: 'string' },
          fix: { type: 'string', description: 'the smallest change that addresses it' },
          knownSource: { type: ['string', 'null'], description: '"Known — [source]" if already documented, else null' },
        },
      },
    },
  },
}

// Synthesis return. The synthesis agent RETURNS the report body as a schema field; the command
// SHIM writes the file deterministically after the workflow returns. The agent does NOT write the
// file itself — agent-side writes are subject to the session's write constraints (plan mode, the
// pre-write worktree hook, permission mode), which silently block the write and were observed to
// do so. Returning the markdown makes report production immune to all of those. The counts +
// signals stay compact for the orchestrator; reportMarkdown is the only large field and never
// re-enters the orchestrator's reasoning context (the shim consumes it straight to disk).
const SYNTHESIS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['counts', 'crossPersonaSignals', 'confidencePass', 'reportMarkdown'],
  properties: {
    counts: {
      type: 'object',
      additionalProperties: false,
      required: ['closeLoop', 'fixSoon', 'track', 'wontfix'],
      properties: {
        closeLoop: { type: 'integer' },
        fixSoon: { type: 'integer' },
        track: { type: 'integer' },
        wontfix: { type: 'integer' },
      },
    },
    crossPersonaSignals: { type: 'array', items: { type: 'string' }, description: 'findings raised by 2+ personas' },
    // Confidence & Blind-Spot Pass (.claude/rules/confidence-interrogation-policy.md) — report-only,
    // never a gate. Q1 grades the verdict you just formed; Q2 reports what the requester likely can't see.
    confidencePass: {
      type: 'object',
      additionalProperties: false,
      required: ['q1', 'q2'],
      properties: {
        q1: {
          type: 'array',
          description: 'least-confident calls in THIS triage, ranked by impact-if-wrong (most impactful first)',
          items: {
            type: 'object',
            additionalProperties: false,
            required: ['claim', 'whyUncertain', 'evidenceThatWouldResolve'],
            properties: {
              claim: { type: 'string', description: 'a specific finding/tier/verdict in this report you are least sure of' },
              whyUncertain: { type: 'string', description: 'why it might be wrong' },
              evidenceThatWouldResolve: { type: 'string', description: 'the one concrete check that would move your confidence' },
            },
          },
        },
        q2: { type: 'string', description: "premortem: the biggest thing the requester likely doesn't realize about the harness right now — a concrete unexamined assumption or out-of-frame risk, not generic hedging" },
      },
    },
    reportMarkdown: { type: 'string', description: 'the COMPLETE markdown report body; the shim writes it to reportPath' },
  },
}

if (!a || !Array.isArray(a.personas) || a.personas.length === 0) {
  throw new Error('harness-review workflow: args.personas must be a non-empty array of {id, prompt}')
}
log('harness-review run ' + a.runId + ': ' + a.personas.length + ' personas; report -> ' + a.reportPath)

phase('Review')
const findings = await parallel(a.personas.map((p) => () =>
  agent(p.prompt, { label: 'review:' + p.id, phase: 'Review', schema: FINDINGS_SCHEMA })
))
const valid = findings.filter(Boolean)
log('review complete: ' + valid.length + '/' + a.personas.length + ' personas returned findings')
// Per-persona findings raised — the baseline the P14 example-widening decision reads.
valid.forEach((r) => log('findings raised — ' + r.persona + ': ' + r.findings.length))

// The dissent rule of .claude/rules/deep-thinking-policy.md, in full: a subagent doesn't load that file.
const DISSENT = "Where a reviewer's verdict on a finding that you keep contradicts another's, quote the dissenting one word for word; a different severity label is no dissent, silence is no agreement, and agreement within one model family is no certainty."

phase('Synthesize')
const synthesisPrompt =
  // Synthesis is the binary-verdict/triage step, so it runs at effort 'xhigh' (set on the agent()
  // call below, per .claude/rules/deep-thinking-policy.md). The ultrathink prefix is at most an in-context
  // nudge — it does not change the effort sent to the API. Coverage personas stay at the
  // inherited effort and unprefixed.
  'ultrathink\n\n' +
  'You are the synthesis arbiter for an adversarial harness review. You received structured findings ' +
  'from ' + valid.length + ' independent personas:\n\n' +
  JSON.stringify(valid, null, 2) +
  '\n\nDo ALL of the following in this single turn:\n' +
  '1. DEDUPLICATE: merge findings describing the same issue from different angles; keep the most specific ' +
  '(with file:line). When merging duplicates, keep the version that carries a ```measurement block. A finding raised by 2+ personas is a cross-persona signal — collect those titles. ' + DISSENT + '\n' +
  '2. NOISE FILTER (apply BEFORE triage — DROP, do not downgrade). ' +
  'Harness personas are framed to attack; ' +
  'that framing can manufacture decay where none exists. Each finding must pass all four gates or be dropped ' +
  'entirely (not demoted to TRACK):\n' +
  '   a. Materiality: does this actually lose signal, break a loop, block a contributor, or weaken enforcement — ' +
  'today? Speculative future rot is not a present finding unless you show it is already happening.\n' +
  '   b. Specificity: concrete artifact with a file path / line / log entry? "The harness feels complex" or ' +
  '"this could decay" are not findings — drop them.\n' +
  '   c. Known-tradeoff: already documented in DESIGN_DECISIONS.md, bypass-governance.md, or a feedback memory ' +
  'as a conscious choice (knownSource set)? Do not re-litigate it.\n' +
  '   d. Convergence: if personas probed a loop or hook and found it sound, that IS the finding — record it as ' +
  'healthy for the Verified Sound section. Do not mine harder.\n' +
  '3. TRIAGE each surviving finding into exactly one tier:\n' +
  '   - CLOSE-LOOP: a loop is open/broken in a way that actively loses signal — fix now or next session.\n' +
  '   - FIX-SOON: drift or a gap that will compound — fix this week.\n' +
  '   - TRACK: a concrete, named decay or gap with file/line/log evidence that is real but not urgent. TRACK is ' +
  'NOT a parking lot for "could be cleaner" or speculative concerns — if it cannot be stated as a falsifiable ' +
  'defect, it failed the noise filter and should already be gone.\n' +
  '   - WONTFIX: valid observation but intentional design (note why). Items marked "Known — [source]" usually land here or in TRACK.\n' +
  '   A report with zero CLOSE-LOOP and zero FIX-SOON is a legitimate, good outcome — it means the harness is ' +
  'converging. Do not pad the tiers to make the run look productive.\n' +
  '4. COMPOSE the complete markdown report as a string (do NOT use the Write tool — the calling ' +
  'command writes the file; you only return its content). Render each finding as its own `### <title>` heading (reserve ### for finding titles; use bold labels inside a finding); the tier section headings are exactly `## CLOSE-LOOP Findings` / `## FIX-SOON Findings` / `## TRACK Findings` / `## WONTFIX (Acknowledged)`; render the measurement blocks of each finding verbatim (fenced ```measurement with three labeled lines: claim: / command: / output:) so the shim can re-execute them; prefix the heading of any finding whose title or evidence states an aggregate (a count, size, percentage, or date) without a measurement block with [UNMEASURED]. Sections: # Harness Review — ' + a.ts + '; ' +
  '## Summary (persona list + surface + tier counts + cross-persona count); ## CLOSE-LOOP Findings ' +
  '(full detail + persona attribution + fix); ## FIX-SOON Findings; ## TRACK Findings; ' +
  '## WONTFIX (Acknowledged); ## Cross-Persona Signals; ## Verified Sound (loops, hooks, and surfaces probed ' +
  'and found healthy, by persona — a clean report with a populated Verified Sound section is the signature of a ' +
  'converged harness, not a review that did not dig); ## Confidence & Blind-Spot Pass (the q1/q2 from step 5, ' +
  'rendered for the reader).\n' +
  '5. CONFIDENCE & BLIND-SPOT PASS (report-only, never a gate — .claude/rules/confidence-interrogation-policy.md). ' +
  'Having formed the verdict, report your calibration on THIS run — artifact-specific, not generic:\n' +
  '   - q1: the specific findings, tiers, or DROP decisions in THIS report you are least confident in, ranked ' +
  'by impact-if-wrong. For each: why it is uncertain, and the one concrete check that would resolve it.\n' +
  '   - q2: a premortem — the biggest thing the requester likely does NOT realize about the harness right now. ' +
  'Assume months from now this review missed a decaying loop or unenforced claim; what unexamined assumption does ' +
  'that expose? Answer from your outside vantage. One concrete blind spot, not generic hedging.\n' +
  '6. RETURN the synthesis object: counts (tally of unique findings per tier), crossPersonaSignals ' +
  '(array of titles raised by 2+ personas), confidencePass ({q1, q2} from step 5), and reportMarkdown (the ' +
  'COMPLETE report body from step 4).'

const synthesis = await agent(synthesisPrompt, { label: 'synthesize', phase: 'Synthesize', schema: SYNTHESIS_SCHEMA, effort: 'xhigh' })
log('synthesis complete: ' + JSON.stringify(synthesis.counts) + ' reportMarkdown=' + (synthesis.reportMarkdown || '').length + ' chars')
const TIER_HEADINGS = { closeLoop: 'CLOSE-LOOP', fixSoon: 'FIX-SOON', track: 'TRACK', wontfix: 'WONTFIX' }
// Printed-vs-stated check: the Summary's tier counts must equal the number of ### findings rendered
// under each tier heading. Report-only — a mismatch is bannered and logged, never dropped.
function countHeadings(markdown, tierHeadings) {
  const printed = {}
  let current = null
  for (const line of String(markdown || '').split('\n')) {
    if (line.startsWith('## ')) {
      current = null
      for (const key of Object.keys(tierHeadings)) if (line.startsWith('## ' + tierHeadings[key])) current = key
    } else if (current && line.startsWith('### ')) {
      printed[current] = (printed[current] || 0) + 1
    }
  }
  for (const key of Object.keys(tierHeadings)) printed[key] = printed[key] || 0
  return printed
}
const printedCounts = countHeadings(synthesis.reportMarkdown, TIER_HEADINGS)
const statedCounts = synthesis.counts || {}
if (Object.keys(printedCounts).some((k) => printedCounts[k] !== statedCounts[k])) {
  log('COUNT MISMATCH: stated ' + JSON.stringify(statedCounts) + ' vs printed ' + JSON.stringify(printedCounts))
  synthesis.reportMarkdown = '> COUNT MISMATCH: stated ' + JSON.stringify(statedCounts) + ' vs printed ' + JSON.stringify(printedCounts) + '\n\n' + (synthesis.reportMarkdown || '')
}

return synthesis
