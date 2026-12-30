---
description: Optimize session context usage — the handoff summary before /clear, what to load for a task, and an efficiency audit. Named context-opt so the built-in /context gauge stays reachable.
---

# Context Optimization

Optimize context for the current session. Load the `context-compression` skill for techniques.

## Actions

**`/context-opt summarize`** — Summarize session progress: completed tasks, in-progress work, key decisions, files modified. Use as the handoff block before `/clear` at a topic switch, or before `/compact` in a long single-task session.

**`/context-opt load [task]`** — Identify which domain CLAUDE.md, skills, and reference docs to load for a task. Avoid loading unrelated domains.

**`/context-opt analyze`** — Audit current context efficiency: estimate token usage, flag candidates for removal, recommend compression. If the request names directories disjoint from the files this session has touched (`.claude/.sessions/<id>.files`), recommend emitting the Session Summary and then `/clear` rather than compacting. The built-in `/context` shows the exact gauge; the status line shows it continuously.

## Quick Compression Reference

| Content | Compress To |
|---------|-------------|
| API responses | `GET /endpoint → 200: { key fields }` |
| Tests (pass) | `Tests: 12 passed (module-a: 4, module-b: 4, module-c: 4)` |
| Errors | `Error: POST /api/users 502 — 5x in 2 min` |
| JSON payloads | `User usr_abc: Jane Doe (admin, active)` |

For full techniques, load the `context-compression` skill.

<user_request>
$ARGUMENTS
</user_request>
