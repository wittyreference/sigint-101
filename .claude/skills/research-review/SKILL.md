---
name: research-review
description: Rerunnable research with adversarial review across model families. A research stage, a disprover and a bolsterer, an advisory assessor and three reviewers from three other families each check the research claim by claim against sources they open themselves; a Claude session rules on every finding and a mechanical consolidation writes v2. Use when a research answer will be acted on and its claims and sources need checking by seats that did not write it. For a build-or-adopt decision use adversarial-review; for one written artifact before it ships, editorial-review.
---

# Research Review

A research answer, checked stage by stage by seats that did not write it, ending in a ruling by a Claude session and a consolidated second version. Every stage is a fresh session with its own persona; the routine's contract is that "nothing found" is a valid outcome when the checks behind it are listed, and that no stage invents findings to fill a list.

This skill is the procedure for whoever runs the routine: a Claude session that rules, by hand or through an orchestrator that feeds stages to the vendors' lanes. Feature Factory ships the procedure, the five personas, the rules every research and judging brief carries, the stage schema and its validator; it ships no orchestrator. The decision behind it, and the parts of D3 it changes, are `DESIGN_DECISIONS.md` D5.

**If you are a seat in one of the stages, this skill is not your procedure: your brief is.**

## Files

| What | Where |
|---|---|
| Research persona | `.claude/reviewers/research-researcher.md` |
| Disprover persona | `.claude/reviewers/research-disprover.md` |
| Bolsterer persona | `.claude/reviewers/research-bolsterer.md` |
| Assessor persona | `.claude/reviewers/research-assessor.md` |
| Reviewer persona, one file for the three vendors | `.claude/reviewers/research-reviewer.md` |
| The rules every research and judging brief carries | `.claude/references/research-review-rules.md` |
| Stage schema | `.claude/schemas/research-stage.schema.json` |
| Validator, hard and soft levels | `scripts/research-review-validate.py` |
| Source checker | `scripts/verify-claims.js` |

## When to use

- A research answer someone will act on: a runbook, a buying decision, a reading list, a summary of the state of a field.
- When the research came from one model family, so its own checks share its blind spots.
- When existing research needs checking without being redone (see *Imported research*).

## When not to use

- A build-or-adopt decision: `adversarial-review`.
- One written artifact before it ships: `editorial-review`.
- A question one primary source answers.

## Stages

| # | Stage | Seat | Persona | Effort tier | Reads | Writes |
|---|---|---|---|---|---|---|
| 1 | Research | Grok | researcher | high | the brief | `<run>/01-research.md` |
| 1b | Claims and source pre-check | no model | none | none | 1 | `<run>/01b-claims.json`, `<run>/01b-source-check.json` |
| 2a | Disprover | Grok, a fresh session | disprover | high | 1, 1b | `<run>/02-disprover.md` and its JSON |
| 2b | Bolsterer | Grok, a fresh session, beside 2a | bolsterer | high | 1, 1b | `<run>/02-bolsterer.md` and its JSON |
| 3 | Assessor | Grok, a fresh session | assessor | xhigh | 1, 1b, 2a, 2b | `<run>/03-assessor.md` and its JSON (rulings and edit list) |
| 4a, 4b, 4c | Review | Codex, agy and Claude, together | reviewer | xhigh | 1, 1b, 3, the shard; 2a and 2b for reference | `<run>/04-review-<seat>.md` and its JSON |
| 5 | Collate | no model | none | none | everything above | `<run>/05-scorecard.md` |
| 6 | Ruling | the Claude session that rules | none | xhigh | the bundle | `<run>/06-ruling.md` |
| 7 | Consolidation | Claude | none | medium | the frozen research, the accepted edit list | `<run>/07-v2.md` |

