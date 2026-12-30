// ABOUTME: Workflow script for /uber-review — Template B (pipeline initial->critical->arbiter -> synthesis).
// ABOUTME: Replaces prose-instructed 30-agent 3-barrier fan-out with a deterministic, resumable pipeline.
//
// TEMPLATE B: "pipeline + synthesize" — the multi-stage generalization of Template A. Each reviewer
// flows through initial -> critical -> arbiter INDEPENDENTLY (pipeline(), not 3 barriered parallel()
// passes), so a fast reviewer's arbiter completes while a slow reviewer is still on its initial pass.
// This collapses the 3-hard-barrier model (wait ALL initial -> wait ALL critical -> wait ALL arbiter)
// down to 1 (the final synthesis), which is the single legitimate barrier — it needs every arbiter.
//
// PHASE SUBSETTING: the requested phases (args.phases) compose the stage list. With one stage the
// reviewers run via parallel(); with two or three they run via pipeline(). The synthesis sources
// from whichever stage is last in the requested set (arbiter, else critical, else initial).
//
// RESUME: args.precomputed carries reviewers whose stages already completed in a prior run; those
// reviewers are excluded from the live pipeline and merged back before synthesis (continue-from-death).
//
// MODEL POLICY: see .claude/rules/model-policy.md. This script omits model/agentType on every agent()
// so each inherits the session model; the command shim pins `best`. A helper that sets either option
// carries `// model-policy: helper` on that line (TC-DRIFT-05); subagent-log.sh records the served model.

export const meta = {
  name: 'uber-review',
  description: 'Parallel multi-persona code review — each reviewer pipelined initial->critical->arbiter, then synthesized',
  phases: [
    { title: 'Initial', detail: 'each reviewer independently reviews the codebase against its persona' },
    { title: 'Critical', detail: 'a peer challenges each initial review for assumptions and blind spots' },
    { title: 'Arbiter', detail: 'a senior expert produces the definitive per-domain assessment' },
    { title: 'Synthesize', detail: 'cross-cutting synthesis sourced from the last completed stage' },
  ],
}

// args arrives as the JSON value the shim passed (workflow reference); an earlier harness build stringified it, so the string branch stays as a guard.
const a = typeof args === 'string' ? JSON.parse(args) : args

// Per-reviewer prompts are assembled by the SHIM (persona file body + domain description + focus +
// prior-knowledge block) and passed in as { id, domain, initialPrompt }. The critical and arbiter
// stage prompts are built here from the prior stage's structured return + the shim-supplied domain.

const REVIEW_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['reviewer', 'review'],
  properties: {
    reviewer: { type: 'string' },
    review: { type: 'string', description: 'the complete review text (markdown)' },
  },
}

// The critical stage emits a structured per-finding verdict alongside its prose, so the arbiter
// consumes structure rather than re-deriving it from text.
const CRITICAL_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['reviewer', 'review', 'adjustedFindings'],
  properties: {
    reviewer: { type: 'string' },
    review: { type: 'string', description: 'the full critical peer-review text (markdown)' },
    adjustedFindings: {
      type: 'array',
      description: "the critical's verdict on each of the initial review's findings",
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['finding', 'verdict', 'confidence'],
        properties: {
          finding: { type: 'string', description: "the initial review's finding, restated in one sentence" },
          verdict: { type: 'string', enum: ['Confirmed', 'Strengthened', 'Weakened', 'Challenged'] },
          confidence: { type: 'string', enum: ['High', 'Medium', 'Low'] },
        },
      },
    },
  },
}

// The arbiter returns structured findings + a calibrated domain score (the synthesis consumes these).
const ARBITER_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['reviewer', 'domainScore', 'findings', 'review'],
  properties: {
    reviewer: { type: 'string' },
    domainScore: { type: 'number', description: 'calibrated 1.0-5.0 domain score' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['severity', 'title', 'confidence', 'source'],
        properties: {
          severity: { type: 'string', enum: ['Critical', 'High', 'Medium', 'Low', 'Positive'] },
          title: { type: 'string', description: 'one-sentence finding' },
          confidence: { type: 'string', enum: ['High', 'Medium', 'Low'] },
          source: { type: 'string', enum: ['Initial', 'Critical', 'Both', 'Arbiter-originated'] },
        },
      },
    },
    review: { type: 'string', description: 'the definitive arbiter assessment text (markdown)' },
  },
}

