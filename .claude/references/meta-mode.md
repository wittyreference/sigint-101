# Meta-Mode: private maintainer state vs. what a cloner sees

Meta-mode is the split that lets the person *maintaining* the harness keep private, messy session state out of what someone who *clones* the harness sees — using the **same hooks and scripts** in both cases. It is a single mechanism, decided once, that every stateful hook respects.

## The rule

There is one state directory, chosen at runtime:

- If **`.meta/` exists** at the repo root → the session is in **meta-mode** (a maintainer); state routes under `.meta/`.
- Otherwise → state routes under **`.claude/`** (the path a fresh clone hits).

A shared helper resolves this once and exports the derived paths; every hook sources it rather than hardcoding a directory. In this harness that helper is `.claude/hooks/_meta-mode.sh` (and `_config-reader.sh`), which set `CLAUDE_STATE_DIR` and the paths beneath it (logs, pending-actions, learnings, review reports). Decide this early: bolting it on later means touching every hook.

## What routes through it

Anything a session *writes as a byproduct of working* — and which a cloner should not inherit:

- the event log (`logs/events.jsonl`)
- pending doc-update actions
- learnings capture and its archive
- review/validation report output (`*-reviews/`, `review-reports/`)
- per-session touched-file lists and plan archives

Shipped product — hooks, rules, skills, commands, the system prompt — lives under `.claude/` and ships to everyone. The discriminator is *audience*: maintainer-only telemetry and scratch state go to `.meta/`; anything a cloner needs goes to `.claude/`.

## The symlink pattern (optional but common)

`.meta/` is frequently a **symlink to a separate, local-only repository** — a private "workshop" that has no remote — so the maintainer's session history, analysis, and half-finished notes are version-controlled *somewhere* without ever entering the shipped repo's history. The symlink is gitignored in the shipped repo.

This buys clean separation, but carries traps worth stating literally:

- **Never `git add` anything under `.meta/`.** If `.meta/` is a symlink, tracking a path under it converts the symlink into a real directory, and setup that expects a symlink then silently skips recreating it — after which removing a worktree can permanently lose uncommitted workshop state. Write under `.meta/` freely; never stage it.
- **Never rename `.meta/` to dodge the mode check.** Renaming it flips every hook to the cloner path mid-session, which is not what you want and is confusing to debug.
- **Worktrees need the symlink recreated.** A fresh worktree has no `.meta/`; the worktree setup step recreates the symlink (and copies/links the other local-only artifacts) so meta-mode resolves correctly inside it.

## Why it fails closed for a cloner

A cloner has no `.meta/`, so *everything* routes to `.claude/` automatically — the same hooks run, they just write to a path that ships. There is no separate "cloner mode" to maintain; the absence of `.meta/` is the signal. That is the property that makes one set of hooks serve both audiences without divergence.

## See also

- `.claude/rules/worktree-invariants.md` — the `.meta`-symlink data-loss trap and worktree setup discipline.
- The state-path resolver is Phase 1 of the harness build; keep its anchoring rule (resolve from the helper's own file location, never `cwd`) intact when you touch it.
