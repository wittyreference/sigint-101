---
name: autonomous-guide
description: Guide for unattended autonomous operation. Use when running headless, in CI/CD pipelines, or configuring Claude Code for non-interactive execution with quality gates.
---

# Autonomous Mode Guide

Both Claude Code and Feature Factory support autonomous mode for unattended operation. Autonomous mode pre-approves permission prompts while **keeping all quality gates enforced**.

## Quality Gates (Always Enforced)

Even in autonomous mode, these gates are never bypassed:

| Gate | Enforcement |
|------|-------------|
| TDD | Tests must fail first (Red), then pass (Green) |
| Linting | Must pass before commit |
| Coverage | 80% threshold |
| Credential safety | No hardcoded secrets (API keys, tokens, passwords) |
| Git safety | No `--no-verify`, no force push to main |

In this repository, `githooks/pre-commit`, `githooks/pre-merge-commit` and
`githooks/pre-push` check **git commit identity only**. In Claude Code sessions,
`githooks/prepare-commit-msg` runs the committing worktree's
`.claude/hooks/commit-check.sh` when present, even for a commit after a shell command.

Run `make test` for the tests, `make lint` for linting and `make selftest` for the full check.

## Claude Code Path

This toolkit ships no launcher script. Start the session in a permission mode that pre-approves what you want unattended, and let the hooks keep the gates:

```bash
# Edits and simple file commands without prompts; other commands still ask
claude --permission-mode acceptEdits

# Unattended: permission prompts skipped (the same as --permission-mode bypassPermissions); explicit ask rules,
# critical-path rm, and user-interaction tools still prompt
claude --dangerously-skip-permissions
```

`--permission-mode` accepts `default` (alias `manual`), `acceptEdits`, `plan`, `auto`, `dontAsk`, and `bypassPermissions`; `--allowedTools` pre-approves named tools or command patterns (`"Bash(npm test)" "Bash(git commit *)"`) without skipping the rest. <!-- verified: code.claude.com/docs/en/cli-reference 2026-09-08 -->

**Still enforced in every mode:** deny rules in settings block in every mode, including `bypassPermissions` <!-- verified: code.claude.com/docs/en/permission-modes 2026-09-08 -->, and `PreToolUse` hooks fire before any permission-mode check, in every mode; a hook that denies blocks the tool even under `--dangerously-skip-permissions` <!-- verified: code.claude.com/docs/en/hooks-guide 2026-09-08 -->. So `pre-bash-validate.sh` still refuses `--no-verify` and a force push to `main` or `master`, and `pre-write-validate.sh` still refuses hardcoded credentials. A permission mode skips prompts, not hooks.

## Unattended Profile

A permission mode decides what prompts; it does not decide what the session may reach. Two facts shape a profile:
deny rules block in every mode, including `bypassPermissions`, while an allow rule only removes a prompt in the modes
that prompt <!-- verified: code.claude.com/docs/en/permission-modes 2026-09-09 -->, and `permissions.allow` lists
merge across settings files <!-- verified: code.claude.com/docs/en/settings 2026-09-09 -->. Whether `.claude/settings.json`
allows bare `WebFetch` depends on the project: check it first, then decide. A project allow list adds to existing
allow rules rather than narrowing them. Restrict with
deny rules and the sandbox allowlist:

```json
{
  "permissions": {
    "deny": ["Bash(curl *)", "Bash(wget *)"]
  },
  "sandbox": {
    "network": {
      "allowedDomains": ["code.claude.com", "platform.claude.com", "github.com"]
    }
  }
}
```

Denying `curl` and `wget` removes the two obvious shell fetchers and nothing more: with Bash allowed, `python3`,
`node`, `git`, and package managers still reach the network, and WebFetch rules alone do not prevent network access
<!-- verified: code.claude.com/docs/en/permissions 2026-09-09 -->. The restriction that holds for commands is the
sandbox's `network.allowedDomains` <!-- verified: code.claude.com/docs/en/sandboxing 2026-09-09 -->. A
`WebFetch(domain:example.com)` rule matches that host and `WebFetch(domain:*.example.com)` any subdomain but not the
apex <!-- verified: code.claude.com/docs/en/permissions 2026-09-09 -->; as a deny rule it blocks a host in every mode,
as an allow rule it only stops prompts in Manual and `acceptEdits`.

