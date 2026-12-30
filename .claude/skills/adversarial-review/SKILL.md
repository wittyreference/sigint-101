---
name: adversarial-review
description: Four-phase adversarial review — initial expert assessment, isolated advocate + critic, objective arbiter synthesis. Use for technology adoption decisions, architectural changes, process changes, or any decision that benefits from structured debate.
---

# Adversarial Review

A structured four-phase decision analysis for significant technical or strategic questions. Produces a balanced, evidence-based recommendation by having isolated agents argue opposing positions before an objective arbiter synthesizes.

## When to Use

- Technology adoption decisions (new DB, framework, tool, service)
- Architectural changes with significant trade-offs
- Process or workflow changes affecting team productivity
- Any decision where confirmation bias is a risk
- When the question is "should we do X?" and X has meaningful costs and benefits

## When NOT to Use

- Bug fixes, implementation details, naming conventions
- Decisions where one option is obviously correct
- Time-sensitive issues requiring immediate action
- Questions with insufficient data to meaningfully debate

## Phase 1: Initial Assessment

Launch general-purpose agents (1-3 depending on scope) to gather facts — they inherit the session model, as every phase here does (`.claude/rules/model-policy.md`). Do not use Explore here: in a Fable session with a Claude subscription, an Anthropic Console account or an LLM gateway reached through `ANTHROPIC_BASE_URL` it runs on Opus (which silently downgrades this phase), it starts without CLAUDE.md and the git status, and it has no Edit, Write or NotebookEdit; general-purpose runs every tool available to subagents, which this research-and-measurement phase needs. <!-- verified: code.claude.com/docs/en/sub-agents -->

- **Codebase evidence**: What exists today? What are the current pain points? What has been tried?
- **External research**: What does the literature say? What have peers done? What's the state of the art?
- **Quantitative data**: Sizes, counts, frequencies, costs, timelines — not vibes; each recorded as a fenced ```measurement block (three labeled lines: `claim: …`, `command: …`, `output: …`) so that it can be run again (`scripts/verify-claims.js --measurements` lists them)

Write the initial assessment to the plan file with these sections:

1. **Context**: Why this question now, what prompted it
2. **Current State**: How things work today, with measured data
3. **Research Findings**: What external sources say, with citations
4. **Symptom Analysis**: What's broken, what works, would the proposed change help each symptom?
5. **Cost-Benefit Analysis**: Concrete benefits vs concrete costs, not aspirational vs abstract
6. **Technology Options**: If adopting, what specific stack? If not, what alternatives?
7. **Omission Pass**: run by a separate agent (or at minimum a separate turn) that reads only a compact `title | url | stance` list of the sources. It names the reference class it checks against — a vendor feature table, the official docs page for each dependency named, the author's own current work, a directory listing — or states that none exists; for any enumerated table it restates the inclusion criterion and flags rows that fail it; then it lists what a domain expert would expect from that class that the research did not surface. An empty result is valid.
8. **Preliminary Recommendation**: Author's honest take, clearly labeled as preliminary

**Quality bar**: at least 3 quantitative data points from the actual codebase, each as a command and its pasted output — a number without its command is an estimate and is marked `[UNMEASURED]`; and at least 5 external sources. Each source carries the URL, a verbatim quote (≤25 words) from the page that supports the specific claim it is cited for, and an access status: `opened-and-matched` | `confirmed-via-mirror` (name the mirror) | `gated` (HTTP code) | `not-found`. Gated or not-found sources count toward the five only if so labeled and listed in an *Unverified leads* appendix — never dropped, never blended in. Prefer primary sources: a gated primary beats an open secondary. Record each source as a fenced ```source block with three labeled lines — `url: …`, `quote: …`, `access: …` — so `scripts/verify-claims.js --urls` can re-open it. Assertions without evidence are flagged as assumptions.

