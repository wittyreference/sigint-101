# Meta-Development Guide — working *on* the harness

This is a quick-start for developing **the harness itself** — its hooks, rules, skills, commands, and tests — not for building your project *with* it (for that, start at the README). If you are extending the harness, read this once; it front-loads the handful of things that are easy to get wrong.

## The one mechanism to understand first

[Meta-mode](meta-mode.md): if `.meta/` exists you're a maintainer and scratch state routes there; otherwise it routes under `.claude/`. Everything else assumes you know that split.

## The session loop

1. **Recall** before you start — `/recall <topic>` surfaces prior decisions, gotchas, and learnings so you don't re-derive (or re-break) something already settled.
2. **Work** in an isolated worktree, not the main checkout. Working in a worktree is our custom; this toolkit ships no guard blocking the main checkout (a project may have one). Make the change and let the hooks check the other invariants.
3. **Wrap up** — `/wrap-up` flushes learnings, surfaces pending doc actions, updates the decisions log, and archives the plan. Do this at the end of every session; it is what feeds the durable substrate the *next* session recalls from.

## Commit discipline

Commit at the granularity of a **coherent unit of functionality**, not one commit per file and not one giant commit per session. A commit should represent a working state you'd be comfortable bisecting to.

- **Batch related changes.** A hook plus its registration plus its test are *one* change — commit them together, not in three separate commits.
- **Don't split a single logical change across commits** just because it touched several files.
- Write the message in imperative mood; say *why*, not just *what*.

## Slash-command decision tree

- **Building a feature** → `/architect` → `/spec` → `/test-gen` → `/dev` → `/review` → `/docs` → `/ship`. The test-before-code gate makes `/test-gen` load-bearing, not optional. (Bug fixes, doc edits, and one-liners skip the pipeline — don't force ceremony on a typo.)
- **Reviewing** → `/review` for a routine change; escalate to `/uber-review` (broad code review), `/hostile-review` (what embarrasses us in front of users), or `/harness-review` (the harness attacking itself) for higher stakes.
- **Ending a session** → `/wrap-up`, then `/ship` when the work is ready to land.
- **Getting oriented** → `/recall <topic>`.

## The things you'll get wrong (from experience)

1. **Editing on the main checkout.** This toolkit ships no guard blocking writes or commits there (a project may have one). Working in a worktree is our custom so concurrent sessions do not step on each other — start a worktree first.
2. **Skipping the test-before-code gate.** Jumping straight to implementation on a net-new function hits a block, by design. Write the failing test first.
3. **Resolving paths from `cwd`.** A hook or script that trusts `$PWD` breaks the instant it runs from a worktree or subdirectory. Anchor a sourced hook to its own file location; anchor a standalone script to the git root.
4. **Tracking files under `.meta/`.** It's a symlink to a local-only repo; staging a path under it can convert it to a real directory and lose uncommitted state. Write there freely; never `git add` it.
5. **Committing with doc debt pending.** The commit gate blocks while there are undrained doc-update suggestions — address them (or take the logged bypass deliberately), don't fight the gate.
6. **Claiming a capability a test doesn't defend.** If a doc says "the harness does X," bind X to an assertion that goes red when it breaks — or write it as roadmap, not present tense.

## See also

- [meta-mode.md](meta-mode.md) — the `.meta`↔`.claude` state split.
- `.claude/rules/worktree-invariants.md` — worktree isolation + the `.meta`-symlink trap.
- `.claude/rules/session-discipline.md` — commit cadence and session hygiene.
- The `doc-flywheel` skill — the capture → promote → clear learnings loop.
