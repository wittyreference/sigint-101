---
description: Compare two runs of /editorial-review for the same artifact. Useful for tracking how the editorial verdict changed across iterations (e.g., what changed between v2 and v3 of a doc).
argument-hint: <slug> [--from <run-date>] [--to <run-date>]
---

# /editorial-review-diff

Compare two runs of the editorial-review pipeline for the same artifact. Backed by `git diff --no-index` over the date-stamped run directories — fast, no model invocation.

## Usage

```
/editorial-review-diff <slug>                          # diff the latest run vs the previous
/editorial-review-diff <slug> --from 2026-05-22 --to 2026-05-25
```

The `<slug>` matches a directory under `.claude/editorial-review/`. With no `--from`/`--to`, it diffs the two most recent runs (ignoring the `latest` symlink and honoring the `-2`/`-3` same-day suffixes).

## Output

Delegates to `scripts/editorial-review-diff.sh`, which resolves `<slug>` → `.claude/editorial-review/<slug>/`, picks the two run directories, and runs `git diff --no-index --color` over them. The full run directory is diffed, so the arbiter synthesis, the edit list, and the consolidated `v_N` artifact all show up in one pass.

## When this is useful

- After re-running `/editorial-review` on a revised artifact, see exactly what your revision changed in the pipeline's verdict.
- Tracking a decision trajectory across many iterations.
- Audit-trail review when a load-bearing claim changed between versions.

## Reference

- Skill: `/editorial-review` (`.claude/skills/editorial-review/SKILL.md`)
- Script: `scripts/editorial-review-diff.sh`