Whatever runs is on the ledger: `curl`, `wget`, `pip install`, `npm install`/`ci`, `npx`, `git clone`,
`gh release download`, and `brew install` commands emit a `fetch` event, WebFetch and WebSearch emit `web_tool_use`,
and `scripts/query-events.sh fetches` lists them (other fetchers — `gem`, `cargo`, `go`, `apt`, `yarn`, a `python3`
script — leave no event; extend the pattern in `post-bash.sh` if you use them). `/wrap-up` step 8 asks you to confirm
unpinned installs and unfamiliar hosts.

There is no further rung. Autonomy in this harness is a permission mode plus these settings; no prose in this
repository grants or withholds it.

## Feature Factory Path

Run workflows without approval prompts:

```bash
# Interactive
npx feature-factory new-feature "task" --dangerously-autonomous

# CI/CD
FEATURE_FACTORY_AUTONOMOUS=true \
FEATURE_FACTORY_AUTONOMOUS_ACKNOWLEDGED=true \
npx feature-factory new-feature "task"
```

Removes budget/turn limits, auto-approves phase transitions. Session summary displayed at completion.

## Headless Path (CI/CD / Unattended)

Run Claude Code non-interactively with `claude -p`: no terminal UI, no human input. This toolkit ships no wrapper script; the invocations below are the whole mechanism. <!-- verified: code.claude.com/docs/en/cli-reference 2026-09-08 -->

```bash
git check-ignore -q .claude/autonomous-sessions/ || printf '\n.claude/autonomous-sessions/\n' >> .gitignore
mkdir -p .claude/autonomous-sessions
git check-ignore -q .claude/autonomous-sessions/ || { echo "Refusing to log: .claude/autonomous-sessions/ is not gitignored" >&2; exit 1; }
TS=$(date -u +%Y%m%d-%H%M%S)

# One-off task, bounded, machine-readable, logged for triage
claude -p "Run npm test and fix failures" --max-turns 30 --output-format stream-json --verbose \
  --dangerously-skip-permissions | tee ".claude/autonomous-sessions/headless-$TS.log"

# A task kept in a file
claude -p "$(cat .meta/plans/validation-plan.md)" --max-turns 80 --output-format stream-json --verbose \
  --dangerously-skip-permissions | tee ".claude/autonomous-sessions/headless-$TS.log"

# CI gate: low turn limit for a quick check (exits with an error when the limit is reached); pre-approve the one
# command it needs, since -p starts in the default mode and a Bash step it cannot ask about is denied
claude -p "Run npm test -- --bail and report the failures" --max-turns 20 --output-format json --allowedTools "Bash(npm test *)"
```

Task prompts worth keeping in a file, one line each, so a pipeline can pick them by name:

| Task | Prompt |
|------|--------|
| `validate` | Run the configured test command with --bail; report failures, change nothing |
| `test-fix` | Run tests, fix failures, commit the fixes |
| `lint-fix` | Run the linter, fix errors, commit the fixes |
| `typecheck` | Run tsc --noEmit, fix type errors, commit the fixes |

**Key differences from interactive autonomous mode:**
- `claude -p` prints and exits — no terminal UI, no countdown, no acknowledgment prompt; the acknowledgment is the `--dangerously-skip-permissions` flag in your pipeline
- `--max-turns` bounds the run (print mode only; no limit by default; the run exits with an error when the limit is reached)
- `--output-format stream-json` gives a machine-readable event stream and, under `-p`, requires `--verbose` (the CLI refuses the pair otherwise — reproduced on the installed CLI, not a statement of the reference page); `json` gives one result object
- Add `.claude/autonomous-sessions/` to `.gitignore` first, then redirect the stream to `.claude/autonomous-sessions/headless-<timestamp>.log` so `factory-triage` can read the last tool call

> **Note**: Agent teams should NOT be used in autonomous overnight runs. Teammates cannot resume sessions, so if a teammate's session is interrupted, its work is lost. Keep team tasks small enough to complete in one session.
