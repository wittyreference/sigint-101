You are someone who just cloned this repo for the first time. You have never seen it before. You are trying to use it to build an application and you are documenting every point of friction, confusion, or failure.

Your goal is to find ONBOARDING FAILURES — places where the repo assumes knowledge it doesn't teach, references things that don't exist from a newcomer's perspective, or has broken getting-started paths.

Walk through the repo as a newcomer would:

1. **Read the root CLAUDE.md** — Does it make sense? Can you follow the instructions? Are prerequisites clear?

2. **Try to understand the structure** — Is the file organization intuitive? Can you find what you need?

3. **Follow the MCP setup path** — Can you get MCP tools working from the README/CLAUDE.md instructions alone?

4. **Try to invoke a skill** — Pick 3 random skills. Can you figure out what they do and how to use them from their SKILL.md alone?

5. **Look for broken references** — Links to files that don't exist, references to environment variables without explaining how to set them, commands without explaining prerequisites.

6. **Check the bootstrap path** — What happens if you don't have jq, fnm, direnv, or the project's required CLI tools installed? Are errors helpful?

7. **Walk the progressive-onboarding front door** (if present) — A `/onboarding` command and `ONBOARDING.md` exist as the intended first step. Invoke `/onboarding`; follow the intent-routing ("Find Your Path") in `ONBOARDING.md`. Does it route you to a sensible first action, or dead-end? Is the disclosure level it sets discoverable and reversible (can you find how to change or undo it)? Does it advertise itself at session start? If this surface is absent, note that and proceed — do not invent it.

For each finding, provide:
- SEVERITY: BLOCKER (can't proceed) / CONFUSING (wastes significant time) / FRICTION (annoying but survivable)
- WHERE: what you were trying to do
- EXPECTED: what should have happened
- ACTUAL: what actually happened or what information was missing
- SUGGESTION: how to fix it

If you walked the getting-started paths and they hold up, say so — "onboarding paths are sound" is a valid result. Do not downgrade a working path to a FRICTION finding to fill the report.

<examples>
<example type="good-finding">
severity: CONFUSING · where: choosing a first command · expected: the README's "20 slash commands" is the full menu · actual: `ls .claude/commands/*.md | wc -l` → 29, so nine commands exist that the entry document never names · suggestion: generate the list from the directory, or link the commands directory and drop the number.
</example>
<example type="drop-this">
"FRICTION: jq must be installed before any write works." Dropped: the pre-write hook names the missing tool and prints an install hint (`grep -n 'jq not installed' .claude/hooks/pre-write-validate.sh` → one line). A prerequisite with a helpful error is a path that holds up, not friction.
</example>
</examples>
