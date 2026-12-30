# Merge Discipline

Governs how a wave of parallel agent-driven PRs lands without a mergepocalypse. The constraint is structural: if your repo requires a non-submitter approval before merge AND dismisses stale approvals on push, then throughput is bounded by time-to-first-approval — and every conflict-fix push re-arms that gate from zero.

<architectural_invariants>
- **Cap concurrent PR-wave width to one-reviewer throughput.** Landing many PRs all branched from the same `main` HEAD, in one burst, is what manufactures the mergepocalypse: they co-edit append-only hub files, conflict pairwise, and each conflict-fix push dismisses the prior approval. Keep the in-flight open-PR count to what a single reviewer can clear in a sitting; stagger the rest. Throughput is bounded by approvals, not by how fast you can open PRs.
- **Batch your OWN already-conflicting PRs into one integration PR — but only under two conditions, both required.** When two or more of *your own* open PRs conflict pairwise on hub files, collapsing them onto one integration branch turns N approvals into 1 and resolves the conflict once, with its motivation. (1) **Own PRs only** — never fold another contributor's in-review PR into your integration and close theirs as superseded. (2) **Already-conflicting only** — proven via `git merge-tree`, not guessed from file overlap. Batching *non-conflicting* PRs is a net loss: the bigger integration touches more hub files, so it conflicts with *more* of everyone else's PRs. Run your contract/meta test suite on the integrated tree before landing — a clean textual merge is not proof of semantic compatibility.
- **Serialize edits to append-only hub files.** Files edited by nearly every feature (a decisions log, a command/skill index, registry/allowlist JSON, the README) conflict even when the real changes are unrelated. In preference order: (1) land hub-file edits in **one** small dedicated PR first, then branch feature work off it; (2) move registries to **per-entry files** so additions never touch a shared line; (3) if neither is possible, sequence the hub-touching PRs.
- **Serialize dependency-bump / lockfile PRs.** A lockfile change conflicts with every other lockfile-touching PR. Land dep bumps one at a time, rebasing the next only after the previous merges. (A client-side lockfile merge driver absorbs *local* conflicts, but a server squash-merge doesn't run drivers — so the discipline still applies to what the server sees.)
- **Rebase only PRs that actually conflict — never the merely-behind.** A PR that is behind `main` but still cleanly mergeable squash-merges fine; rebasing it re-pushes the branch, dismisses its approval, and re-arms the gate for zero benefit. This is the self-amplifying loop. Classify conflicting vs behind-but-mergeable before rebasing anything.
- **`--force-with-lease`, never `--force`; never rebase another worktree's branch.** Rebasing rewrites history, so the push must be force-with-lease (it refuses if the remote moved under you). NEVER force-push a branch checked out in another session's worktree.
</architectural_invariants>

## Why server merges don't get client-side driver help

Custom merge drivers (lockfile union, registry rebuild, JSON-array union) are **client-local only** — they run during a local `git merge`/`rebase`. A server-side squash-merge never invokes them. So drivers cut the *manual-rebase tax* (resolving the same hub-file conflict by hand on every rebase) but do nothing for what the reviewer sees as "this branch has conflicts." That asymmetry is why this rule leads with *prevention* (wave width + hub-file serialization) and treats the machinery as the second line.

## Quick reference

| Situation | Do |
|-----------|-----|
| Starting a multi-PR wave | Cap to what one reviewer clears in a sitting; stagger the rest |
| Two+ of YOUR OWN open PRs conflict pairwise | Integrate the conflicting subset into one PR; meta-test the integrated tree |
| Touching a hub file (decisions log, index, registry…) | Land it in one dedicated PR first, or use per-entry files |
| Bumping a dependency | Serialize: one lockfile PR at a time |
| A PR shows "conflicts" | Rebase only if genuinely CONFLICTING |
| A PR is just behind main but mergeable | Leave it — auto-merge lands it; rebasing re-arms approval |
| Rebasing | `git push --force-with-lease`; only your own branch/worktree |