const SYNTHESIS_SCHEMA = {
  type: 'object',
  additionalProperties: false,
  required: ['scorecard', 'consensusFindings', 'confidencePass', 'reportMarkdown', 'reviewerArtifacts'],
  properties: {
    scorecard: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['domain', 'score'],
        properties: { domain: { type: 'string' }, score: { type: 'number' } },
      },
    },
    // Array of OBJECTS (not titles) so the shim's --create-issues step consumes structure directly
    // instead of re-parsing the report markdown.
    consensusFindings: {
      type: 'array',
      description: 'findings confirmed across the review (multi-reviewer or Critical severity)',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['title', 'tier', 'severity', 'fingerprint'],
        properties: {
          title: { type: 'string', description: 'one-sentence finding' },
          tier: { type: 'string', enum: ['Tier1', 'Tier2', 'Tier3'], description: 'priority tier for issue creation' },
          severity: { type: 'string', enum: ['Critical', 'High', 'Medium', 'Low', 'Positive'] },
          fingerprint: { type: 'string', description: 'lowercase-hyphenated slug of the title for dedup' },
        },
      },
    },
    // Confidence & Blind-Spot Pass (.claude/rules/confidence-interrogation-policy.md) — report-only,
    // never a gate. Q1 grades the cross-cutting verdict you just formed; Q2 reports what the requester
    // likely can't see (frame-error premortem), from the model's outside vantage.
    confidencePass: {
      type: 'object',
      additionalProperties: false,
      required: ['q1', 'q2'],
      properties: {
        q1: {
          type: 'array',
          description: 'least-confident calls in THIS synthesis, ranked by impact-if-wrong (most impactful first)',
          items: {
            type: 'object',
            additionalProperties: false,
            required: ['claim', 'whyUncertain', 'evidenceThatWouldResolve'],
            properties: {
              claim: { type: 'string', description: 'a specific consensus finding, score, or priority call in this report you are least sure of' },
              whyUncertain: { type: 'string', description: 'why it might be wrong' },
              evidenceThatWouldResolve: { type: 'string', description: 'the one concrete check that would move your confidence' },
            },
          },
        },
        q2: { type: 'string', description: "premortem: the biggest thing the requester likely doesn't realize about this codebase/review right now — a concrete unexamined assumption or out-of-frame risk, not generic hedging" },
      },
    },
    reportMarkdown: { type: 'string', description: 'the COMPLETE cross-cutting synthesis report; the shim writes it to reportPath' },
    // Per-reviewer stage outputs the shim persists to {output-dir}/{run-id}/{id}-{stage}.md — this
    // enables a later --resume and is the acknowledged-large field (the compact orchestrator-facing
    // fields are scorecard + consensusFindings).
    reviewerArtifacts: {
      type: 'array',
      items: {
        type: 'object',
        additionalProperties: false,
        required: ['id', 'stage', 'review'],
        properties: {
          id: { type: 'string' },
          stage: { type: 'string', enum: ['initial', 'critical', 'arbiter'] },
          review: { type: 'string' },
        },
      },
    },
  },
}

if (!a || !Array.isArray(a.reviewers) || a.reviewers.length === 0) {
  throw new Error('uber-review workflow: args.reviewers must be a non-empty array of {id, domain, initialPrompt}')
}

// --- Phase subsetting -------------------------------------------------------
// Compose the stage-function list from the requested phases. Initial always runs; critical and
// arbiter are appended only when requested. The synthesis sources from the last stage in the set.
const PHASE_ORDER = ['initial', 'critical', 'arbiter']
const requestedPhases = Array.isArray(a.phases) && a.phases.length
  ? PHASE_ORDER.filter((p) => a.phases.includes(p))
  : PHASE_ORDER.slice()
const lastStage = requestedPhases[requestedPhases.length - 1]

// STAGE 1 — initial: the shim-assembled persona prompt.
const initialFn = (r) => agent(r.initialPrompt, { label: 'initial:' + r.id, phase: 'Initial', schema: REVIEW_SCHEMA })

// The dissent rule of .claude/rules/deep-thinking-policy.md, in full: a subagent doesn't load that file.
const DISSENT = "Where a reviewer's verdict on a finding that you keep contradicts another's, quote the dissenting one word for word; a different severity label is no dissent, silence is no agreement, and agreement within one model family is no certainty."