- **In parallel:** 2a with 2b; 4a, 4b and 4c together. The reviewers never see each other's work.
- **The assessor is advisory.** It is the stage some requesters call the arbiter; here it advises, and the Claude session at stage 6 rules (D3's ruling seat). Stages 1 to 3 are one model family agreeing with itself (D3, item 7), which is why three other families review after them.
- **One session per stage.** Every stage starts fresh, with no memory carried from another stage and no subagents.
- **Time limits:** research 180 minutes; 2a, 2b and 3 at 90; the reviews at 120; consolidation at 45. There is no turn cap: time is the cap, and these limits are the run's budget line (`.claude/rules/model-policy.md`).
- **Effort tiers.** The breadth stages (research and the two critics) run at high, the judgment stages (the assessor and the reviewers) at xhigh, the mechanical consolidation at medium. The three reviewers all run at xhigh because the parallel phase waits on its slowest seat, so raising the other two costs no time. The model ids live in the orchestrator's profiles, never in this skill. A tier moves only on data from five runs: each seat's precision (accepted findings over findings raised); findings only one seat raised that the ruling accepted; a seat that gave a 10 next to an accepted finding that changed a conclusion; compactions; QUOTE-NOT-FOUND per seat; and the time the ruling took.

## Briefs

The orchestrator assembles the brief of every stage from the research to the reviews (stages 1 to 4) from a pinned copy of this toolkit and the run's topic:

1. the stage's persona file;
2. the rules reference, which carries the validator's soft rules and tells the seat that the brief is its whole procedure;
3. for a judging stage, the bytes of the stage schema;
4. the topic as the ruling side wrote it: the question, its constraints and the purpose the answer serves, which the researcher covers part by part and the assessor and the reviewers judge fit against;
5. for the assessor, the field it is the expert in;
6. the seat's name, which the stage's JSON gives back as `seat`;
7. the stage's input and output paths.

Stage 7 has no persona and judges nothing, so its brief carries neither the rules reference nor the schema, whose model line, JSON and score are not its work: it carries the rules reference's injection clause on its own (its inputs, the frozen research and the accepted edit list, are seat-written text), the instruction to apply the accepted edits to the frozen research, copying each replacement text verbatim, and its input and output paths. The frozen research and the accepted edit list arrive in its `inputs/`.

Everything in a brief is written by the toolkit or by the ruling side, so the topic, the field and the seat's name pass the privacy scan's fail-closed tier. What a seat wrote (the research, the critics' and the assessor's reports) and the reviewer's shard travel as files in the stage's own `inputs/` folder, never inside the brief. Each report names its own seat's self-reported model on a line of the form `Model: <name>; effort: <level>`, which the rules reference asks for first, so the orchestrator removes the line of that form wherever it falls in the report's first five lines, never the first line blindly, and the JSON's `seat`, `model_self_reported` and `effort_self_reported` values, from the copy it stages for a later stage: no seat is handed the model behind what it reads (D3, item 5), and the originals stay in the bundle for the scorecard. The hashes of the persona, the rules reference, the schema and the tools go into the run's manifest.

**The pin.** The orchestrator fetches the toolkit, refuses a commit that is not on `origin/main`, and materializes it once without line-ending conversion (`git -c core.autocrlf=false worktree add --detach <path> <pin>`). The validator, the source checker and the safety pattern files run from that copy, with their hashes in the manifest. The personas, the rules reference and the schema are kept LF in `.gitattributes` so their hashes are the same on every host.

**Installed skills go stale.** A vendor seat whose user has the ported `ff-*` skills installed may load them; the rules reference forbids it, and after a change to this skill or to `adversarial-review` the port is installed again for those users (from the toolkit checkout, run `scripts/ff-agents-install.sh`, then its `--doctor`).

## The research (stage 1)

The researcher persona defines the form: each claim opens with `[C<n>]`, names its sources as `[S<n>]` and closes with its confidence; each source is a fenced `source` block (`id`, `url`, `quote`, `access`, `date`) that the source checker re-opens. The research stage writes no JSON.

### Imported research

Research that already exists enters as stage 1 without being redone. The orchestrator freezes a copy, gives each paragraph, table row and bullet a `[U<n>]` anchor, gives each unique normalized URL an `[S<n>]` id in order of first appearance, and records each unit's sources in the claims file. The import is deterministic: a second run of it gives the same ids. The cost: the scorecard counts units, not claims, and the pre-check can open the URLs but cannot match quotes. If the imported research is missing a part the brief asks for, stage 1 runs under the researcher persona, told to extend the file rather than start over.

## Claims and the pre-check (stage 1b)

The claims file is one JSON object with a `claims` list (or `units`, for imported research) and a `sources` list, each of objects with an `id`; each claim or unit lists its source ids. The validator reads it to check every target.

The pre-check runs the source checker once per URL, from the pinned copy, in a detached child process that writes its results and a done marker, so that no fetch runs inside an orchestrator's poll. The routine needs three things of the checker: a guarded fetch (it refuses loopback, private, link-local and shared address space and single-label names, follows redirects itself and pins the address it checked), a `PDF-UNCHECKED` result in place of a false quote miss, and a URL-only mode for imported research.

## Source shards (stage 4)

Each reviewer checks:

- every source behind a claim the assessor marked as changing a conclusion;
- every source the pre-check could not confirm;
- every source behind a bolsterer addition the assessor accepted;
- a third of the rest, by S-number mod 3: Codex 0, agy 1, Claude 2.

PDFs go to agy first, then Claude. Each reviewer's list arrives as `inputs/shard.json`. Reviewers use github.com pages, not the GitHub API, whose anonymous limit the seats would share. A claim whose only source one vendor can open is marked "single-vendor verified" on the scorecard. A search snippet never counts as opened.

## Outputs and the check

Each judging stage writes its report and one JSON file. The orchestrator runs the validator from the pin:

```bash
python3 scripts/research-review-validate.py <run>/<stage>.json --stage <stage> --claims <run>/01b-claims.json
```

(`py -3` where `python3` is a stub.) Exit 0 passes, with any soft flags printed; exit 1 is a hard failure; exit 2 is a usage error, the orchestrator's own problem. `--json` prints one object for a program to read, and `--rules` prints the hard and soft rules; the rules reference carries the soft ones verbatim.

- **Hard** (not one JSON document, not the schema, a key that names a cost, a spend in usd or a token count): one short repair run that rewrites only the JSON from the stage's own report.
- **Soft** (a score the findings do not carry, a verdict word that does not fit, a target not in the claims file, and the rest the rules reference lists): flagged on the scorecard, never retried.

The orchestrator also hashes what it put in each stage's `inputs/` and compares the hashes after the stage; a stage that changed its inputs is flagged `wrote-inputs`. The toolkit's safety patterns flag matches in every output. Outputs are parsed as data only, and vendor text is escaped wherever it is shown.

## Retries

| What happens | What the orchestrator does |
|---|---|
| A stall, a timeout, or any reported status other than done | One retry, round 2, in the same stage folder: "your partial output is at X; continue" |
| JSON that fails the hard level | One short repair run that rewrites only the JSON, from the stage's own report |
| A soft problem | Flagged on the scorecard; no retry |
| A second failure | The stage is recorded failed. A missing critic: the assessor runs and says which input is missing. A missing reviewer: that seat is `unavailable`, and nothing stands in under its name. Research failing twice ends the run |
| A sign-in failure | `unavailable: sign-in`; no retry |
| Any other launch error | The run stops at that stage and the ruling side is told |

## Collate (stage 5)

The scorecard gives each seat its model and effort as reported and as served, its score, verdict, finding counts by severity, soft flags, `injection_seen` count, `wrote-inputs`, and its QUOTE-NOT-FOUND count. That last count comes from the seat-evidence check: every seat's `evidence` entries and its `source_checks` marked `opened` are written out as source blocks and run through the same guarded check, so a 10 whose listed checks do not hold up shows there.

Dispositions are pre-filled: `duplicate` for findings with the same target and kind across seats, and a proposed `accepted` for each assessor ruling no reviewer contested. Dissent is printed verbatim. The scorecard carries no usage or spend figure.

## Ruling (stage 6)

The Claude session that rules gives every finding one of D3's dispositions: accepted, rebutted with evidence, duplicate, out of scope, unverifiable. It confirms the pre-filled ones in one line and writes the rest itself: the contested claims and the findings that change a conclusion. The assessor's rulings are advice; agreement between seats is weak evidence, and a dissenting seat is quoted, not outvoted. The ruling ends with two answers: (1) the claims of this document you are least sure of, ranked by the harm if wrong, each with the reason and the one check that would settle it; (2) assume that the decision has failed months from now, and name the one thing that the person who asked most likely doesn't see today. It is a report and blocks nothing. The time the ruling took is recorded with the run.

## Consolidation (stage 7)

Mechanical, as `editorial-review`'s Phase 4: a Claude stage at medium effort applies the accepted edit list to the frozen research, copying replacement text verbatim. A deterministic check then compares the units before and after; a changed unit that is not in the accepted edit list is flagged. v2 is made before the person who asked sees the result, so they decide in one sitting.

## The verdict

The person who asked gets one decision, its options numbered with the recommendation first:

1. Accept v2 (recommended)
2. Accept the research as it was
3. Rerun a seat
4. Hold

The answer goes into the ruling file. Findings never become work items on their own.

## Privacy

Every brief and every staged input passes the ruling side's privacy scan, at the exact bytes it sends, before a seat sees it. Text the ruling side wrote (the topic, the brief, the persona, the schema) fails closed on any hit: a host name, an employer, a personal identifier, a reference to a repository kept from vendors, an address, a local path or a credential. Text a seat wrote and the next stage reads holds that stage on a credential, and is flagged on the scorecard for a host name or a personal identifier, matched on word boundaries; it is not scanned for repository names, addresses or paths, which research about networks and tools is full of. The scan's lists live with the ruling side, never in this toolkit.

## Records

A run's bundle holds the topic, the manifest, each stage's report and JSON, the claims and pre-check files, the scorecard, the ruling and v2. The bundle is kept byte-for-byte (no line-ending conversion), because the manifest's hashes cover it. A local seat's own log, which carries usage, stays out of the bundle's history. No usage or spend figure appears anywhere in a run's records.

## Calibration notes

- "10/10, no notes" is a deliberate rule for every critic, the assessor and every reviewer, and so are "nothing refuted" and "nothing undersold" (D5). A stage that invents a finding to fill a list fails the routine as surely as one that misses a real one.
- The assessor is not required to disagree with either critic. Where both are right, it says so.
- Notes are at most three per stage and never become work.
- One family's stages agree with each other by construction; the three reviewers exist because of that.
