---
name: hooks-reference
description: Reference for project hook configuration. Use when understanding pre/post tool hooks, modifying quality gates, or debugging why a hook blocked an action.
---

# Claude Code Hooks Reference

This project uses Claude Code hooks (configured in `.claude/settings.json`) to enforce coding standards automatically.

## Active Hooks

| Hook | Event | Purpose |
|------|-------|---------|
| `pre-write-validate.sh` | PreToolUse (Write/Edit/NotebookEdit) | Blocks credentials, magic test values, learnings bulk-clear; warns on naming |
| `pre-bash-validate.sh` | PreToolUse (Bash/PowerShell/Monitor) | Blocks credentials in the command text, commit hook bypass, pending-actions, validates deploy |
| `commit-check.sh` | Git `prepare-commit-msg` (opt-in) and called by `pre-bash-validate.sh` | Checks staged links, deleted tests, coverage regression, hardcoded local paths, staged credentials, meta-only registered hooks, and type errors; refuses sessions and tells people |
| `post-write.sh` | PostToolUse (Write/Edit) | Auto-lints JS/TS files, tracks files to .session-files, increments tool-call counter |
| `flywheel-doc-check.sh` | PostToolUse (Write/Edit) | Suggests doc updates based on 4 sources (git status, commits, session-files, pattern-db) |
| `post-bash.sh` | PostToolUse (Bash) | Logs deploy/test completions, increments tool-call counter, records a `fetch` event (urls, packages, pinned) for network fetches and package installs |
| `post-bash-failure.sh` | PostToolUseFailure (Bash) | Increments the session tool-call counter and logs `bash_command` (plus `test_run` for test commands) with `result: "failed"` or `"interrupted"` — no deploy, notification, doc reminder, or fetch event |
| `post-fetch.sh` | PostToolUse (WebFetch/WebSearch) | Records a `web_tool_use` event (tool, url and host, or query, and the agent when inside a subagent) — fetched content enters context, an injection surface, and the URL is on record |
| `subagent-log.sh` | SubagentStop | Records agent type, the model that served the agent (from its transcript), and the effort level to `subagent_complete`; triggers flywheel |
| `teammate-idle-check.sh` | TeammateIdle | Opt-in (`teamGates.enabled: false` by default): runs `flywheel-doc-check.sh` only (no task checks) |
| `task-completed-check.sh` | TaskCompleted | Opt-in (`teamGates.enabled: false` by default): enforces `phase: red` (tests fail) and `phase: green` (tests and lint pass) in caller's checkout |
| `session-checklist.sh` | Stop | Warns about uncommitted changes, unpushed commits, stale learnings, MEMORY.md size |
| `archive-plan.sh` | Stop | Archives the active plan once per plan version (content hash in the metadata), with branch and title |
| `notify-ready.sh` | Stop | Desktop notification when done |
| `pre-compact.sh` | PreCompact | Creates compaction marker for post-compact-summary |
| `session-start-log.sh` | SessionStart (all) | Logs session starts, 8 bootstrap checks (env, stale session, exercises, updates, context hub, direnv, codebase smoke test, MEMORY.md auto-prune), context loading, resets session tracking |
| `post-compact-summary.sh` | SessionStart (compact) | Extracts compaction summary from transcript |
| `_meta-mode.sh` | *(sourced by other hooks)* | Helper: detects `.meta/` directory, sets environment-aware paths |

## Project warnings

Two optional top-level keys in `ff.config.json` control which findings can warn. Each defaults to `"block"` when omitted or null. An invalid value also blocks and the refusal names it. These settings are independent of `pipeline.enforce`.

- `"qualityChecks": "warn"` allows a missing ABOUTME header on a new file, suspected prompt injection, and bulk removal from `learnings.md` when the file is tracked and its current contents match HEAD. At commit time it allows open documentation reminders, deleted tests, coverage regression and type errors. **Deployments can proceed despite failing tests, a failed coverage command, coverage below the threshold or lint errors.**
- `"privatePaths": "warn"` allows hardcoded local paths in staged lines and refused staged symlinks.

A warning leaves later checks in force. Neither key relaxes credential checks, meta-mode restrictions, record protection, force-push or commit verification rules, or failures to run a check.

Use the target worktree’s settings for writes and staged changes. The Bash guard uses its project for documentation reminders and deploys. Git’s installed hook checks the committing worktree even for `git -C` and `cd`. It prints warnings to stderr for sessions and people. The guards collect them in one reply. Project warnings do not record a `bypass_used` event. The blocking lists below describe the defaults.

## When a Hook Blocks You

**Fix the hook, don't bypass the system.** If a hook is blocking legitimate work:
- Open a separate Claude window and fix the hook behavior
- Check the bypass tier in `.claude/rules/bypass-governance.md` -- Tier 1 bypasses require user approval
- **NEVER rename `.meta/`** to disable meta mode -- this breaks all session routing

