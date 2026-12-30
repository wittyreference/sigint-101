# CLAUDE.md — SIGINT 101 working agreement

A self-contained, touch-screen, learn-by-doing SIGINT course that takes a beginner to competent
signals-intelligence fundamentals by driving the real radios of a SpecFive Nomad 2 Recon paired
with a Flipper Zero.

Authoritative detail lives in the owner's private plan (kept outside this repository) and
`STATUS.md` (living state). This file is the lean agreement; when they disagree, the plan wins.

## Dev pipeline

Every feature moves through: **architect -> spec -> test-gen -> dev -> review -> test -> docs**
(slash commands of the same name). Work one feature/module per worktree.

**TDD is non-negotiable** for any code with logic:
1. Write the failing test first (`tests/test_<module>.py`).
2. Run it; watch it fail for the *right* reason.
3. Write the minimal code to make it pass.
4. Refactor green. Never edit a test to fit a bug.

- **Acceptance gate:** `make selftest` (`pytest --cov=sigint101 --cov-fail-under=80`) green with
  **pristine output** — no warnings, no stray prints. Lint clean: `make lint` (`ruff check .`).
- HIL (hardware-in-the-loop) steps are "done" only when the real run is observed on the real
  target and its output/artifact is captured back into the repo.

## Code conventions

- **ABOUTME:** every `.py` starts with exactly two comment lines:
  ```python
  # ABOUTME: <what this file does>
  # ABOUTME: <key behavior or context>
  ```
  (Enforced by the pre-write hook; `.py` only, source files.)
- **Test naming:** `tests/test_<module>.py`.
- Smallest change that works. Match surrounding style. Keep comments; use evergreen names (never
  `new`/`improved`/`enhanced`). No fake/mock mode in the product — real code only; test doubles
  live at hardware/app boundaries, never as proof.
- Layout: `sigint101/` (FastAPI console, lesson engine, hardware probe), `lesson_packs/` (one file
  per lesson), `tests/` (unit, integration, e2e).

## Capability posture (D16 — no artificial gates)

The recipient is an experienced ethical hacker, new to radio but not to ethics. The device is a
capable instrument, not a locked toy.

- **Enable the full hardware:** transmit, LoRa/Meshtastic, active scanning, every band the radios
  reach. No call-sign gate, no fail-closed questionnaire, no "you can't use LoRa" wall.
- **No legal content in the course.** Legal responsibility lives only in `LEGAL-NOTICE.md`; the
  course teaches radio craft and ships the official Technician exam question pool as study material,
  not a lockout.
- **The one retained guard** is a **non-blocking antenna-before-TX hardware-protection warning**
  (so the LoRa PA is never keyed into an open jack). It protects the gift, not a usage gate.

## RF & teaching invariants (never violate)

- **Never render invented signal.** The canvas waterfall draws **one pixel per `rtl_power` bin** —
  no interpolation, no synthetic fill. If there is no signal, show the empty band honestly.
- **The hardware probe is no-mock.** It detects a real RTL-SDR or admits it can't find one. It
  never fakes a device.
- **Recorded walkthroughs are labelled "replay"** and mint **no reception badge**.
- **Badges only for real receptions with provenance** (an `events`-logged reception). Offline/
  recorded earn a visibly different "replay/seen" mark — that distinction is itself the lesson.
- **Counter-surveillance honesty:** "no alert never means no camera." A heuristic can't prove
  catcher vs. a new legit tower. Teach the epistemics; never imply false certainty.

## Touch UI constraints

- Fixed **800x480**; one task per screen; **Back always visible**.
- Touch targets **72-80 px**; body text **>=18-20 px**.
- Three themes: **dark / sunlight / red-night**.
- **Keyboard-free prediction input** (tap + long-press; no on-screen keyboard for the predict gate).

## Infra & workflow

- **Dev runs on the droplet** (D14). The owner's lab boxes (a Nomad for the SDR, a Pi for the
  Flipper) are **acceptance-test targets only**, reached over SSH — never dev hosts. No Claude
  session runs on the Pis; the droplet runs the hardware command remotely and captures the
  output back.
- **All repo edits go through linked worktrees.** The global pre-write hook blocks writes to the
  main checkout. Create a worktree, edit there, commit there, then remove it from main.
- **Stage files by name** — never `git add -A`.
- **Never `--no-verify`.** Fix what a commit hook flags; never bypass by rewriting history.
- **Merge with `--squash`, not `--merge`** — a GitHub-side merge commit stamps the account's
  primary email and bypasses the local identity hook; squash keeps the committed author.
- Self-learning ledger: append non-obvious findings to `.claude/learnings.md` as you hit them;
  grep it during `architect`/`spec` so the fleet doesn't repeat mistakes.
  When you are corrected, find the earliest cheap check that would have caught it.

## Project facts

