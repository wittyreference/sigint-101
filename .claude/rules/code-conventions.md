---
paths:
  - "src/**"
  - "lib/**"
  - "scripts/**"
  - "__tests__/**"
  - "*.js"
  - "*.ts"
---

# Code Conventions

- CRITICAL: NEVER USE --no-verify WHEN COMMITTING CODE
- When modifying code, match the style and formatting of surrounding code, even if it differs from standard style guides. Consistency within a file is more important than strict adherence to external standards.
- NEVER remove code comments unless you can prove that they are actively false. Comments are important documentation and should be preserved even if they seem redundant or unnecessary to you.
- All **source code** files (`.js`, `.ts`, `.py`, `.sh`, etc.) should start with a brief 2-line comment explaining what the file does. Each line of the comment should start with the string "ABOUTME: " commented out in whatever the file's comment syntax is, to make it easy to grep for. **Do NOT add ABOUTME comments to Markdown files** — slash commands, SKILL.md files, and reference docs use YAML frontmatter (`description:` field) for their summary instead. An HTML comment placed before the frontmatter `---` opener appears verbatim in autocomplete/skill listings, which is the bug ABOUTME exists to avoid.
- When writing comments, avoid referring to temporal context about refactors or recent changes. Comments should be evergreen and describe the code as it is, not how it evolved or was recently changed.
- NEVER implement a simulated backend, fake API, or stub server for testing or demos. Test against real services and APIs, never simulated environments. Note: unit-test doubles (mocks/stubs/spies used to isolate the unit under test) are standard and required — they are NOT what this rule prohibits.
- YOU MUST NEVER throw away an old implementation and rewrite without explicit permission from the user.
- NEVER name things as 'improved' or 'new' or 'enhanced', etc. Code naming should be evergreen. What is new today will be "old" someday.
- Commit your work regularly using git. Commit whenever you complete an atomic unit of functionality — a discrete feature, bug fix, or substantial logical chunk — regardless of how many files changed. Each commit should represent a coherent, working state. Write clear, descriptive commit messages in imperative mood. Don't wait until everything is done; commit incrementally as you complete meaningful pieces.
- **LLM velocity trap**: AI tools can produce plausible-looking code faster than anyone can evaluate it, locking you into an approach that conceals subtle problems. The pipeline enforcement, TDD mandate, and "smallest reasonable changes" principle exist to counteract this — they force validation checkpoints before momentum builds. When you feel the urge to skip ahead, that's the trap working.
