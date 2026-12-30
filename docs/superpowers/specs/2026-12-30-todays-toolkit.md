<!-- ABOUTME: What has to hold after this repository got today's Feature Factory: the criteria of the recorded plan, one by one. -->
<!-- ABOUTME: The plan with its reasons and the reading against it stands in .ff/changes/todays-toolkit-*/. -->

# Today's Feature Factory in this repository

## Acceptance Criteria
- [ ] A session reads a note when a written source file lacks its two-line header, and none when `fileHeaders.enabled` is false.
- [ ] A new source file without a test, and a new test file without its header, are warned of; a new source file without its header is refused.
- [ ] A password in a file, a forced push to main, `--no-verify` and a private path in staged lines are refused.
- [ ] In a session a commit is checked however it is written, `cd DIR && git commit` too; a clean commit, an amend, a merge and a rebase go through.
- [ ] A person's commit, and one in a tree without the checker, goes through without a word and without jq.
- [ ] The three identity hooks and `worktree-gate.sh` work as before.
- [ ] `/push` and `/ship` merge by squash alone.
- [ ] CLAUDE.md, `.claude/learnings.md` and `.claude/rules/worktree-invariants.md` keep what stood in them.
- [ ] No private name, address or home folder comes into the public files.
- [ ] The course, its lessons and its updater don't change.