- **Repo:** github.com/wittyreference/sigint-101 (public, MIT). Nothing personal to MC committed.
- **Git identity:** wittyreference <7786644+wittyreference@users.noreply.github.com>. Check `git config user.name` and
  `git config user.email` before your first commit each session; if it differs, stop and say so.
- **Plan:** the owner's private plan, kept outside this repository (authoritative detail).
- **Living state:** `STATUS.md` (NEXT ACTION first, then done, blockers). Keep it true after every
  merge or push.
- **Stack:** FastAPI + Jinja2 + polling JS + offline CSS + SQLite progress + append-only JSONL
  events, on a Pi 4 / Bookworm / aarch64 board (Chromium `--kiosk`).
- **Hand-over:** 2026-12-09.

## Corrections

- When a decision needs MC, **ask ONE focused question at a time** and act on the answer — not a
  multi-option menu dump. (Session 2026-10-26.)
- **Be autonomous: don't hand back checks or wait.** Finish the phase, move to the next thing, and
  only pause for what genuinely NEEDS MC's input (taste, a physical/hardware step, an irreversible
  action). This reinforces the global "do it without asking" rule. (Session 2026-10-26.)
  - **Sharpened 2026-10-29:** never gate a reversible build step by asking "should I start / build /
    go?" — just do it and report. Default to **subagent-heavy** execution: fan research and
    independent chunks out to subagents. Ending a turn with "Want me to go?" is the exact ping-pong
    MC called out. One unavoidable tap remains (EnterWorktree); flag it, then stay heads-down.
- **The reference Nomad is the WORKING HIL target**; the owner's second Nomad is the deaf one
  (busted RX antenna). Don't conflate them. (Session 2026-10-26.)
- **Lesson copy ALWAYS shrinks to fit the fixed 800x480 — never scroll, never ask.** When a stage
  overflows (the Next/Commit button pushed past 480px), trim the prose and the concept banner until
  it fits; do not add scrolling and do not ask scroll-vs-trim — the answer is always trim. Fit at
  800x480 is a required check in every lesson's HIL. (Session 2026-10-29.)
- **Don't stop to checkpoint mid-build.** Once a plan or phase is approved, execute straight through
  the whole build — review → integrate → HIL → ship — without pausing to report progress or to say
  "proceeding next" between sub-steps. MC resumes from STATUS, not from mid-session checkpoints, so a
  milestone report belongs at the END of the build or on a real blocker, never at every phase
  boundary. This sharpens the autonomy rule above. (Session 2026-10-30: "Quit stopping bro".)
- **Render-verify a UI change at 800x480 before calling it fixed.** Logic is TDD'd (pytest/node),
  but layout/scroll/fit is proven only by actually rendering it — a backend-only check (the route
  works, the button is in the HTML) is NOT verification of a UI fix. Use the headless-chromium
  render-assert (scratchpad `flipper/render_scroll.py`; wire it into the repo) to measure
  scrollability, clipping and button position. (Session 2026-11-01: shipped an "Explain scroll fix"
  verified only on the backend; it was still broken on the panel.)
- **Reading/reveal stages and the home grid SCROLL; interactive controls still fit without
  scrolling — refines the trim-to-fit rule above.** Instrument/predict stages keep trim-to-fit (the
  Next/Commit button rides the fixed tune strip and must show without scrolling). But a long reading
  stage (frame/explain) and the home tile grid now scroll their own body with the action button
  pinned (`.stage-foot`) and keyboard scroll (`static/scroll-keys.js`) — do NOT trim a reveal to
  nothing or rip that scroll out. And lessons must be COMPLETABLE: the last stage carries a
  "Complete lesson" button wired to `POST /api/complete`. (Session 2026-11-01, MC.)
- **Know the kit; look it up before asking MC to.** The Nomad has a physical keyboard. Its jacks,
  ports and antenna layout are in the hardware research (a ports survey kept beside the private
  plan) and the vendor's docs. Read those, and try every remote fix (an esptool reset, an ssh
  command), before handing MC a check or step in the real world. (Session 2026-11-02, MC:
  "why do you need me to do something IRL".)

---

## Feature Factory

This project uses Feature Factory for self-documenting, TDD-enforcing development. See `ff.config.json` for configuration.

### Slash Commands

| Command | Description |
|---------|-------------|
| `/architect` | Design review, pattern selection |
| `/spec` | Technical specification writer |
| `/test-gen` | TDD Red Phase - failing tests first |
| `/dev` | TDD Green Phase - implement to pass |
| `/review` | Code review with security audit |
| `/test` | Run and validate test suites |
| `/docs` | Documentation updates |
| `/commit` | Git commit with validation |
| `/architect` | Pipeline entry point — design review, then follow phases |
| `/push` | Open a pull request and squash after CI passes |
| `/learn` | Learning exercises from autonomous work |
