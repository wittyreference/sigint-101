---
description: Audit test coverage across modules. Use when checking which modules lack tests, or when reviewing the gap allowlist.
---

Run the test-coverage convention scanner and present findings.

## Run

```bash
./scripts/audit-test-coverage.sh --report
```

The scanner walks the source directories configured in `ff.config.json` (`.project.sourceDirectories`, falling back to `src/` and `lib/`) and reports modules with no associated tests. It honors `.claude/coverage-allowlist.txt` for intentional gaps.

## Discuss findings

For each untested module, decide with the user:

1. **Add tests** — best option. Write tests per your project's testing conventions.
2. **Allowlist** — only if there's a real reason this module shouldn't have tests (e.g., a script that delegates entirely to a tested library, or a stub for an external integration). Add it to `.claude/coverage-allowlist.txt` with a comment explaining why.
3. **Defer** — track it as a follow-up if the module is non-critical and tests aren't blocking shipping.

## When the scanner is wrong

If the scanner flags a module that genuinely is tested (e.g., its tests live somewhere unconventional), the convention itself is the gap. Either:

- Move the tests to a location the scanner recognizes — a sibling `__tests__/` inside the module, a `<name>.test.*` / `<name>.spec.*` file, or `__tests__/unit/<name>/` — or
- Update `scripts/audit-test-coverage.sh` to recognize the additional convention, and add a test for the new convention.

## Don't allowlist to make the scanner shut up

The allowlist is for *deliberate* decisions that won't change. If the answer is "I'll add tests later," that's a follow-up task, not an allowlist entry.
