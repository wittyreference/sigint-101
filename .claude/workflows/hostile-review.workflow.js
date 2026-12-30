// ABOUTME: Workflow script for /hostile-review — Template A (fan-out finders -> 1 synthesis).
// ABOUTME: Replaces prose-instructed 7/9-persona fan-out with a deterministic, resumable workflow.
//
// REUSABLE TEMPLATE A: "fan-out + synthesize" (shared with harness-review.workflow.js). The
// script is persona-list-agnostic: the command shim resolves which personas to run and passes
// the resolved list in args.personas. This script never knows which set it's running.
//
// MODEL POLICY: see .claude/rules/model-policy.md. This script omits model/agentType on every agent()
// so each inherits the session model; the command shim pins `best`. A helper that sets either option
// carries `// model-policy: helper` on that line (TC-DRIFT-05); subagent-log.sh records the served model.

export const meta = {
  name: 'hostile-review',
  description: 'Adversarial hostile review — N personas attack the surface in parallel, 1 synthesis triages',
  phases: [
    { title: 'Review', detail: 'each hostile persona reviews the shipped/tooling surface independently' },
    { title: 'Completeness', detail: 'one critic names hostile angles no persona exercised' },
    { title: 'Synthesize', detail: 'dedup, triage to 4 tiers, compose report body, return compact summary' },
  ],
}

// args arrives as the JSON value the shim passed (workflow reference); an earlier harness build stringified it, so the string branch stays as a guard.
// Defensive parse before ANY property access, or every a.foo is silently undefined.
const a = typeof args === 'string' ? JSON.parse(args) : args

// Per-finder output contract. severity is a FREE STRING because personas keep their native vocab
// verbatim (EMBARRASSING / VULNERABILITY / COMPLIANCE-RISK / OVERPROMISE / BLOCKER / ...). The
// 4-tier triage (STOP-SHIP/FIX-SOON/TRACK/WONTFIX) is the SYNTHESIS's job, as the prose Phase 2 did.
const FINDINGS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['persona', 'findings'],
  properties: {
    persona: { type: 'string', description: 'the persona name, e.g. "The Debunker"' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['severity', 'title', 'evidence', 'impact', 'fix'],
        properties: {
          severity: { type: 'string', description: "the persona's native severity label for this finding" },
          title: { type: 'string', description: 'one-sentence statement of the finding' },
          evidence: { type: 'string', description: 'file paths + line numbers / counts / dates' },
          impact: { type: 'string', description: 'what happens when someone acts on / hits this' },
          fix: { type: 'string', description: 'the smallest change that addresses it' },
          knownSource: { type: ['string', 'null'], description: '"Known — [source]" if already documented, else null' },
        },
      },
    },
  },
}

// Completeness-critic output contract. One agent (not a persona in the parallel set — it needs
// every persona's findings) names hostile angles NONE of the personas exercised. Coverage is what
// the fan-out gives us; completeness verification is what it lacks.
const COMPLETENESS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['uncoveredAngles'],
  properties: {
    uncoveredAngles: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['angle', 'surfaceOrFile', 'whyItMatters'],
        properties: {
          angle: { type: 'string', description: 'the concrete hostile angle / attack class no persona exercised' },
          surfaceOrFile: { type: 'string', description: 'the actual surface, file, or user-journey it concerns' },
          whyItMatters: { type: 'string', description: 'what a hostile user could do there that the run did not check' },
          suggestedPersonaOrProbe: { type: ['string', 'null'], description: 'a persona or probe that would exercise it, or null' },
        },
      },
    },
  },
}

// Synthesis return. The synthesis agent RETURNS the report body as a schema field; the command
// SHIM writes the file deterministically after the workflow returns. The agent does NOT write the
// file itself — agent-side writes are subject to the session's write constraints (plan mode, the
// pre-write worktree hook, permission mode), which silently block the write (observed live on the
// harness-review pilot). Returning the markdown makes report production immune to all of those.
const SYNTHESIS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['counts', 'crossPersonaSignals', 'coverageGaps', 'confidencePass', 'reportMarkdown'],
  properties: {
    counts: {
      type: 'object',
      additionalProperties: false,
      required: ['stopShip', 'fixSoon', 'track', 'wontfix'],
      properties: {
        stopShip: { type: 'integer' },
        fixSoon: { type: 'integer' },
        track: { type: 'integer' },
        wontfix: { type: 'integer' },
      },
    },
    crossPersonaSignals: { type: 'array', items: { type: 'string' }, description: 'findings raised by 2+ personas' },
    coverageGaps: { type: 'array', items: { type: 'string' }, description: 'uncovered hostile angles that survived the noise filter (from the completeness critic)' },
    // Confidence & Blind-Spot Pass (.claude/rules/confidence-interrogation-policy.md) — report-only,
    // never a gate. Q1 grades the verdict you just formed (known-unknowns); Q2 reports what the
    // requester likely can't see (frame-error premortem), from the model's outside vantage.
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
        q2: { type: 'string', description: "premortem: the biggest thing the requester likely doesn't realize about this review/surface — a concrete unexamined assumption or out-of-frame risk, not generic hedging" },
      },
    },
    reportMarkdown: { type: 'string', description: 'the COMPLETE markdown report body; the shim writes it to reportPath' },
  },
}