// STAGE 2 — critical: peer-review the initial (does NOT re-review the codebase from scratch) and emit
// a structured per-finding verdict.
const criticalFn = (initial, r) => agent(
  'You are a critical reviewer — a senior expert in ' + r.domain + ' conducting a PEER REVIEW of a codebase review. ' +
  'Do NOT re-review the codebase from scratch; evaluate the QUALITY of the initial review. Spot-check claims, but your ' +
  'primary input is the review document. Assess unstated assumptions, unsupported assertions, blind spots, and ' +
  'methodological concerns. For each major finding in the initial review, record an adjustedFinding with a verdict ' +
  '(Confirmed / Strengthened / Weakened / Challenged) and your confidence. ' + DISSENT + '\n\n' +
  'THE INITIAL REVIEW:\n' + initial.review + '\n\nReturn reviewer="' + r.id + '", your full critical review text, and adjustedFindings.',
  { label: 'critical:' + r.id, phase: 'Critical', schema: CRITICAL_SCHEMA }
)

// STAGE 3 — arbiter: definitive synthesis of initial + critical for this domain. Consumes the
// critical's structured adjustedFindings, not just its prose.
const arbiterFn = (critical, r) => agent(
  'You are an arbiter — a very senior, widely respected expert in ' + r.domain + '. Produce the DEFINITIVE assessment ' +
  'for this domain, synthesizing the initial review and the critical peer review. You are not a tiebreaker; you are an ' +
  'independent assessor with codebase access. Confirm consensus, resolve disagreements with reference to evidence, ' +
  'elevate underweighted findings. Before assigning each severity/confidence verdict and the domainScore, `ultrathink` ' +
  "through the finding's evidence quality, materiality, and cross-reviewer corroboration — verdict and score " +
  'assignment is the binary-judgment step where the keyword belongs per `.claude/rules/deep-thinking-policy.md`. ' +
  'Then produce the definitive findings list (each: severity, confidence, source) and a ' +
  'calibrated 1-5 domainScore. ' + DISSENT + '\n\nTHE CRITICAL REVIEW:\n' + critical.review +
  "\n\nTHE CRITICAL'S STRUCTURED VERDICTS (adjustedFindings):\n" + JSON.stringify(critical.adjustedFindings, null, 2) +
  '\n\nReturn reviewer="' + r.id + '".',
  { label: 'arbiter:' + r.id, phase: 'Arbiter', schema: ARBITER_SCHEMA }
)

const STAGE_FN = { initial: initialFn, critical: criticalFn, arbiter: arbiterFn }
const stageFns = requestedPhases.map((p) => STAGE_FN[p])

// --- Resume (continue-from-death) -------------------------------------------
// Reviewers already completed in a prior run arrive in args.precomputed; exclude them from the live
// run and merge them back before synthesis.
const precomputed = Array.isArray(a.precomputed) ? a.precomputed : []
const precomputedIds = new Set(precomputed.map((p) => p.id))
const todo = a.reviewers.filter((r) => !precomputedIds.has(r.id))
log('uber-review run ' + a.runId + ': ' + a.reviewers.length + ' reviewers, phases=' + requestedPhases.join('+') +
  ', ' + precomputed.length + ' precomputed, ' + todo.length + ' to run; report -> ' + a.reportPath)

// One stage -> parallel(); two or three -> pipeline() (each reviewer flows the stages independently).
const ran = todo.length === 0
  ? []
  : (stageFns.length === 1
    ? (await parallel(todo.map((r) => () => stageFns[0](r)))).filter(Boolean)
    : (await pipeline(todo, ...stageFns)).filter(Boolean))

// Merge precomputed results (their stored last-stage output) with the freshly-run ones.
const completed = ran.concat(precomputed.map((p) => p.result).filter(Boolean))
log('stage run complete: ' + completed.length + '/' + a.reviewers.length + ' reviewers at stage "' + lastStage + '"')
// Per-reviewer findings raised (arbiter stage only carries a findings array) — the P14 widening baseline.
completed.forEach((r) => log('findings raised — ' + r.reviewer + ': ' + (Array.isArray(r.findings) ? r.findings.length : 'n/a at stage ' + lastStage)))

