---
description: Stage and commit with validation. Use when user wants to commit, save progress, or checkpoint work.
allowed-tools: Bash(git:*), Bash, Read, Grep, Edit
---

# Commit Helper

Stage and commit changes with pre-commit validation and conventional commit messages.

## Pre-Commit Checks

Run these checks before staging. Stop and report if any fail.

### 1. Type Checking (if applicable)

Read `ff.config.json` for the project language and run the appropriate type check:

```bash
# Read language from config
LANG=$(jq -r '.project.language // "javascript"' ff.config.json 2>/dev/null)
# Read explicit typeCheck command if configured
TYPE_CMD=$(jq -r '.typeCheck.command // empty' ff.config.json 2>/dev/null)

# Use explicit command if set, otherwise dispatch by language
if [ -n "$TYPE_CMD" ]; then
    eval "$TYPE_CMD"
elif [ "$LANG" = "typescript" ] || [ "$LANG" = "javascript" ]; then
    [ -f tsconfig.json ] && npx tsc --noEmit
elif [ "$LANG" = "go" ]; then
    go vet ./...
elif [ "$LANG" = "python" ]; then
    command -v mypy &>/dev/null && mypy . || true
elif [ "$LANG" = "rust" ]; then
    cargo check
fi
```

### 2. Test Suite

Read the test command from `ff.config.json` (`.testing.command`):

```bash
TEST_CMD=$(jq -erj '.testing.command | select(type == "string") | select(test("\\S"))' ff.config.json) && eval "$TEST_CMD"
```

If the block fails without having run a test, the config is missing or unreadable, or it names no `testing.command`: say which, and ask before you commit without a test run. That is not a pass.

### 3. ABOUTME Comments

For any **new** files (untracked), verify they start with a 2-line ABOUTME comment:

```
// ABOUTME: [What this file does]
// ABOUTME: [Key behaviors or context]
```

Flag any missing ones — do not commit without them.

## Staging

Prefer staging specific files over `git add -A`:

```bash
git add <file1> <file2> ...
```

Review the diff of what will be committed:

```bash
git diff --cached
```

Do NOT stage files that likely contain secrets (`.env`, `credentials.json`, etc.).

## Commit Message

Generate a conventional commit message from the staged diff.

### Format

Use HEREDOC format. NEVER use `--no-verify`.

```bash
git commit -m "$(cat <<'EOF'
<type>: <description in imperative mood>

- Detail 1
- Detail 2

Co-Authored-By: <the attribution line the session provides — the model's name, then <noreply@anthropic.com>>
EOF
)"
```

### Types

| Type | When |
|------|------|
| `feat` | New feature or capability |
| `fix` | Bug fix |
| `test` | Adding or updating tests |
| `refactor` | Code restructuring without behavior change |
| `docs` | Documentation only |

## Post-Commit

### 1. Todo Check

Determine the todo file path:
- If `.meta/` directory exists: `.meta/todo.md`
- Otherwise: `todo.md`

If the committed work completes a todo item, check it off.

### 2. Pending Actions

Determine the pending actions path:
- If `.meta/` directory exists: `.meta/pending-actions.md`
- Otherwise: `.claude/pending-actions.md`

If the file has entries, mention any doc update suggestions related to the committed files.

## Output

```
## Commit Complete

SHA: <short sha>
Message: <commit message first line>
Files: <count> files changed

Post-commit:
- Todo: <updated / no changes>
- Pending actions: <suggestions found / none>

Ready to push? Use /push.
```

## What to Commit

<user_request>
$ARGUMENTS
</user_request>