if (!a || !Array.isArray(a.personas) || a.personas.length === 0) {
  throw new Error('hostile-review workflow: args.personas must be a non-empty array of {id, prompt}')
}
log('hostile-review run ' + a.runId + ' (' + (a.mode || 'unknown') + ' mode): ' + a.personas.length + ' personas')

phase('Review')
const findings = await parallel(a.personas.map((p) => () =>
  agent(p.prompt, { label: 'review:' + p.id, phase: 'Review', schema: FINDINGS_SCHEMA })
))
const valid = findings.filter(Boolean)
log('review complete: ' + valid.length + '/' + a.personas.length + ' personas returned findings')
// Per-persona findings raised — the baseline the P14 example-widening decision reads.
valid.forEach((r) => log('findings raised — ' + r.persona + ': ' + r.findings.length))

// Completeness critic — coverage is what the fan-out gives us; this finds what it MISSED. One agent
// (it needs every persona's output, so it can't run in the parallel set), run at the inherited effort
// and NOT ultrathink-prefixed: it is a breadth/coverage task, and the deep-thinking policy reserves
// raised effort for the binary verdict (the NEXT phase). It inherits the session model (no
// model/agentType) like every review agent.
phase('Completeness')
const personaNames = a.personas.map((p) => p.id).join(', ')
const completenessPrompt =
  'You are a completeness critic for an adversarial hostile review. ' + valid.length + ' hostile personas ' +
  '(' + personaNames + ') just attacked this surface in parallel. Here is everything they found:\n\n' +
  JSON.stringify(valid, null, 2) +
  '\n\nYour single job: name the hostile angles NONE of these personas exercised. Not "they should have ' +
  'found more bugs" — name actual UNPROBED attack surfaces, claim categories, or user-journeys on the ACTUAL ' +
  'surface under review. Apply the same discipline as the finders: ' +
  'a speculative "someone could maybe" is NOT a gap — name a concrete angle tied to a real surface/file, and say ' +
  'what a hostile user could do there that this run did not check. If the personas genuinely covered the surface, ' +
  'return an empty uncoveredAngles array — that is a valid, valuable result (the coverage was complete), not a ' +
  'failure to find something.'
const completeness = await agent(completenessPrompt, { label: 'completeness', phase: 'Completeness', schema: COMPLETENESS_SCHEMA })
const uncoveredAngles = (completeness && completeness.uncoveredAngles) || []
log('completeness critic: ' + uncoveredAngles.length + ' uncovered angle(s) identified')

// The dissent rule of .claude/rules/deep-thinking-policy.md, in full: a subagent doesn't load that file.
const DISSENT = "Where a reviewer's verdict on a finding that you keep contradicts another's, quote the dissenting one word for word; a different severity label is no dissent, silence is no agreement, and agreement within one model family is no certainty."