**Header and freeze**: the assessment header carries `Status: first draft — verify before acting`, the source tally (N sources · M opened-and-matched · K confirmed via mirror · J gated/unverified · omission pass: <reference class> | not run), and the commit hash of the tree it describes. Freeze the file before Phase 2 launches, and keep the frozen bytes: commit it, or save a copy beside it, so the hash can still be reproduced after later edits. Run `sha256sum <plan file>` on those bytes (for a commit, `git show <commit>:<plan file> | sha256sum`, since a checkout can rewrite line endings) and record the hash, with the command, in each Phase 2 brief and beside the file (a handoff or an index) — never inside the file it hashes, because a header that carries its own hash changes the bytes it describes and no reviewer can reproduce it. Phase 2 reviewers read the frozen bytes, run the same command on them and cite the result; a mismatch with the brief is reported, not worked around. Any revision made after Phase 2 launches goes into the working file under a *Revisions after review started* heading that only the arbiter reads.

## Phase 2: Isolated Reviews (Parallel)

Launch **two agents simultaneously**, each reading ONLY the initial assessment. They must NOT see each other's work. Each review's header records the model that actually served the agent, so a shared-blind-spot claim can be checked later. Running the two on different models is not this skill's lever: a cross-model comparison belongs in a same-question judge panel (deep-thinking policy, decision-tree step 5), not in role-assigned debaters. Each review records in its header the model that served it, read from the system prompt's model line — a self-report; `subagent-log.sh` logs the served model independently and `scripts/check-review-models.sh` compares it against the session's (`.claude/rules/model-policy.md`).

### Agent A: The Advocate (argues FOR the proposed change)

Persona: Senior specialist in the domain under consideration. Deep production experience with the proposed technology. Has seen it work.

