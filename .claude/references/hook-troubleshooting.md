<!-- ABOUTME: Consolidated troubleshooting guide for all Claude Code hooks. -->
<!-- ABOUTME: Covers common blocks, bypass env vars, and debugging instructions. -->

# Hook Troubleshooting Guide

When a hook blocks your action, this guide tells you why and how to fix it.

## Which project supplies the rules?

The guards keep an explicit `PROJECT_ROOT`. Otherwise, Bash starts in the shell’s current directory. Write and Edit start at the file’s nearest existing parent, resolving relative paths from the current directory. A Git worktree with its own `ff.config.json` supplies the rules. Without that file, the guards use `CLAUDE_PROJECT_DIR`, then the Git root, then the current directory.

In another repository without a config, the session’s credential rules still apply. The Bash guard also checks verification bypasses, staged symlinks and forced pushes. It skips project-specific commit checks there, including documentation reminders.

## Why did a finding warn or still block?

Check `qualityChecks` and `privatePaths` at the top of the target worktree’s `ff.config.json`. Neither inherits a session setting from another repository. Documentation reminders and deploy checks use the Bash guard’s project. Only `"warn"` changes the default refusal. A project warning does not log a bypass, and a later check can still block the call.

`privatePaths` covers staged local paths and refused staged symlinks. Refused is a new or changed link that points outside the repository or to a file that git ignores, one that git itself ignores, and one named `node_modules` or `dist`; a link whose target isn't in the commit is a note. Exceptions are listed in `.claude/skills/hooks-reference/SKILL.md`. `qualityChecks` covers missing headers, suspected injection, recoverable learnings truncation, documentation reminders, deleted tests, coverage regressions, type failures and deployment checks. For a learnings refusal, check that HEAD holds the current file. For command status 126 or 127, check the executable and PATH. Repair unreadable coverage reports before retrying.

## Quick Reference: All Hooks

| Hook | Event | Purpose |
|------|-------|---------|
| `pre-write-validate.sh` | PreToolUse (Write/Edit/NotebookEdit) | Credential safety, ABOUTME headers, meta-mode isolation, pipeline gate |
| `pre-bash-validate.sh` | PreToolUse (Bash/PowerShell/Monitor) | Credentials in the command text, git safety (`--no-verify`, force push), deploy validation |
| `commit-check.sh` | Git `prepare-commit-msg` (opt-in) / bash guard | Staged links, deleted tests, coverage drop, local paths, staged credentials, meta-only hooks, type check (`install`/`uninstall`/`status`) |
| `post-write.sh` | PostToolUse (Write/Edit) | Auto-lint, session file tracking |
| `flywheel-doc-check.sh` | PostToolUse (Write/Edit) | Suggests doc updates from code changes |
| `post-bash.sh` | PostToolUse (Bash) | Logs deployments, sends notifications |
| `post-bash-failure.sh` | PostToolUseFailure (Bash) | Logs failed/interrupted `bash_command` and `test_run` events and increments tool-call counter |
| `session-start-log.sh` | SessionStart | Logs session events, bootstrap checks |
| `post-compact-summary.sh` | SessionStart (compact) | Captures compaction summary |
| `pre-compact.sh` | PreCompact | Logs pre-compaction token count |
| `session-checklist.sh` | Stop | Reminds about learnings, docs, uncommitted work |
| `archive-plan.sh` | Stop | Archives current plan file with dedup |
| `notify-ready.sh` | Stop | Desktop notification when Claude finishes |
| `subagent-log.sh` | SubagentStop | Doc update reminder after subagent work |
| `task-completed-check.sh` | TaskCompleted | Opt-in (`teamGates.enabled: false` by default): `phase: red` / `phase: green` test & lint check in caller's checkout |
| `teammate-idle-check.sh` | TeammateIdle | Opt-in (`teamGates.enabled: false` by default): doc flywheel check only (no task checks) |
| `generate-learning-exercises.sh` | PostToolUse | Creates learning exercises from session logs |
| `_meta-mode.sh` | (sourced) | Helper: detects meta-development environment |

## When a guard cannot run

Fresh installs set `"onFailure": "block"` on both PreToolUse guards. A broken
Bash guard refuses every Bash call (also PowerShell and Monitor). A broken
write guard refuses every Write, Edit and NotebookEdit call. If a shared helper breaks both,
every Bash, Write, Edit and NotebookEdit call is refused, including attempts to repair the
guards through those tools.

When a guard cannot complete, Claude Code reports only one of these two:

- **`failed; blocking because onFailure is "block"`:** From the project root in your terminal (or prefixed with `!` inside Claude Code), check whether the guard scripts and shared helpers exist, are executable, and parse, and read what the hook printed:

```bash
for file in .claude/hooks/{pre-bash-validate,pre-write-validate,commit-check,_project-root,_read-stdin,_config-reader,_meta-mode,_emit-event,_safety-patterns}.sh; do
    [ -x "$file" ] || echo "not executable: $file"
    bash -n "$file"
done
```

  If a script is missing or damaged (won't parse, empty, or conflict-marked), look at both `git diff -- <file>` and `git diff --cached -- <file>`, save the edits you need from either, and restore that file: `git checkout -- <file>` for damage that isn't staged, `git checkout <good commit> -- <file>` (for instance `origin/main`) for damage that is staged or committed. If every script is present, executable, and parses, fix the runtime cause (such as a missing tool or a full disk) instead of checking files out.
- **`timed out; blocking because onFailure is "block"`:** Try once more in smaller parts. If it times out again, inspect why from your terminal or with `!`; do not check files out.

In both cases, run a harmless call with the same tool afterwards to confirm the guard answers. If calls still fail, start a session with hooks switched off using
`claude --settings '{"disableAllHooks":true}'`. Restart normally after repair
to restore the checks.

Hooks switched off means all of them, your user-level ones included.

An existing install changes in one commit of its own: copy the hooks folder,
then replace `$(git rev-parse --show-toplevel)` by `"$CLAUDE_PROJECT_DIR"`, quoted,
in every hook command and the status line of `.claude/settings.json`. The path
without the hooks makes the guards judge by the wrong project. Whether a guard
that fails stops work is the project's choice: `"onFailure": "block"` beside
each guard's `command`.

## Common Blocks and Fixes

### "PIPELINE GATE: New source files require tests"

**Hook:** `pre-write-validate.sh`
**Trigger:** Creating a new file in a tracked source directory without a corresponding test file.
**Why:** TDD enforcement — tests must exist before implementation.

**Fix:** Write the test file first (use `/test-gen`), then create the source file.
**Bypass:** A person sets `SKIP_PIPELINE_GATE=true` in the environment that Claude Code is started from (Tier 1; logged as `bypass_used` with `check: "pipeline_new_file"`). Putting it in front of a shell command has no effect.

### "missing plan", "missing red run", "Records are written by ff-change.sh only"

The project has `"pipeline": {"enforce": "block"}` in its `ff.config.json`, so the write guard and the bash guard ask
`.claude/hooks/ff-change.sh` before Write or Edit of a source file (NotebookEdit counts as a Write of its cell) and before `git commit`. With `"warn"` these calls go
through and a Claude Code session is told what would have been refused; the rule that a new source file needs a test file stays.
Verdicts and waivers are refused with `"warn"` too. With `"off"` or without the key nothing is asked. A file written by a
shell command is judged when it is committed.

| Refusal | What to do |
|---|---|
| a missing step: plan, approval, spec, red run | run the command in the second line of the refusal; when the first line says to write a test, write it before |
| "missing matching test for PATH" | Stage a test whose name contains the source name without its extension, or add or edit a test that mentions the exact name shown in the refusal (for example, `job-scope` or `src/index.js`) and stage it. |
| "missing approved planreview" (a feature's plan; a fix needs the plan's record, no approval of it), a verdict by the session | start the subagent `ff-reviewer`; an agent file that is new in this session is known a message or two later. Without such a subagent, as in Codex and agy, a person runs the printed line in a terminal |
| "Use a person's terminal for waive" | a person runs the printed line, with their name in place of NAME; the session commits the record |
| a command that names `.ff` | read records with `cat`, `ls`, `jq`, `grep` or `git log`, `show`, `diff` on the path; leave them out of another program with a quoted pattern, `'.ff/*'` |
| `gh pr merge`: a step is missing | the request is judged as it lies on the server, by the config at its base branch: do the step on the change's branch, commit the record, push, merge again |
| `gh pr merge`: "gh pr view failed", "Invalid gh pr view response", "git fetch ... failed" | write the request's number, not a variable: the guard sees the command before the shell fills it in. Else run that command by hand; when it cannot be mended here, a person merges in a terminal |
| `gh pr merge`: "Cannot read ff.config.json or invalid pipeline.enforce at base" | the config on the base branch is broken; a person repairs it there, by a merge in a terminal |
| "Skipping ... because no remote matched" | no refusal: the request belongs to another repository, or the remote stands under an ssh alias; then nobody has judged it |
| "cannot read this clone's list of source folders" | `info/ff-sources` is no readable file: a person puts it right or removes it, see below |
| "path outside repository" | the path climbs out of the project that the guard judges. When it comes for every file, on macOS or a BSD, see "On macOS" below |
| "awk could not read this path" | the first `awk` in PATH, or the `tr` beside it, ends with an error: `command -v awk` names it, `awk 'BEGIN { print 1 }'` shows what it says |
| "Fix pipeline.enforce", a config that does not parse | repair `ff.config.json` with Write or Edit; it is never asked about |

`SKIP_PIPELINE_GATE=true` lifts the questions about writes and commits when `pipeline.enforce` is `"block"`, not those about records, verdicts and merges (in `"warn"` mode the warning is shown as without the variable, with no `pipeline` event; a clean answer leaves nothing). A person sets it in the environment that Claude Code is started from (Tier 1); it never counts in front of a command, and each lifted refusal emits a notice and a `bypass_used` event (`check: "pipeline"`).

#### The switch for one clone

`ff.config.json` travels: whoever merges from the project gets its values. A clone that shall be stricter than a project
that says `"warn"` gets a list of its own source folders, one per line, in git's own folder, which no merge, push or
install carries. From the project's root, in a terminal:

```bash
printf '%s\n' scripts/ .claude/hooks/ > "$(git rev-parse --git-path info/ff-sources)"
```

From then on this clone, its linked worktrees included, is judged as if `ff.config.json` said `"block"` and named these
folders beside its own. Blank lines and lines that begin with `#` do not count; an empty file adds no folder and still
means `"block"`. Remove the file to end it; the key `ownRepository` (next section) goes on without it.

- It acts only where the config says `"warn"`: the folder's config for writes and commits, the one at the base branch for a
  merge (the folder's again when the request cannot be looked up). With `"block"`, `"off"`, no key or a broken config all is as without the list.
- What a guard refuses in a clone with neither the list nor the key it refuses with them, too. What `"block"` lets through (a plan with
  `Test: none, because`, a waiver, `SKIP_PIPELINE_GATE`) goes through the pipeline's question here as well; a day in
  `pipeline.openUntil` does not count. The older rule stays beside it: a new file in the project's own folders needs a test.
- Each clone needs its own list. Whoever has a shell can remove it, as they can edit `ff.config.json`.
- Git's own commit hook does not ask about the pipeline, with or without the list. A file that one shell command writes and
  commits is first seen at `gh pr merge`.
- A red run names only files of folders that counted as source where it was recorded. Say a script lies in a folder that only
  the list or the key names, and a red run was made after its change in a clone where neither counted: the run does not name
  the script, and a strict clone takes it for one from before the change.
- A longer list makes more files sources, and the exceptions for sources hold for them. An unchanged move between two listed folders,
  or a feature that only deletes a listed script, needs a plan and no red run. A guard (`pipeline.guardPaths`: every hook, and
  by default names with "install" or "guard" in them) still needs one, at `qa` and at the merge check.

#### The switch for a project's own clones

`ownRepository` in `ff.config.json` does the same for every clone of one repository, from its first minute and without a list:

```json
"ownRepository": { "address": "github.com/OWNER/NAME", "sourceDirectories": ["scripts/", ".claude/hooks/"] }
```

It is for a project whose config travels into others, as this one's does with `scripts/update.sh`. The key arrives there and
does nothing, as long as `origin` is another repository by the rule below. `init.sh` does not write it.

- The clone is meant when the address that git fetches `origin` from (`git remote get-url origin`) is that repository. Over
  https and `git://` host, owner and name have to agree; user, port, `.git` and upper and lower case do not count. Over ssh
  (`ssh://` or `HOST:owner/name`) owner and name are enough, because the host may be an alias of the ssh configuration. So a
  repository of the same owner and name on another ssh server counts as well: writes there are strict, and `gh pr merge` may
  judge that server's request of the same number, which can refuse a good request or pass a bad one.
- It is as strict as a list in `info/ff-sources` and acts, like that, only where the config says `"warn"`. The folders of both
  add up. Removing the list does not end the strictness in such a clone; an `origin` of its own does, or deleting the key.
- A project that still is a plain clone, with `origin` on the repository named, cannot be told from a fresh clone. It is strict too.
- `gh pr merge` reads the key at the base branch. With an ssh alias as `origin`, and no other remote that matches the
  request, the folder's config needs the key too, else the request is not judged, and the call says so. For that the key
  counts whatever the folder's `pipeline.enforce` says; the value at the base branch then decides.
- "The address of origin has no known form": the folders of the key are left out and the call goes on. Give `origin` an
  https or ssh address, or list the folders in `info/ff-sources`.

#### On macOS

`ff-change.sh` puts every path in order with `awk`. The awk of macOS and the BSDs reads that line only with brackets around
`i==1?"":"/"`. An older copy, without them, answers "path outside repository" for every file it has to judge: `"block"` then refuses
these writes, and `"warn"` puts a false warning behind each. Ask the project's copy before setting `"block"` on a Mac:

```bash
grep -c '(i==1?' .claude/hooks/ff-change.sh
```

`1` is a sound copy. With `0`, `bash scripts/update.sh` brings the current one; it stops at uncommitted changes. A copy of it that
says "Not a git repository" in a linked worktree works in the main checkout. A project without that script takes this one file from
an updated toolkit.

A commit that ends with nothing but the checklist, or with nothing at all, and is not made: the shell exports `SHELLOPTS`
with `errexit` in it (`env | grep SHELLOPTS`), and git's hook in this clone is an older one, which runs under `/bin/sh`.
That is bash on macOS, so the hook takes the setting over and stops before it can read the answer of the check. Nothing is
let through. `bash .claude/hooks/commit-check.sh status` calls such a hook an older shipped version; `install` in place of
`status` brings the current one.

### "Possible credential in staged changes"

**Hook:** `commit-check.sh` (called by `pre-bash-validate.sh` and git `prepare-commit-msg`)
**Trigger:** An added line in a staged non-exempt file (including `.env` and `.env.*` other than `.env.example` and `.env.sample`) matches one of the `credentialPatterns` of the `ff.config.json` in the git index (or of the one in the folder when git does not hold the file or holds a link in its place), or one of the 15 built-in key forms (`anthropic-key`, `openrouter-key`, `openai-key`, `github-token`, `slack-token`, `aws-access-key`, `google-api-key`, `xai-key`, `huggingface-token`, `digitalocean-token`, `private-network-key`, `langsmith-key`, `age-secret-key`, `web-token`, `private-key-header`). The 15 built-in forms run in exact case in every project that has the hooks, whatever its list holds — with or without `ff.config.json`, and with an empty list too. Project patterns are matched case-insensitively unless the pattern holds a capital letter outside `[...]` brackets (e.g. `AKIA` stays case-sensitive). Values that are one repeated character, values containing `EXAMPLE`, `REPLACE_ME`, or `CHANGE_ME` (without underscore too), `<...>` placeholders, or bare variable references (`{{ ... }}`, `${{ ... }}`, `${NAME}`, `$NAME`) are left out. An `excludePattern` counts at a commit only when it stands inside of the match; the write guard takes it anywhere in the line. Values with no fixed beginning (an AWS secret, a token of bare hex digits, typed passwords) are not found alone by the built-in forms; the shipped patterns for passwords, API keys and tokens want the value in quotes, so a bare `NAME=value` line in an `.env` file without a fixed beginning needs a project pattern of its own, for example `^[A-Z_]*(SECRET|TOKEN|KEY)=[^ ]{8,}`. The refusal names file, line, and pattern name(s) grouped per line for at most ten lines and never prints the line or matched value.
**Why:** Catches credentials in files created outside the file tool (copied, generated, unpacked, or edited externally) before they enter git history. The bash guard judges the index as it stands before the command runs: what `git commit -a`, `git commit PATH` or a `git add` on an earlier line of the same command brings in is missed in a clone without git's hook, which sees what is really committed.

**Fix:** Remove the credential and read it from an environment variable. For a false positive:
1. **Single line:** add `ff-allow-credential` anywhere on that line (usually in a comment explaining why). Each use prints one line on stderr with file and line; git's hook also logs a `bypass_used` event (`check: "credential"`, `reason: "ff-allow-credential"`). In a clone without git's hook nothing is logged. This mark counts in `commit-check.sh` only; `pre-write-validate.sh` and `pre-bash-validate.sh` still refuse it.
2. **Whole commit (Tier 2):** run `SKIP_CREDENTIAL_SCAN=true git commit ...` (or export `SKIP_CREDENTIAL_SCAN=true`). The bash guard emits a notice (naming file, line, and pattern, never the line text or value) and logs one `bypass_used` event (`check: "credential"`, `tier: 2`, `reason: "SKIP_CREDENTIAL_SCAN"`, `caller: "guard"`). With git's hook installed, the hook also logs one event without `caller` when both callers lift the same finding (a finding first staged by `git commit -a`, `git commit PATH`, or `git add` on an earlier line produces only the hook event, and none when the hook then refuses the commit for something else).
3. **Lasting false positive on a built-in key form:** add a row with the same name in `credentialPatterns` of `ff.config.json` (narrowing the pattern or giving it an `excludePattern`) to take all built-in rows of that name's place across all three guards. A value that fits two built-in rows needs both names replaced. The replacing row is read like any other of the project: the shell guard reads it without regard to case, so it can find more than the form did; an `excludePattern` narrows it. A web app that keeps a public key in its source (`google-api-key` for Firebase, `web-token` for a public Supabase key) or a program that holds the header of a private key as a constant (`private-key-header`) needs such a row: the write guard and the shell guard have no mark for a single line.

### "CREDENTIAL DETECTED: Hardcoded secret/token/key"

**Hook:** `pre-write-validate.sh`
**Trigger:** File content contains patterns matching `credentialPatterns` configured in `ff.config.json` or any of the 15 built-in key forms (`anthropic-key`, `openrouter-key`, `openai-key`, `github-token`, `slack-token`, `aws-access-key`, `google-api-key`, `xai-key`, `huggingface-token`, `digitalocean-token`, `private-network-key`, `langsmith-key`, `age-secret-key`, `web-token`, `private-key-header`), which run in every project that has the hooks whatever its list holds.
**Why:** Prevents credential leaks in committed code. Values with no fixed beginning (an AWS secret, a token of bare hex digits, typed passwords) are not found alone by the built-in forms.

**Fix:** Use environment variables (`process.env.API_KEY` or equivalent) instead of hardcoded values. Put test fixtures with fake credentials in exempt test files or folders (no env var bypasses `pre-write-validate.sh`'s credential check). For a lasting false positive on a built-in key form, add a row with that form's name in `credentialPatterns` of `ff.config.json` to take its place (a value that fits two rows needs both names replaced).

### "Hardcoded … in the command text"

**Hook:** `pre-bash-validate.sh` (Claude Code's Bash, PowerShell and Monitor tools); `ff-guard.sh` in `bash` mode (Codex and agy)
**Trigger:** The text of a shell command holds a credential-shaped literal, read as written or with one or two levels of quote escaping undone. Every command is scanned, not only writes.
**Why:** A secret that a shell command writes (a heredoc, `echo … >`, `Set-Content`, a `python -c` one-liner) never reaches the file check.

The reason names the pattern and shows what matched, with the value replaced by its length:

```text
BLOCKED: Hardcoded AWS Access Key ID in the command text!

  AKI<17 chars>
```

Codex and agy show the guard's one-line form: `BLOCKED: hardcoded API key in the command text (api_key = "<24 chars>"). Write files with the file tool …`. A keyword match keeps the keyword, the separator and the quotes; a token keeps its first three characters after any boundary character, which for every shipped token pattern lie in its fixed prefix, so no character of the key appears. The match can sit anywhere in the command (a heredoc body, a commit message, a header, an inline assignment), and it may come from an unescaped view, so a `\"` in the command shows as `"`.

Every match blocks unless its pattern's exclusion matches it (`process.env`, `os.environ`, `env.`, `getenv`, tested on the match itself), whatever its value starts with or looks like: a double-quoted `"$DB_PASSWORD"`, `"${DB_PASSWORD}"` or `"$(cat …)"` that the shell would expand, a single-quoted `'$…'`, a value that holds the other quote character, a value that starts with a space, a path. There is no exemption, in a command or in a file write. A dropped match never hides one after it: the scan re-reads the inside of every dropped match from each place where another match can start. A command that holds none of the patterns' trigger strings (each pattern's leading literal, such as `password`, `token`, `AKIA` or `sk-`) is cleared without the rest of the scan.

**Fix:** Take the route for what the command was doing. No environment variable turns this check off.

| The command was | Route |
|---|---|
| Writing a file: a heredoc, `echo … >`, `tee`, `printf`, `Set-Content`, `[IO.File]::WriteAllText`, `python -c` | Write it with the file tool (Write or Edit; `apply_patch` in Codex, `write_file` in agy). Its path exemptions apply: test files and folders, `.md` docs, env files. A real secret belongs in an environment variable. |
| Passing commit or PR text that quotes an example | Write the text to a `.md` file with the file tool and pass the file: `git commit -F <file>.md`, `gh pr create --body-file <file>.md`. A `.txt` file is checked like code. Keep the file out of the commit (outside the repository, or unstaged). |
| Setting a dev value: `DB_PASSWORD="…" npm start` | Put it in an env file written with the file tool (`.env.local`) and let the app read it there. |
| Sending a token: `curl -H "Authorization: token …"` | Reference an environment variable instead: `curl -H "Authorization: token $GITHUB_TOKEN" …`. |
| Piping a hook payload that carries a credential-shaped fixture | Write the payload under a test folder with the file tool, then pipe the file: `bash .claude/hooks/pre-write-validate.sh < tests/fixtures/payload.json`. |
| Searching for a literal key: `git log -S'<key>'`, `grep -r '<key>'` | Search with a regex that the pattern itself does not match: `git log -G'AKIA[0-9A-Z]{16}'`, `grep -rnE 'AKIA[0-9A-Z]{16}' .`. A command that searches for the header of a private key with its dashes is refused by `private-key-header`; search for `PRIVATE KEY` without the dashes instead. |

**Meta mode:** The file tool can write fixtures under `.claude/`, `scripts/` and a root `__tests__/`. Put a credential-shaped one in a test folder there (`.claude/hooks/__tests__/`, `scripts/__tests__/`, `__tests__/`), which the credential check exempts. With `CLAUDE_ALLOW_PRODUCTION_WRITE=true` exported in Claude Code's environment, a test folder outside those meta paths is written like in any project, with the exemption for sample credentials included (logged as `meta_write`).

**Accepted false blocks:** Every exemption is a place where a real credential could pass, so the check has none and blocks these, none of which holds a credential:

| Blocked | Route |
|---|---|
| A double-quoted variable or command substitution after a keyword: `export DB_PASSWORD="$DB_PASSWORD_FROM_VAULT"`, `mysql --password="$(cat ~/.my.pw)"` | In an assignment, leave the reference unquoted (`export DB_PASSWORD=$DB_PASSWORD_FROM_VAULT`; an assignment does not split words): the keyword patterns check quoted values only. Give a program its password through the file or variable it reads (`mysql --defaults-extra-file=<file>`, or set `PGPASSWORD` in an env file), not in a quoted argument. |
| An empty-string assignment followed by another quoted argument: `PGPASSWORD="" psql -h localhost -c "select 1"` (undoing the doubled quotes leaves a value that runs into the next argument) | Leave the empty value unquoted (`PGPASSWORD= psql …`): the keyword patterns check quoted values only. Or set it in an env file. |
| A search for `password=` piped to a second quoted search: `grep -rn "password=" . \| grep -v 'tests/'` (the match runs from the first double quote to the next single one) | Write the search so no quote follows the keyword and its separator: `grep -rn 'password[=]' .`, or leave the second argument unquoted. |
| A path under a name that contains `secret`, `token`, `api_key`, `access_key` or `pwd`: `SECRETS_DIR = "/root/.config/app/secrets"` in a heredoc, `export OLDPWD="/home/…"`, `pwd = "/home/…"` in a file | Build the path at run time (`Path.home() / ".config" / …`), read it from an env file, or give the variable a name without those words. |
| A double-quoted `${…}` value in a compose file, written with the file tool or by a heredoc (`cat > docker-compose.yml <<'EOF'`): `password: "${DB_PASSWORD}"` | Leave the reference unquoted (`password: ${DB_PASSWORD}`; YAML reads it the same), or use the compose file's `env_file`. Write the file with the file tool either way. |
| Mixed quotes in a file: a script that holds `grep -rn "password=" . \| grep -v 'tests/'` | As for the command: `password[=]`. A test helper can live under a test folder, which the write check exempts. |
| A model name or a relative path under a name that contains `secret` or `token`: `--tokenizer_name="…"`, `SECRETS_DIR = "config/secrets/…"`, when the value is 20 or more letters, digits, `/`, `.`, `_`, `-`, `+` or `=` (the port's "Secret or token assignment" pattern, Codex and agy; the same line blocks in a file) | Pass the value through an environment variable or an env file. |

What the scan cannot see is listed in `.claude/skills/hooks-reference/SKILL.md`, under "What the Check Does Not Stop".

### "The credential check … could not run"

**Hook:** `pre-bash-validate.sh`, `pre-write-validate.sh` (Claude Code); `ff-guard.sh` (Codex and agy)
**Trigger:** The credential scan itself failed. A check that cannot run blocks instead of letting commands through unchecked, until the cause is fixed. A config or pattern file that cannot be read blocks every call the check sees (Claude Code's Bash, PowerShell and Monitor calls, and its writes of files that are scanned; the guard's shell commands and file writes). In Claude Code one write stays open for the repair: that of the project's own `ff.config.json`, by any path that leads to it, unless the config is a link to a record under `.ff/` or meta mode blocks the write. With a wrong shape that write is not scanned; with a broken expression every other pattern is still looked for. A pattern or exclusion that `grep -E` rejects blocks the commands (and the port guard's calls) that could hold a credential: those that hold one of the patterns' trigger strings, which the reason says. The write guard tries each pattern on every file it scans, so there a broken pattern blocks them all.

| Reason | Fix |
|---|---|
| `ff.config.json could not be parsed`, with jq's message | `ff.config.json` is not valid JSON. Find the error with `jq empty ff.config.json` and fix it with the file tool (Write or Edit). In meta mode, which blocks writes to `ff.config.json` too, the user fixes it outside the session (an editor, or a `!` command). |
| `ff.config.json has the wrong shape for credentialPatterns` | The file parses, but it is not one JSON object, or `credentialPatterns` is neither missing, `null` nor a list of objects, or a `pattern`, `name` or `excludePattern` is a list or an object or holds a character below U+0020 (a tab, a line break) or DEL. Fix it with the file tool; in meta mode as above. |
| `grep -E rejected a pattern in ff.config.json's credentialPatterns` (or `the pattern '<name>'`, `the exclusion of '<name>'`) | A `pattern` or `excludePattern` is not an ERE that `grep -E` accepts. Fix it in `ff.config.json` with the file tool. A broken pattern blocks the commands that could hold a credential, those that hold one of the patterns' trigger strings, or every command when some pattern's triggers cannot be read (unpaired parentheses or brackets, for one); a broken exclusion blocks the commands its pattern matches. |
| `The credential check could not read the command` (`tr`, `sed` or `grep could not read the command`) | The scan could not feed the command through `tr`, `sed` or `grep` (a broken pipe or tool failure; the scan reads over pipes and needs no room for temporary files). Try the command again, or split a large command into smaller steps. |
| `grep -E rejected pattern '<name>' in ff.config.json`, `… the exclusion of pattern '<name>' …` | The same, from the write guard: a broken pattern blocks every write that is scanned, a broken exclusion the writes its pattern matches. |
| `…/.claude/hooks/_NAME.sh could not be loaded` | A helper of the two guards is missing, cannot be read, holds a syntax error or lacks a function. The shell and the file tools are blocked, so the user runs `! git checkout -- .claude/hooks/_NAME.sh`, or moves the broken helper aside and runs `bash scripts/init.sh /path/to/project` from a Feature Factory checkout. |
| Guard: `the credential check could not run (grep could not read the text)`, `… (sed could not read the text)`, `the git rules could not run (tr or sed could not read the command)` | The check could not complete: the pipe to the tool broke, or `tr` or `sed` failed or was killed. Try the call again, or in smaller parts. The scan reads over pipes and needs no room for temporary files. |
| Guard: `the command's payload could not be read`, `the write's payload could not be read` | jq could not read what the CLI sent. Run the adapter with `FF_HOOK_DEBUG=1` to log the payload (verbatim, so delete the log afterwards) and report it. |
| Guard: `…/ff-guard-credentials.json is missing or not a list of patterns`, `… holds no patterns`, `the pattern '…' … was not rewritten for grep -E`, `the exclusion of '…' … was not rewritten for grep -E`, `grep rejected …` | The installed pattern file is missing or broken, or the guard's jq program did not rewrite a pattern's `(?:` or `\s` (an edited guard, or a jq that cannot run it). From a terminal in a Feature Factory checkout, reinstall with `bash scripts/ff-agents-install.sh`, then run `bash scripts/ff-agents-install.sh --doctor`; its credential probes fail while the check cannot run. A pattern that `grep` rejects comes from `ff.config.json` or `ports/src/hooks/extra-credentials.json`: fix it there, run `bash scripts/ff-port.sh`, then reinstall. |

A project with no `credentialPatterns` in `ff.config.json` is not an error: project-specific patterns are skipped, while the 15 built-in key forms still run in all three guards.

### "META MODE: Cannot write to production paths"

**Hook:** `pre-write-validate.sh`
**Trigger:** Writing to source directories or `.claude/` paths when `.meta/` exists (meta-development mode).
**Why:** Separates tooling development from shipped product code.

**Fix:** A person sets `CLAUDE_ALLOW_PRODUCTION_WRITE=true` in the environment that Claude Code is started from (Tier 1; logged as `bypass_used` with `check: "meta_write"`), or removes `.meta/` to exit meta mode. Putting `CLAUDE_ALLOW_PRODUCTION_WRITE=true` in front of a shell command has no effect on the write guard (and shell commands are still scanned for credentials).
**Do NOT:** Edit hooks, modify settings.json env blocks, or rename `.meta/`.

### "ABOUTME header required"

**Hook:** `pre-write-validate.sh`
**Trigger:** Creating a new source file without ABOUTME comments in the first 2 lines.
**Why:** Every file should have a brief description for grepability.

**Fix:** Add two comment lines starting with `ABOUTME:` at the top of the file.

### "Blocked: --no-verify / force push" / "This forced push doesn't say which branch it goes to!"

**Hook:** `pre-bash-validate.sh`
**Trigger:**
- `git commit` with `--no-verify`, `-n`, short-option clusters such as `-nm` or `-anm`, or with git options before `commit` (`git -C DIR commit --no-verify`, `git -c NAME=VALUE commit ...`).
- Forced pushes (`--force`, `-f`, `--force-with-lease`, `--delete`, `--mirror`, `+main`, `:main`) targeting `main`/`master` directly, or without a target when `main`/`master` is checked out or is the branch's upstream (unless `push.default` is `current` or another remote is named), or with `HEAD`/`@` when `main`/`master` is checked out (checked in the folder of preceding `cd` and `-C` options).
- Forced pushes whose target cannot be determined: an unknown folder (`$VAR`, command substitution, or quoted space in `cd`/`-C`), a branch change earlier in the same command (`git checkout` without `--`, `git switch`, `gh pr checkout`), a variable or substitution in the refspec destination, `push.default=matching`, a detached HEAD, or a non-repository folder.
**Why:** Prevents skipping pre-commit hooks and destructive forced pushes to protected branches. Neither `pipeline.enforce` nor `qualityChecks` relaxes these refusals.

**Fix:** For commits, fix the underlying hook failure instead of bypassing it. For a forced push to your own branch whose target the guard cannot determine, name the target explicitly: `git push --force-with-lease origin HEAD:refs/heads/BRANCH`.

### "Pending actions require attention"

**Hook:** `session-checklist.sh` (at session end) or commit-time check
**Trigger:** A line that starts with `- [` in the pending-actions file: a document names every file of a folder, and a file the commit adds there is missing from it. Lines that start with `- (note)` stop nothing.
**Why:** Documentation flywheel — ensures doc updates aren't forgotten.

**Fix:** Name the added file in the document; the line goes by itself at the next commit.
**Bypass:** `SKIP_PENDING_ACTIONS=true git commit ...`

### "Type check failed" (blocking) vs built-in type-check notice (non-blocking)

**Hook:** `commit-check.sh` (called by `pre-bash-validate.sh` and git `prepare-commit-msg`)
**Trigger:**
- **Blocks:** Any configured `typeCheck.command` in `ff.config.json` that exits non-zero (in any language, by exit status alone), or built-in `npx tsc --noEmit` when its output contains `error TS`.
- **Tells only (notice):** Built-in `go vet ./...`, `mypy .`, and `cargo check` on non-zero exit, and built-in `npx tsc --noEmit` on non-zero exit without `error TS`. Shown on stderr in git's hook and as a hook notice (`systemMessage` / `additionalContext`, or on stderr before a later refusal) in the bash guard.

**Fix:** Resolve the reported errors, or set `typeCheck.command` in `ff.config.json` (with any options the project needs) to make a built-in check block.
**Bypass:** `SKIP_TSC_CHECK=true git commit ...` (applies to every configured `typeCheck.command` and built-in `tsc`). In the bash guard, a lifted type check's notice repeats what the checker printed (cut to 15 lines / 2000 bytes), a value from the source included; the logged `bypass_used` event holds no checker output.

### "the coverage command could not run or failed" / "Code coverage below … threshold"

**Hook:** `pre-bash-validate.sh` (deploy gate)
**Trigger:** When a command matches `deployment.command`, `testing.coverageCommand` runs on every deploy when non-empty. By default a non-zero exit blocks with the exit status and the last 15 lines of stdout/stderr; after a status-0 run, `coverage/coverage-summary.json` (if present) is compared against `testing.coverageThreshold` and any threshold refusal names that file.

**Fix:** Repair `testing.coverageCommand` in `ff.config.json` (or set it to `""` to skip coverage checks at deploy), or regenerate/remove a stale low `coverage/coverage-summary.json`. If a commit message only mentions the deploy command, put the message in a file and run `git commit -F <file>`.

### "Team gate could not judge this task" / "Team gate stopped retrying this task"

**Hook:** `task-completed-check.sh` (whether the gate is on is read from `teamGates.enabled` in `ff.config.json` alone — `CLAUDE_CODE_ENABLE_TODO_TOOLS=1` in `.claude/settings.json` `env`, unset in shipped settings, only decides whether the client has the task tools; once on, the hook also reads `testing.command`, `linting.command`, and `teamGates.timeoutSeconds`)
**Trigger:** The hook exited `0` with `{"decision":"block","continue":false,...}` because either:
- The task could not be judged (empty/invalid payload, both `phase: red` and `phase: green` in `task_description`, missing/invalid/outside `cwd`, missing or placeholder `testing.command` — a missing `linting.command` is allowed — a placeholder `linting.command`, a missing `package.json` in the checkout when the project's own folder has one, or missing package script reported by yarn 1, yarn 2+, npm, pnpm, or bun — including `yarn run NAME`, a red-phase failure with no output, syntax error, timeout beyond `teamGates.timeoutSeconds` [1–540, default 480], exit `124` or `>=126`, `pytest` exit `2`–`6`, or unwritable counter directory), or
- The same `(session_id, task_id)` was refused 3 times in a row (for example, a broken linter config, missing module, or unfixable test).

**Fix:** Do not keep retrying in a loop — report the reason to the team lead. Repair `testing.command`, `linting.command`, or `teamGates.timeoutSeconds` in `ff.config.json`, complete the task from the checkout where the changes live, or set `teamGates.enabled` to `false`. Note: a non-zero exit does not prove failure for the right reason; output matching the known missing- or placeholder-script phrases (from yarn 1, yarn 2+, npm, pnpm, and bun, including `yarn run NAME`) stops judgment for any command that exits non-zero and never for one that exits `0`, and a missing `package.json` stops judgment only when the project's own folder has one; a child that creates its own process group is not killed at timeout. Running the gate costs a full test run (and lint for `green`) on every marked task. Live team status: seen with a real team on Claude Code 2.1.357 (interactive session, one Sonnet teammate): a red task was refused while the tests passed and a green one while they failed, each completed after the repair; with tests over the limit TaskUpdate was refused with the reason, and at the end of its turn the teammate went idle with the task in progress. A task that stays in progress costs a run of the test command at every end of a turn. Teammates need an interactive session: under `claude -p` a named agent is an ordinary subagent without the task tools.

## Bypass Environment Variables

Every variable override that lifts a finding emits a notice and logs a `bypass_used` event to `events.jsonl` (if logging fails, one line on stderr says so and the call proceeds). A variable that changes nothing leaves no notice and no event. The inline `ff-allow-credential` mark prints on stderr and leaves an event in git's hook only.

| Variable | Tier | Where it counts | What it logs |
|----------|------|-----------------|--------------|
| `SKIP_PATH_CHECK=true` | 2 | In front of `git commit` or exported (`commit-check.sh` via bash guard and git hook) | `check: "local_path"`, `tier: 2`, `head`, `reason`/`mechanism: "SKIP_PATH_CHECK"`, `caller: "guard"` (hook event has no `caller`) |
| `SKIP_CREDENTIAL_SCAN=true` | 2 | In front of `git commit` or exported (`commit-check.sh` via bash guard and git hook; inline `ff-allow-credential` on one line logs in git hook only) | `check: "credential"`, `tier: 2`, `head`, `reason`/`mechanism: "SKIP_CREDENTIAL_SCAN"`, `caller: "guard"` (never line text or value; hook event has no `caller`) |
| `SKIP_META_HOOK_CHECK=true` | 2 | In front of `git commit` or exported (`commit-check.sh` via bash guard and git hook) | `check: "meta_hook"`, `tier: 2`, `head`, `reason`/`mechanism: "SKIP_META_HOOK_CHECK"`, `caller: "guard"` (hook event has no `caller`) |
| `SKIP_TSC_CHECK=true` | 2 | In front of `git commit` or exported (`commit-check.sh` via bash guard and git hook) | `check: "type_check"`, `tier: 2`, `head`, `reason`/`mechanism: "SKIP_TSC_CHECK"`, `caller: "guard"` (hook event has no `caller`) |
| `SKIP_PENDING_ACTIONS=true` (or `1`) | 2 | In front of `git commit` or exported (`pre-bash-validate.sh` only) | `check: "pending_actions"`, `tier: 2`, `head`, `reason`/`mechanism: "SKIP_PENDING_ACTIONS"`, `caller: "guard"` |
| `SKIP_LEARNINGS_GUARD=true` | 2 | Exported in the environment Claude Code is started from (`pre-write-validate.sh` only; never in front of a shell command) | `check: "learnings"`, `tier: 2`, `mechanism: "SKIP_LEARNINGS_GUARD"`, `caller: "guard"` (no path, no text) |
| `SKIP_COVERAGE_CHECK=true` | 1 | Exported in the environment Claude Code is started from: lifts the bash guard only (never in front of a command; git's hook still refuses a session — a person makes the commit in a terminal) | `check: "deleted_tests"`, `"coverage_regression"`, or `"coverage"` (unreadable report/baseline), `tier: 1`, `head`, `reason`/`mechanism: "SKIP_COVERAGE_CHECK"`, `caller: "guard"` |
| `SKIP_PIPELINE_GATE=true` | 1 | Exported in the environment Claude Code is started from (`pre-write-validate.sh` and `ff_may` in both guards; never in front of a shell command) | `check: "pipeline"` (`may-write`/`may-commit` in block mode) or `"pipeline_new_file"` (new source file without tests), `tier: 1`, `mechanism: "SKIP_PIPELINE_GATE"`, `caller: "guard"` (no path, no text) |
| `CLAUDE_ALLOW_PRODUCTION_WRITE=true` | 1 | Exported in the environment Claude Code is started from (`pre-write-validate.sh` only; never in front of a shell command) | `check: "meta_write"`, `tier: 1`, `mechanism: "CLAUDE_ALLOW_PRODUCTION_WRITE"`, `caller: "guard"` (no path, no text) |

Prefix assignments recognised by the bash guard must stand at the very start of the command (after blanks), with bare, single-quoted, or double-quoted values containing no backslash, line break, `$`, or backtick, followed by the whole words `git commit` (and without `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, or `GIT_OBJECT_DIRECTORY` in the prefix). The last assignment of a variable wins and overrides an exported value.

## Debugging Hook Failures

1. **Check which hook fired:** The error message includes the hook filename
2. **Read the hook source:** `.claude/hooks/<hook-name>.sh` — hooks are well-commented
3. **Check settings.json:** `.claude/settings.json` maps events to hooks
4. **Check settings.local.json:** May contain additional permissions or overrides
5. **Test a hook manually:** `printf '{"tool_input":{"file_path":"test.js","content":"test"}}' | bash .claude/hooks/pre-write-validate.sh`

## Hook Configuration

Hooks are configured in `.claude/settings.json` under the `hooks` key. Each hook maps to a lifecycle event:

- `PreToolUse` — Runs before Write/Edit/NotebookEdit or a Bash, PowerShell or Monitor command (can block the action)
- `PostToolUse` — Runs after Write/Edit or Bash (observational, cannot block)
- `PostToolUseFailure` — Runs after a failed or interrupted Bash command (`post-bash-failure.sh`; logs `result: "failed"` or `"interrupted"` without deploy/fetch/doc-check side effects)
- `SessionStart` — Runs when a session begins or after context compaction
- `Stop` — Runs when Claude finishes responding (every turn, not once per session)
- `SessionEnd` — Runs once when the session terminates (no hook in this harness binds it)
- `PreCompact` — Runs before context window compaction
- `SubagentStop` — Runs after a subagent completes
- `TaskCompleted` — Runs when a team task is marked complete
- `TeammateIdle` — Runs when a team agent goes idle

Existing projects keep their `.claude/settings.json` when `scripts/init.sh` runs even with `--force`; without the block below under `.hooks`, `post-bash-failure.sh` is installed but does nothing:

```json
"PostToolUseFailure": [
  {
    "matcher": "Bash",
    "hooks": [
      {
        "type": "command",
        "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/post-bash-failure.sh"
      }
    ]
  }
]
```