phase('Synthesize')
const synthesisPrompt =
  'You are the synthesis arbiter for an adversarial hostile review. You received structured findings ' +
  'from ' + valid.length + ' independent hostile personas:\n\n' +
  JSON.stringify(valid, null, 2) +
  '\n\nA completeness critic also identified hostile angles NO persona exercised:\n\n' +
  JSON.stringify(uncoveredAngles, null, 2) +
  '\n\nDo ALL of the following in this single turn:\n' +
  '1. DEDUPLICATE: merge findings describing the same issue from different angles; keep the most specific ' +
  '(with file:line). When merging duplicates, keep the version that carries a ```measurement block. A finding raised by 2+ personas is a cross-persona signal — collect those titles. ' + DISSENT + '\n' +
  '2. NOISE FILTER (apply BEFORE triage — DROP, do not downgrade). ' +
  'A persona under adversarial framing can ' +
  'over-produce. Each finding must pass all four gates or be dropped entirely (not demoted to TRACK):\n' +
  '   a. Materiality: would fixing it change observable behavior, prevent a real failure, or remove a real ' +
  'embarrassment? If not, drop it.\n' +
  '   b. Specificity: is there a concrete defect with a file path and line/section? Vague concerns ("could be ' +
  'improved", "might confuse someone", "consider hardening") are not findings — drop them.\n' +
  '   c. Known-tradeoff: already documented as a conscious decision (knownSource set, or in DESIGN_DECISIONS.md ' +
  'or the project gotcha docs)? Do not re-litigate it.\n' +
  '   d. Convergence: if multiple personas probed an area and none found anything material, that IS the finding — ' +
  'record the area as sound for the Verified Sound section. Do not mine harder to manufacture something.\n' +
  '3. TRIAGE each surviving finding into exactly one tier. Before assigning labels, `ultrathink` through each ' +
  "finding's evidence quality, materiality, and cross-persona corroboration — verdict assignment is the " +
  'binary-judgment step where the keyword belongs per `.claude/rules/deep-thinking-policy.md`:\n' +
  '   - STOP-SHIP: would publicly embarrass us / is exploitable — must fix before release.\n' +
  '   - FIX-SOON: noticeable to careful reviewers — fix within the week.\n' +
  '   - TRACK: a concrete, named defect or risk with file:line evidence that is real but not urgent. TRACK is NOT ' +
  'a parking lot for style preferences or speculative concerns — if it cannot be stated as a falsifiable defect, ' +
  'it failed the noise filter and should already be gone.\n' +
  '   - WONTFIX: valid observation but intentional design (note why). Items marked "Known — [source]" usually land here or in TRACK.\n' +
  '   A report with zero STOP-SHIP and zero FIX-SOON is a legitimate, good outcome — it means the surface is sound. ' +
  'Do not pad the tiers to make the run look productive.\n' +
  '4. COVERAGE GAPS: run the completeness critic\'s uncoveredAngles through the SAME noise filter (gates a–d). ' +
  'Keep only gaps that name a concrete, material, unprobed angle on the actual surface; drop speculative ones. ' +
  'These are not findings (nothing is broken yet) — they are honest coverage limits, so the reader knows what ' +
  'this run did NOT check.\n' +
  '5. COMPOSE the complete markdown report as a string (do NOT use the Write tool — the calling ' +
  'command writes the file; you only return its content). Render each finding as its own `### <title>` heading (reserve ### for finding titles; use bold labels inside a finding); the tier section headings are exactly `## STOP-SHIP Findings` / `## FIX-SOON Findings` / `## TRACK Findings` / `## WONTFIX (Acknowledged)`; render the measurement blocks of each finding verbatim (fenced ```measurement with three labeled lines: claim: / command: / output:) so the shim can re-execute them; prefix the heading of any finding whose title or evidence states an aggregate (a count, size, percentage, or date) without a measurement block with [UNMEASURED]. Sections: # Hostile Review — ' + a.ts + '; ' +
  '## Summary (persona list + surface + tier counts + cross-persona count); ## STOP-SHIP Findings ' +
  '(full detail + persona attribution + fix); ## FIX-SOON Findings; ## TRACK Findings; ' +
  '## WONTFIX (Acknowledged); ## Cross-Persona Signals; ## Verified Sound (areas attacked and found solid, by ' +
  'persona — makes a clean review legible: an empty STOP-SHIP section paired with a populated Verified Sound ' +
  'section is the signature of a mature surface, not a review that did not look hard enough); ## Coverage Gaps ' +
  '(the surviving uncovered angles from step 4 — what this run did not probe and a suggested follow-up; omit the ' +
  'section only if there are none); ## Confidence & Blind-Spot Pass (the q1/q2 from step 6, rendered for the ' +
  'reader — least-confident calls and the one blind spot).\n' +
  '6. CONFIDENCE & BLIND-SPOT PASS (report-only, never a gate — .claude/rules/confidence-interrogation-policy.md). ' +
  'Having formed the verdict, report your calibration on THIS run — be artifact-specific, not generic ' +
  '("I might miss edge cases" is a failed pass):\n' +
  '   - q1: the specific findings, tiers, or DROP decisions in THIS report you are least confident in, ranked ' +
  'by impact-if-wrong (would flipping it change the ship verdict?). For each: why it is uncertain, and the one ' +
  'concrete check that would resolve it.\n' +
  '   - q2: a premortem — the biggest thing the requester likely does NOT realize about this surface right now. ' +
  'Assume months from now this review missed something embarrassing; what unexamined assumption or out-of-frame ' +
  'attack surface does that expose? Answer from your outside vantage (you read the whole surface; they hold ' +
  'business context you lack). One concrete blind spot, not generic hedging.\n' +
  '7. RETURN the synthesis object: counts (tally of unique findings per tier), crossPersonaSignals ' +
  '(array of titles raised by 2+ personas), coverageGaps (array of the surviving uncovered-angle titles from ' +
  'step 4 — empty if coverage was complete), confidencePass ({q1, q2} from step 6), and reportMarkdown (the ' +
  'COMPLETE report body from step 5).'

// Synthesis is the binary-verdict step: effort 'xhigh' per .claude/rules/deep-thinking-policy.md.
// The in-prompt `ultrathink` mention is at most an in-context nudge; the effort option is the lever.
const synthesis = await agent(synthesisPrompt, { label: 'synthesize', phase: 'Synthesize', schema: SYNTHESIS_SCHEMA, effort: 'xhigh' })
log('synthesis complete: ' + JSON.stringify(synthesis.counts) + ' coverageGaps=' + ((synthesis.coverageGaps || []).length) +
  ' reportMarkdown=' + (synthesis.reportMarkdown || '').length + ' chars')
const TIER_HEADINGS = { stopShip: 'STOP-SHIP', fixSoon: 'FIX-SOON', track: 'TRACK', wontfix: 'WONTFIX' }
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
