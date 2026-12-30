---
name: agent-teams-guide
description: Reference for agent team configurations and coordination. Use when launching /team, understanding teammate communication, or choosing between parallel workflows (new-feature, bug-fix, code-review, refactor, docs-update).
---

# Agent Teams Guide

Agent Teams (experimental) coordinate multiple Claude Code instances for parallel work. Each teammate gets its own context window and can communicate via direct messaging and a shared task list.

## How to Use

```
/team new-feature "Add user registration"
/team bug-fix "API returning 500 for empty body"
/team code-review src/handlers/
/team refactor src/helpers/
```

## Configurations

| Team | Structure | Best For |
|------|-----------|----------|
| `new-feature` | Sequential build -> parallel qa + review -> docs | Complex features |
| `bug-fix` | 3 parallel investigators -> fix -> verify | Debugging |
| `code-review` | 3 parallel reviewers -> cross-challenge | Thorough review |
| `refactor` | Parallel analysis -> implement -> parallel verify | Restructuring |
| `docs-update` | Parallel blind writers -> parallel multi-lens reviewers -> final editor | Batch doc fixes, doc-gap remediation |
| `validation` | Parallel domain validators -> lead synthesizes | Post-deploy E2E verification |

## Key Characteristics

- Lead operates in delegate mode (coordination only, no direct coding)
- Optional team quality gates via `TaskCompleted` and `TeammateIdle` hooks (off by default; see [Team Quality Gates](#team-quality-gates))
- Teammates share findings via messaging -- not just results flowing one direction
- ~2-3x token cost vs subagents -- use for high-value tasks

## Team Quality Gates

Team gate hooks (`task-completed-check.sh` and `teammate-idle-check.sh`) are **off by default**. Enabling them requires **two lines**:

1. In `ff.config.json`:
   ```json
   "teamGates": { "enabled": true, "timeoutSeconds": 480 }
   ```
2. In `.claude/settings.json` under `"env"` (shipped settings do not set it; without it, current models omit the task tools and `TaskCompleted` never fires):
   ```json
   "CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"
   ```

**What the gate does:**
- `task-completed-check.sh` looks for a standalone `phase: red` or `phase: green` line in `task_description` (any case). Unmarked tasks run nothing and complete with a one-line `systemMessage`.
- `phase: red` requires `testing.command` to fail; `phase: green` requires `testing.command` and any configured `linting.command` to exit `0`.
- Commands run in the caller's checkout/worktree (the teammate that did the work completes its own phase task; the lead completes one only when the change is in the lead's checkout), sharing `timeoutSeconds` (`1`–`540`, default `480`), with a 3-refusal cap per task and session before escalating to the lead.
- `teammate-idle-check.sh` runs only `flywheel-doc-check.sh` (its payload carries no task).

**What it does not do & known limits:**
- Does not check changed tests, coverage thresholds, or credentials — `ff-change.sh`, `commit-check.sh`, and the deploy gate judge changed tests and coverage on the real change; the write guard (`pre-write-validate.sh`) and bash guard (`pre-bash-validate.sh`) scan file writes and shell commands for credentials, and `commit-check.sh` scans the staged lines.
- A non-zero exit does not prove a test failed for the right reason.
- Output matching the known missing- or placeholder-script phrases (from yarn 1, yarn 2+, npm, pnpm, and bun, including `yarn run NAME`) stops judgment rather than counting as a failing test for any command that exits non-zero, and never for one that exits `0`; another runner's missing-script message counts as a failing test unless the exit status itself stops judgment (124, or 126 and above). A missing `package.json` in the checkout stops judgment only when the project's own folder has one.
- A child process that creates its own process group is not killed at timeout (though output descriptors are closed so the hook still exits).
- **Cost:** Runs the full configured test command (and lint for `green`) on every marked task.
- **Live team status:** Seen with a real team on Claude Code 2.1.357 (interactive session, one Sonnet teammate): a red task was refused while the tests passed and a green one while they failed, each completed after the repair; with tests over the limit TaskUpdate was refused with the reason, and at the end of its turn the teammate went idle with the task in progress. A task that stays in progress costs a run of the test command at every end of a turn. Teammates need an interactive session: under `claude -p` a named agent is an ordinary subagent without the task tools.

## When to Use Teams vs Subagents

| Criteria | Use Sequential Phases | Use Teams (`/team`) |
|----------|----------------------|---------------------|
| Task structure | Sequential, clear phases | Parallel or adversarial |
| Communication | Results flow one direction | Agents discuss findings |
| Context needs | Shared context is fine | Each agent needs fresh context |
| Token budget | Tight | Flexible (2-3x more) |
| Best for | Routine features | Bug debugging, code review, complex features |

## Enable/Disable

Enabled by default via `.claude/settings.json`:
```json
"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"
```

To disable, remove the line above or override per-session:
```bash
CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=0 claude
```

When disabled, `/team` won't work, `TeammateIdle`/`TaskCompleted` hooks are inert, and all existing subagent workflows continue unchanged.