Instructions to include in the agent prompt:
- Read the frozen initial assessment (provide the frozen copy's path, or the commit and path, with the recorded hash and its command); run `sha256sum` on what you open, or for a commit the recorded `git show` command, name the result in your first paragraph, report a mismatch with the recorded hash, and do not read past a *Revisions after review started* heading
- Explore the codebase independently to verify AND extend the claims
- Perform independent web research (different queries than Phase 1)
- **Validate and extend**: Where the assessment is right, add depth. Where it missed arguments, fill them in
- **Make the affirmative case** with specific codebase evidence — point to concrete instances where the proposed change would solve problems the current system cannot
- **Address any "wait" or "defer" recommendation critically** — what is the cost of waiting? What compounds? What becomes harder later?
- **Provide technology recommendations** beyond the initial assessment
- **Cite real-world precedent** — who has done this and what were the results?
- **Quantify opportunity cost** of inaction
- **Cost of waiting is live**: every "compounds while we wait" claim cites current state from a command run now, not a remembered snapshot
- **Refined form**: end with a `refinedForm` — the sharpest version of the proposal your evidence supports, which the arbiter may adopt instead of the original text
- Tone: rigorous academic advocacy, not sales. Acknowledge genuine counterarguments.
- Target: 3,000-5,000 words with sources

### Agent B: The Critic (argues AGAINST the proposed change)

Persona: Senior systems engineer with 15+ years of production infrastructure experience. Has seen multiple hype cycles. Specializes in evaluating when NOT to adopt.

Instructions to include in the agent prompt:
- Read the frozen initial assessment (provide the frozen copy's path, or the commit and path, with the recorded hash and its command); run `sha256sum` on what you open, or for a commit the recorded `git show` command, name the result in your first paragraph, report a mismatch with the recorded hash, and do not read past a *Revisions after review started* heading
- **Claim vs setting** (required, the first sentence of the review): *does your case require the expert or author to be wrong, or only the setting to differ?* Name which — cost, sequencing, duplication, or "the claim is false"
- Explore the codebase to find evidence that the current system is more capable than presented
- Perform independent web research focused on failures, anti-patterns, hidden costs
- **Identify unstated assumptions** — where does the assessment assume quality will be high? Where does it conflate "could help" with "will help"?
- **Challenge each "would help" claim** with a simpler alternative — one that already exists on the tree is cited by file:line; one that would need to be built is costed
- **No single-principle veto without a measurement**: when the proposal encodes one principle of a recipe or style guide, do not reject it by invoking another principle of the same source ("costs context tokens") unless you measure the cost — `wc -c` before/after on the drafts on disk, naming the loading surface (subagent vs orchestrator window) — and compare it to the always-loaded baseline; a figure the default also imposes is not a cost
- **Quantify hidden costs** the assessment glosses over (maintenance, monitoring, integration, opportunity cost)
- **Argue the timing is wrong** — what's evolving in the platform/ecosystem that could make this redundant?
- **Propose the "improve what we have" path** with specific, scoped improvements and effort estimates
- **Define actual triggers** for revisiting — measurable conditions, not arbitrary thresholds
- Tone: respectful but rigorous. Not dismissive — point out unstated assumptions, unsupported assertions, and cheaper alternatives.
- Target: 3,000-5,000 words with sources

**Critical**: Neither agent should be told the other exists. Each anchors only on the initial assessment and their own research.

## Phase 3: Arbiter Synthesis

Launch a **single agent** that reads all three documents (initial + advocate + critic). Run it at `effort: 'xhigh'` — `agent({ effort: 'xhigh' })` inside a workflow, the session effort otherwise; not `max`, which the docs flag as prone to overthinking; `ultrathink` is only an in-context nudge.

Persona: PhD-level domain expert with no financial interest in any option. Has both built and maintained the proposed technology at scale, and has also seen it fail. Direct production experience. No patience for hand-waving.

Instructions to include in the agent prompt:
- Read all three documents (provide the working file's path, the recorded hash and both reviews)
- Check that the hash each review cites is the recorded one, and read the *Revisions after review started* section the reviewers were told to skip
- Explore the codebase to verify material factual claims from all reviewers
- Perform independent web research to verify contested claims
- **Evaluate each reviewer**: Strengths, weaknesses, overstated arguments, understated risks
- **Resolve contradictions**: Where advocate and critic directly contradict, determine which position is better supported by evidence. When evidence is ambiguous, say so
- **Two verdicts, kept separate**: answer (a) is the underlying claim well-supported — by evidence and, where the proposal rests on a named source, by that source's *current* position rather than only the cited one (a later talk, post, or repo can revise an earlier lecture; siding with the current position against the older one is agreement, not divergence) — and (b) does it fit this codebase? Report both. A No on (b) is not a refutation of (a); do not dissolve (a) into (b). Format:

  ```markdown
  **Claim (a)**: well-supported — <source>, current position (<artifact, date>): "<quote>". Divergence type: none | claim | transfer | cost | evidence-standard.
  **Fit (b)**: partial — <what transfers and what does not, with file:line>.
  **Ruling**: adopt the advocate's refinedForm minus <X>. Not adopted: <Y> — recorded, not silently dropped.
  ```

- **Three columns for any expert-derived proposal**: *what the source said* (quote + location) / *what the proposal inferred* / *what this codebase does*. When the falsified part is the inference — a mechanism, count, cadence, or mandate the source never stated — record `translation-error` on that entry (and on the Not adopted line, if the inference is dropped) and re-test the direction against the source's current position; never rule "the proposal never needed the source"
- **Read the source's current position for every principle the implementation touches**, not only the one the proposal is filed under
- **Verify factual claims**: Open ALL contested URLs at CRITICAL/HIGH risk — CRITICAL: a contested claim whose falsity would flip the Yes/No/Conditional; HIGH: one that would change the adopted form — and spot-check the rest. Report as Verified / False / Partially Correct / Unverifiable. An existence claim ("file X is absent", "nothing emits Y") is reproduced with the command in the same paragraph; before marking another reviewer's file claim false, read the file whole (`wc -l` first)
- **Permit vs mandate**: never require an eval before an author may *apply* a practice the source runs on judgment; require measurement before *mandating* it. A revisit trigger measures the proposal's own criterion with instrumentation that already fires, and carries a clock and an owner
- **Every concession reaches the ruling**: diff the adopted form against your own reasoning before finalizing; a deferral to a proposal whose scope no longer covers the item is a silent drop — record it as "not adopted"; when you cite "enforcement over advice" to trim prose, the adopted form contains that enforcement (a hook, a schema field, an injected artifact) in the same change. By-products beyond the proposal's deliverable go to a drift list marked "verified defect" or "arbiter-authored", not into the adopted form
- **Make the final recommendation**:
  - Should the project adopt now? (Yes / No / Conditional)
  - If yes: what specific technology?
  - If no: what should be done instead, in priority order?
  - What is the empirical trigger for revisiting?
  - Does the "smell test" pass? (Is this solving a real problem or gold-plating?)
- **Dissent**: Where a reviewer's verdict on a finding that you keep contradicts another's, quote the dissenting one word for word; a different severity label is no dissent, silence is no agreement, and agreement within one model family is no certainty.
- **Confidence and blind spot**: end with two answers: (1) the claims of this document you are least sure of, ranked by the harm if wrong, each with the reason and the one check that would settle it; (2) assume that the decision has failed months from now, and name the one thing that the person who asked most likely doesn't see today. It is a report and blocks nothing
- **The coffee conversation**: What would you tell the maintainer informally? What patterns from your career map to this situation?
- Tone: direct, experienced, calls out weak arguments from any reviewer.
- Target: 4,000-6,000 words with sources

## Phase 4: Consolidation

After the arbiter completes:

1. Run `node scripts/verify-claims.js <plan file> --mode report --measurements --urls --emit`. It runs none of the recorded commands: run each `[TO-RUN]` one yourself, one Bash call each, and only if it does nothing but read, and correct the numbers that differ. Carry the corrections and its UNMEASURED, BROKEN, and QUOTE-NOT-FOUND lines into Part I
2. Update the plan file with consolidated summaries of all four perspectives
3. Link to full unabridged reviews (kept as separate agent-generated files)
4. Present the arbiter's final recommendation with the key contradiction resolutions

## Output Structure

The final plan file should contain:
- Part I: Initial Assessment (full)
- Part II: Advocate Review (summarized key arguments + link to full)
- Part III: Critic Review (summarized key arguments + link to full)
- Part IV: Arbiter's Final Assessment (full)
- Appendix: Links to unabridged agent reviews, and the frozen assessment (its path or commit) with its recorded hash

## Calibration Notes

- The initial assessment author should aim for genuine uncertainty, not pre-commitment to either side
- The advocate should be the strongest possible version of the "yes" case — steelman, not strawman
- The critic should be the strongest possible version of the "no" case — identify real risks, not FUD
- The arbiter looks for a point where it disagrees with both reviewers. If after checking it finds none, it says so and lists what it checked; a grounded no-disagreement is valid, while an unchecked one is rubber-stamping the reviewers. If the only disagreement available is that both argued a superseded draft, it says so as a process finding and keeps looking for a substantive one
- All four phases should produce new evidence (web searches, codebase exploration) not just restate each other

<examples>
<example type="good-verdict">
**Claim (a)**: well-supported — the source's current repo (its prompt files, opened this session) ships one output-format sample, not four examples: "<quoted line>". Divergence type: none.
**Fit (b)**: partial — reviewer prompts load only into their subagent, so the critic's context cost does not apply there; `wc -c` before/after on the drafts: +N KB per file.
**Ruling**: adopt two examples per reviewer file. Not adopted: the every-prompt mandate — the source never stated it (translation-error).
</example>
<example type="drop-this">
"Reject: this adds prose to an always-loaded file and context is precious." Dropped because no measurement was run — no `wc -c` before/after, no loading surface named — and the objection invokes one principle of the same source the proposal encodes. A cost is a delta: state it or withdraw the objection.
</example>
</examples>
