# ABOUTME: SQLite progress store — lessons opened and completed, and what the learner predicted.
# ABOUTME: Stdlib sqlite3, thread-safe for the kiosk (Starlette runs sync routes off-thread).

from __future__ import annotations

import inspect
import json
import sqlite3
import threading
import time
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from . import retrieval
from .challenges import CHALLENGE_KIND, AttemptKind
from .migrations import CHALLENGE_ATTEMPTS_DDL, CHALLENGE_PASSES_DDL, challenge_identity_steps

_ATTEMPT_SEQ_PLACE = "__attempt_seq__"
_ATTEMPT_ID_PLACE_PREFIX = "__attempt_id__"
_STORE_ID_PLACE = "__store_id__"
_RETIRED_ANSWER_PLACE_PREFIX = "__retired_answer__"
_RETIRED_LESSON_PLACE_PREFIX = "__retired_lesson__"
STAGE_LAYOUT_PLACE_PREFIX = "__stage_layout__"
_UNSET = object()


def _callback_accepts_arg(fn) -> bool:
    """Return True if `fn` accepts at least one positional argument."""
    for param in inspect.signature(fn).parameters.values():
        if param.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        ):
            return True
    return False

# The store lives under data/ by default, which .gitignore keeps out of the repo so a
# learner's progress is never committed. Tests pass an explicit temp path instead, and so
# never touch this shared file.
DEFAULT_DB_PATH = "data/progress.db"

# CREATE IF NOT EXISTS on every open, instead of a migration step: the kiosk has no
# deploy pipeline, so the database a power cut left behind must come up as-is and gain
# any new table the moment the console starts.
SCHEMA = """
CREATE TABLE IF NOT EXISTS progress (
    lesson_id INTEGER PRIMARY KEY,
    opened    INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0,
    updated   REAL
);
"""

# Free-text answers, one row per lesson per kind. A separate table rather than
# columns on progress, so an earlier build's database gains it on open instead of
# needing a migration.
SCHEMA += """
CREATE TABLE IF NOT EXISTS responses (
    lesson_id INTEGER NOT NULL,
    kind      TEXT NOT NULL,
    body      TEXT NOT NULL,
    updated   REAL,
    PRIMARY KEY (lesson_id, kind)
);
"""

# Where the learner is inside each lesson: the stage last shown, and the furthest position (index
# in the lesson's stage order) ever reached, so a reload or a power cut resumes in place and the
# rail keeps every visited stage reachable. Its own table for the same reason as responses: a
# database from an earlier build gains it on open, with its progress and predictions untouched.
SCHEMA += """
CREATE TABLE IF NOT EXISTS stages (
    lesson_id INTEGER PRIMARY KEY,
    stage     TEXT NOT NULL,
    furthest  INTEGER NOT NULL DEFAULT 0,
    updated   REAL
);
"""

# Where the learner was left outside a lesson, one row per place: the rack's last instrument, so
# /operate reopens on it after a reload or a power cut the way a lesson resumes its stage. Its own
# table, so an earlier build's database gains it on open.
SCHEMA += """
CREATE TABLE IF NOT EXISTS places (
    name    TEXT PRIMARY KEY,
    value   TEXT NOT NULL,
    updated REAL
);
"""

# A badge keeps its first evidence even after the source line rotates away. The event digests
# track which lines of the retained log have already contributed to each count.
SCHEMA += """
CREATE TABLE IF NOT EXISTS stamps (
    instrument TEXT PRIMARY KEY,
    first_ts   REAL NOT NULL,
    count      INTEGER NOT NULL,
    provenance TEXT NOT NULL,
    digest     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stamp_events (
    digest BLOB PRIMARY KEY
) WITHOUT ROWID;
"""

# Card-sort answers (M5's 12-card law sort): additive table so existing databases gain it on open.
# Score is shown to the learner for feedback and never gates completion (D16).
SCHEMA += """
CREATE TABLE IF NOT EXISTS sort_answers (
    lesson_id INTEGER NOT NULL,
    card_key  TEXT NOT NULL,
    choice    TEXT NOT NULL,
    correct   INTEGER NOT NULL,
    updated   REAL,
    PRIMARY KEY (lesson_id, card_key)
);
"""

# Pre-lesson retrieval card schedule: additive table so existing databases gain it on open.
# Kept apart from responses so answering a recall card never touches a lesson's own check.
SCHEMA += """
CREATE TABLE IF NOT EXISTS retrieval (
    lesson_id   INTEGER PRIMARY KEY,
    box         INTEGER NOT NULL DEFAULT 1,
    last_seen   REAL NOT NULL,
    seen        INTEGER NOT NULL DEFAULT 0,
    correct     INTEGER NOT NULL DEFAULT 0,
    last_choice TEXT
);
"""

# Tier B live-find attempts and permanent pass history, separate from lesson progress (D16).
for _ddl in (CHALLENGE_ATTEMPTS_DDL, CHALLENGE_PASSES_DDL):
    SCHEMA += _ddl.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1) + ";\n"

# The separate replay ledger records first evidence and a count without changing live stamps.
SCHEMA += """
CREATE TABLE IF NOT EXISTS replays_seen (
    instrument TEXT PRIMARY KEY,
    first_ts   REAL NOT NULL,
    count      INTEGER NOT NULL,
    recording  TEXT NOT NULL,
    digest     TEXT NOT NULL
);
"""

# Tier C per-unit solos and capstone attempts, per-leg reception passes, and legal calls:
# additive tables so existing databases gain them on open without touching any existing table.
SCHEMA += """
CREATE TABLE IF NOT EXISTS solo_attempts (
    solo_id       TEXT PRIMARY KEY,
    attempt_id    TEXT NOT NULL,
    started_at    REAL NOT NULL,
    window_s      INTEGER NOT NULL,
    boot_id       TEXT NOT NULL DEFAULT '',
    attempt_order INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS solo_passes (
    solo_id    TEXT NOT NULL,
    attempt_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    band_slot  INTEGER NOT NULL,
    passed_at  REAL NOT NULL,
    instrument TEXT NOT NULL,
    provenance TEXT NOT NULL,
    digest     TEXT NOT NULL,
    PRIMARY KEY (solo_id, attempt_id, band_slot)
);
CREATE TABLE IF NOT EXISTS solo_calls (
    solo_id       TEXT NOT NULL,
    attempt_id    TEXT NOT NULL,
    started_at    REAL NOT NULL,
    band_slot     INTEGER NOT NULL,
    call          TEXT NOT NULL,
    why_key       TEXT NOT NULL,
    call_correct  INTEGER NOT NULL,
    why_correct   INTEGER NOT NULL,
    answered_at   REAL NOT NULL,
    item_revision TEXT NOT NULL,
    PRIMARY KEY (solo_id, attempt_id, band_slot)
);
"""

# Tier A bench (recorded-replay) challenge attempts and PRACTICE pass history: additive tables
# completely separate from live stamps and Tier B challenge_passes.
SCHEMA += """
CREATE TABLE IF NOT EXISTS bench_attempts (
    unit_id            INTEGER PRIMARY KEY,
    attempt_id         TEXT    NOT NULL,
    started_at         REAL    NOT NULL,
    window_s           INTEGER NOT NULL,
    replay_run_id      TEXT    NOT NULL,
    recording          TEXT    NOT NULL,
    digest             TEXT    NOT NULL,
    recording_identity TEXT    NOT NULL,
    tries              INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bench_challenge_passes (
    unit_id       INTEGER NOT NULL,
    attempt_id    TEXT    NOT NULL,
    started_at    REAL    NOT NULL,
    passed_at     REAL    NOT NULL,
    window_s      INTEGER NOT NULL,
    recording     TEXT    NOT NULL,
    digest        TEXT    NOT NULL,
    tries         INTEGER NOT NULL,
    answer_field  TEXT    NOT NULL,
    choice        TEXT    NOT NULL,
    PRIMARY KEY (unit_id, attempt_id)
);
"""

# The `kind` key for the learner's pre-reveal guess. Fresh-only readers read only this kind.
PREDICTION = "prediction"

# A prediction submitted after a post-predict stage was exposed, or revising an earlier call.
# Kept separate from PREDICTION so fresh scoring and item analysis stay clean on SQLite v1.
PREDICTION_AFTER_REVEAL = "prediction_after_reveal"

# The `kind` key for the learner's first answer to a lesson's post-explain check.
CHECK = "check"

# Subsequent check answers, stored separately so the learner's first scored check row stays intact.
CHECK_RETRY = "check_retry"

# Whole lessons retired from the course: active learner rows for a listed lesson are archived into
# `places` once the lesson pack is no longer shipped, while preserving the v1 SQLite schema.
RETIRED_LESSONS: frozenset[int] = frozenset({5})
_RETIRED_LESSON_TABLES: tuple[tuple[str, str], ...] = (
    ("progress", "lesson_id"),
    ("stages", "lesson_id"),
    ("responses", "lesson_id, kind"),
    ("sort_answers", "lesson_id, card_key"),
    ("retrieval", "lesson_id"),
)


def is_retired_lesson(lessons, lesson_id: int) -> bool:
    """True when `lesson_id` is a named retired lesson absent from the loaded `lessons`."""
    return lesson_id in RETIRED_LESSONS and lesson_id not in lessons


