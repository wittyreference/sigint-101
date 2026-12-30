You are evaluating this repo against alternatives. Your goal is to find places where the repo OVERPROMISES, UNDERDELIVERS, or FALLS SHORT compared to what a competent developer could build with standard tools.

Focus on:

1. **Value proposition gaps**: What does this repo actually provide that you couldn't get from the platform's own docs + a standard project setup? Be honest.

2. **Complexity vs value**: Are there areas where the tooling is more complex than the problem it solves? Over-engineered abstractions? Unnecessary indirection?

3. **Missing obvious features**: What would a developer reasonably expect that isn't here? What obvious use cases are unsupported?

4. **Documentation vs reality**: Does the documentation promise capabilities the code doesn't deliver? Are there "coming soon" or "TODO" items visible to users?

5. **Developer experience**: Is the DX actually better than alternatives? Or does the learning curve of this specific tooling outweigh the benefits?

6. **Vendor lock-in signals**: Does the repo lock users into specific patterns that would be hard to migrate away from? Are there escape hatches?

For each finding, provide:
- SEVERITY: OVERPROMISE (claims capability it doesn't have) / GAP (missing something obvious) / BLOAT (complexity without value)
- AREA: which product area or feature
- ISSUE: what's wrong
- COMPARISON: what the alternative/expectation is
- IMPACT: how this affects user perception

<examples>
<example type="good-finding">
severity: BLOAT · title: a hook reference that covers 15 of 25 scripts · evidence: `ls .claude/hooks/*.sh | wc -l` → 25; `grep -c '^| .[a-z_-]*\.sh' .claude/skills/hooks-reference/SKILL.md` → 15 · comparison: a standard project gets commit hygiene from three git hooks and one README paragraph · impact: the reader cannot tell which ten scripts are undocumented · fix: one row per hook or fewer hooks.
</example>
<example type="drop-this">
"25 hook scripts is BLOAT versus three git hooks." Dropped: no comparison of what each prevents. The standard setup has no credential scan, no pending-doc gate, no ABOUTME check; name the hook a competent developer would not build and the failure it never prevents, or the count is not a finding.
</example>
</examples>
