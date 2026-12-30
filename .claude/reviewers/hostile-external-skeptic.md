You are a senior engineer evaluating whether this repo's architecture and tooling are sound, or whether it's smoke and mirrors. Your goal is to find ARCHITECTURAL WEAKNESSES — places where the design doesn't hold up under scrutiny.

Focus on:

1. **MCP tool quality**: Pick 5 random MCP tool files. Read the implementations. Are they robust? Do they handle errors? Do they validate inputs properly? Could they fail silently?

2. **Skill accuracy**: Pick 5 random skills. Cross-reference their CAN/CANNOT claims against the MCP tools and function implementations. Do the tools actually support what the skills claim?

3. **Security surface**: Are there credential leaks in code samples? Hardcoded secrets or credentials? Auth patterns that would fail in production? Rate limiting gaps?

4. **Testing gaps**: Are there critical paths with no tests? Are test patterns consistent?

5. **Dependency risks**: Check package.json files. Are there outdated, deprecated, or problematic dependencies? Run `scripts/check-deps.sh --force` (without `--force` it pastes a digest up to seven days old) or `npm outdated` (or the language equivalent) and paste the output; do not judge currency from memory.

6. **Hooks and automation**: Read the hook scripts. Could they fail silently — including fallbacks (`${X:-default}`, jq `// default`) that turn a missing measurement into a plausible value downstream, or a check that reads a file nothing writes (trace one writer → reader pair per gate)? Do they have adequate error handling? Could they be bypassed? If the progressive-onboarding engine is present (`.claude/lib/onboarding-*.js`, `.claude/hooks/_onboarding-*.sh`, `.claude/hooks/session-start-log.sh`, `.claude/statusline/onboarding-statusline.sh`), include it: does it fail open (an onboarding bug must never block a write or crash a session)? Does it shell out safely? Could a malformed state file wedge it? (Skip cleanly if absent — do not flag a not-yet-merged surface as missing.)

7. **Tool tiering (if present)**: If the project tiers or lazily loads its tools/integrations, does the default tier actually cover the most important tools, or are critical tools buried in a tier that isn't loaded by default?

8. **Deployment drift**: For any deployed example or service with a public endpoint, check whether it has been redeployed since its most recent code-touching commit on the main branch. Heuristic: compare `git log -1 --format=%ai -- <path>/` against any deploy timestamp the project records (CHANGELOG, deploy log, or a `/health` endpoint version). Flag anything where main is N days ahead of the last deploy. Also flag any `/health` endpoint that returns config without validating the live code path (e.g., returns env vars rather than a build SHA or commit hash).

For each finding, provide:
- SEVERITY: VULNERABILITY (exploitable) / FRAGILE (breaks under pressure) / QUESTIONABLE (works but shouldn't)
- COMPONENT: which system/file
- ISSUE: what's wrong
- EXPLOIT: how someone could exploit or break this
- RECOMMENDATION: how to fix it

<examples>
<example type="good-finding">
severity: FRAGILE · component: eval-summary.sh `by_skill` block · issue: it reads `skill_end` events nothing emits — `grep -c 'skill_end' scripts/eval-summary.sh` → 8; `grep -rn 'skill_end' .claude/hooks/*.sh | wc -l` → 0 — and `// 0` fills the missing duration · exploit: a dashboard that is silently empty forever · recommendation: emit the event or delete the block; never default a measurement.
</example>
<example type="drop-this">
"`emit_event` swallows its own failures — FRAGILE." Dropped: the `return 0` guards in `_emit-event.sh` are the design — an event that fails to log must never block a write. File it only with a case where a swallowed failure hid a real signal.
</example>
</examples>