## Running a Hook by Hand

Hooks read their JSON event from stdin, and most `cat` it before doing anything else. When you invoke one manually, from a script, or from a test without piping input, redirect stdin from `/dev/null` -- otherwise the hook blocks on an open, non-tty stdin (seen as `npm test` hanging at the first flywheel test case):

```bash
echo '{"tool_input":{"file_path":"src/app.js"}}' | .claude/hooks/post-write.sh   # with input
.claude/hooks/flywheel-doc-check.sh --force </dev/null                          # without
```

## What Gets Blocked (Exit Code 2)

- Hardcoded credentials matching config-driven `credentialPatterns` from `ff.config.json` or the 15 built-in key forms (`anthropic-key`, `openrouter-key`, `openai-key`, `github-token`, `slack-token`, `aws-access-key`, `google-api-key`, `xai-key`, `huggingface-token`, `digitalocean-token`, `private-network-key`, `langsmith-key`, `age-secret-key`, `web-token`, `private-key-header`), in a written file or in the text of a Bash, PowerShell or Monitor command (see [Credentials in the Command Text](#credentials-in-the-command-text))
- Every Bash, PowerShell and Monitor command while the credential check cannot run (an `ff.config.json` jq cannot parse; a pattern `grep -E` rejects, for the commands that hold a trigger)
- `git commit` with hook-bypass flags (`--no-verify`, `-n`, short-option clusters with value-free flags before `n` such as `-nm` or `-anm`, and forms with git options before `commit` such as `git -C DIR commit --no-verify` or `git -c NAME=VALUE commit ...`)
- `git commit` with unaddressed pending-actions.md (override: `SKIP_PENDING_ACTIONS=true`)
- `git commit` when a configured `typeCheck.command` exits non-zero (any language), or when built-in `tsc` prints `error TS` for any file it reads, staged or not (it runs for `project.language` javascript or typescript when a `.ts`/`.tsx` file is staged, `tsconfig.json` lies in the project folder and `npx` is on `PATH`; override: `SKIP_TSC_CHECK=true`)
- `git push --force` / `-f` / `--force-with-lease` to `main`/`master` — whether named directly, sent without a target when `main`/`master` is checked out or is the branch's upstream (unless `push.default` is `current` or another remote is named), or sent to `HEAD`/`@` while `main`/`master` is checked out (including via `cd DIR &&` and `git -C DIR`) — and forced pushes whose target cannot be determined (unknown folder or branch change in the same command, variable/substitution target, `push.default=matching`, detached HEAD, or non-repository; name the target with `git push --force-with-lease origin HEAD:refs/heads/BRANCH`)
- Deployment when tests fail
- Deployment when `testing.coverageCommand` is non-empty and cannot run or exits non-zero, or when `testing.coverageCommand` is non-empty and `coverage/coverage-summary.json` exists with statements or branches below `testing.coverageThreshold` (default 80%)
- Deployment when linting fails
- Hardcoded local paths in staged changes (override: `SKIP_PATH_CHECK=true`)
- Possible credentials in staged changes (inline mark `ff-allow-credential` on a single line, or override: `SKIP_CREDENTIAL_SCAN=true`)
- Meta-only scripts registered as shipped hooks (override: `SKIP_META_HOOK_CHECK=true`)
- New source files without ABOUTME comments
- Test fixture values (magic numbers, placeholder tokens) in non-test files

With `pipeline.enforce` set to `block` in ff.config.json, also: Write, Edit or NotebookEdit of a source file and `git commit` of one while a step that its plan asks for is not
recorded (approval, spec, red run), a record under `.ff/` changed by anything but `ff-change.sh`, a verdict by anybody but the subagent `ff-reviewer`, every waiver by a session, and `gh pr merge` of a request that
`ff-change.sh check` does not pass. For the merge the switch at the request's base branch counts, not the one in the worktree.
`warn` says it for writes, commits, records and merges instead of refusing them; `off` (or omitting the key) disables the switch, and a fresh install sets `warn` when the test command can run, else `off`. One clone of a project that says `warn` can be held to `block`, with source folders of its own, by a list in `info/ff-sources` of its git folder; all clones of one repository by the key `ownRepository`, which does nothing where `origin` is another repository (over ssh: one of another owner or name). The refusals and the ways on: `.claude/references/hook-troubleshooting.md`, "missing plan".

## What Gets Warned (Non-blocking)

- Non-evergreen naming patterns (`ImprovedX`, `NewHandler`, `BetterY`, `EnhancedZ`)
- High-risk assertions (cannot/never/always, numeric limits) without a `<!-- verified: url YYYY-MM-DD -->` or `<!-- UNVERIFIED: -->` marker in CLAUDE.md files, skills, rules, reviewer personas, commands, and references. The warning is printed to stderr by a hook that exits 0, so it reaches the debug log, not the session — an open finding, recorded in the learnings
- Test files without ABOUTME comments
- `.meta/` references in staged changes (potential leakage) — warning on stderr only (shown by git's hook; not returned in bash guard JSON on exit 0)
- Ephemeral branch commits (`validation-*`, `headless-*`, `uber-val-*`, `fresh-install-*`) — warning on stderr only (shown by git's hook; not returned in bash guard JSON on exit 0)
- Uncommitted changes before deployment
- Built-in type checks (`go vet ./...`, `mypy .`, `cargo check`) that exit non-zero, and built-in `tsc` failures without `error TS`: printed to stderr in git's hook and returned as a hook notice (`systemMessage` / `additionalContext`) in the bash guard (never blocks; set `typeCheck.command` in `ff.config.json` to make it block)

## Credentials in the Command Text

A secret that a shell command writes (a heredoc, `echo … >`, `tee`, `printf`, PowerShell's `Set-Content` or `[IO.File]::WriteAllText`, a `python -c` or `node -e` one-liner) never reaches `pre-write-validate.sh`. So `pre-bash-validate.sh` scans the text of every command before its git and deploy checks. Its matcher in `.claude/settings.json` is `Bash|PowerShell|Monitor`: all three tools carry the command in `tool_input.command`, and all three get every check in the hook.

- **Every command, whole.** A command's targets cannot be known reliably, so there are no path exemptions and no list of write verbs: an inline commit message, a PR body, a `curl` header, a `DB_PASSWORD="…"` prefix and a search for a literal key are scanned like a heredoc, however long the command is. Content that belongs in a test, doc or env file goes through the file tool, whose path exemptions apply (routes: `.claude/references/hook-troubleshooting.md`).
- **The patterns** are `credentialPatterns` in `ff.config.json`, the list `pre-write-validate.sh` reads, matched case-insensitively because shell text names secrets in environment style (`DB_PASSWORD`, `API_KEY`), followed by the 15 built-in key forms (`anthropic-key`, `openrouter-key`, `openai-key`, `github-token`, `slack-token`, `aws-access-key`, `google-api-key`, `xai-key`, `huggingface-token`, `digitalocean-token`, `private-network-key`, `langsmith-key`, `age-secret-key`, `web-token`, `private-key-header`) matched in exact case in bytes. The file check stays case-sensitive for project patterns as well. The built-in key forms run in every project that has the hooks, whatever its list holds — with or without `ff.config.json`, and even with an empty `credentialPatterns` list. A project row in `credentialPatterns` with the same name as a built-in form takes that form's place (all built-in rows of that name); a value that fits two built-in rows needs both names replaced. Values with no fixed beginning — an AWS secret, a token of bare hex digits, typed passwords — are not found alone by the built-in forms. Because `private-key-header` matches the header of a private key with its dashes anywhere in text, a command that searches for that header with its dashes is refused; searching for `PRIVATE KEY` without the dashes passes.
- **Three views.** The command is scanned as written; then with continuations (backslash-newline) joined and one level of quote escaping undone; then with a second level undone (`bash -c "…"`, `node -e`, a JSON-encoded command). Undoing a level turns, in this order, bash's `'\''` and `'"'"'` into `'`, a run of backslashes before a quote (`\"`, `\\\"`, `\'`) into the quote, PowerShell's `` `" `` and `` `' `` into the quote, and a doubled quote (`""`, `''`) into one. The text as written is always scanned too, so undoing an escape cannot hide a match.
- **The exclusion is tested per match.** A match is dropped when the matched text itself matches its pattern's `excludePattern` (`process.env`, `os.environ`, `env.`, `getenv`). The rest of the line does not count, so an env reference elsewhere in a one-line write excuses nothing.
- **The value rule has no exemption.** A match that ends in a quote has a value, the text between its first quote and that last one, and every match is a literal, whichever quote closes it and whatever its value starts with or looks like: a double-quoted `"$DB_PASSWORD"`, `"${DB_PASSWORD}"` or `"$(cat …)"` that the shell would expand, a single-quoted `'$…'`, a value that holds the other quote character (`"hunter2hunter2'x"`), a value that starts with a space, a path. A command is read as the file check has always read a file. Each exemption would be a place where a real credential could pass, so the check has none and accepts the false blocks they would remove (listed, with a route for each, in `.claude/references/hook-troubleshooting.md`).
- **A dropped match never hides one after it.** Matches can overlap: one that its exclusion drops can run into an assignment after it (`const a = "password: " + process.env.X; const password = "…"`), and `grep -o` reads on after the end of each match it reports. So for each pattern one `grep -o` lists the matches on the lines it matches and one more `grep` tests them against the exclusion; any match left blocks. When every match was dropped, the scan re-reads only inside the dropped matches: it finds each on its line, collects the places inside it where another match can start (each occurrence of one of the pattern's triggers after its first character; for a pattern with a leading boundary, one character earlier), reads at most 512 characters from each place with one more `grep -o`, and tests what it finds against the exclusion. Every real match of a shipped pattern fits in 512 characters: the longest token, an OpenAI project key, is about 170, and a quoted password, key or secret fits with a value of up to about 480. One re-read is enough, since a match that starts inside a re-read one starts inside the same dropped match or after it, where the first `grep -o` read. A pattern with triggers therefore starts at most five processes, however many matches it drops, and the work grows with the line and the inside of its dropped matches, not with the triggers elsewhere on it. A pattern without usable triggers (see the fast path), or one that holds an anchor (`$`, `\b`, `\B`, `\<`, `\>`, and GNU grep's `` \` `` and `\'`: its match text can stand earlier on the line without matching there, so the text alone does not place it), is read line by line instead, again from one character past the start of each dropped match, at two processes per match. Inside one dropped match the walk over its trigger occurrences grows with the square of that match's length: a single dropped match of 40 KB takes about 7.5 s on Windows, inside Claude Code's 600 s default.
- **The fast path.** Each pattern brings its own trigger strings, read from the pattern itself: its leading literal, or that of each alternative of its leading group, after a leading `(^|[^A-Za-z0-9])` boundary (for the defaults `password`, `passwd`, `pwd`, `api`, `apikey`, `secret`, `token`, `AKIA` and `sk-`). A command that holds none of them, case aside and with continuations joined, holds no match, so the scan ends there without starting `sed` or `grep`. A pattern whose triggers cannot be read that way, or are shorter than three characters (`[0-9a-f]{40}`), sends every command through the whole scan. So does a trigger that is not a plain literal (it holds an ERE operator or a backslash): the literal was not found, and the fast path never skips a pattern on a trigger no command can hold. A literal also ends at a quote or a backtick, and a trigger holding one sends its pattern to the whole scan: the views undo quote escaping, so a view could hold such a trigger while the command as written does not (a JSON-key pattern, `"password"…`, on an escaped command). Before each scan a self-test reads fixed patterns with fixed answers (`AKIA[0-9A-Z]{16}` gives `AKIA`, a group gives each alternative's literal, `?`, `*` and `{0,…}` drop the last character, a leading quote gives no trigger); any other answer means no pattern's triggers are used for that call. The leading literal is read one character at a time, each compared with quoted literals, never through a bracket expression: bash before 5.3 read the bracket expression that once did this (`[][.()*+?{}|^$\\]`, whose `[.` opens a collating symbol it never closes) as literal text, so on bash 5.2 every pattern with a bracket kept its whole text as its trigger and was never scanned (found on a Raspberry Pi, 2026-11-17). `BASH_COMPAT` does not bring back an older bash's bracket parsing, so such a difference shows only on that bash.
- **The reason** names the pattern and shows the match with its value replaced by its length: `api_key = "<24 chars>"`, or for a token its first three characters after any boundary character and a length, `AKI<17 chars>`, `sk-<29 chars>`. Every shipped token pattern starts with a fixed prefix of three characters or more, so no character of a key or a value appears.
- **Errors block.** The scan runs in a subshell, and a scan that cannot run blocks the command. "ff.config.json could not be parsed" (jq cannot read `ff.config.json`) and "ff.config.json has the wrong shape for credentialPatterns" block every Bash, PowerShell and Monitor call until fixed, and every write that `pre-write-validate.sh` scans; only the project's own `ff.config.json` can still be written, so that it can be repaired, unless meta mode is on or it is a link to a record under `.ff/`. A pattern or exclusion that `grep -E` rejects blocks the commands that could hold a credential (and every write that is scanned, for a pattern), and the reason says so: those that hold one of the patterns' trigger strings (every command, when a pattern's parentheses or brackets do not pair and the fast path cannot read it); a rejected exclusion surfaces on the commands its pattern matches.

The guard that Feature Factory's port installs for Codex and agy (`ff-guard.sh`, which `ff-hook-adapter.sh` runs on every shell command and file write, in every repository; see the toolkit checkout’s ports guide) shares the scan. Its `bash` mode scans the command text with the same three views before its git checks. Its `write` mode runs the same matching on the file content, without the views (the value rule with no exemption, the exclusion per match, the re-read inside dropped matches, the fast path; errors block), after its exemptions for tests, docs, env files and dependencies. Its patterns, `ff-guard-credentials.json`, are `credentialPatterns` plus the port's extras (GitHub and Slack tokens, `sk-` keys that contain `_` or `-`, private-key headers, a broader secret-or-token assignment), always matched case-insensitively. A pattern file that is missing, empty or not a list, or a payload that jq cannot read, blocks every call the guard checks; so does a pattern that still holds `(?:` or `\s` after jq's rewrite, since `grep -E` never matches a `(?:` group and says nothing; a pattern that `grep -E` rejects blocks as in Claude Code's scan. In a Feature Factory project the adapter runs the project's own `pre-bash-validate.sh` as well, so a Codex or agy command there goes through both scans. In the toolkit checkout, `scripts/ff-agents-install.sh --doctor` probes the installed guard with an invented credential for each pattern the checkout ships, by name, once written by a shell command and once as a file write, and fails a pattern's line unless both are blocked for that pattern; a shipped pattern with no probe fails too.

### What the Check Does Not Stop

It closes the plain route: a secret spelled out in the command that writes it. It does not see:

- encoded content: PowerShell `-EncodedCommand`, base64 or hex pipelines, `[char]` arithmetic, quotes written as `\x22` or `\042`, cmd's `^"`;
- a value assembled at run time: string concatenation, or a value held in a neutrally named variable, even when the variable is set in the same command;
- an unquoted value after a keyword (`PASSWORD=<value> some-command`): the keyword patterns need quotes (the token patterns, such as `AKIA…` and `ghp_…`, do not);
- a credential whose match is longer than 512 characters and starts inside a match that its exclusion drops: the re-read covers 512 characters from each place (no shipped pattern's real match is that long, though a long token in a `token = "…"` assignment could be);
- a script written elsewhere and then run, a file copied from an exempt path (a test fixture) or from outside the repository, a patch applied from a file, a download, a generator or a package manager;
- tools that run commands or write files without passing through these hooks: the desktop app's terminal tool, MCP tools such as Desktop Commander's, and any Codex or agy tool other than the shell and the file tools;
- for Claude Code, credentials with no fixed beginning (an AWS secret, a token of bare hex digits, typed passwords) when not matching a project pattern, and upper-case names such as `API_KEY` in its case-sensitive file check;
- a quoted key (`"password": "…"`, JSON style): the closing quote sits between the keyword and the separator, so no pattern matches, for any CLI, in files or commands.

It stops an agent from hardcoding a secret by accident with the shell; it is not a sandbox against an agent that hides one.

### What It Costs per Call

Measured on Windows (Git Bash), where every program start costs 35 to 65 ms and every `$(…)` or pipeline stage about 30 ms. A Claude Code Bash or PowerShell call costs about 1.2 to 1.4 s in `pre-bash-validate.sh`. About 0.2 s of that is the credential check: on a command with none of the triggers, only the pattern read (`jq`, `tr`, `sed`); a command with a trigger adds the views and a `grep`. The rest is checks already in the hook: the hook command's own `bash -c` and `git rev-parse` (about 0.15 s), the payload read (`cat`, `jq`; 0.15 s), its setup (`dirname`, and a second `git rev-parse` in the config reader; 0.13 s), the five `echo | grep` git checks (0.36 s) and the deploy check's `jq` (0.09 s). A PowerShell call paid none of it before its matcher was added. The Codex and agy guard is back to `main`'s speed on a command without a trigger (about 0.65 s per shell command), and its write check, which started a `sed` and a `grep` per pattern, now costs about 0.4 s instead of about 2.3 s. A rewrite of `pre-bash-validate.sh`'s existing checks with bash builtins follows as its own change.

Speed is part of the check. Claude Code lets a `PreToolUse` call through when its command hook times out (600 s by default; `settings.json` sets no timeout) or exits with anything but 2, unless the hook sets `onFailure: "block"` <!-- verified: code.claude.com/docs/en/hooks 2026-11-17 -->, and Codex lets a call through when its hook fails (the installer gives its hook 600 s) <!-- UNVERIFIED: that Codex treats a timed-out hook like a failed one is inferred from its handling of a failed hook, not read in its docs -->, so a scan that ran past the timeout would let through what it is meant to stop. The scan's time grows with the text, not with how often a trigger repeats on a line, since the re-read covers only the inside of dropped matches. On Windows, a 6.4 KB command line of 1,600 `pwd` words after an excluded match takes about 2 s in the guard and in `pre-bash-validate.sh`, a 22 KB minified-style line written as a file about 1 s, and a password that an excluded match hides on such a line still blocks in about 2 s; the test suites hold each case to 10 s on Windows and 15 s elsewhere. A project's own pattern with no usable trigger costs more (one that starts with a bracket, a class or an anchor, or whose leading literal is shorter than three characters): every command takes the whole scan, and its matches are read line by line, two processes per match. A pattern that holds an anchor (`$`, `\b`) is read line by line too, though its triggers still clear the commands that lack them. No shipped pattern is of either kind.

## Commit-Time Checks (`commit-check.sh`)

`commit-check.sh` holds the commit-time checks shared by `pre-bash-validate.sh` and git's `prepare-commit-msg` hook. Turn the git hook on or off per clone with `bash .claude/hooks/commit-check.sh install`, `uninstall`, and `status` (it writes one stub at `git rev-parse --git-path hooks`/prepare-commit-msg and leaves existing hooks and `core.hooksPath` untouched). An update of the project doesn't change the installed stub: `status` names an older one, and `install` replaces it.

- **Sessions, people, and guard overrides:** In git's hook, a Claude Code session (`CLAUDECODE=1`) is refused on findings; a person (without `CLAUDECODE=1`) is told the same reason and the commit proceeds. `SKIP_COVERAGE_CHECK` never counts in front of a command and is ignored by git's hook in a session (a person makes that commit in a terminal); exported `SKIP_COVERAGE_CHECK=true` lifts only the bash guard's finding (deleted tests, coverage regression, or unreadable coverage report/baseline, emitting a notice and logging `bypass_used` with `caller: "guard"`, while remaining checks still run). `SKIP_PATH_CHECK=true`, `SKIP_CREDENTIAL_SCAN=true`, `SKIP_TSC_CHECK=true`, and `SKIP_META_HOOK_CHECK=true` (and `SKIP_PENDING_ACTIONS=true` or `1` in the bash guard) lift their findings either exported or in a plain assignment prefix directly in front of `git commit` (the last assignment wins over exported values; prefixes naming `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_INDEX_FILE`, or `GIT_OBJECT_DIRECTORY` are left to git's hook). In both callers, each lifted finding emits one `bypass_used` event (`check`, `tier`, `head`, `reason`, `mechanism`, plus `caller: "guard"` for the bash guard; hook events keep their fields without `caller`), without commit text or credential values. In the bash guard, `commit-check.sh` prints its notices itself and the bash guard passes them on; pending actions, deployment warnings and the pipeline go through `ff_notice`. When git's hook is installed, a tier 2 override leaves two events (one from each caller) only when both callers see and lift the same finding and git's hook finishes its checks (a commit that git's hook refuses for something else leaves the guard's event alone); a finding first staged by `SKIP_PATH_CHECK=true git commit -a`, `git commit PATH`, or `git add` on an earlier line is seen only by git's hook and produces only the hook event, and none when the hook then refuses the commit for something else; documentation actions (`SKIP_PENDING_ACTIONS`) exist only in the guard and leave one event; inline `ff-allow-credential` leaves its event in git's hook only. Git's hook runs only on commits where git invokes `prepare-commit-msg` (see "Ways past the hook" below). If an event cannot be logged, one line on stderr names the finding and the call proceeds. Anything else that cannot be judged (a failed git read or grep search, missing `jq`, unreadable `ff.config.json`, invalid `credentialPatterns` or rejected pattern/exclusion, missing or damaged helper, or unreadable git local env vars) refuses sessions and the guard with no `SKIP_*` override, and tells a person once while logging `unreadable`.
- **What stops and what tells:** Refused is a new or changed link that points outside the repository or to a file that git ignores, one that git itself ignores, and one named `node_modules` or `dist`; a link whose target isn't in the commit is a note. Link exceptions: an ignored file that git tracks passes without a word, a target below a submodule passes without a word (what lies inside the submodule isn't looked at), and a target that goes through another link in the index draws a note without being reckoned further. The ignore rules are those in the folder, so a `.gitignore` that is staged in part can differ from the commit. Also blocking: deleted test files matching `*.test.{js,ts,py}` or `*.spec.{js,ts,py}`, coverage regression (baseline and report both there, a metric down by more than two points), hardcoded local paths (file and line only, never the line text), staged credentials (added lines of non-exempt files including `.env` and `.env.*` other than `.env.example`/`.env.sample`, using `credentialPatterns` of the `ff.config.json` in the git index, or of the one in the folder when git does not hold the file or holds a link in its place, followed by the 15 built-in key forms in exact case in every project with the hooks, whatever its list holds — skipping any form name defined in the project rows read above; project patterns are case-insensitive unless a pattern holds a capital letter outside `[...]` brackets; leaves out one repeated character, values containing `EXAMPLE`, `REPLACE_ME`, or `CHANGE_ME` with or without underscore, `<...>` placeholders, and bare variable references `{{ ... }}`/`${{ ... }}`/`${NAME}`/`$NAME`; prints file, line and pattern name(s) grouped per line for at most ten lines, never the line or match; false positives use `ff-allow-credential` on the line, `SKIP_CREDENTIAL_SCAN=true`, or a same-named row in `credentialPatterns` to replace a built-in form, naming both if a value fits two rows), meta-only registered hook scripts (a pattern with brackets like `lint-[0-9].sh` is taken as a name: a script that only it reaches is not looked at), a configured `typeCheck.command` exiting non-zero (any language; heading names `typeCheck.command in ff.config.json, status N`, never printing the command text; what the compiler says is passed on as it is, so it can print a value that stands in the source), and built-in `tsc` printing `error TS` block sessions and the bash guard (`SKIP_TSC_CHECK=true` overrides configured type checks and built-in `tsc`). Ephemeral branch names and `.meta/` references write warnings only to stderr (shown by git's hook; not returned in bash guard `systemMessage` / `additionalContext` on exit 0). Non-blocking built-in type-check failures (`go vet ./...`, `mypy .`, `cargo check`, and built-in `tsc` without `error TS`) write to stderr in git's hook and return a hook notice (`systemMessage` / `additionalContext`, or stderr before a later refusal) in the bash guard.
- **What is judged (and what the three credential checks cover):** Symlinks, deleted tests, hardcoded local paths, staged credentials, meta-only registered hook scripts, and the `.meta/` warning read the git index (`GIT_INDEX_FILE`), unaffected by external diff, textconv, forced color, `diff.relative`, `diff.noprefix`, `diff.mnemonicPrefix`, or pathspec modes; a file marked `-diff` whose staged blob has no NUL in its first 8,000 bytes is re-diffed with `--text`; one with a NUL there is a binary and is not read. Across all three credential checks: `pre-write-validate.sh` scans file writes (with shared test/doc/env-example/`node_modules` exemptions plus `.env*`, and its own extra check on Markdown for quoted 32-digit hex values); `pre-bash-validate.sh` scans shell command text; `commit-check.sh` scans staged diffs (shared exemptions, scanning `.env` and `.env.*`). Without git's hook, nothing sees what a commit brings in after the bash guard has looked at the index (`git commit -a`, `git commit PATH`, a `git add` on an earlier line of the same command), or a commit in a form that the guard does not recognise. None of the three sees existing history or a credential that no pattern describes. Coverage reads the report on disk (`.coverage-baseline.json` and `coverage/coverage-summary.json`), and the type check reads the working folder (with git's local env vars unset in the hook, and the environment untouched in the guard). Operations that take over existing commits (`merge`, `pull`, `cherry-pick`, `revert`, `rebase`, `am`) pass unless `--continue` ends a resolved conflict.
- **Ways past the hook:** `git -c core.hooksPath=/dev/null commit`, `git config core.hooksPath`, `GIT_CONFIG_*`, or moving/deleting the stub (covered by the bash guard where it recognises the command); `commit-tree`, `update-ref`, or another git library; a clone without the hook installed or GitHub's web UI; unsetting `CLAUDECODE`; `rebase --exec 'exec git commit -n'` (whose parent is the rebase); `rebase --apply` after a conflict or `git am` (git runs no `prepare-commit-msg` hook); `git revert` removing a test; and `cherry-pick` or `merge` of an unjudged commit from outside.
- **Platform coverage:** Tried on Linux (git 2.43). On macOS 26 (bash 3.2, git 2.56) 971 of the 974 cases of its suite passed; one of the other three was the awk line in `.claude/references/hook-troubleshooting.md`, "On macOS", one is `rebase --exec` with `exec git commit`, and one, an exported `errexit` in the shell that commits, is mended and tried on Linux with bash as `/bin/sh`, not yet on a Mac. Not tried on Git Bash.

## Commit Checklist

On every `git commit`, the hook displays a reminder checklist:
- Updated `.meta/todo.md`?
- Captured learnings in `.claude/learnings.md`?
- Design decision documented if architectural?

## Bypass Governance

Hook bypasses are tiered by risk. See `.claude/rules/bypass-governance.md` for the full reference.

**Tier 1 -- Require user confirmation before use (never count in front of a shell command):**
- `CLAUDE_ALLOW_PRODUCTION_WRITE` -- Meta-mode isolation (pre-write; exported in Claude Code's environment; logs `meta_write`)
- `SKIP_PIPELINE_GATE` -- Pipeline enforcement (`may-write`/`may-commit` in block mode, logs `pipeline`) and TDD requirement for new source files (pre-write, logs `pipeline_new_file`); exported in Claude Code's environment
- `SKIP_COVERAGE_CHECK` -- Coverage regression, unreadable coverage report/baseline, and test deletion (exported lifts bash guard only; git's hook ignores it in a session — a person makes the commit in a terminal)

**Tier 2 -- Autonomous, logged to events.jsonl:**
- Commit prefix or exported: `SKIP_TSC_CHECK` (any configured `typeCheck.command` or built-in `tsc`), `SKIP_PENDING_ACTIONS` (guard only; accepts `true` or `1`), `SKIP_META_HOOK_CHECK`, `SKIP_PATH_CHECK`, `SKIP_CREDENTIAL_SCAN` (and inline `ff-allow-credential`, logged in git's hook only)
- Exported in Claude Code's environment only: `SKIP_LEARNINGS_GUARD` (pre-write; logs `learnings`)

Every variable override that lets a finding through emits a notice and logs a `bypass_used` event for audit; a variable that changes nothing leaves neither. The inline `ff-allow-credential` mark prints on stderr and leaves an event in git's hook only. Full table: `.claude/references/hook-troubleshooting.md`.

## Failed Bash Commands (`post-bash-failure.sh`)

When a Bash command fails or is interrupted, Claude Code fires `PostToolUseFailure` rather than `PostToolUse`. `post-bash-failure.sh` increments the same session `.tool-calls` counter and emits `bash_command` (plus `test_run` using the same test-command pattern as `post-bash.sh`) with `"result": "failed"`, or `"result": "interrupted"` when `is_interrupt` is true. It never announces deployments, sends desktop notifications, runs `flywheel-doc-check.sh`, or emits `deploy` or `fetch` events.

- **Success convention and legacy logs:** Missing `result` on a `bash_command` or `test_run` row is the current `PostToolUse` (`post-bash.sh`) convention for exit-zero commands; explicit legacy `exit_code` fields on older logs are preserved by `scripts/query-events.sh failures`.
- **Whole-command status only:** `result` reflects the status of the whole shell command as the client reports it (for example, without pipefail, `npm test | tail` succeeds when `tail` exits 0), not individual test outcomes.
- **Existing projects:** The installer keeps your `.claude/settings.json` even with `--force`. It prints missing registrations. To enable `post-bash-failure.sh`, merge this block under `.hooks` if missing.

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

## Team Gates (`task-completed-check.sh`, `teammate-idle-check.sh`)

Both hooks are **off by default** (`teamGates.enabled: false` in `ff.config.json`) and exit `0` silently without loading helpers or running `git`. Turning them on requires two settings:

1. `"teamGates": { "enabled": true, "timeoutSeconds": 480 }` in `ff.config.json` (only JSON `true` turns it on; `timeoutSeconds` accepts whole numbers `1`–`540`, else `480`).
2. `"CLAUDE_CODE_ENABLE_TODO_TOOLS": "1"` in `.claude/settings.json` under `"env"` (shipped settings leave it unset; without it, current models omit task tools and `TaskCompleted` never fires).

- **Behavior:** `task-completed-check.sh` reads `task_description` for a standalone `phase: red` or `phase: green` line (any case). Unmarked tasks run no commands and complete with a one-line `systemMessage`. Marked tasks run `testing.command` (and `linting.command` for `green`) in the caller's checkout/worktree (falling back to the project's `ff.config.json` if the worktree has none) with a shared `timeoutSeconds` process-group budget. On a test or lint refusal it exits `2` with the last 15 lines of output; on the 3rd consecutive refusal for the same `(session_id, task_id)` — or whenever a task cannot be judged (bad payload, both phases, a missing, placeholder or unparseable command, a missing or placeholder `package.json` script (what such a script holds is not parsed: only its status and output count), bad `cwd`, timeout, exit `124`/`>=126`, or `pytest` `2`–`6`) — it exits `0` with `{"decision":"block","reason":...,"continue":false,"stopReason":...}` so the teammate stops retrying and tells the lead. `teammate-idle-check.sh` delegates only to `flywheel-doc-check.sh`.
- **What it does not check & limits:** Does not check changed tests, coverage thresholds, or credentials (`ff-change.sh`, `commit-check.sh`, and the deploy gate judge changed tests and coverage on the real change; the write guard `pre-write-validate.sh` and bash guard `pre-bash-validate.sh` scan file writes and shell commands for credentials, and `commit-check.sh` scans the staged lines). A non-zero exit does not prove failure for the right reason; a child process that creates its own process group is not killed on timeout (output descriptors are isolated so the hook still exits); only the caller's `cwd` checkout is visible.
- **Cost:** Runs the full configured test command (and lint for `green`) on every marked task.
- **Live team status:** Seen with a real team on Claude Code 2.1.357 (interactive session, one Sonnet teammate): a red task was refused while the tests passed and a green one while they failed, each completed after the repair; with tests over the limit TaskUpdate was refused with the reason, and at the end of its turn the teammate went idle with the task in progress. A task that stays in progress costs a run of the test command at every end of a turn. Teammates need an interactive session: under `claude -p` a named agent is an ordinary subagent without the task tools.

## Hook Scripts Location

All hook scripts are in `.claude/hooks/` and can be modified to adjust behavior.

## Plan Archival

On every Stop (Claude finished responding), `archive-plan.sh` archives the active plan file, once per plan version.

**Environment-aware archival:**

| Environment | Writes To | Purpose |
|-------------|-----------|---------|
| Meta-development (`.meta/` exists) | `.meta/plans/` | Local plans (gitignored) |
| Shipped product (no `.meta/`) | `.claude/archive/plans/` | User plans, in .gitignore (`git add -f` keeps one) |

**What gets archived:**
- Plans modified within the last hour (likely from current session)
- Plan content with added metadata header (timestamp, branch, project, source)
- Descriptive filename: `YYYY-MM-DD-HHMMSS-plan-title-slug.md`

**Metadata captured:**
```yaml
archived: 2026-02-01T15:30:45-08:00
branch: main
project: feature-factory
source: ~/.claude/plans/deep-nibbling-castle.md
title: Plan Title From First Heading
```
