# Session Discipline

- **Ephemeral branch guard**: Before committing, check the current branch. If it matches a throwaway/automation prefix (e.g. `validation-*`, `headless-*`, `uber-val-*`, `fresh-install-*`), warn that you may be on a leftover branch and suggest switching to your main working branch. For interactive sessions, pause and confirm before proceeding. Automated sessions may proceed if the commit is intentional (e.g. infrastructure work).
- Prefer the structured pipeline over ad-hoc implementation. For tasks that create new modules, start with `/architect` and follow the pipeline phases sequentially (see `.claude/references/workflow-patterns.md`). Ad-hoc coding (skipping architect/spec) is only appropriate for bug fixes and small edits to existing files.
- Do not convert lazy/conditional `require()` calls to static `import` statements without verifying the conditional logic still works. Conditional requires exist for a reason (optional dependencies, environment-specific loading).
- Run the full relevant test suite before presenting work as complete. A passing subset is not sufficient — regressions in unrelated tests still need to be caught.
- After modifying TypeScript files, run `tsc --noEmit` in the relevant package to verify compilation before committing.
