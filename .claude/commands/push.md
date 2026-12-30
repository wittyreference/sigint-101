---
description: Push changes via pull request. Use when user wants to push, upload, or sync changes to GitHub.
allowed-tools: Bash(git:*), Bash(gh:*), Bash(jq:*), Bash(eval:*), Bash(npm:*), Bash(make:*), Bash(pytest:*), Read, Grep, AskUserQuestion
---

# Push via Pull Request

Push changes to remote through a PR workflow. Never pushes directly to main — always creates a PR, waits for CI, and merges.

## Pre-Push Checks

Run these checks before pushing. Stop and report if any fail.

### 1. Uncommitted Changes

```bash
git status
```

If there are uncommitted changes, warn the user and suggest `/commit` first.

### 2. Test Suite

Read the test command from `ff.config.json` (`.testing.command`):

```bash
TEST_CMD=$(jq -erj '
  .testing.command
  | if . == null then "make test"
    elif type != "string" then error("invalid testing.command")
    elif test("\\S") then .
    else "make test" end
' ff.config.json) && eval "$TEST_CMD"
```

Use `make test` when the command is unset or blank. Stop if the config is missing,
unreadable or invalid. All tests must pass before pushing.

### 3. gh CLI

Verify `gh` is installed and authenticated:

```bash
gh auth status
```

If not authenticated, tell the user to run `! gh auth login`.

## Determine Push Strategy

Check the current branch and unpushed commits:

```bash
BRANCH=$(git branch --show-current)
git fetch origin main
UNPUSHED=$(git log --oneline origin/main..HEAD)
```

### If on main with unpushed commits

1. **Show the commits** and ask the user: push all as one PR (default), or specify a subset?
2. **Create PR branch** from `origin/main`:
   ```bash
   git checkout -b <branch-name> origin/main
   git cherry-pick <commit1> <commit2> ...
   ```
   Branch naming: derive from commit messages using conventional format (`feat/thing`, `fix/thing`, `docs/thing`). For mixed types, use the dominant one.
3. **Push the branch**: `git push -u origin <branch-name>`
4. Stay on the pushed branch through **Create PR** and **Merge** so HEAD names the pushed commit.

### If on a feature/worktree branch

1. **Push the branch**: `git push -u origin <branch-name>`
2. **Check for existing PR**:
   ```bash
   gh pr view --json number,state 2>/dev/null
   ```
   If a PR already exists and is open, skip to **Wait for CI**.
3. Continue to **Create PR** below.

### If no unpushed commits

Report "Nothing to push" and stop.

## Create PR

Generate a PR title and body from the commits:

```bash
gh pr create \
  --title "<title>" \
  --body "<body>" \
  --base main
```

**Title**: For 1-commit PRs, use the commit message. For multi-commit, write a summary in conventional commit style.

**Body**: Include:
- `## What` — brief description of changes
- `## Why` — motivation (derive from commit messages)
- Commit list if multi-commit

## Wait for CI

```bash
gh pr checks <pr-number>
```

Report results. If checks are still running, tell the user and ask if they want to check again. Do NOT poll in a loop.

- All pass → proceed to **Merge**
- Any fail → report failures, stop

## Merge

Use `--squash` only. A merge commit made on GitHub stamps the account's primary
email and bypasses the local identity hook. Squashing keeps the committed author.

Ask the user for confirmation, then:

```bash
gh pr merge <pr-number> --squash --delete-branch --match-head-commit "$(git rev-parse HEAD)"
```

After merge, sync local main:

```bash
git stash          # if needed (check git status first)
git pull --rebase origin main
git stash pop      # if stashed
```

## Output

```
## Push Complete

PR: #<number> (<url>)
Branch: <branch-name>
CI: <all passed / N checks passed>
Status: <merged / awaiting CI / awaiting merge>

Commits:
- <sha> <message>

Total: <count> commits
```

## Push Target

<user_request>
$ARGUMENTS
</user_request>

In a worktree? After the squash merge, follow the worktree cleanup instructions in CLAUDE.md.