# Answer keys retired by lesson-pack updates: (lesson_id, kind, key). A saved answer is retired
# only when listed here AND the loaded lesson pack no longer offers that key.
RETIRED_ANSWER_KEYS: frozenset[tuple[int, str, str]] = frozenset(
    {
        (1, PREDICTION, "higher"),
        (1, PREDICTION, "lower"),
        (1, PREDICTION, "same"),
        (1, PREDICTION_AFTER_REVEAL, "higher"),
        (1, PREDICTION_AFTER_REVEAL, "lower"),
        (1, PREDICTION_AFTER_REVEAL, "same"),
        (1, PREDICTION, "wider"),
        (1, PREDICTION, "narrower"),
        (1, PREDICTION_AFTER_REVEAL, "wider"),
        (1, PREDICTION_AFTER_REVEAL, "narrower"),
        (1, CHECK, "power"),
        (1, CHECK, "hd"),
        (1, CHECK, "two"),
        (1, CHECK_RETRY, "power"),
        (1, CHECK_RETRY, "hd"),
        (1, CHECK_RETRY, "two"),
        (2, CHECK, "gain"),
        (2, CHECK, "theme"),
        (2, CHECK, "antenna"),
        (2, CHECK_RETRY, "gain"),
        (2, CHECK_RETRY, "theme"),
        (2, CHECK_RETRY, "antenna"),
        (2, CHECK, "contrast"),
        (2, CHECK_RETRY, "contrast"),
        (3, PREDICTION, "left"),
        (3, PREDICTION, "right"),
        (3, PREDICTION, "unknown"),
        (3, PREDICTION_AFTER_REVEAL, "left"),
        (3, PREDICTION_AFTER_REVEAL, "right"),
        (3, PREDICTION_AFTER_REVEAL, "unknown"),
        (3, PREDICTION, "glance"),
        (3, PREDICTION, "dimming"),
        (3, PREDICTION, "alike"),
        (3, PREDICTION_AFTER_REVEAL, "glance"),
        (3, PREDICTION_AFTER_REVEAL, "dimming"),
        (3, PREDICTION_AFTER_REVEAL, "alike"),
        (4, CHECK, "dial"),
        (4, CHECK, "clock"),
        (4, CHECK, "station"),
        (4, CHECK, "fiftytwo"),
        (4, CHECK, "sixteen"),
        (4, CHECK_RETRY, "dial"),
        (4, CHECK_RETRY, "clock"),
        (4, CHECK_RETRY, "station"),
        (4, CHECK_RETRY, "fiftytwo"),
        (4, CHECK_RETRY, "sixteen"),
        (7, PREDICTION, "yes"),
        (7, PREDICTION, "no"),
        (7, PREDICTION, "little"),
        (7, PREDICTION, "depends"),
        (7, PREDICTION_AFTER_REVEAL, "yes"),
        (7, PREDICTION_AFTER_REVEAL, "no"),
        (7, PREDICTION_AFTER_REVEAL, "little"),
        (7, PREDICTION_AFTER_REVEAL, "depends"),
        (7, CHECK, "notch"),
        (7, CHECK, "legs"),
        (7, CHECK, "gain"),
        (7, CHECK_RETRY, "notch"),
        (7, CHECK_RETRY, "legs"),
        (7, CHECK_RETRY, "gain"),
        (12, PREDICTION, "shows"),
        (12, PREDICTION, "hidden"),
        (12, PREDICTION, "faint"),
        (12, PREDICTION_AFTER_REVEAL, "shows"),
        (12, PREDICTION_AFTER_REVEAL, "hidden"),
        (12, PREDICTION_AFTER_REVEAL, "faint"),
        (13, PREDICTION, "licence"),
        (13, PREDICTION_AFTER_REVEAL, "licence"),
        (15, PREDICTION, "law"),
        (15, PREDICTION, "encryption"),
        (15, PREDICTION, "console"),
        (15, PREDICTION, "signal"),
        (15, PREDICTION_AFTER_REVEAL, "law"),
        (15, PREDICTION_AFTER_REVEAL, "encryption"),
        (15, PREDICTION_AFTER_REVEAL, "console"),
        (15, PREDICTION_AFTER_REVEAL, "signal"),
        (18, PREDICTION, "weak-hint"),
        (18, PREDICTION, "strong-hit"),
        (18, PREDICTION, "certain"),
        (18, PREDICTION_AFTER_REVEAL, "weak-hint"),
        (18, PREDICTION_AFTER_REVEAL, "strong-hit"),
        (18, PREDICTION_AFTER_REVEAL, "certain"),
        (19, PREDICTION, "near-proof"),
        (19, PREDICTION_AFTER_REVEAL, "near-proof"),
        (22, PREDICTION, "half"),
        (22, PREDICTION, "full"),
        (22, PREDICTION, "double"),
        (22, PREDICTION_AFTER_REVEAL, "half"),
        (22, PREDICTION_AFTER_REVEAL, "full"),
        (22, PREDICTION_AFTER_REVEAL, "double"),
        (25, PREDICTION, "photo"),
        (25, PREDICTION, "noise"),
        (25, PREDICTION, "numbers"),
        (25, PREDICTION_AFTER_REVEAL, "photo"),
        (25, PREDICTION_AFTER_REVEAL, "noise"),
        (25, PREDICTION_AFTER_REVEAL, "numbers"),
        (26, PREDICTION, "timing"),
        (26, PREDICTION, "onemsg"),
        (26, PREDICTION_AFTER_REVEAL, "timing"),
        (26, PREDICTION_AFTER_REVEAL, "onemsg"),
        (27, PREDICTION, "always-voice"),
        (27, PREDICTION, "ids-voice-sometimes"),
        (27, PREDICTION, "nothing"),
        (27, PREDICTION_AFTER_REVEAL, "always-voice"),
        (27, PREDICTION_AFTER_REVEAL, "ids-voice-sometimes"),
        (27, PREDICTION_AFTER_REVEAL, "nothing"),
        (28, PREDICTION, "relayed"),
        (28, PREDICTION, "dies"),
        (28, PREDICTION, "direct-only"),
        (28, PREDICTION_AFTER_REVEAL, "relayed"),
        (28, PREDICTION_AFTER_REVEAL, "dies"),
        (28, PREDICTION_AFTER_REVEAL, "direct-only"),
        (29, PREDICTION, "a-bench"),
        (29, PREDICTION, "more-range"),
        (29, PREDICTION, "faster-radios"),
        (29, PREDICTION_AFTER_REVEAL, "a-bench"),
        (29, PREDICTION_AFTER_REVEAL, "more-range"),
        (29, PREDICTION_AFTER_REVEAL, "faster-radios"),
        (40, PREDICTION, "shares-radio"),
        (40, PREDICTION, "radio-busy"),
        (40, PREDICTION, "server-stops"),
        (40, PREDICTION_AFTER_REVEAL, "shares-radio"),
        (40, PREDICTION_AFTER_REVEAL, "radio-busy"),
        (40, PREDICTION_AFTER_REVEAL, "server-stops"),
        (44, PREDICTION, "same"),
        (44, PREDICTION, "differ"),
        (44, PREDICTION, "close"),
        (44, PREDICTION_AFTER_REVEAL, "same"),
        (44, PREDICTION_AFTER_REVEAL, "differ"),
        (44, PREDICTION_AFTER_REVEAL, "close"),
        (73, PREDICTION, "wall-charger"),
        (73, PREDICTION, "power-bank"),
        (73, PREDICTION_AFTER_REVEAL, "wall-charger"),
        (73, PREDICTION_AFTER_REVEAL, "power-bank"),
        (49, PREDICTION, "console"),
        (49, PREDICTION, "hackrf"),
        (49, PREDICTION, "nearby"),
        (49, PREDICTION_AFTER_REVEAL, "console"),
        (49, PREDICTION_AFTER_REVEAL, "hackrf"),
        (49, PREDICTION_AFTER_REVEAL, "nearby"),
        (50, PREDICTION, "place"),
        (50, PREDICTION, "strength"),
        (50, PREDICTION, "sound"),
        (50, PREDICTION_AFTER_REVEAL, "place"),
        (50, PREDICTION_AFTER_REVEAL, "strength"),
        (50, PREDICTION_AFTER_REVEAL, "sound"),
        (54, PREDICTION, "host"),
        (54, PREDICTION, "handheld"),
        (54, PREDICTION, "update"),
        (54, PREDICTION_AFTER_REVEAL, "host"),
        (54, PREDICTION_AFTER_REVEAL, "handheld"),
        (54, PREDICTION_AFTER_REVEAL, "update"),
        (57, PREDICTION, "louder-audio"),
        (57, PREDICTION, "more-power"),
        (57, PREDICTION_AFTER_REVEAL, "louder-audio"),
        (57, PREDICTION_AFTER_REVEAL, "more-power"),
        (57, CHECK, "vfo-mr"),
        (57, CHECK, "ab"),
        (57, CHECK, "ptt"),
        (57, CHECK_RETRY, "vfo-mr"),
        (57, CHECK_RETRY, "ab"),
        (57, CHECK_RETRY, "ptt"),
        (58, CHECK, "raise-sql"),
        (58, CHECK, "lower-sql"),
        (58, CHECK, "press-ptt"),
        (58, CHECK_RETRY, "raise-sql"),
        (58, CHECK_RETRY, "lower-sql"),
        (58, CHECK_RETRY, "press-ptt"),
        (59, PREDICTION, "blank-sheet"),
        (59, PREDICTION, "download-save"),
        (59, PREDICTION_AFTER_REVEAL, "blank-sheet"),
        (59, PREDICTION_AFTER_REVEAL, "download-save"),
        (60, PREDICTION, "plays-static"),
        (60, PREDICTION, "stays-silent"),
        (60, PREDICTION, "changes-band"),
        (60, PREDICTION_AFTER_REVEAL, "plays-static"),
        (60, PREDICTION_AFTER_REVEAL, "stays-silent"),
        (60, PREDICTION_AFTER_REVEAL, "changes-band"),
        (61, PREDICTION, "overload"),
        (61, PREDICTION, "clean-line"),
        (61, PREDICTION, "no-effect"),
        (61, PREDICTION_AFTER_REVEAL, "overload"),
        (61, PREDICTION_AFTER_REVEAL, "clean-line"),
        (61, PREDICTION_AFTER_REVEAL, "no-effect"),
        (65, PREDICTION, "needs-plan"),
        (65, PREDICTION, "inactive-sim"),
        (65, PREDICTION, "phone-call"),
        (65, PREDICTION_AFTER_REVEAL, "needs-plan"),
        (65, PREDICTION_AFTER_REVEAL, "inactive-sim"),
        (65, PREDICTION_AFTER_REVEAL, "phone-call"),
        (67, PREDICTION, "nothing-reported"),
        (67, PREDICTION, "low-finding"),
        (67, PREDICTION, "high-finding"),
        (67, PREDICTION_AFTER_REVEAL, "nothing-reported"),
        (67, PREDICTION_AFTER_REVEAL, "low-finding"),
        (67, PREDICTION_AFTER_REVEAL, "high-finding"),
        (75, PREDICTION, "match-only"),
        (75, PREDICTION, "may-differ"),
        (75, PREDICTION, "differ-only"),
        (75, PREDICTION_AFTER_REVEAL, "match-only"),
        (75, PREDICTION_AFTER_REVEAL, "may-differ"),
        (75, PREDICTION_AFTER_REVEAL, "differ-only"),
        (76, PREDICTION, "live-count"),
        (76, PREDICTION, "recon-log"),
        (76, PREDICTION, "saved-record"),
        (76, PREDICTION_AFTER_REVEAL, "live-count"),
        (76, PREDICTION_AFTER_REVEAL, "recon-log"),
        (76, PREDICTION_AFTER_REVEAL, "saved-record"),
    }
)


def _offered_check_keys(lesson) -> set[str]:
    """Keys currently offered by `lesson`'s check stage, or empty when `lesson` has none."""
    if lesson is None or not lesson.check or "check" not in lesson.stage_order:
        return set()
    return {choice["key"] for choice in lesson.check["choices"]}


def is_retired_answer(lesson, kind: str, key: str) -> bool:
    """True when `(lesson.id, kind, key)` is a named retirement no longer offered by `lesson`."""
    if lesson is None or (lesson.id, kind, key) not in RETIRED_ANSWER_KEYS:
        return False
    if kind in (PREDICTION, PREDICTION_AFTER_REVEAL):
        return bool(lesson.choices) and key not in {c["key"] for c in lesson.choices}
    if kind in (CHECK, CHECK_RETRY):
        offered = _offered_check_keys(lesson)
        return bool(offered) and key not in offered
    return False


# Named lesson stage-layout migrations: lesson_id -> transition spec. Only stores without the
# target layout marker in `places` are translated, and only when the loaded lesson uses `to_order`.
STAGE_LAYOUT_MIGRATIONS: dict[int, dict] = {
    39: {
        "target_layout": "intro",
        "from_order": ("predict", "operate", "observe", "explain"),
        "to_order": ("frame", "demo", "try", "predict", "observe", "explain"),
        "stage_map": {
            "predict": "predict",
            "operate": "observe",
            "observe": "observe",
            "explain": "explain",
        },
        "furthest_map": {0: 3, 1: 4, 2: 4, 3: 5},
    },
}


def stage_layout_place_key(lesson_id: int) -> str:
    """Return the internal `places` key recording a lesson's active stage layout."""
    return f"{STAGE_LAYOUT_PLACE_PREFIX}:{lesson_id}"


def stage_layout_migration(lesson) -> dict | None:
    """Return the named stage-layout migration spec when `lesson` uses its target layout."""
    if lesson is None:
        return None
    spec = STAGE_LAYOUT_MIGRATIONS.get(lesson.id)
    if spec is None or tuple(lesson.stage_order) != spec["to_order"]:
        return None
    return spec


def is_retired_stage(lesson, stage: str) -> bool:
    """True when `stage` is a named retired stage for `lesson`'s active layout migration."""
    spec = stage_layout_migration(lesson)
    if spec is None:
        return False
    return stage in spec["stage_map"] and stage not in lesson.stage_order


def _translate_stage_row(stage: str, furthest, spec: dict) -> tuple[str, int] | None:
    """Translate an old-layout `(stage, furthest)` pair to the target layout, or None."""
    if type(furthest) is not int:
        return None
    if stage not in spec["stage_map"] or furthest not in spec["furthest_map"]:
        return None
    new_stage = spec["stage_map"][stage]
    new_furthest = max(spec["furthest_map"][furthest], spec["to_order"].index(new_stage))
    return new_stage, new_furthest