// --- Synthesis (the single barrier) — sources from the last completed stage --
phase('Synthesize')
const synthesisPrompt =
  // Synthesis is the cross-cutting binary-verdict step (consensus findings + scorecard across all
  // domains), so it runs at effort 'xhigh' — set on the agent() call below, per
  // .claude/rules/deep-thinking-policy.md. The ultrathink prefix is at most an in-context nudge; it does
  // not change the effort sent to the API. The per-domain arbiter stage above carries the same nudge
  // at the inherited effort; this is the distinct cross-domain synthesis (coverage personas stay unprefixed).
  'ultrathink\n\n' +
  'You are producing the cross-cutting synthesis for a multi-stage review of a codebase. The review ran phases: ' +
  requestedPhases.join(' -> ') + ', so you are sourcing from the "' + lastStage + '" stage (the last completed stage; ' +
  'if arbiter did not run, source from the critical adjustedFindings, else from the initial reviews). ' +
  'You received ' + completed.length + ' "' + lastStage + '"-stage results:\n\n' +
  JSON.stringify(completed, null, 2) +
  '\n\nApply the NOISE FILTER before including any finding — drop, do not downgrade: ' +
  '(a) Materiality — would fixing it change observable behavior or ' +
  'prevent a real failure? (b) Specificity — concrete defect with file:line, not a vague concern? (c) Known-tradeoff — ' +
  'already documented in DESIGN_DECISIONS.md or the project gotcha docs as a conscious decision? do not re-litigate. ' +
  '(d) Convergence — if reviewers probed an area and found nothing material, that area is sound; do not mine harder. Then:\n' +
  '1. CONSENSUS FINDINGS: issues confirmed by 2+ reviewers or marked Critical by any arbiter — these carry the most weight. ' + DISSENT + '\n' +
  '2. SCORECARD: one row per reviewer domain with its (arbiter) domainScore where available, plus an overall average.\n' +
  '3. COMPOSE the complete markdown report (do NOT use the Write tool — the calling command writes the file). Render each finding as its own `### <title>` heading (reserve ### for finding titles; use bold labels inside a finding); render the measurement blocks of each finding verbatim (fenced ```measurement with three labeled lines: claim: / command: / output:) so the shim can re-execute them; prefix the heading of any finding whose title or evidence states an aggregate (a count, size, percentage, or date) without a measurement block with [UNMEASURED]. Sections: ' +
  '# Uber-Review Synthesis — ' + a.ts + '; ## Executive Summary; ## Consensus Findings (table); ## Priority Action Items ' +
  '(ordered: multi-reviewer first, then any-Critical, then by severity); ## Scorecard (table); ## Reviewer Highlights; ' +
  '## Confidence & Blind-Spot Pass (the q1/q2 from step 4, rendered for the reader).\n' +
  '4. CONFIDENCE & BLIND-SPOT PASS (report-only, never a gate — .claude/rules/confidence-interrogation-policy.md). ' +
  'Having formed the cross-cutting verdict, report your calibration on THIS synthesis — artifact-specific, not generic ' +
  '("I might miss edge cases" is a failed pass):\n' +
  '   - q1: the specific consensus findings, domain scores, or priority calls in THIS report you are least confident ' +
  'in, ranked by impact-if-wrong. For each: why it is uncertain, and the one concrete check that would resolve it.\n' +
  '   - q2: a premortem — the biggest thing the requester likely does NOT realize about this codebase right now. ' +
  'Assume months from now a shipped issue traces to something this review waved through; what unexamined assumption ' +
  'or out-of-frame risk does that expose? Answer from your outside vantage (you read every domain; they hold product ' +
  'context you lack). One concrete blind spot, not generic hedging.\n' +
  '5. RETURN the synthesis object:\n' +
  '   - scorecard: array of {domain, score}\n' +
  '   - consensusFindings: array of OBJECTS {title, tier (Tier1/Tier2/Tier3), severity, fingerprint (lowercase-hyphenated slug of the title)}\n' +
  '   - confidencePass: {q1, q2} from step 4\n' +
  '   - reportMarkdown: the COMPLETE report body from step 3\n' +
  '   - reviewerArtifacts: one entry per reviewer {id, stage ("' + lastStage + '"), review (that reviewer\'s last-stage review text)}'

const synthesis = await agent(synthesisPrompt, { label: 'synthesize', phase: 'Synthesize', schema: SYNTHESIS_SCHEMA, effort: 'xhigh' })
log('synthesis complete: ' + synthesis.scorecard.length + ' domains, ' + synthesis.consensusFindings.length +
  ' consensus findings, reportMarkdown=' + (synthesis.reportMarkdown || '').length + ' chars')

return synthesis