def _is_target_stage_row(stage: str, furthest, spec: dict) -> bool:
    """True when `(stage, furthest)` is already valid in the target layout."""
    return (
        type(furthest) is int
        and stage in spec["to_order"]
        and 0 <= furthest < len(spec["to_order"])
    )


class RecallNotDue(RuntimeError):
    """A recall answer for a card that is not enrolled or not yet due.

    Refused under the store lock so a resubmitted form cannot climb a box twice.
    """


class AttemptSuperseded(RuntimeError):
    """A competing Start persisted a newer attempt before this Start could save."""


class RollbackQuarantineError(sqlite3.OperationalError):
    """SQLite rollback could not be confirmed; store is quarantined with both errors preserved."""

    def __init__(
        self,
        message: str,
        *,
        original_error: BaseException,
        rollback_error: BaseException | None,
    ) -> None:
        super().__init__(message)
        self.original_error = original_error
        self.rollback_error = rollback_error


def _add_correct_column(conn) -> None:
    """Give an earlier build's responses table the `correct` column, keeping every row it holds.

    CREATE IF NOT EXISTS cannot add a column to a table that already exists, so a database from
    before scoring is checked on open and altered in place; a fresh one is left as SCHEMA made it.
    NULL means "not scored" (the pack had no answer key), never a guessed wrong.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(responses)")}
    if "correct" not in columns:
        conn.execute("ALTER TABLE responses ADD COLUMN correct INTEGER")


class Progress:
    """Where the learner's journey through a lesson is kept.

    SQLite rather than a file because the console is a kiosk that loses power in the
    field: a half-written row must not cost the learner their progress.
    """

    def __init__(self, db_path=DEFAULT_DB_PATH, *, managed: bool = False, read_only: bool = False):
        self.db_path = str(db_path)
        # check_same_thread=False + a lock: the FastAPI threadpool touches this from
        # a different thread than the one that opened it. The lock serializes access.
        self._lock = threading.Lock()
        self._closed = False
        self._quarantined_reason: str | None = None
        self._challenge_history: dict[int, dict] = {}
        if managed:
            from .migrations import PROGRESS_SCHEMA_VERSION, reviewed_signatures
            from .storage import open_managed_sqlite

            self._conn = open_managed_sqlite(
                self.db_path,
                expected_version=PROGRESS_SCHEMA_VERSION,
                expected_signature=reviewed_signatures("progress")["v1"],
                read_only=read_only,
            )
            return
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            self._conn.row_factory = sqlite3.Row
            with self._lock:
                self._conn.execute("PRAGMA synchronous=FULL")
                self._conn.executescript(SCHEMA)
                with self._conn:
                    self._conn.execute("BEGIN IMMEDIATE")
                    _add_correct_column(self._conn)
                    steps = challenge_identity_steps(
                        lambda table: {col[1] for col in self._conn.execute(
                            f"PRAGMA table_info({table})"
                        )}
                    )
                    for stmt in steps:
                        self._conn.execute(stmt)
        except BaseException:
            self._closed = True
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
            raise

    def mark_opened(self, lesson_id: int, *, clock=None) -> None:
        """Note that the learner has looked at a lesson, without claiming they did it."""
        updated = clock() if clock else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO progress(lesson_id, opened, updated) VALUES(?, 1, ?) "
                "ON CONFLICT(lesson_id) DO UPDATE SET opened=1, updated=excluded.updated",
                (lesson_id, updated),
            )
            self._conn.commit()

    def mark_completed(self, lesson_id: int, *, clock=None) -> None:
        """Note that the learner finished a lesson.

        Also sets opened, so a lesson can never be recorded as completed but unopened
        however the rows were written.
        """
        updated = clock() if clock else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO progress(lesson_id, opened, completed, updated) VALUES(?, 1, 1, ?) "
                "ON CONFLICT(lesson_id) DO UPDATE SET "
                "completed=1, opened=1, updated=excluded.updated",
                (lesson_id, updated),
            )
            self._conn.commit()

    def record_prediction(
        self,
        lesson_id: int,
        body: str,
        *,
        correct=None,
        predict_position: int | None = None,
        exposure_unverified: bool = False,
        lesson=None,
        archive_now: float | None = None,
        clock=None,
    ) -> dict:
        """Store a learner's prediction with atomic four-case freshness classification.

        Fails closed on a blank answer or negative predict position. Inside one BEGIN IMMEDIATE
        transaction, reads monotonic `stages.furthest`, `progress.completed`, and existing
        `prediction`, `prediction_after_reveal`, `check`, and `check_retry` rows, then classifies
        independently by:
          - `exposed`: reveal already exposed by a stage saved past predict
            (`furthest > predict_position`), a check answer (`check` or `check_retry`), a
            completed lesson (`progress.completed`, when `predict_position` is given), or
            `exposure_unverified=True` (into which the server folds the record-scoped reveal
            cookie, the in-memory reveal-exposed set, the form's exposure field, the page reveal
            mark, and unavailable progress state)
          - `had_prior`: a prior `prediction` or `prediction_after_reveal` row already exists

        1. not exposed, not had_prior -> insert fresh `prediction`.
        2. not exposed, had_prior -> idempotent recovery when repeating the exact fresh choice
           before reveal (no late row written); otherwise preserve fresh and upsert
           `prediction_after_reveal`.
        3. exposed, not had_prior -> upsert `prediction_after_reveal` only (`get_prediction()`
           stays None).
        4. exposed, had_prior -> leave any fresh `prediction` untouched and upsert
           `prediction_after_reveal`.
        """
        body = (body or "").strip()
        if not body:
            raise ValueError("a prediction cannot be blank")
        if predict_position is not None and predict_position < 0:
            raise ValueError("a predict stage position cannot be negative")

        updated = clock() if clock else None
        with self._lock:
            self._require_usable_unlocked()
            self._begin_immediate_clean_unlocked()
            try:
                if lesson is not None:
                    archived_at = float(
                        archive_now if archive_now is not None
                        else (updated if updated is not None else time.time())
                    )
                    self._archive_retired_responses_unlocked(
                        lesson,
                        kinds=(PREDICTION, PREDICTION_AFTER_REVEAL),
                        archived_at=archived_at,
                    )
                stage_row = self._conn.execute(
                    "SELECT furthest FROM stages WHERE lesson_id=?",
                    (lesson_id,),
                ).fetchone()
                furthest = stage_row["furthest"] if stage_row is not None else None
                prog_row = self._conn.execute(
                    "SELECT completed FROM progress WHERE lesson_id=?",
                    (lesson_id,),
                ).fetchone()
                is_completed = bool(prog_row and prog_row["completed"])
                rows = {
                    row["kind"]: row["body"]
                    for row in self._conn.execute(
                        "SELECT kind, body FROM responses "
                        "WHERE lesson_id=? AND kind IN (?, ?, ?, ?)",
                        (lesson_id, PREDICTION, PREDICTION_AFTER_REVEAL, CHECK, CHECK_RETRY),
                    ).fetchall()
                }
                fresh_body = rows.get(PREDICTION)
                late_body = rows.get(PREDICTION_AFTER_REVEAL)
                has_check = CHECK in rows or CHECK_RETRY in rows

                exposed = (
                    bool(exposure_unverified)
                    or has_check
                    or (
                        predict_position is not None
                        and (
                            is_completed
                            or (furthest is not None and furthest > predict_position)
                        )
                    )
                )
                had_prior = (fresh_body is not None) or (late_body is not None)

                if not exposed and not had_prior:
                    self._insert_response(lesson_id, PREDICTION, body, updated, correct)
                    after_reveal, revised, recovered = False, False, False
                elif not exposed and had_prior:
                    if fresh_body is not None and late_body is None and body == fresh_body:
                        after_reveal, revised, recovered = False, False, True
                    else:
                        self._upsert_response(
                            lesson_id, PREDICTION_AFTER_REVEAL, body, updated, correct
                        )
                        after_reveal, revised, recovered = False, True, False
                elif exposed and not had_prior:
                    self._upsert_response(
                        lesson_id, PREDICTION_AFTER_REVEAL, body, updated, correct
                    )
                    after_reveal, revised, recovered = True, False, False
                else:
                    self._upsert_response(
                        lesson_id, PREDICTION_AFTER_REVEAL, body, updated, correct
                    )
                    after_reveal, revised, recovered = True, True, False

                self._conn.execute(
                    "INSERT INTO progress(lesson_id, opened, updated) VALUES(?, 1, ?) "
                    "ON CONFLICT(lesson_id) DO UPDATE SET opened=1, updated=excluded.updated",
                    (lesson_id, updated),
                )
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
        return {
            "after_reveal": after_reveal,
            "revised": revised,
            "recovered": recovered,
        }

    def _insert_response(self, lesson_id: int, kind: str, body: str, updated, correct) -> bool:
        """Write one response row unless one of this kind is already there; True when written.

        The caller holds the lock and commits. `correct` is stored as 1/0, or NULL when unscored.
        """
        stored_correct = None if correct is None else int(bool(correct))
        return bool(self._conn.execute(
            "INSERT INTO responses(lesson_id, kind, body, updated, correct) "
            "VALUES(?, ?, ?, ?, ?) ON CONFLICT(lesson_id, kind) DO NOTHING",
            (lesson_id, kind, body, updated, stored_correct),
        ).rowcount)

    def _upsert_response(self, lesson_id: int, kind: str, body: str, updated, correct) -> None:
        """Insert or update one response row. The caller holds the lock and commits."""
        stored_correct = None if correct is None else int(bool(correct))
        self._conn.execute(
            "INSERT INTO responses(lesson_id, kind, body, updated, correct) "
            "VALUES(?, ?, ?, ?, ?) ON CONFLICT(lesson_id, kind) DO UPDATE SET "
            "body=excluded.body, updated=excluded.updated, correct=excluded.correct",
            (lesson_id, kind, body, updated, stored_correct),
        )

    def record_check(
        self,
        lesson_id: int,
        body: str,
        *,
        correct: bool,
        stage: str | None = None,
        stage_position: int | None = None,
        lesson=None,
        archive_now: float | None = None,
        clock=None,
    ) -> dict:
        """Store the chip the learner chose on a lesson's check, and whether it was the key.

        Fails closed on a blank answer. When `lesson` is supplied, archives any retired `check` or
        `check_retry` rows for that lesson inside the same transaction before writing so a prior
        startup archive fault never lets a new submission overwrite an unarchived retired row. The
        first answer is stored under kind `check` only when neither `check` nor `check_retry`
        already exists; subsequent answers (including after a retired first row was archived while
        a valid `check_retry` remained) upsert `check_retry` so `get_check()` stays first-only and
        `get_latest_check()` reflects the new submission. When `stage` and `stage_position` are
        supplied, advances `stages.furthest` in the same SQLite transaction so viewing check
        feedback always marks exposure durably.
        """
        body = (body or "").strip()
        if not body:
            raise ValueError("a check answer cannot be blank")
        if (stage is None) != (stage_position is None):
            raise ValueError("stage and stage_position must be provided together")
        clean_stage = None
        if stage is not None:
            clean_stage = (stage or "").strip()
            if not clean_stage:
                raise ValueError("a stage cannot be blank")
            if stage_position < 0:
                raise ValueError("a stage position cannot be negative")
        updated = clock() if clock else None
        with self._lock:
            self._require_usable_unlocked()
            self._begin_immediate_clean_unlocked()
            try:
                if lesson is not None:
                    archived_at = float(
                        archive_now if archive_now is not None
                        else (updated if updated is not None else time.time())
                    )
                    self._archive_retired_responses_unlocked(
                        lesson,
                        kinds=(CHECK, CHECK_RETRY),
                        archived_at=archived_at,
                    )
                existing_kinds = {
                    row["kind"]
                    for row in self._conn.execute(
                        "SELECT kind FROM responses WHERE lesson_id=? AND kind IN (?, ?)",
                        (lesson_id, CHECK, CHECK_RETRY),
                    ).fetchall()
                }
                if not existing_kinds:
                    self._insert_response(lesson_id, CHECK, body, updated, correct)
                    retry = False
                else:
                    self._upsert_response(lesson_id, CHECK_RETRY, body, updated, correct)
                    retry = True
                if clean_stage is not None:
                    self._conn.execute(
                        "INSERT INTO stages(lesson_id, stage, furthest, updated) "
                        "VALUES(?, ?, ?, ?) "
                        "ON CONFLICT(lesson_id) DO UPDATE SET stage=excluded.stage, "
                        "furthest=MAX(furthest, excluded.furthest), updated=excluded.updated",
                        (lesson_id, clean_stage, stage_position, updated),
                    )
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
        return {"retry": retry}

    def get_check(self, lesson_id: int, *, lesson=None):
        """The first check answer as {"choice", "correct"}, or None if unanswered (first-only).

        When `lesson` is supplied, ignores a retired check key so an unarchived retired answer
        never counts after a startup archive fault.
        """
        with self._lock:
            self._require_usable_unlocked()
            row = self._conn.execute(
                "SELECT body, correct FROM responses WHERE lesson_id=? AND kind=?",
                (lesson_id, CHECK),
            ).fetchone()
        if row is None:
            return None
        if lesson is not None and is_retired_answer(lesson, CHECK, row["body"]):
            return None
        return {"choice": row["body"], "correct": bool(row["correct"])}

    def get_latest_check(self, lesson_id: int, *, lesson=None):
        """Latest check answer: `check_retry` if present, otherwise `check`.

        When `lesson` is supplied, ignores a retired `check` row and requires a `check_retry` row
        to be currently offered by `lesson`'s check so unarchived retired answers never count after
        a startup archive fault, while a surviving valid `check_retry` remains visible for display
        and recall eligibility without promoting it into first-only `get_check()`.
        """
        offered = _offered_check_keys(lesson) if lesson is not None else None
        with self._lock:
            self._require_usable_unlocked()
            rows = {
                row["kind"]: row
                for row in self._conn.execute(
                    "SELECT kind, body, correct FROM responses "
                    "WHERE lesson_id=? AND kind IN (?, ?)",
                    (lesson_id, CHECK, CHECK_RETRY),
                ).fetchall()
            }
        if lesson is not None and not offered:
            return None
        retry = rows.get(CHECK_RETRY)
        if retry is not None and (offered is None or retry["body"] in offered):
            return {"choice": retry["body"], "correct": bool(retry["correct"]), "retry": True}
        first = rows.get(CHECK)
        if first is not None and (
            lesson is None or not is_retired_answer(lesson, CHECK, first["body"])
        ):
            return {"choice": first["body"], "correct": bool(first["correct"]), "retry": False}
        return None

    def record_sort_answer(self, lesson_id: int, card_key: str, choice: str, *,
                           correct: bool, clock=None) -> None:
        """Store one card-sort answer, updating in place if re-sorted."""
        card_key = (card_key or "").strip()
        choice = (choice or "").strip()
        if not card_key:
            raise ValueError("a sort card key cannot be blank")
        if not choice:
            raise ValueError("a sort choice cannot be blank")
        updated = clock() if clock else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO sort_answers(lesson_id, card_key, choice, correct, updated) "
                "VALUES(?, ?, ?, ?, ?) ON CONFLICT(lesson_id, card_key) DO UPDATE SET "
                "choice=excluded.choice, correct=excluded.correct, updated=excluded.updated",
                (lesson_id, card_key, choice, int(bool(correct)), updated),
            )
            self._conn.commit()

    def get_sort_answers(self, lesson_id: int) -> dict[str, dict]:
        """All recorded card-sort answers for a lesson, keyed by card_key."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT card_key, choice, correct FROM sort_answers WHERE lesson_id=?",
                (lesson_id,),
            ).fetchall()
        return {
            row["card_key"]: {"choice": row["choice"], "correct": bool(row["correct"])}
            for row in rows
        }

    def get_prediction(self, lesson_id: int, *, lesson=None):
        """The learner's fresh pre-reveal prediction, or None if none was made (fresh-only)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT body FROM responses WHERE lesson_id=? AND kind=?",
                (lesson_id, PREDICTION),
            ).fetchone()
        if row is None:
            return None
        if lesson is not None and is_retired_answer(lesson, PREDICTION, row["body"]):
            return None
        return row["body"]

    def get_correct(self, lesson_id: int):
        """Whether the fresh pre-reveal prediction was right: True, False, or None (fresh-only)."""
        with self._lock:
            row = self._conn.execute(
                "SELECT correct FROM responses WHERE lesson_id=? AND kind=?",
                (lesson_id, PREDICTION),
            ).fetchone()
        if row is None or row["correct"] is None:
            return None
        return bool(row["correct"])

    def get_latest_prediction(self, lesson_id: int, *, lesson=None):
        """Latest prediction for display, whether fresh or after-reveal, plus fresh provenance."""
        with self._lock:
            rows = {
                row["kind"]: row
                for row in self._conn.execute(
                    "SELECT kind, body, correct FROM responses "
                    "WHERE lesson_id=? AND kind IN (?, ?)",
                    (lesson_id, PREDICTION, PREDICTION_AFTER_REVEAL),
                ).fetchall()
            }
        fresh = rows.get(PREDICTION)
        late = rows.get(PREDICTION_AFTER_REVEAL)
        if lesson is not None:
            if fresh is not None and is_retired_answer(lesson, PREDICTION, fresh["body"]):
                fresh = None
            if late is not None and is_retired_answer(
                lesson, PREDICTION_AFTER_REVEAL, late["body"]
            ):
                late = None
        if late is not None:
            return {
                "choice": late["body"],
                "correct": None if late["correct"] is None else bool(late["correct"]),
                "after_reveal": True,
                "revised": fresh is not None,
                "has_fresh": fresh is not None,
                "fresh_choice": fresh["body"] if fresh is not None else None,
            }
        if fresh is not None:
            return {
                "choice": fresh["body"],
                "correct": None if fresh["correct"] is None else bool(fresh["correct"]),
                "after_reveal": False,
                "revised": False,
                "has_fresh": True,
                "fresh_choice": fresh["body"],
            }
        return None

    @staticmethod
    def _retired_answer_place_key(lesson_id: int, kind: str, body: str) -> str:
        return f"{_RETIRED_ANSWER_PLACE_PREFIX}:{lesson_id}:{kind}:{body}"

    @staticmethod
    def _retired_lesson_place_key(lesson_id: int) -> str:
        return f"{_RETIRED_LESSON_PLACE_PREFIX}:{lesson_id}"

    def _archive_retired_responses_unlocked(
        self,
        lesson,
        *,
        kinds: tuple[str, ...],
        archived_at: float,
    ) -> list[dict]:
        """Archive retired response rows for one loaded lesson inside an active transaction."""
        placeholders = ",".join("?" for _ in kinds)
        rows = self._conn.execute(
            "SELECT lesson_id, kind, body, updated, correct FROM responses "
            f"WHERE lesson_id=? AND kind IN ({placeholders}) ORDER BY kind",
            (lesson.id, *kinds),
        ).fetchall()
        moved: list[dict] = []
        for row in rows:
            lid, kind, body = row["lesson_id"], row["kind"], row["body"]
            if not is_retired_answer(lesson, kind, body):
                continue
            record = {
                "lesson_id": lid,
                "kind": kind,
                "body": body,
                "updated": row["updated"],
                "correct": row["correct"],
                "archived": archived_at,
            }
            place_name = self._retired_answer_place_key(lid, kind, body)
            self._conn.execute(
                "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
                "ON CONFLICT(name) DO NOTHING",
                (place_name, json.dumps(record, sort_keys=True), archived_at),
            )
            self._conn.execute(
                "DELETE FROM responses WHERE lesson_id=? AND kind=? AND body=?",
                (lid, kind, body),
            )
            moved.append(record)
        return moved

    def archive_retired_lessons(self, lessons, *, now: float | None = None) -> list[dict]:
        """Archive every active row for named retired lessons into `places` in one transaction.

        Only lessons named in `RETIRED_LESSONS` and absent from `lessons` are archived. Writes
        each lesson's archive into `places` before deleting active rows so a write fault rolls
        back cleanly with all original rows intact and no partial archive.
        """
        target_ids = sorted(lid for lid in RETIRED_LESSONS if lid not in lessons)
        if not target_ids:
            return []
        archived_at = float(time.time() if now is None else now)

        def _collect_unlocked(lid: int) -> dict[str, list[dict]]:
            return {
                table: [
                    dict(row)
                    for row in self._conn.execute(
                        f"SELECT * FROM {table} WHERE lesson_id=? ORDER BY {order_by}",
                        (lid,),
                    ).fetchall()
                ]
                for table, order_by in _RETIRED_LESSON_TABLES
            }

        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return []
            pending = [lid for lid in target_ids if any(_collect_unlocked(lid).values())]
            if not pending:
                return []
            archived: list[dict] = []
            self._begin_immediate_clean_unlocked()
            try:
                for lid in pending:
                    tables = _collect_unlocked(lid)
                    if not any(tables.values()):
                        continue
                    record = {
                        "lesson_id": lid,
                        "archived": archived_at,
                        "tables": tables,
                    }
                    place_name = self._retired_lesson_place_key(lid)
                    existing = self._conn.execute(
                        "SELECT 1 FROM places WHERE name=?",
                        (place_name,),
                    ).fetchone()
                    if existing is not None:
                        place_name = f"{place_name}:{uuid4().hex[:8]}"
                    self._conn.execute(
                        "INSERT INTO places(name, value, updated) VALUES(?, ?, ?)",
                        (place_name, json.dumps(record, sort_keys=True), archived_at),
                    )
                    for table, _ in _RETIRED_LESSON_TABLES:
                        if tables[table]:
                            self._conn.execute(
                                f"DELETE FROM {table} WHERE lesson_id=?",
                                (lid,),
                            )
                    archived.append(record)
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
        return archived

    def archive_retired_answers(self, lessons, *, now: float | None = None) -> list[dict]:
        """Move every retired answer out of `responses` into `places` in one transaction.

        Only rows whose `(lesson_id, kind, body)` is named in `RETIRED_ANSWER_KEYS` and no longer
        offered by `lessons` are moved. Archived entries live as individual JSON rows in `places`
        so the v1 schema stays unchanged, and existing archived rows are never rewritten or deleted.
        """
        archived_at = float(time.time() if now is None else now)
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return []
            candidates = self._conn.execute(
                "SELECT lesson_id, kind, body, updated, correct FROM responses "
                "ORDER BY lesson_id, kind"
            ).fetchall()
            if not any(
                is_retired_answer(lessons.get(row["lesson_id"]), row["kind"], row["body"])
                for row in candidates
            ):
                return []
            moved: list[dict] = []
            self._begin_immediate_clean_unlocked()
            try:
                rows = self._conn.execute(
                    "SELECT lesson_id, kind, body, updated, correct FROM responses "
                    "ORDER BY lesson_id, kind"
                ).fetchall()
                for row in rows:
                    lid, kind, body = row["lesson_id"], row["kind"], row["body"]
                    if not is_retired_answer(lessons.get(lid), kind, body):
                        continue
                    record = {
                        "lesson_id": lid,
                        "kind": kind,
                        "body": body,
                        "updated": row["updated"],
                        "correct": row["correct"],
                        "archived": archived_at,
                    }
                    place_name = self._retired_answer_place_key(lid, kind, body)
                    self._conn.execute(
                        "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
                        "ON CONFLICT(name) DO NOTHING",
                        (place_name, json.dumps(record, sort_keys=True), archived_at),
                    )
                    self._conn.execute(
                        "DELETE FROM responses WHERE lesson_id=? AND kind=? AND body=?",
                        (lid, kind, body),
                    )
                    moved.append(record)
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
        return moved

    def retired_answers(self) -> list[dict]:
        """Return archived retired answers with their saved scoring and timestamps."""
        prefix = f"{_RETIRED_ANSWER_PLACE_PREFIX}:"
        with self._lock:
            self._require_usable_unlocked()
            rows = self._conn.execute(
                "SELECT value FROM places WHERE substr(name, 1, ?) = ? ORDER BY name",
                (len(prefix), prefix),
            ).fetchall()
        items = [json.loads(row["value"]) for row in rows]
        items.sort(
            key=lambda item: (item["lesson_id"], item["kind"], item["archived"], item["body"])
        )
        return items

    def migrate_stage_layout(self, lesson, *, now: float | None = None) -> bool:
        """Migrate one lesson's saved stage row to its target layout and mark the store.

        Updates `stages` and writes the internal layout marker in `places` in one BEGIN IMMEDIATE
        transaction so a fault rolls both back. Already-marked stores and unrelated or unlisted
        stage rows are left untouched. Returns True when a migration transaction commits.
        """
        spec = stage_layout_migration(lesson)
        if spec is None:
            return False
        migrated_at = float(time.time() if now is None else now)
        place_name = stage_layout_place_key(lesson.id)
        target = spec["target_layout"]
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return False
            marker = self._conn.execute(
                "SELECT value FROM places WHERE name=?",
                (place_name,),
            ).fetchone()
            if marker is not None and marker["value"] == target:
                return False
            row = self._conn.execute(
                "SELECT stage, furthest FROM stages WHERE lesson_id=?",
                (lesson.id,),
            ).fetchone()
            if (
                row is not None
                and _translate_stage_row(row["stage"], row["furthest"], spec) is None
                and not _is_target_stage_row(row["stage"], row["furthest"], spec)
            ):
                return False
            self._begin_immediate_clean_unlocked()
            try:
                marker = self._conn.execute(
                    "SELECT value FROM places WHERE name=?",
                    (place_name,),
                ).fetchone()
                if marker is not None and marker["value"] == target:
                    self._conn.rollback()
                    return False
                row = self._conn.execute(
                    "SELECT stage, furthest FROM stages WHERE lesson_id=?",
                    (lesson.id,),
                ).fetchone()
                if row is not None:
                    translated = _translate_stage_row(row["stage"], row["furthest"], spec)
                    if translated is not None:
                        new_stage, new_furthest = translated
                        self._conn.execute(
                            "UPDATE stages SET stage=?, furthest=? WHERE lesson_id=?",
                            (new_stage, new_furthest, lesson.id),
                        )
                    elif not _is_target_stage_row(row["stage"], row["furthest"], spec):
                        self._conn.rollback()
                        return False
                self._conn.execute(
                    "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET value=excluded.value, "
                    "updated=excluded.updated",
                    (place_name, target, migrated_at),
                )
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
        return True

    def migrate_stage_layouts(self, lessons, *, now: float | None = None) -> list[int]:
        """Apply every active named stage-layout migration for the loaded `lessons`."""
        migrated: list[int] = []
        for lid in sorted(STAGE_LAYOUT_MIGRATIONS):
            lesson = lessons.get(lid)
            if lesson is not None and self.migrate_stage_layout(lesson, now=now):
                migrated.append(lid)
        return migrated

    def has_any_response(self, lesson_id: int) -> bool:
        """True if any response row (fresh/late prediction or check/retry) exists for the lesson."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM responses WHERE lesson_id=? LIMIT 1",
                (lesson_id,),
            ).fetchone()
        return row is not None

    def record_stage(self, lesson_id: int, stage: str, position: int, *, clock=None) -> None:
        """Remember the stage the learner is on, and keep the furthest position ever reached.

        `position` is the stage's index in the lesson's own order. Stepping back lowers the
        current stage but never the furthest, so going back to re-read the setup does not lock
        the stages already seen. Fails closed on a blank stage or a negative position, which no
        real walk produces.
        """
        stage = (stage or "").strip()
        if not stage:
            raise ValueError("a stage cannot be blank")
        if position < 0:
            raise ValueError("a stage position cannot be negative")

        updated = clock() if clock else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO stages(lesson_id, stage, furthest, updated) VALUES(?, ?, ?, ?) "
                "ON CONFLICT(lesson_id) DO UPDATE SET stage=excluded.stage, "
                "furthest=MAX(furthest, excluded.furthest), updated=excluded.updated",
                (lesson_id, stage, position, updated),
            )
            self._conn.commit()

    def get_stage(self, lesson_id: int):
        """The stage last shown and the furthest position reached, or None if never recorded."""
        with self._lock:
            row = self._conn.execute(
                "SELECT stage, furthest FROM stages WHERE lesson_id=?", (lesson_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_effective_stage(self, lesson):
        """Read-only saved stage for `lesson`, translating an unmigrated old-layout row."""
        spec = stage_layout_migration(lesson)
        with self._lock:
            self._require_usable_unlocked()
            row = self._conn.execute(
                "SELECT stage, furthest FROM stages WHERE lesson_id=?", (lesson.id,)
            ).fetchone()
            if row is None:
                return None
            stage, furthest = row["stage"], row["furthest"]
            if spec is not None:
                marker = self._conn.execute(
                    "SELECT value FROM places WHERE name=?",
                    (stage_layout_place_key(lesson.id),),
                ).fetchone()
                if marker is None or marker["value"] != spec["target_layout"]:
                    translated = _translate_stage_row(stage, furthest, spec)
                    if translated is not None:
                        stage, furthest = translated
        return {"stage": stage, "furthest": furthest}

    def record_place(self, name: str, value: str, *, clock=None) -> None:
        """Remember where the learner was left in a place outside the lessons (the rack).

        Fails closed on a blank value, which no real visit produces.
        """
        value = (value or "").strip()
        if not value:
            raise ValueError("a place cannot be blank")
        updated = clock() if clock else None
        with self._lock:
            self._conn.execute(
                "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET value=excluded.value, updated=excluded.updated",
                (name, value, updated),
            )
            self._conn.commit()

    def get_place(self, name: str):
        """Where the learner was last left in a place, or None if never."""
        with self._lock:
            row = self._conn.execute("SELECT value FROM places WHERE name=?", (name,)).fetchone()
        return row["value"] if row else None

    def store_id(self) -> str | None:
        """Return this learner store's durable identity, or None if not yet stamped."""
        with self._lock:
            self._require_usable_unlocked()
            row = self._conn.execute(
                "SELECT value FROM places WHERE name=?", (_STORE_ID_PLACE,)
            ).fetchone()
        return row["value"] if row and row["value"] else None

    def ensure_store_id(self) -> str:
        """Return this learner store's durable identity, minting and saving one if absent."""
        with self._lock:
            self._require_usable_unlocked()
            row = self._conn.execute(
                "SELECT value FROM places WHERE name=?", (_STORE_ID_PLACE,)
            ).fetchone()
            if row is not None and row["value"]:
                return row["value"]
            candidate = uuid4().hex
            self._begin_immediate_clean_unlocked()
            try:
                self._conn.execute(
                    "INSERT INTO places(name, value, updated) VALUES(?, ?, NULL) "
                    "ON CONFLICT(name) DO UPDATE SET value=excluded.value "
                    "WHERE places.value=''",
                    (_STORE_ID_PLACE, candidate),
                )
                row = self._conn.execute(
                    "SELECT value FROM places WHERE name=?", (_STORE_ID_PLACE,)
                ).fetchone()
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
        return row["value"]

    def get(self, lesson_id: int):
        """Everything known about one lesson's progress, prediction included."""
        with self._lock:
            # LEFT JOIN, not an inner one: a lesson that has been opened but not yet
            # predicted still has progress worth reporting, and must not vanish here.
            row = self._conn.execute(
                "SELECT p.lesson_id, p.opened, p.completed, p.updated, r.body AS prediction "
                "FROM progress p "
                "LEFT JOIN responses r ON r.lesson_id = p.lesson_id AND r.kind = ? "
                "WHERE p.lesson_id = ?",
                (PREDICTION, lesson_id),
            ).fetchone()
        return dict(row) if row else None

    def record_stamps(self, stamps, *, backfill=False) -> bool:
        """Count each event once, keeping the first evidence and any retired badge rows."""
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return False
            with self._conn:
                expired = ({row[0] for row in self._conn.execute("SELECT digest FROM stamp_events")}
                           if backfill else set())
                for stamp in stamps:
                    digest = bytes.fromhex(stamp.get("watermark", stamp["digest"]))
                    expired.discard(digest)
                    inserted = self._conn.execute(
                        "INSERT INTO stamp_events(digest) VALUES(?) ON CONFLICT DO NOTHING",
                        (digest,),
                    )
                    if inserted.rowcount:
                        self._conn.execute(
                            "INSERT INTO stamps(instrument, first_ts, count, provenance, digest) "
                            "VALUES(?, ?, 1, ?, ?) ON CONFLICT(instrument) DO UPDATE SET "
                            "count=stamps.count + 1",
                            (stamp["instrument"], stamp["first_ts"],
                             json.dumps(stamp["provenance"]), stamp["digest"]),
                        )
                if expired:
                    self._conn.executemany("DELETE FROM stamp_events WHERE digest=?",
                                           ((digest,) for digest in expired))
            return True

    def stamps(self) -> list[dict]:
        """The stamps earned so far, with the evidence of each first reception."""
        with self._lock:
            self._require_usable_unlocked()
            rows = self._conn.execute(
                "SELECT instrument, first_ts, count, provenance, digest FROM stamps"
            ).fetchall()
        return [{**dict(row), "provenance": json.loads(row["provenance"])} for row in rows]

    @staticmethod
    def _decode_pass_row(kind: AttemptKind, row) -> dict:
        out = dict(row)
        for col in kind.json_pass_columns:
            if col in out and isinstance(out[col], str):
                out[col] = json.loads(out[col])
        return out

    @staticmethod
    def _resolve_attempt_id(
        kind: AttemptKind,
        attempt_id: str | None,
        source: dict | None = None,
        *,
        generate: bool = False,
    ) -> str | None:
        if kind.identity_column is None:
            if attempt_id is not None:
                raise ValueError(
                    f"attempt kind {kind.kind!r} does not define an identity_column"
                )
            return None
        resolved = attempt_id
        if resolved is None and source is not None:
            resolved = source.get(kind.identity_column)
        if resolved is None and generate:
            resolved = uuid4().hex
        if kind == CHALLENGE_KIND and resolved == "":
            # Migrated legacy rows keep their timestamp identity until the next Start.
            return resolved
        if not isinstance(resolved, str) or not resolved.strip():
            raise ValueError(
                f"attempt kind {kind.kind!r} requires a non-empty {kind.identity_column!r}"
            )
        return resolved

    @staticmethod
    def _pass_columns_and_values(
        kind: AttemptKind,
        key,
        started_at: float,
        slot,
        pass_row: dict,
        *,
        attempt_id: str | None = None,
    ) -> tuple[list[str], list, str | None]:
        Progress._validate_attempt_key(kind, key)
        if kind.slot_column is not None and slot is None:
            raise ValueError(f"attempt kind {kind.kind!r} requires a slot value")
        if kind.slot_column is None and slot is not None:
            raise ValueError(f"attempt kind {kind.kind!r} does not accept a slot value")
        resolved_id = Progress._resolve_attempt_id(kind, attempt_id, pass_row)
        missing = [col for col in kind.pass_columns if col not in pass_row]
        if missing:
            raise ValueError(
                f"attempt kind {kind.kind!r} pass_row missing columns: {', '.join(missing)}"
            )
        cols = [kind.key_column, "started_at"]
        vals = [key, started_at]
        if kind.identity_column is not None:
            cols.append(kind.identity_column)
            vals.append(resolved_id)
        if kind.slot_column is not None:
            cols.append(kind.slot_column)
            vals.append(slot)
        json_cols = set(kind.json_pass_columns)
        for col in kind.pass_columns:
            cols.append(col)
            val = pass_row[col]
            vals.append(json.dumps(val) if col in json_cols else val)
        return cols, vals, resolved_id

    @staticmethod
    def _validate_attempt_key(kind: AttemptKind, key) -> None:
        if type(key) is not kind.key_type:
            raise TypeError(f"{kind.kind} attempt key must be {kind.key_type.__name__}")

    @staticmethod
    def _attempt_id_place_key(kind: AttemptKind, key) -> str:
        Progress._validate_attempt_key(kind, key)
        return Progress._attempt_id_place_prefix(kind) + str(key)

    @staticmethod
    def _attempt_id_place_prefix(kind: AttemptKind) -> str:
        type_tag = "i" if kind.key_type is int else "t"
        return f"{_ATTEMPT_ID_PLACE_PREFIX}:{kind.kind}:{type_tag}:"

    @staticmethod
    def _prepare_guarded_pass_insert(
        kind: AttemptKind,
        key,
        started_at: float,
        slot,
        pass_row: dict,
        *,
        attempt_id: str | None = None,
        window_s: int | None = None,
        attempt_seq: str | None = None,
        check_seq: bool = False,
    ) -> tuple[str, tuple]:
        """Build an atomic insert-once pass SQL guarded on the matching attempt row."""
        cols, vals, resolved_id = Progress._pass_columns_and_values(
            kind, key, started_at, slot, pass_row, attempt_id=attempt_id,
        )
        placeholders = ", ".join("?" for _ in cols)
        guards = [f"{kind.key_column}=?", "started_at=?"]
        guard_vals: list = [key, started_at]
        if window_s is not None:
            guards.append("window_s=?")
            guard_vals.append(window_s)
        if kind.identity_column is not None:
            guards.append(f"{kind.identity_column}=?")
            guard_vals.append(resolved_id)
        for col in kind.replay_binding_columns:
            guards.append(f"{col}=?")
            guard_vals.append(pass_row[col])
        where_sql = " AND ".join(guards)
        seq_guard = ""
        seq_vals: tuple = ()
        if check_seq:
            place_key = Progress._attempt_id_place_key(kind, key)
            if attempt_seq is not None:
                seq_guard = " AND EXISTS (SELECT 1 FROM places WHERE name=? AND value=?)"
                seq_vals = (place_key, attempt_seq)
            else:
                seq_guard = " AND NOT EXISTS (SELECT 1 FROM places WHERE name=?)"
                seq_vals = (place_key,)
        sql = (
            f"INSERT INTO {kind.passes_table}({', '.join(cols)}) "
            f"SELECT {placeholders} "
            f"WHERE EXISTS ("
            f"  SELECT 1 FROM {kind.attempts_table} "
            f"  WHERE {where_sql}"
            f"){seq_guard} ON CONFLICT DO NOTHING"
        )
        return sql, (*vals, *guard_vals, *seq_vals)

    @staticmethod
    def _validate_attempt_extra(kind: AttemptKind, extra: dict) -> None:
        expected = set(kind.attempt_columns)
        provided = set(extra.keys())
        if provided != expected:
            missing = sorted(expected - provided)
            unexpected = sorted(provided - expected)
            raise ValueError(
                f"attempt kind {kind.kind!r} attempt columns mismatch "
                f"(missing={missing}, unexpected={unexpected})"
            )

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    @property
    def quarantined_reason(self) -> str | None:
        with self._lock:
            return self._quarantined_reason

    def _require_usable_unlocked(self) -> None:
        if self._quarantined_reason is not None:
            raise sqlite3.OperationalError(self._quarantined_reason)

    def _quarantine_unlocked(self, reason: str) -> None:
        self._quarantined_reason = reason
        self._closed = True
        try:
            self._conn.close()
        except sqlite3.Error:
            pass

    def _check_fresh_identity_unlocked(self, kind: AttemptKind, key, attempt_id: str) -> None:
        assert kind.identity_column is not None
        id_col = kind.identity_column
        existing = self._conn.execute(
            f"SELECT 1 FROM {kind.attempts_table} WHERE {kind.key_column}=? AND {id_col}=? "
            f"UNION ALL "
            f"SELECT 1 FROM {kind.passes_table} WHERE {kind.key_column}=? AND {id_col}=? "
            f"LIMIT 1",
            (key, attempt_id, key, attempt_id),
        ).fetchone()
        if existing is not None:
            raise ValueError(
                f"attempt kind {kind.kind!r} cannot reuse {id_col} {attempt_id!r}"
            )

    def _issue_attempt_identity_unlocked(
        self, kind: AttemptKind, key, started_at: float,
    ) -> tuple[str, str | None]:
        """Issue a durable, strictly monotonic attempt identity inside an active transaction."""
        row = self._conn.execute(
            "SELECT value FROM places WHERE name=?",
            (_ATTEMPT_SEQ_PLACE,),
        ).fetchone()
        next_seq = (int(row["value"]) if row is not None else 0) + 1
        seq_str = str(next_seq)
        self._conn.execute(
            "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value, updated=excluded.updated",
            (_ATTEMPT_SEQ_PLACE, seq_str, started_at),
        )
        place_key = self._attempt_id_place_key(kind, key)
        self._conn.execute(
            "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value, updated=excluded.updated",
            (place_key, seq_str, started_at),
        )
        issued_id = None
        if kind.identity_column is not None:
            issued_id = f"att-{next_seq:012d}-{uuid4().hex[:8]}"
            self._check_fresh_identity_unlocked(kind, key, issued_id)
        return seq_str, issued_id

    def _insert_attempt_pass_unlocked(
        self,
        kind: AttemptKind,
        key,
        started_at: float,
        slot,
        pass_row: dict,
        *,
        attempt_id: str | None = None,
        window_s: int | None = None,
        attempt_seq: str | None = None,
        check_seq: bool = False,
    ) -> bool:
        sql, params = self._prepare_guarded_pass_insert(
            kind,
            key,
            started_at,
            slot,
            pass_row,
            attempt_id=attempt_id,
            window_s=window_s,
            attempt_seq=attempt_seq,
            check_seq=check_seq,
        )
        return bool(self._conn.execute(sql, params).rowcount)

    def _begin_immediate_clean_unlocked(self) -> None:
        if self._conn.in_transaction:
            rb_err = None
            try:
                self._conn.rollback()
            except sqlite3.Error as exc:
                rb_err = exc
            if rb_err is not None or self._conn.in_transaction:
                detail = str(rb_err) if rb_err is not None else "transaction remained open"
                msg = f"progress store quarantined after unconfirmed rollback: {detail}"
                self._quarantine_unlocked(msg)
                raise sqlite3.OperationalError(msg) from rb_err
        self._conn.execute("BEGIN IMMEDIATE")

    def _rollback_or_quarantine_unlocked(self, exc: BaseException) -> None:
        rollback_error = None
        if self._conn.in_transaction:
            try:
                self._conn.rollback()
            except sqlite3.Error as rb_exc:
                rollback_error = rb_exc
        if rollback_error is not None or self._conn.in_transaction:
            detail = (
                str(rollback_error) if rollback_error is not None
                else "transaction remained open"
            )
            orig_detail = str(exc) or exc.__class__.__name__
            msg = (
                f"progress store quarantined after unconfirmed rollback: {detail} "
                f"(original error: {orig_detail})"
            )
            self._quarantine_unlocked(msg)
            # Chain the failing operation's traceback and retain the rollback error separately.
            raise RollbackQuarantineError(
                msg,
                original_error=exc,
                rollback_error=rollback_error,
            ) from exc

    def stage_attempt(
        self,
        kind: AttemptKind,
        key,
        started_at: float,
        window_s: int,
        *,
        extra: dict | None = None,
        on_staged=None,
        attempt_id: str | None = None,
        expected_prior_id=_UNSET,
    ) -> bool:
        """Upsert an attempt in an uncommitted transaction; commit only if `on_staged` succeeds."""
        self._validate_attempt_key(kind, key)
        if attempt_id is not None:
            raise ValueError(
                f"attempt kind {kind.kind!r} issues its own durable identity; "
                f"caller-supplied attempt_id is not permitted"
            )
        if expected_prior_id is not _UNSET and kind.identity_column is None:
            raise ValueError(
                f"attempt kind {kind.kind!r} does not define an identity_column "
                f"for expected_prior_id"
            )
        extra_cols = dict(extra or {})
        self._validate_attempt_extra(kind, extra_cols)
        cols = [kind.key_column, "started_at", "window_s"]
        update_cols = ["started_at", "window_s"]
        if kind.identity_column is not None:
            cols.append(kind.identity_column)
            update_cols.append(kind.identity_column)
        cols.extend(kind.attempt_columns)
        update_cols.extend(kind.attempt_columns)
        placeholders = ", ".join("?" for _ in cols)
        updates = ", ".join(f"{col}=excluded.{col}" for col in update_cols)
        pass_id_to_hook = on_staged is not None and _callback_accepts_arg(on_staged)
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return False
            self._begin_immediate_clean_unlocked()
            try:
                if expected_prior_id is not _UNSET:
                    assert kind.identity_column is not None
                    prior_row = self._conn.execute(
                        f"SELECT {kind.identity_column} FROM {kind.attempts_table} "
                        f"WHERE {kind.key_column}=?",
                        (key,),
                    ).fetchone()
                    actual_prior_id = prior_row[0] if prior_row is not None else None
                    if actual_prior_id != expected_prior_id:
                        raise AttemptSuperseded(
                            f"attempt for {kind.display_label} {key!r} was superseded "
                            f"by a newer Start"
                        )
                _, resolved_id = self._issue_attempt_identity_unlocked(kind, key, started_at)
                val_list: list = [key, started_at, window_s]
                if kind.identity_column is not None:
                    val_list.append(resolved_id)
                val_list.extend(extra_cols[col] for col in kind.attempt_columns)
                self._conn.execute(
                    f"INSERT INTO {kind.attempts_table}({', '.join(cols)}) VALUES({placeholders}) "
                    f"ON CONFLICT({kind.key_column}) DO UPDATE SET {updates}",
                    tuple(val_list),
                )
                if on_staged is not None:
                    if pass_id_to_hook:
                        on_staged(resolved_id)
                    else:
                        on_staged()
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
            return True

    def start_attempt(
        self,
        kind: AttemptKind,
        key,
        started_at: float,
        window_s: int,
        *,
        attempt_id: str | None = None,
        **extra,
    ) -> bool:
        """Upsert one attempt row (including any kind.attempt_columns) without altering passes."""
        return self.stage_attempt(
            kind,
            key,
            started_at,
            window_s,
            extra=extra,
            attempt_id=attempt_id,
        )

    def restore_attempt(self, kind: AttemptKind, key, previous: dict | None) -> bool:
        """Restore a key's previous attempt row (including extra columns), or delete if None."""
        self._validate_attempt_key(kind, key)
        extra_needed = (
            (kind.identity_column, *kind.attempt_columns)
            if kind.identity_column is not None
            else kind.attempt_columns
        )
        if previous is not None:
            needed = ("started_at", "window_s", *extra_needed)
            missing = [col for col in needed if col not in previous]
            if missing:
                raise ValueError(
                    f"attempt kind {kind.kind!r} previous attempt missing columns: "
                    f"{', '.join(missing)}"
                )
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return False
            place_key = self._attempt_id_place_key(kind, key)
            if previous is None:
                self._conn.execute(
                    f"DELETE FROM {kind.attempts_table} WHERE {kind.key_column}=?",
                    (key,),
                )
                self._conn.execute("DELETE FROM places WHERE name=?", (place_key,))
            else:
                cols = [kind.key_column, "started_at", "window_s", *extra_needed]
                update_cols = ["started_at", "window_s", *extra_needed]
                placeholders = ", ".join("?" for _ in cols)
                updates = ", ".join(f"{col}=excluded.{col}" for col in update_cols)
                values = (
                    key,
                    previous["started_at"],
                    previous["window_s"],
                    *(previous[col] for col in extra_needed),
                )
                self._conn.execute(
                    f"INSERT INTO {kind.attempts_table}({', '.join(cols)}) "
                    f"VALUES({placeholders}) "
                    f"ON CONFLICT({kind.key_column}) DO UPDATE SET {updates}",
                    values,
                )
                row = self._conn.execute(
                    "SELECT value FROM places WHERE name=?",
                    (_ATTEMPT_SEQ_PLACE,),
                ).fetchone()
                next_seq = (int(row["value"]) if row is not None else 0) + 1
                self._conn.execute(
                    "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "value=excluded.value, updated=excluded.updated",
                    (_ATTEMPT_SEQ_PLACE, str(next_seq), previous["started_at"]),
                )
                self._conn.execute(
                    "INSERT INTO places(name, value, updated) VALUES(?, ?, ?) "
                    "ON CONFLICT(name) DO UPDATE SET "
                    "value=excluded.value, updated=excluded.updated",
                    (place_key, str(next_seq), previous["started_at"]),
                )
            self._conn.commit()
            return True

    def attempt(self, kind: AttemptKind, key) -> dict:
        """Return a key's current attempt, its own pass(es), newest pass overall, and pass count."""
        self._validate_attempt_key(kind, key)
        attempt_cols_list = [kind.key_column, "started_at", "window_s"]
        if kind.identity_column is not None:
            attempt_cols_list.append(kind.identity_column)
        attempt_cols_list.extend(kind.attempt_columns)
        attempt_cols = ", ".join(attempt_cols_list)
        pass_cols_list = [kind.key_column, "started_at"]
        if kind.identity_column is not None:
            pass_cols_list.append(kind.identity_column)
        if kind.slot_column is not None:
            pass_cols_list.append(kind.slot_column)
        pass_cols_list.extend(kind.pass_columns)
        pass_cols = ", ".join(pass_cols_list)
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
            attempt_row = self._conn.execute(
                f"SELECT {attempt_cols} FROM {kind.attempts_table} WHERE {kind.key_column}=?",
                (key,),
            ).fetchone()
            attempt_pass_rows = []
            if attempt_row is not None:
                where_parts = [f"{kind.key_column}=?", "started_at=?"]
                where_vals: list = [key, attempt_row["started_at"]]
                if kind.identity_column is not None:
                    where_parts.append(f"{kind.identity_column}=?")
                    where_vals.append(attempt_row[kind.identity_column])
                where_sql = " AND ".join(where_parts)
                if kind.slot_column is not None:
                    attempt_pass_rows = self._conn.execute(
                        f"SELECT {pass_cols} FROM {kind.passes_table} "
                        f"WHERE {where_sql} "
                        f"ORDER BY {kind.slot_column}",
                        tuple(where_vals),
                    ).fetchall()
                else:
                    row = self._conn.execute(
                        f"SELECT {pass_cols} FROM {kind.passes_table} WHERE {where_sql}",
                        tuple(where_vals),
                    ).fetchone()
                    if row is not None:
                        attempt_pass_rows = [row]
            pass_order = "passed_at DESC, started_at DESC"
            if kind == CHALLENGE_KIND:
                pass_order += ", attempt_id DESC"
            pass_row = self._conn.execute(
                f"SELECT {pass_cols} FROM {kind.passes_table} WHERE {kind.key_column}=? "
                f"ORDER BY {pass_order} LIMIT 1",
                (key,),
            ).fetchone()
            count = self._conn.execute(
                f"SELECT COUNT(*) FROM {kind.passes_table} WHERE {kind.key_column}=?",
                (key,),
            ).fetchone()[0]
            latest = self._decode_pass_row(kind, pass_row) if pass_row else None
            if kind == CHALLENGE_KIND:
                if latest is None:
                    self._challenge_history.pop(key, None)
                else:
                    self._challenge_history[key] = {
                        "passes": count, "latest_pass": deepcopy(latest),
                    }
        attempt_passes = [self._decode_pass_row(kind, r) for r in attempt_pass_rows]
        attempt_pass = attempt_passes[0] if attempt_passes else None
        return {
            "attempt": dict(attempt_row) if attempt_row else None,
            "attempt_pass": attempt_pass,
            "attempt_passes": attempt_passes,
            "latest_pass": latest,
            "passes": count,
        }

    def increment_attempt_tries(
        self,
        kind: AttemptKind,
        key,
        started_at: float,
        *,
        attempt_id: str,
        replay_binding: dict | None = None,
    ) -> int | None:
        """Atomically increment tries only if this exact attempt is current and not yet passed."""
        self._validate_attempt_key(kind, key)
        if "tries" not in kind.attempt_columns:
            raise ValueError(f"attempt kind {kind.kind!r} does not define a 'tries' column")
        resolved_id = self._resolve_attempt_id(kind, attempt_id)
        where_parts = [f"{kind.key_column}=?", "started_at=?"]
        params: list = [key, started_at]
        if kind.identity_column is not None:
            where_parts.append(f"{kind.identity_column}=?")
            params.append(resolved_id)
        binding = dict(replay_binding or {})
        for col in kind.replay_binding_columns:
            if col not in binding:
                raise ValueError(
                    f"attempt kind {kind.kind!r} increment_attempt_tries missing binding {col!r}"
                )
            where_parts.append(f"{col}=?")
            params.append(binding[col])
        pass_where = [f"{kind.key_column}=?"]
        pass_params: list = [key]
        if kind.identity_column is not None:
            pass_where.append(f"{kind.identity_column}=?")
            pass_params.append(resolved_id)
        else:
            pass_where.append("started_at=?")
            pass_params.append(started_at)
        sql = (
            f"UPDATE {kind.attempts_table} "
            f"SET tries = tries + 1 "
            f"WHERE {' AND '.join(where_parts)} "
            f"  AND NOT EXISTS ("
            f"    SELECT 1 FROM {kind.passes_table} "
            f"    WHERE {' AND '.join(pass_where)}"
            f"  ) "
            f"RETURNING tries"
        )
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
            self._begin_immediate_clean_unlocked()
            try:
                row = self._conn.execute(sql, (*params, *pass_params)).fetchone()
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
            return int(row[0]) if row is not None else None

    def record_attempt_pass(
        self,
        kind: AttemptKind,
        key,
        started_at: float,
        slot,
        pass_row: dict,
        *,
        attempt_id: str | None = None,
        tries_from_attempt: bool = False,
    ) -> bool | tuple[bool, int | None]:
        """Insert one pass row atomically only if the matching attempt still exists."""
        if not tries_from_attempt:
            sql, params = self._prepare_guarded_pass_insert(
                kind, key, started_at, slot, pass_row, attempt_id=attempt_id,
            )
            with self._lock:
                self._require_usable_unlocked()
                if self._closed:
                    return False
                with self._conn:
                    return bool(self._conn.execute(sql, params).rowcount)

        if "tries" not in kind.attempt_columns or "tries" not in kind.pass_columns:
            raise ValueError(
                f"attempt kind {kind.kind!r} requires 'tries' in both attempt_columns and "
                f"pass_columns for tries_from_attempt=True"
            )
        row_for_cols = {**pass_row, "tries": 0}
        cols, vals, resolved_id = self._pass_columns_and_values(
            kind, key, started_at, slot, row_for_cols, attempt_id=attempt_id,
        )
        select_exprs: list[str] = []
        select_vals: list = []
        for col, val in zip(cols, vals, strict=True):
            if col == "tries":
                select_exprs.append("a.tries + 1")
            else:
                select_exprs.append("?")
                select_vals.append(val)
        guards = [f"a.{kind.key_column}=?", "a.started_at=?"]
        guard_vals: list = [key, started_at]
        if kind.identity_column is not None:
            guards.append(f"a.{kind.identity_column}=?")
            guard_vals.append(resolved_id)
        for col in kind.replay_binding_columns:
            guards.append(f"a.{col}=?")
            guard_vals.append(pass_row[col])
        sql = (
            f"INSERT INTO {kind.passes_table}({', '.join(cols)}) "
            f"SELECT {', '.join(select_exprs)} "
            f"FROM {kind.attempts_table} AS a "
            f"WHERE {' AND '.join(guards)} "
            f"ON CONFLICT DO NOTHING RETURNING tries"
        )
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
            self._begin_immediate_clean_unlocked()
            try:
                row = self._conn.execute(sql, (*select_vals, *guard_vals)).fetchone()
                if row is None:
                    self._conn.commit()
                    return False, None
                recorded_tries = int(row[0])
                upd_where = [f"{kind.key_column}=?", "started_at=?"]
                upd_params: list = [recorded_tries, key, started_at]
                if kind.identity_column is not None:
                    upd_where.append(f"{kind.identity_column}=?")
                    upd_params.append(resolved_id)
                self._conn.execute(
                    f"UPDATE {kind.attempts_table} SET tries=? WHERE {' AND '.join(upd_where)}",
                    tuple(upd_params),
                )
                self._conn.commit()
                return True, recorded_tries
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise

    def credit_attempts(self, kind: AttemptKind, stamps, qualifies) -> list[dict]:
        """Credit open live_reception attempts in one transaction using guarded insert-once."""
        if kind.credit != "live_reception":
            raise ValueError(
                f"credit_attempts only accepts live_reception kinds, got {kind.credit!r}"
            )
        attempt_cols = [kind.key_column, "started_at", "window_s"]
        if kind.identity_column is not None:
            attempt_cols.append(kind.identity_column)
        attempt_cols.extend(kind.attempt_columns)
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return []
            credited: list[dict] = []
            with self._conn:
                seq_prefix = self._attempt_id_place_prefix(kind)
                seq_join = (
                    f"LEFT JOIN places ai ON ai.name = ? "
                    f"|| CAST(c.{kind.key_column} AS TEXT)"
                )
                if kind.slot_column is None:
                    col_sql = ", ".join(f"c.{col}" for col in attempt_cols)
                    id_join = (
                        f" AND p.{kind.identity_column} = c.{kind.identity_column}"
                        if kind.identity_column is not None
                        else ""
                    )
                    raw_rows = self._conn.execute(
                        f"SELECT {col_sql}, ai.value AS __attempt_seq__ "
                        f"FROM {kind.attempts_table} c "
                        f"{seq_join} "
                        f"WHERE NOT EXISTS ("
                        f"  SELECT 1 FROM {kind.passes_table} p "
                        f"  WHERE p.{kind.key_column} = c.{kind.key_column} "
                        f"    AND p.started_at = c.started_at{id_join}"
                        f") ORDER BY c.{kind.key_column}",
                        (seq_prefix,),
                    ).fetchall()
                    open_attempts: list[tuple[dict, str | None]] = []
                    for row in raw_rows:
                        item = dict(row)
                        seq = item.pop("__attempt_seq__")
                        open_attempts.append((item, seq))
                    if not open_attempts:
                        return []
                    for stamp in stamps:
                        if not open_attempts:
                            break
                        remaining: list[tuple[dict, str | None]] = []
                        for attempt, expected_seq in open_attempts:
                            if qualifies(attempt, stamp):
                                pass_row = {
                                    "passed_at": stamp["first_ts"],
                                    "instrument": stamp["instrument"],
                                    "provenance": stamp["provenance"],
                                    "digest": stamp["digest"],
                                }
                                aid = (
                                    attempt[kind.identity_column]
                                    if kind.identity_column is not None
                                    else None
                                )
                                inserted = self._insert_attempt_pass_unlocked(
                                    kind,
                                    attempt[kind.key_column],
                                    attempt["started_at"],
                                    None,
                                    pass_row,
                                    attempt_id=aid,
                                    window_s=attempt["window_s"],
                                    attempt_seq=expected_seq,
                                    check_seq=True,
                                )
                                if inserted:
                                    item = {
                                        kind.key_column: attempt[kind.key_column],
                                        "started_at": attempt["started_at"],
                                        **pass_row,
                                        "event_id": stamp.get("event_id"),
                                    }
                                    if kind.identity_column is not None:
                                        item[kind.identity_column] = aid
                                    credited.append(item)
                            else:
                                remaining.append((attempt, expected_seq))
                        open_attempts = remaining
                else:
                    col_sql = ", ".join(f"c.{col}" for col in attempt_cols)
                    raw_rows = self._conn.execute(
                        f"SELECT {col_sql}, ai.value AS __attempt_seq__ "
                        f"FROM {kind.attempts_table} c "
                        f"{seq_join} "
                        f"ORDER BY c.{kind.key_column}",
                        (seq_prefix,),
                    ).fetchall()
                    open_attempts = []
                    for row in raw_rows:
                        item = dict(row)
                        seq = item.pop("__attempt_seq__")
                        open_attempts.append((item, seq))
                    if not open_attempts:
                        return []
                    id_join = (
                        f" AND p.{kind.identity_column} = c.{kind.identity_column}"
                        if kind.identity_column is not None
                        else ""
                    )
                    id_select = (
                        f", p.{kind.identity_column}"
                        if kind.identity_column is not None
                        else ""
                    )
                    passed_slots = {
                        tuple(row)
                        for row in self._conn.execute(
                            f"SELECT p.{kind.key_column}, p.started_at, p.{kind.slot_column}"
                            f"{id_select} "
                            f"FROM {kind.passes_table} p "
                            f"JOIN {kind.attempts_table} c "
                            f"  ON p.{kind.key_column} = c.{kind.key_column} "
                            f" AND p.started_at = c.started_at{id_join}"
                        ).fetchall()
                    }
                    for stamp in stamps:
                        for attempt, expected_seq in open_attempts:
                            slot = qualifies(attempt, stamp)
                            if slot is None or slot is False:
                                continue
                            if slot is True:
                                raise TypeError(
                                    f"slotted attempt kind {kind.kind!r} qualifies() "
                                    f"must return a slot value or None, not True"
                                )
                            aid = (
                                attempt[kind.identity_column]
                                if kind.identity_column is not None
                                else None
                            )
                            slot_key = (
                                (attempt[kind.key_column], attempt["started_at"], slot, aid)
                                if kind.identity_column is not None
                                else (attempt[kind.key_column], attempt["started_at"], slot)
                            )
                            if slot_key in passed_slots:
                                continue
                            pass_row = {
                                "passed_at": stamp["first_ts"],
                                "instrument": stamp["instrument"],
                                "provenance": stamp["provenance"],
                                "digest": stamp["digest"],
                            }
                            inserted = self._insert_attempt_pass_unlocked(
                                kind,
                                attempt[kind.key_column],
                                attempt["started_at"],
                                slot,
                                pass_row,
                                attempt_id=aid,
                                window_s=attempt["window_s"],
                                attempt_seq=expected_seq,
                                check_seq=True,
                            )
                            if inserted:
                                passed_slots.add(slot_key)
                                item = {
                                    kind.key_column: attempt[kind.key_column],
                                    "started_at": attempt["started_at"],
                                    kind.slot_column: slot,
                                    **pass_row,
                                    "event_id": stamp.get("event_id"),
                                }
                                if kind.identity_column is not None:
                                    item[kind.identity_column] = aid
                                credited.append(item)
            if kind == CHALLENGE_KIND:
                for unit_id in {row["unit_id"] for row in credited}:
                    self._remember_challenge_history_unlocked(unit_id)
            return credited

    def start_challenge(self, unit_id: int, started_at: float, window_s: int) -> bool:
        """Upsert a unit's current live-find attempt without altering earned passes."""
        return self.start_attempt(CHALLENGE_KIND, unit_id, started_at, window_s)

    def restore_challenge(self, unit_id: int, previous: dict | None) -> bool:
        """Restore a unit's previous live-find attempt, or remove it if none existed."""
        return self.restore_attempt(CHALLENGE_KIND, unit_id, previous)

    def challenge(self, unit_id: int) -> dict:
        """Return a unit's current attempt, its own pass, newest pass overall, and pass count."""
        saved = self.attempt(CHALLENGE_KIND, unit_id)
        return {
            "attempt": saved["attempt"],
            "attempt_pass": saved["attempt_pass"],
            "latest_pass": saved["latest_pass"],
            "passes": saved["passes"],
        }

    def _remember_challenge_history_unlocked(self, unit_id: int) -> None:
        # This query has no dependency on the current attempt row. Preserve the last
        # verified result if SQLite cannot read the evidence now.
        try:
            row = self._conn.execute(
                "SELECT *, COUNT(*) OVER () AS pass_count FROM challenge_passes "
                "WHERE unit_id=? ORDER BY passed_at DESC, started_at DESC, attempt_id DESC LIMIT 1",
                (unit_id,),
            ).fetchone()
            if row is not None:
                latest = self._decode_pass_row(CHALLENGE_KIND, row)
                self._challenge_history[unit_id] = {
                    "passes": latest.pop("pass_count"), "latest_pass": latest,
                }
            else:
                self._challenge_history.pop(unit_id, None)
        except (OSError, sqlite3.Error, ValueError):
            pass

    def challenge_history(self, unit_id: int) -> dict | None:
        """Read verified pass evidence independently, retaining it through store failure."""
        self._validate_attempt_key(CHALLENGE_KIND, unit_id)
        with self._lock:
            if not self._closed:
                self._remember_challenge_history_unlocked(unit_id)
            return deepcopy(self._challenge_history.get(unit_id))

    def credit_challenges(self, stamps, qualifies) -> list[dict]:
        """Credit open live-find attempts in one transaction using the first qualifying stamp."""
        return self.credit_attempts(CHALLENGE_KIND, stamps, qualifies)

    def solo_calls(self, solo_id: str, attempt_id: str) -> list[dict]:
        """Return all legal calls recorded for one solo attempt, ordered by band_slot."""
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return []
            rows = self._conn.execute(
                "SELECT solo_id, attempt_id, started_at, band_slot, call, why_key, "
                "call_correct, why_correct, answered_at, item_revision "
                "FROM solo_calls WHERE solo_id=? AND attempt_id=? ORDER BY band_slot",
                (solo_id, attempt_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_solo_complete_pass_ts(self, solo_id: str, leg_count: int) -> float | None:
        """Newest passed_at where all `leg_count` legs passed reception."""
        if leg_count <= 0:
            return None
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                return None
            row = self._conn.execute(
                "SELECT MAX(passed_at) AS done_at "
                "FROM solo_passes "
                "WHERE solo_id=? "
                "GROUP BY attempt_id "
                "HAVING COUNT(DISTINCT band_slot) >= ? "
                "ORDER BY done_at DESC LIMIT 1",
                (solo_id, int(leg_count)),
            ).fetchone()
        return float(row["done_at"]) if row and row["done_at"] is not None else None

    def record_solo_call(
        self,
        solo_id: str,
        attempt_id: str,
        started_at: float,
        band_slot: int,
        *,
        call: str,
        why_key: str,
        call_correct: bool,
        why_correct: bool,
        answered_at: float,
        item_revision: str,
    ) -> bool:
        """Commit one solo legal call in SQLite before any event-log append.

        Guards on the active attempt_id and its heard solo_pass row so a stale or duplicate call
        inserts nothing. If the insert or COMMIT fails, rolls back cleanly or quarantines the
        store when rollback cannot be confirmed.
        """
        with self._lock:
            self._require_usable_unlocked()
            if self._closed:
                raise sqlite3.ProgrammingError("Cannot operate on a closed database.")
            self._begin_immediate_clean_unlocked()
            try:
                cur = self._conn.execute(
                    "INSERT INTO solo_calls("
                    "solo_id, attempt_id, started_at, band_slot, call, why_key, call_correct, "
                    "why_correct, answered_at, item_revision"
                    ") SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ? "
                    "WHERE EXISTS ("
                    "  SELECT 1 FROM solo_attempts WHERE solo_id=? AND attempt_id=?"
                    ") AND EXISTS ("
                    "  SELECT 1 FROM solo_passes "
                    "  WHERE solo_id=? AND attempt_id=? AND band_slot=?"
                    ") ON CONFLICT DO NOTHING",
                    (
                        solo_id,
                        attempt_id,
                        started_at,
                        band_slot,
                        call,
                        why_key,
                        1 if call_correct else 0,
                        1 if why_correct else 0,
                        answered_at,
                        item_revision,
                        solo_id,
                        attempt_id,
                        solo_id,
                        attempt_id,
                        band_slot,
                    ),
                )
                if not cur.rowcount:
                    self._conn.rollback()
                    return False
                self._conn.commit()
            except BaseException as exc:
                self._rollback_or_quarantine_unlocked(exc)
                raise
            return True

    def enroll_recall(self, lesson_ids, *, now: float) -> None:
        """Enrol newly eligible completed lessons into box 1 without overwriting existing rows."""
        ids = [int(lid) for lid in lesson_ids]
        if not ids:
            return
        ts = float(now)
        with self._lock:
            self._conn.executemany(
                "INSERT INTO retrieval(lesson_id, box, last_seen, seen, correct, last_choice) "
                "VALUES(?, 1, ?, 0, 0, NULL) ON CONFLICT(lesson_id) DO NOTHING",
                [(lid, ts) for lid in ids],
            )
            self._conn.commit()

    def get_retrieval(self, lesson_ids) -> dict[int, dict]:
        """Current retrieval rows for the given lesson IDs, keyed by lesson_id."""
        ids = [int(lid) for lid in lesson_ids]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self._lock:
            rows = self._conn.execute(
                "SELECT lesson_id, box, last_seen, seen, correct, last_choice "
                f"FROM retrieval WHERE lesson_id IN ({placeholders})",
                ids,
            ).fetchall()
        return {row["lesson_id"]: dict(row) for row in rows}

    def record_recall(self, lesson_id: int, choice: str, *, correct: bool, now: float) -> int:
        """Record one recall answer and return its new box, refusing if missing or not yet due."""
        choice = (choice or "").strip()
        if not choice:
            raise ValueError("a recall answer cannot be blank")
        ts = float(now)
        with self._lock:
            row = self._conn.execute(
                "SELECT box, last_seen FROM retrieval WHERE lesson_id=?",
                (int(lesson_id),),
            ).fetchone()
            if row is None or not retrieval.is_due(row["box"], row["last_seen"], now=ts):
                raise RecallNotDue(f"lesson {lesson_id} recall card is not due")
            new_box = retrieval.next_box(row["box"], correct)
            self._conn.execute(
                "UPDATE retrieval SET box=?, last_seen=?, seen=seen + 1, "
                "correct=correct + ?, last_choice=? WHERE lesson_id=?",
                (new_box, ts, 1 if correct else 0, choice, int(lesson_id)),
            )
            self._conn.commit()
        return new_box

    def record_replay_seen(self, instrument, *, recording, digest, ts) -> bool:
        """Count one replay with output and retain the first recording as its evidence."""
        with self._lock:
            if self._closed:
                return False
            with self._conn:
                self._conn.execute(
                    "INSERT INTO replays_seen(instrument, first_ts, count, recording, digest) "
                    "VALUES(?, ?, 1, ?, ?) ON CONFLICT(instrument) DO UPDATE SET "
                    "count=replays_seen.count + 1",
                    (instrument, ts, recording, digest),
                )
            return True

    def replays_seen(self) -> dict:
        """Read the separate replay ledger, keyed by instrument."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT instrument, first_ts, count, recording, digest FROM replays_seen"
            ).fetchall()
        return {row["instrument"]: {key: row[key] for key in ("first_ts", "count", "recording",
                                                             "digest")} for row in rows}

    def close(self) -> None:
        """Close the database and fence any late reception writes under the same lock."""
        with self._lock:
            if not self._closed:
                self._closed = True
                self._conn.close()
