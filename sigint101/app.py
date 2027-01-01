# ABOUTME: The SIGINT 101 console — a FastAPI app that serves the touch shell end to end.
# ABOUTME: Wires lessons/progress/events/spectrum with server-side commit-before-reveal.

from __future__ import annotations

import contextvars
import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from collections import Counter, OrderedDict, deque
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import ip_address
from pathlib import Path
from secrets import token_hex, token_urlsafe
from time import monotonic

# Form bodies are decoded with parse_qs rather than Starlette's request.form(). Starlette pulls
# in python-multipart for form parsing even when the body is plain urlencoded, and this console
# keeps its dependency list short enough to install on an ARM board offline.
from urllib.parse import parse_qs
from uuid import uuid4

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException as StarletteHTTPException

from .acars import AcarsDecoder, AcarsUnavailable
from .adsb import DEFAULT_ADSB_HZ, AdsbDecoder, AdsbUnavailable
from .ais import AIS_CHANNEL_A_HZ, AIS_CHANNEL_B_HZ, AisDecoder, AisUnavailable
from .aprs import AprsDecoder, AprsUnavailable
from .apt import DEFAULT_APT_HZ, AptDecoder, AptUnavailable
from .bandmap import CAPTION as BANDMAP_CAPTION
from .bandmap import KEY_LINE as BANDMAP_KEY_LINE
from .bandmap import build_map as build_band_map
from .battery import BatteryGauge
from .buildinfo import read_build
from .capture import Capture, CaptureUnavailable
from .challenges import (
    BENCH_CATALOG,
    BENCH_KIND,
    CHALLENGE_KIND,
    CHALLENGES,
    RESERVED_EVENT_FLAGS,
    AttemptKind,
    bench_for,
    challenge_for,
    format_bench_pass_summary,
    format_evidence,
    format_pass_summary,
    has_bench_display_value,
    matches_bench_decode,
    rack_label,
)
from .challenges import (
    qualifies as challenge_qualifies,
)
from .challenges import (
    status as challenge_status,
)
from .childproc import command_line
from .decode import Decoder, DecodeUnavailable
from .dmr import DmrDecoder, DmrUnavailable
from .events import log_event, read_events
from .exam import (
    EXAM_SIZE,
    PASS_MARK,
    ExamStore,
    PoolError,
    build_exam,
    load_pool,
    next_sim_question,
    score_exam,
    study_note,
)
from .fieldcard import LESSON_PROMPT_LINE, build_field_rows, field_row_for
from .flipper import FlipperError, FlipperSelectionError
from .flipperconsole import FlipperConsole
from .flock import FlockUnavailable, configured_flock_detector
from .hardware import (
    RTLSDR_SERIAL_ENV,
    DeviceSelectionError,
    list_rtlsdr_devices,
    probe_rtlsdr,
    select_rtlsdr_index,
)
from .kiosk import KioskExitBlocked, legacy_exit_gate, request_exit
from .lessons import CHECK_STAGE, COMMIT_STAGE, load_lessons
from .lora import LoRaListener, LoRaSendLost, LoRaTxDisabled, LoRaUnavailable
from .meteor import MeteorDecoder, MeteorUnavailable
from .operate import (
    DEFAULT_INSTRUMENT,
    INSTRUMENTS,
    RECEIVERS,
    decoder_band_note,
    reception_record,
    tunable,
    validate_decoder_hz,
    without_page_words,
)
from .operate import instrument as rack_instrument
from .pocsag import PocsagDecoder, PocsagUnavailable
from .power import DEFAULT_NOTICE_PATH, format_power_notice, read_power_notice
from .ppm import PpmCalibration, PpmUnavailable, measure_pilot_ppm
from .progress import (
    _UNSET,
    AttemptSuperseded,
    Progress,
    RecallNotDue,
    RollbackQuarantineError,
)
from .provenance import (
    BaselineLog,
    compare_to_baseline,
    gather_provenance,
    record_baseline_sample,
)
from .pulse_view import display_stem, load_pulse_view
from .radio_control import (
    CAPTURING,
    CLAIM_QUEUE_WAIT_S,
    LESSON_RADIO_BASELINE,
    NEWER_LESSON,
    STALE_REASON,
    TUNED,
    RadioArbiter,
    ReceptionSink,
    Superseded,
    TuningBusy,
    TuningGate,
    finish_console,
)
from .rayhunter import RayhunterMonitor, RayhunterUnavailable
from .rds import RDSDecoder, RDSUnavailable, configured_rds_hz
from .receiver_lifecycle import (
    OwnedRun,
    RunRef,
    SupervisedReceiver,
    bound_receiver_run,
    daemon,
    owned_run_scope,
    register_owned_run,
)
from .receiver_socket import PortOccupied
from .replay import (
    RECORDINGS_DIR,
    LaunchedReplay,
    Recording,
    RecordingNotFound,
    RecordingRefused,
    ReplayBusy,
    ReplayDecoder,
    ReplayUnavailable,
    canonical_pair_identity,
    list_recordings,
    load_recording,
)
from .retrieval import MAX_CARDS
from .retrieval import due as recall_due
from .safety import LoRaDestinationRefused, lora_send_request, notice_for
from .solos import (
    SOLO_AUDITS,
    SOLO_KIND,
    SOLOS,
    format_solo_payload,
    solo_is_audited,
    validate_solo_catalog,
)
from .solos import (
    qualifies_slot as solo_qualifies_slot,
)
from .spectrum import (
    DEFAULT_BIN,
    DEFAULT_HIGH,
    DEFAULT_LOW,
    SpectrumUnavailable,
    Sweeper,
    SweepNotStalled,
    TuneError,
    validate_gain,
    validate_span,
    validate_target_span,
)
from .sstv import SstvDecoder, SstvUnavailable
from .stamps import STAMP_INSTRUMENTS, mint
from .survey import SurveyUnavailable, WifiSurvey
from .units import UNIT_NUMBERS, UNITS, get_unit, teaching_position, unit_for_lesson

BASE_DIR = Path(__file__).resolve().parent
REPO_DIR = BASE_DIR.parent
PACK_DIR = REPO_DIR / "lesson_packs"
DATA_DIR = (REPO_DIR / "data").resolve()
REPLAY_RUNNING = "a replay is running"


class SoloStandDownError(RuntimeError):
    """A running receiver failed to stand down when starting a solo attempt."""


class SoloSendBusyError(RuntimeError):
    """A LoRa send is in flight or awaiting its report, so a solo Start must wait."""


# Technician exam subelement titles, shown when a learner taps a topic chip on results.
SUBELEMENT_TITLES: dict[str, str] = {
    "T1": "COMMISSION'S RULES",
    "T2": "OPERATING PROCEDURES",
    "T3": "RADIO WAVE PROPAGATION",
    "T4": "AMATEUR RADIO PRACTICES",
    "T5": "ELECTRICAL PRINCIPLES",
    "T6": "ELECTRONIC AND ELECTRICAL COMPONENTS",
    "T7": "PRACTICAL CIRCUITS",
    "T8": "SIGNALS AND EMISSIONS",
    "T9": "ANTENNAS AND FEED LINES",
    "T0": "SAFETY",
}

_NO_RTL_HUNT_NOTICE = "No RTL-\u2060SDR attached: the timer still runs."


@dataclass(frozen=True)
class _AttemptStartOutcome:
    """Structured outcome from `_start_attempt(..., return_outcome=True)`."""

    started_at: float
    error: str | None
    failure_kind: str | None = None
    failure_exc: BaseException | None = None


@dataclass(frozen=True)
class _CarrySnapshot:
    """In-memory snapshot of one lesson's outgoing tuner state for an explicit carry-over."""

    from_lesson: int
    at: float
    sweep_center_hz: int
    sweep_span_hz: int
    sweep_bin_hz: int
    sweep_gain: float | None
    decoder_hz: dict[str, int]


@dataclass(frozen=True)
class LessonEntryToken:
    """Immutable token tying a replay side effect to the lesson boundary it was issued under."""

    seq: int
    at: float | None = None
    lesson_id: int | None = None

    def encode(self, epoch: str) -> str:
        at_part = "" if self.at is None else repr(float(self.at))
        lesson_part = "" if self.lesson_id is None else str(self.lesson_id)
        return f"{epoch}:{self.seq}:{lesson_part}:{at_part}"

    @classmethod
    def decode(cls, raw: str, expected_epoch: str) -> LessonEntryToken | None:
        """Parse an encoded token, returning None when it belongs to a different boot epoch."""
        parts = raw.split(":", 3)
        if len(parts) != 4:
            raise ValueError("invalid entry_token")
        epoch, seq_raw, lesson_raw, at_raw = parts
        try:
            seq = int(seq_raw)
        except ValueError as exc:
            raise ValueError("invalid entry_token") from exc
        if seq < 0:
            raise ValueError("invalid entry_token")
        lesson_id = None
        if lesson_raw != "":
            try:
                lesson_id = int(lesson_raw)
            except ValueError as exc:
                raise ValueError("invalid entry_token") from exc
        at = None
        if at_raw != "":
            try:
                at = float(at_raw)
            except ValueError as exc:
                raise ValueError("invalid entry_token") from exc
            if not math.isfinite(at):
                raise ValueError("invalid entry_token")
        if epoch != expected_epoch:
            return None
        return cls(seq=seq, at=at, lesson_id=lesson_id)


@dataclass(frozen=True)
class _LessonReplayOwner:
    """Active lesson-owned replay run and the entry token it was admitted under."""

    lesson_id: int
    run_id: str
    token: LessonEntryToken


class _LessonReplayGuard:
    """Order lesson boundaries and replay effects under boundary_cond.

    Lifecycle changes take _life first. Reader updates and cancellation take _runs
    only after the boundary, and replay journal I/O runs outside the boundary.
    """

    def __init__(self, state):
        self._state = state
        self._starting: tuple[LessonEntryToken | None] | None = None

    def _is_current_locked(self, token: LessonEntryToken | None) -> bool:
        if token is None:
            return True
        state = self._state
        if token.seq > state.lesson_boundary_seq:
            return False
        if token.at is None:
            return state.lesson_boundary_seq == token.seq
        if token.at < state.lesson_boundary_at:
            return False
        if token.at == state.lesson_boundary_at and state.lesson_boundary_seq != token.seq:
            return False
        return True

    def is_current(self, token: LessonEntryToken | None) -> bool:
        with self._state.boundary_cond:
            return self._is_current_locked(token)

    def require_current(self, token: LessonEntryToken | None) -> None:
        with self._state.boundary_cond:
            if not self._is_current_locked(token):
                raise ReplayBusy(STALE_REASON)

    def issue_start_token(
        self, *, lesson_id: int, at: float | None,
    ) -> LessonEntryToken:
        with self._state.boundary_cond:
            if at is not None and at < self._state.lesson_boundary_at:
                raise ReplayBusy(STALE_REASON)
            return LessonEntryToken(
                seq=self._state.lesson_boundary_seq,
                at=at,
                lesson_id=lesson_id,
            )

    @contextmanager
    def admit_start(self, token: LessonEntryToken | None):
        """Let a fresh lesson tap queue behind retirement of a superseded start only."""
        with self._state.boundary_cond:
            while True:
                if not self._is_current_locked(token):
                    raise ReplayBusy(STALE_REASON)
                if self._starting is None:
                    self._starting = (token,)
                    break
                if token is None or self._is_current_locked(self._starting[0]):
                    raise ReplayBusy(REPLAY_RUNNING)
                self._state.boundary_cond.wait()
        try:
            yield
        finally:
            with self._state.boundary_cond:
                self._starting = None
                self._state.boundary_cond.notify_all()

    def live_refusal(self, *, include_start=False) -> str | None:
        """A superseded lesson can no longer hold the live panel or its receiver claim."""
        with self._state.boundary_cond:
            owner = self._state.lesson_replay_owner_record
            current = owner is None or self._is_current_locked(owner.token)
            if current and self._state.replay.running:
                return REPLAY_RUNNING
            if (include_start and self._starting is not None
                    and self._is_current_locked(self._starting[0])):
                return "a replay is starting"
        return None

    def commit_publish(self, token: LessonEntryToken | None, run_id: str, publish) -> None:
        with self._state.boundary_cond:
            if not self._is_current_locked(token):
                raise ReplayBusy(STALE_REASON)
            publish()
            self._state.lesson_replay_owner = (token.lesson_id, run_id) if token else None
            self._state.lesson_replay_owner_record = (
                _LessonReplayOwner(lesson_id=token.lesson_id, run_id=run_id, token=token)
                if token else None
            )

    def clear_owner(self, run_id: str) -> None:
        with self._state.boundary_cond:
            self._clear_owner_locked(run_id)

    def _clear_owner_locked(self, run_id: str | None) -> None:
        owner = self._state.lesson_replay_owner_record
        if owner is not None and owner.run_id == run_id:
            self._state.lesson_replay_owner = None
            self._state.lesson_replay_owner_record = None

    def commit_stop(self, token: LessonEntryToken | None, run_id: str | None, cancel,
                    *, recover=False) -> None:
        with self._state.boundary_cond:
            if recover:
                owner = self._state.lesson_replay_owner_record
                if owner is None or owner.run_id != run_id or owner.token != token:
                    raise ReplayBusy(STALE_REASON)
            elif not self._is_current_locked(token):
                raise ReplayBusy(STALE_REASON)
            cancel()
            self._clear_owner_locked(run_id)

    def begin_boundary_locked(self, lesson_id: int, at: float) -> LessonEntryToken:
        if at < self._state.lesson_boundary_at:
            raise Superseded(STALE_REASON)
        self._state.lesson_boundary_seq += 1
        self._state.lesson_boundary_at = at
        self._state.boundary_cond.notify_all()
        return LessonEntryToken(seq=self._state.lesson_boundary_seq, at=at, lesson_id=lesson_id)

    def run_if_current(self, token: LessonEntryToken | None, action) -> bool:
        with self._state.boundary_cond:
            if token is not None and not self._is_current_locked(token):
                return False
            action()
            return True

    def owner_superseded_by_locked(
        self, restore_at: float, *, only_lesson_id: int | None = None,
    ) -> str | None:
        """Return the active lesson-owned replay run_id if it predates `restore_at`."""
        record = self._state.lesson_replay_owner_record
        if record is None:
            return None
        if only_lesson_id is not None and record.lesson_id != only_lesson_id:
            return None
        if record.token.at is not None and record.token.at > restore_at:
            return None
        return record.run_id


def start_replay(
    state,
    recording: Recording,
    *,
    lesson_id: int | None = None,
    token: LessonEntryToken | None = None,
    start_at: float | None = None,
) -> OwnedRun:
    """Start a validated recording under the same reservation as the live decoder."""
    replay = state.replay
    guard = state.replay_guard
    if lesson_id is not None and token is None:
        token = guard.issue_start_token(lesson_id=lesson_id, at=start_at)
    with guard.admit_start(token):
        if replay.running:
            raise ReplayBusy(REPLAY_RUNNING)
        if reason := replay.release_failure(pending=True):
            raise ReplayUnavailable(reason)
        deadline = time.monotonic() + CLAIM_QUEUE_WAIT_S
        # Keep the rack/bench handoff in one reservation. A lesson's file-only spawn
        # can retire after a boundary without keeping the incoming poll in the radio queue.
        with state.radio_arbiter.reserve("replay", ReplayUnavailable, deadline):
            guard.require_current(token)
            state.decoder.release()
            if reason := state.decoder.release_failure(pending=True):
                raise ReplayUnavailable(reason)
            if token is None:
                return replay.start_replay(recording)
        return replay.start_replay(recording, token=token)

# The RTL-SDR has one antenna input, so only one of these consumers can hold it at a time.
SDR_CONSUMERS = (
    "sweeper", "decoder", "rds", "adsb", "aprs", "pocsag", "acars", "ais", "dmr",
    "apt", "sstv", "meteor", "capture",
)

# The line glyph a home tile falls back to. The waterfall glyph is the one every lesson earns —
# the spectrogram is the instrument the whole course is built on.
DEFAULT_TILE_GLYPH = "waterfall"

# Where the ADS-B radar is standing. Set to the receiver's own latitude/longitude, the scope turns
# each aircraft's position into a range and bearing; left unset, the scope lists contacts without
# placing them, because a range drawn from a guessed location would be a real-looking lie.
RX_LAT_ENV = "SIGINT101_RX_LAT"
RX_LON_ENV = "SIGINT101_RX_LON"


def _env_float(name: str):
    """Read an environment value as a float, or None if unset or not a number."""
    raw = os.environ.get(name)
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None

# A ppm measurement captures this many seconds of IQ from one station. Shorter than the module
# default so the kiosk's "Measure ppm" tap returns promptly; the trade-off is resolution, which the
# measurement reports so the learner sees how finely it could read.
PPM_SECONDS = 8.0
SHUTDOWN_TOTAL_S = 15.0

# How many recent receptions the console keeps in memory for the rack's log line. The events log
# keeps every one; this only bounds what a poll looks through.
RECEPTION_MEMORY = 200
# Replaying the retained log is expensive. Give the store time to recover after a failure.
STAMP_RETRY_S = 30.0

# The progress store's place name for the rack's last instrument.
RACK_PLACE = "rack"


async def _field(request: Request, name: str) -> str:
    """Pull one field from a posted body — urlencoded form or JSON.

    Starlette's request.form() needs python-multipart. The predict gate posts a plain urlencoded
    form, which parse_qs handles from the stdlib, so the Nomad gains no dependency for one
    radio-button field. JSON is accepted too, for curl and tests.
    """
    raw = (await request.body()).decode("utf-8", "replace")
    if "application/json" in request.headers.get("content-type", ""):
        try:
            return str(json.loads(raw).get(name, ""))
        except (ValueError, AttributeError):
            return ""
    return parse_qs(raw).get(name, [""])[0]


def _is_done(progress: Progress, lesson_id: int) -> bool:
    """Has this lesson been completed? (Opening it is progress, not completion.)"""
    return bool((progress.get(lesson_id) or {}).get("completed"))


def _unit_tiles(lessons: dict, progress: Progress) -> list:
    """Build the home grid: one tile per curriculum unit, carrying its lesson progress.

    No tile is ever locked (D16). A unit counts only the lessons whose packs have loaded, so a
    unit with nothing built yet reads 0/0 and drills into an honest empty page rather than
    pretending to be gated. The first unit that has lessons and is not fully finished reads as
    active ("you are here"); a fully-finished unit reads done; the rest are plainly available.
    """
    tiles = []
    active_marked = False
    for unit in UNITS:
        in_unit = [lessons[i] for i in unit.lesson_ids if i in lessons]
        total = len(in_unit)
        done = sum(1 for lesson in in_unit if _is_done(progress, lesson.id))
        if total and done == total:
            status = "done"
        elif total and not active_marked:
            status = "active"
            active_marked = True
        else:
            status = ""
        tiles.append({
            "id": unit.id,
            "code": f"U{unit.number}",
            "name": unit.title,
            "glyph": unit.glyph,
            "status": status,
            "href": f"/unit/{unit.id}",
            "lessons_total": total,
            "lessons_done": done,
        })
    return tiles


def _lesson_tiles(unit, lessons: dict, progress: Progress) -> list:
    """Build a unit page's grid: one tile per loaded lesson in the unit, in curriculum order.

    Mirrors the unit tiles' status logic one level down: a finished lesson reads done, the first
    unfinished one reads active, the rest are available. Unbuilt lessons are simply skipped — not
    shown as locked (D16) — so the page lists only what a learner can actually open today.
    """
    tiles = []
    active_marked = False
    for lesson_id in unit.lesson_ids:
        if lesson_id not in lessons:
            continue
        lesson = lessons[lesson_id]
        done = _is_done(progress, lesson_id)
        if done:
            status = "done"
        elif not active_marked:
            status = "active"
            active_marked = True
        else:
            status = ""
        tiles.append({
            "id": lesson.id,
            # The code a learner reads is the lesson's place in the teaching order, not its id:
            # ids were handed out as lessons were built and stay the storage keys and URLs.
            "code": f"L{teaching_position(lesson.id)}",
            "name": lesson.title,
            "glyph": DEFAULT_TILE_GLYPH,
            "status": status,
            "href": f"/lesson/{lesson.id}",
            "lessons_total": 1,
            "lessons_done": 1 if done else 0,
            "needs": lesson.hardware_badges,
        })
    return tiles


def _after_complete_href(lesson_id: int, lessons: dict) -> str:
    """Where finishing a lesson leads: the next built lesson in its unit, else the unit's page.

    Teaching order within the unit, skipping ids whose packs have not loaded, so the learner goes
    straight on to what they can actually open. The end of a unit returns to it, where its tiles
    show the unit finished.
    """
    unit = unit_for_lesson(lesson_id)
    if unit is None:
        return "/"
    for next_id in unit.lesson_ids[unit.lesson_ids.index(lesson_id) + 1:]:
        if next_id in lessons:
            return f"/lesson/{next_id}"
    return f"/unit/{unit.id}"


class _TrainerDisabled(Exception):
    """An exam route was asked for while the pool stands refused; the message is the reason."""


def _pool_refusal(exc: Exception) -> str:
    """Why the exam pool was refused at start-up, in words for the trainer's page and the log.

    The pool's own guard already says what failed. A file that cannot be read reaches here as an
    OSError; one that is not JSON, or not shaped like a pool (a question has lost a field, or a
    list or string stands where an object belongs), as the loader's ValueError, KeyError,
    TypeError or AttributeError. Those are put into words here.

    An OSError gives only its strerror, the system's own words ("Permission denied"). One without
    a strerror carries free text at most, which may hold the file's whole path, so it is left out.
    """
    if isinstance(exc, PoolError):
        return str(exc)
    if isinstance(exc, OSError):
        if exc.strerror:
            return f"pool file cannot be read: {exc.strerror}"
        return "pool file cannot be read"
    if isinstance(exc, KeyError):
        return f"pool file is malformed: a question has no {exc} field"
    return f"pool file is malformed: {exc}"


def _resume_stage(lesson, saved) -> tuple:
    """The stage a lesson opens on and the furthest position reached, from the saved place.

    Every stage in the lesson's order is reachable on first load. Opens where the learner left
    it when saved; with nothing saved it opens on the first stage (never jumping past predict
    solely from a prediction row whose stage advance has not been durably recorded).
    """
    order = lesson.stage_order
    current = order[0]
    if saved and saved["stage"] in order:
        current = saved["stage"]
    reached = max(saved["furthest"] if saved else 0, order.index(current))
    return current, min(reached, len(order) - 1)


def _open_screen(
    lesson,
    *,
    forced_stage: str | None,
    saved_stage: dict | None,
    read_failed: bool,
    unlocked: str | None,
) -> int | None:
    """Running screen number to open for a screen-list lesson, or None for legacy lessons.

    A saved step opens on its first screen, except saved `predict` always opens on the question
    (matching old records). Nothing saved opens on screen 1. A forced or refused predict, a
    failed read, or `?unlocked=` with nothing saved opens the question. A forced post-predict
    step (e.g. saved answer whose stage advance failed) opens that step's first screen.
    """
    if not lesson.screens:
        return None
    question = next(s for s in lesson.screens if s.kind == "question")
    if forced_stage is not None:
        if forced_stage == COMMIT_STAGE:
            return question.number
        return next(s.number for s in lesson.screens if s.step == forced_stage)
    if read_failed:
        return question.number
    if saved_stage is not None and saved_stage["stage"] in lesson.stage_order:
        stage = saved_stage["stage"]
        if stage == COMMIT_STAGE:
            return question.number
        return next(s.number for s in lesson.screens if s.step == stage)
    if unlocked is not None:
        return question.number
    return lesson.screens[0].number


def _planned_sweep_bounds(lesson) -> tuple[int, int, int]:
    """Pure (low_hz, high_hz, bin_size) planned for a lesson's waterfall sweep."""
    if lesson.tune:
        center = configured_rds_hz() if lesson.uses_rds else lesson.tune["center_hz"]
        return validate_target_span(
            center,
            lesson.tune["high_hz"] - lesson.tune["low_hz"],
            lesson.tune["bin_hz"],
        )
    return DEFAULT_LOW, DEFAULT_HIGH, DEFAULT_BIN


def _format_planned_mhz(hz: int) -> str:
    """Format whole Hz in MHz with up to six fractional digits, trimming trailing zeroes."""
    return f"{hz // 1_000_000}.{hz % 1_000_000:06d}".rstrip("0").rstrip(".")


_PREDICT_SWEEP_LESSONS = frozenset({1, 7, 8, 9, 50, 58, 61})


def _planned_sweep_context(lesson) -> dict[str, str] | None:
    """Read-only planned sweep bounds for the frozen Predict waterfall, or None if unavailable."""
    if lesson.id not in _PREDICT_SWEEP_LESSONS:
        return None
    try:
        low_hz, high_hz, _ = _planned_sweep_bounds(lesson)
    except TuneError:
        return None
    if lesson.tune:
        digits = 3 if high_hz - low_hz < 1_000_000 else 1
        return {
            "low": f"{low_hz / 1_000_000:.{digits}f} MHz",
            "mid": f"Target {lesson.tune['center_hz'] / 1_000_000:.3f} MHz",
            "high": f"{high_hz / 1_000_000:.{digits}f} MHz",
        }
    mid_hz = (low_hz + high_hz) // 2
    return {
        "low": f"{_format_planned_mhz(low_hz)} MHz",
        "mid": f"Planned sweep · {_format_planned_mhz(mid_hz)} MHz",
        "high": f"{_format_planned_mhz(high_hz)} MHz",
    }


def build_receiver_factories(
    *,
    data_dir: Path,
    probe=probe_rtlsdr,
    list_devices=list_rtlsdr_devices,
    managed: bool = False,
    sweeper_factory=None,
    decoder_factory=None,
    lora_factory=None,
    rds_factory=None,
    adsb_factory=None,
    aprs_factory=None,
    pocsag_factory=None,
    acars_factory=None,
    ais_factory=None,
    dmr_factory=None,
    apt_factory=None,
    sstv_factory=None,
    meteor_factory=None,
    capture_factory=None,
    flock_factory=None,
    rayhunter_factory=None,
    flipper_factory=None,
    survey_factory=None,
) -> tuple[dict, list]:
    """Construct the console's receiver factory table shared by public startup and private trial."""
    radio_census: list = []

    def enumerate_radios():
        devices = list_devices()
        radio_census[:] = list(devices)
        return devices

    def _sdr_kwargs():
        return {
            "radio_present": lambda: probe().present,
            "serial": os.environ.get(RTLSDR_SERIAL_ENV),
            "list_devices": enumerate_radios,
        }

    factories = {
        "sweeper": sweeper_factory or (lambda: Sweeper(**_sdr_kwargs())),
        "decoder": decoder_factory or (lambda: Decoder(**_sdr_kwargs())),
        "lora": lora_factory or LoRaListener,
        "rds": rds_factory or (lambda: RDSDecoder(**_sdr_kwargs())),
        "adsb": adsb_factory or (
            lambda: AdsbDecoder(
                **_sdr_kwargs(),
                receiver_lat=_env_float(RX_LAT_ENV),
                receiver_lon=_env_float(RX_LON_ENV),
            )
        ),
        "aprs": aprs_factory or (lambda: AprsDecoder(**_sdr_kwargs())),
        "pocsag": pocsag_factory or (lambda: PocsagDecoder(**_sdr_kwargs())),
        "acars": acars_factory or (lambda: AcarsDecoder(**_sdr_kwargs())),
        "ais": ais_factory or (lambda: AisDecoder(**_sdr_kwargs())),
        "dmr": dmr_factory or (lambda: DmrDecoder(**_sdr_kwargs())),
        "apt": apt_factory or (
            lambda: AptDecoder(
                output_dir=Path(data_dir) / "apt",
                data_dir=Path(data_dir),
                **_sdr_kwargs(),
                sync_assets=managed,
            )
        ),
        "sstv": sstv_factory or (
            lambda: SstvDecoder(
                output_dir=Path(data_dir) / "sstv",
                data_dir=Path(data_dir),
                **_sdr_kwargs(),
                sync_assets=managed,
            )
        ),
        "meteor": meteor_factory or (
            lambda: MeteorDecoder(
                data_dir=data_dir,
                radio_present=lambda: probe().present,
                list_devices=enumerate_radios,
                sync_assets=managed,
            )
        ),
        "capture": capture_factory or (lambda: Capture(data_dir, **_sdr_kwargs())),
        "flock": flock_factory or configured_flock_detector,
        "rayhunter": rayhunter_factory or RayhunterMonitor,
        "flipper": flipper_factory or FlipperConsole,
        "survey": survey_factory or WifiSurvey,
    }
    return factories, radio_census


@dataclass(frozen=True)
class _RegisteredAttemptKind:
    kind: AttemptKind
    qualifies: object = None
    backfill_gate: object = None


def initialize_console_state(
    state,
    *,
    pack_dir=PACK_DIR,
    data_dir=DATA_DIR,
    pool_path=None,
    managed: bool = False,
    read_only: bool = False,
    trial: bool = False,
    probe=probe_rtlsdr,
    list_devices=list_rtlsdr_devices,
    receiver_factories: dict | None = None,
    record_transmission=None,
    ppm_measure=None,
    backfill_stamps=None,
    attach_reception_hooks=None,
    replay_factory=None,
) -> None:
    """Shared console initialization used by both public startup and read-only updater trials.

    When trial=True, stores open read-only, stamp backfill and exam_disabled log writes are
    suppressed, and no receiver hooks are attached so the data generation stays untouched.
    Legacy startup (managed=False, trial=False) matches main exactly: no env path overrides and
    a missing pack directory loads zero lessons rather than raising.
    """
    from .exam import POOL_PATH as DEFAULT_POOL_PATH

    resolved_pack = Path(pack_dir)
    resolved_data = Path(data_dir)
    resolved_pool = Path(pool_path) if pool_path is not None else None
    if (managed or trial) and not resolved_pack.is_dir():
        raise FileNotFoundError(f"lesson pack directory does not exist: {resolved_pack}")

    if receiver_factories is None:
        receiver_factories, _ = build_receiver_factories(
            data_dir=resolved_data,
            probe=probe,
            list_devices=list_devices,
            managed=managed,
        )

    state.pack_dir = resolved_pack
    state.data_dir = resolved_data
    state.pool_path = resolved_pool if resolved_pool is not None else DEFAULT_POOL_PATH
    state.lessons = load_lessons(resolved_pack)
    state.band_map = build_band_map(state.lessons)
    state.progress = Progress(
        resolved_data / "progress.db", managed=managed, read_only=read_only
    )
    try:
        try:
            state.store_id = state.progress.store_id()
        except sqlite3.Error:
            state.store_id = None
        state.events_path = resolved_data / "events.jsonl"
        state.baseline = BaselineLog(state.events_path)
        for attr, factory in receiver_factories.items():
            setattr(state, attr, factory())
        if not trial and record_transmission is not None:
            state.lora.on_transmission = record_transmission

        state.exam_pool = None
        state.exam_disabled_reason = None
        try:
            pool = load_pool(resolved_pool)
            pool.verify()
        except (PoolError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            reason = _pool_refusal(exc)
            state.exam_disabled_reason = reason
            if not trial:
                log_event(state.events_path, "exam_disabled", {"reason": reason})
        else:
            state.exam_pool = pool

        state.exam_store = ExamStore(
            resolved_data / "exam.db", managed=managed, read_only=read_only
        )
        if trial:
            state.ppm_measure = ppm_measure or measure_pilot_ppm
        else:
            state.replay = (replay_factory or ReplayDecoder)(
                events_path=state.events_path, progress=state.progress, sync=managed)
            state.ppm_calibration = PpmCalibration()
            state.ppm_measure = ppm_measure or state.ppm_calibration.measure
        state.receptions = None
        state.reception_error = None
        state.stamp_error = None
        state.challenge_error = None
        state.challenge_start_errors = {}
        state.attempt_errors = {}
        state.attempt_start_errors = {}
        if not hasattr(state, "attempt_registry"):
            state.attempt_registry = {}
        state.boot_id = uuid4().hex
        state.rx_order = 0
        state.stamp_window = None
        state.stamp_retry_at = 0.0
        if not trial and backfill_stamps is not None:
            backfill_stamps(state)
        state.last_ppm = None
        state.radio_arbiter = RadioArbiter()
        state.tuning_gate = TuningGate()
        state.boundary_lock = threading.Lock()
        state.boundary_cond = threading.Condition(state.boundary_lock)
        state.active_lesson = None
        state.outgoing_carry = None
        state.lesson_replay_owner = None
        state.lesson_replay_owner_record = None
        state.lesson_boundary_seq = 0
        state.lesson_boundary_at = float("-inf")
        state.replay_guard = _LessonReplayGuard(state)
        if not trial and hasattr(state.replay, "set_token_guard"):
            state.replay.set_token_guard(state.replay_guard)
        state.reception_sink = ReceptionSink()
        if not trial and attach_reception_hooks is not None:
            attach_reception_hooks(state)
    except BaseException:
        if getattr(state, "exam_store", None) is not None:
            try:
                state.exam_store.close()
            except Exception:  # noqa: BLE001
                pass
        if getattr(state, "progress", None) is not None:
            try:
                state.progress.close()
            except Exception:  # noqa: BLE001
                pass
        raise


async def shutdown_console_state(state, *, trial: bool = False) -> list[str]:
    """Close console receivers, arbiter, reception sink, and SQLite stores cleanly."""
    if trial:
        errors: list[str] = []
        arbiter = getattr(state, "radio_arbiter", None)
        if arbiter is not None:
            arbiter.close()
        for label, store in (
            ("progress", getattr(state, "progress", None)),
            ("exam", getattr(state, "exam_store", None)),
        ):
            if store is not None:
                try:
                    store.close()
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{label}: {exc}")
        state.shutdown_errors = errors
        return errors

    state.radio_arbiter.close()
    names = (*SDR_CONSUMERS, "replay", "lora", "flock", "rayhunter")
    receivers = [
        (name, getattr(receiver, "shutdown", receiver.stop))
        for name in names
        if (receiver := getattr(state, name))
    ]
    receivers.append(("ppm", state.ppm_calibration.stop))
    stores = [("progress", state.progress.close), ("exam", state.exam_store.close)]
    logger = logging.getLogger(__name__)
    reported_owners = set()

    def report_owners():
        reasons = []
        for name in (*SDR_CONSUMERS, "ppm"):
            try:
                if name == "ppm":
                    reason = state.ppm_calibration.release_failure()
                else:
                    failure = getattr(getattr(state, name), "release_failure", None)
                    reason = failure(pending=True) if failure is not None else None
            except Exception as exc:  # noqa: BLE001
                reason = f"radio ownership could not be confirmed ({exc})"
            if reason:
                reasons.append(f"{name}: {reason}")
        for reason in reasons:
            logger.error("console shutdown: %s", reason)
        reported_owners.update(reasons)
        return reasons

    state.shutdown_errors = await finish_console(
        receivers, stores, state.reception_sink, SHUTDOWN_TOTAL_S, report_owners=report_owners,
    )
    for reason in state.shutdown_errors:
        if reason not in reported_owners:
            logger.error("console shutdown: %s", reason)
    return state.shutdown_errors


_NOT_OWN_REQUEST = ("SIGINT 101 answers only its own pages. "
                    "Open the course by address: 127.0.0.1 or localhost, with its port.\n")


class _Arrival:
    """Notes when each request reached the console, on the gate's monotonic clock (C81).

    It runs on the event loop as the request arrives, before any worker thread or hardware
    probe, so a learner's tune or lesson restore that carries no usable stamp is ordered by when
    it arrived, and a stamp is clamped to it: a request held in a probe cannot overtake one that
    arrived after it.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            scope.setdefault("state", {})["arrived_ms"] = TuningGate.now_ms()
        await self.app(scope, receive, send)


class _UncachedPages:
    """Serves every HTML page `Cache-Control: no-store` (C81).

    Each page carries the console's clock (base.html), which its learner actions are stamped on.
    A page the browser kept in its HTTP cache would come back on Back with its old clock, and
    stamp its actions as long ago as the learner was away: its lesson's restore was then refused
    as stale on the lesson the learner was on. Uncached, Back fetches the page again, with a
    fresh clock, and the page posts its restore. A response header writes nothing.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_uncached(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = {name.lower() for name, _ in headers}
                html = any(name.lower() == b"content-type" and value.startswith(b"text/html")
                           for name, value in headers)
                if html and b"cache-control" not in names:
                    headers.append((b"cache-control", b"no-store"))
                    message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_uncached)


def _asked_for_by_address(host: str) -> bool:
    """Whether a Host header names the console as localhost or by an IP address, not by a name."""
    name = re.sub(r":[0-9]+$", "", host)
    if name.startswith("[") and name.endswith("]"):
        name = name[1:-1]
    if name.lower() == "localhost":
        return True
    try:
        ip_address(name)
    except ValueError:
        return False
    return True


def _is_own_request(scope) -> bool:
    headers = Headers(scope=scope)
    host, origin = headers.get("host", ""), headers.get("origin")
    if not _asked_for_by_address(host):
        return False
    if origin is not None and origin.partition("://")[2].lower() != host.lower():
        return False
    if headers.get("sec-fetch-site") not in ("cross-site", "same-site"):
        return True
    return (scope["method"] == "GET" and not scope["path"].startswith("/api/")
            and headers.get("sec-fetch-mode") == "navigate"
            and headers.get("sec-fetch-dest") == "document")


class _OwnRequests:
    """Answers only what is asked of the console itself, by its own pages or by the device's tools.

    The Host has to be an address or localhost. A browser names the page that sent a request in
    Origin; when there is one, it has to be the console at that same Host. Not every request
    carries an Origin, so what the browser marks in Sec-Fetch-Site as coming from another site
    (same-site is another port of this device) may only open one of the course's pages in a
    window. The device's own tools send neither header, and an address typed by hand is marked
    none. The check stands in front of every route, so a refused request has no effect.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not _is_own_request(scope):
            refusal = PlainTextResponse(_NOT_OWN_REQUEST, status_code=403)
            await refusal(scope, receive, send)
            return
        await self.app(scope, receive, send)


def arrival_ms(request) -> float | None:
    """When the request reached the console (_Arrival), or None if nothing noted it."""
    return getattr(request.state, "arrived_ms", None)


def create_app(*, pack_dir=PACK_DIR, data_dir=DATA_DIR, probe=probe_rtlsdr,
               sweeper_factory=None, decoder_factory=None, lora_factory=None,
               rds_factory=None, adsb_factory=None, aprs_factory=None, pocsag_factory=None,
               acars_factory=None, ais_factory=None, dmr_factory=None,
               apt_factory=None, sstv_factory=None, meteor_factory=None, capture_factory=None,
               flock_factory=None, rayhunter_factory=None, flipper_factory=None,
               survey_factory=None, pool_path=None,
               recordings_dir=RECORDINGS_DIR, replay_factory=None,
               ppm_measure=None, list_devices=list_rtlsdr_devices,
               kiosk_exit=request_exit, kiosk_home=None, battery_gauge=None,
               power_notice_path=DEFAULT_NOTICE_PATH, power_clock=time.monotonic,
               clock=time.time, managed: bool = False,
               solos=None, solo_audits=None) -> FastAPI:
    """Build the console with its collaborators injectable.

    Tests hand in a fixture pack, a temp data dir, their own probe, and a sweeper that truthfully
    reports "no radio" — which is how the suite honours the no-mock-hardware invariant with no
    dongle attached. The module-level `app` below uses the real ones.
    """
    active_solos = SOLOS if solos is None else tuple(solos)
    active_solo_audits = SOLO_AUDITS if solo_audits is None else dict(solo_audits)
    validate_solo_catalog(active_solos, active_solo_audits, require_audit=False)
    # The status bar reads the UPS's INA219. A box without a measurement shows a dash.
    # Tests can supply a gauge at the app boundary.
    battery = BatteryGauge() if battery_gauge is None else battery_gauge

    def status_bar(request: Request) -> dict:
        reading = battery.read()
        ppm = request.app.state.last_ppm
        if reading is None:
            return {"battery_pct": None, "battery_charging": False, "ppm_value": ppm}
        return {"battery_pct": reading.percent, "battery_charging": reading.charging,
                "battery_low": reading.low, "battery_volts": reading.voltage, "ppm_value": ppm}

    def flock_tool(request: Request) -> dict:
        """The Flock source's tool, read off the detector the site configured: tcpdump or Marauder.

        The rack's picker, the Flock panel's title and lesson 18's predict frame name it, so none
        says tcpdump while the console types into Marauder. A stand-in detector with no tool of
        its own reads as the instrument's default.
        """
        detector = getattr(request.app.state, "flock", None)
        return {"flock_tool": getattr(detector, "tool", None) or rack_instrument("flock").tool}

    def power_notice_context(_request: Request) -> dict:
        """Read-only low-battery notice for base.html; writes nothing and never touches I2C."""
        notice = read_power_notice(power_notice_path, clock=power_clock)
        return {
            "power_notice": format_power_notice(notice),
            "power_notice_state": notice,
        }

    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"),
                                context_processors=[status_bar, flock_tool, power_notice_context])
    templates.env.globals["teaching_position"] = teaching_position
    templates.env.globals["unit_number"] = UNIT_NUMBERS.get

    receiver_factories, radio_census = build_receiver_factories(
        data_dir=data_dir,
        probe=probe,
        list_devices=list_devices,
        managed=managed,
        sweeper_factory=sweeper_factory,
        decoder_factory=decoder_factory,
        lora_factory=lora_factory,
        rds_factory=rds_factory,
        adsb_factory=adsb_factory,
        aprs_factory=aprs_factory,
        pocsag_factory=pocsag_factory,
        acars_factory=acars_factory,
        ais_factory=ais_factory,
        dmr_factory=dmr_factory,
        apt_factory=apt_factory,
        sstv_factory=sstv_factory,
        meteor_factory=meteor_factory,
        capture_factory=capture_factory,
        flock_factory=flock_factory,
        rayhunter_factory=rayhunter_factory,
        flipper_factory=flipper_factory,
        survey_factory=survey_factory,
    )
    lora_send_permits = {surface: token_urlsafe(24) for surface in ("rack", "lesson-28")}

    def record_transmission(kind, payload):
        try:
            log_event(app.state.events_path, kind, payload)
        except OSError as exc:
            logging.getLogger(__name__).warning("could not log LoRa %s: %s", kind, exc)

    def _run_startup_backfill(state) -> None:
        """The public console's startup writes; the read-only trial never runs this hook."""
        # Preserve already-earned evidence even if startup backfill quarantines the store.
        for challenge in CHALLENGES:
            state.progress.challenge_history(challenge.unit_id)
        try:
            state.store_id = state.progress.ensure_store_id()
        except sqlite3.Error as exc:
            logging.getLogger(__name__).error("progress store id: %s", exc)
        try:
            state.progress.archive_retired_lessons(state.lessons, now=clock())
        except sqlite3.Error as exc:
            logging.getLogger(__name__).error("retired lesson archive: %s", exc)
        try:
            state.progress.archive_retired_answers(state.lessons, now=clock())
        except sqlite3.Error as exc:
            logging.getLogger(__name__).error("retired answer archive: %s", exc)
        try:
            state.progress.migrate_stage_layouts(state.lessons, now=clock())
        except sqlite3.Error as exc:
            logging.getLogger(__name__).error("stage layout migration: %s", exc)
        try:
            _backfill_stamps(state.progress, _stamp_window())
        except (OSError, sqlite3.Error) as exc:
            _stamp_failed(exc)
        # Check lessons completed with an answered check before enrolment moved to the completion
        # post have no recall row yet: enrol them once here, at startup, so no page load ever has
        # to write one. Never enrol a lesson whose check was not answered, or a recall card would
        # show the check's answer before the learner's first fresh check.
        try:
            sources = [lid for lid, item in state.lessons.items()
                       if item.check
                       and (state.progress.get(lid) or {}).get("completed")
                       and state.progress.get_latest_check(lid, lesson=item) is not None]
            state.progress.enroll_recall(sources, now=clock())
        except (OSError, sqlite3.Error) as exc:
            logging.getLogger(__name__).error("recall enrolment backfill: %s", exc)

    def _attach_hooks(state) -> None:
        def capture_event(kind, payload):
            # The store syncs the saved pair. These events only describe the capture attempt.
            try:
                log_event(state.events_path, kind, payload)
            except OSError as exc:
                logging.getLogger(__name__).warning("could not log %s: %s", kind, exc)

        state.capture.on_event = capture_event
        for attr, inst in RECEIVERS.items():
            receiver = getattr(state, attr)
            receiver.on_reception = _heard(inst, receiver)
            receiver.reception_sink = state.reception_sink
        if isinstance(state.ais, AisDecoder):
            state.ais.on_foreign_datagrams = _log_foreign_ais

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        """Open the console's state for the server's lifetime, and put it away cleanly.

        The sweeper must not outlive the server: a leaked rtl_power would keep the dongle claimed,
        and the next start would find the radio busy with nothing visibly running.
        """
        initialize_console_state(
            app.state,
            pack_dir=pack_dir,
            data_dir=data_dir,
            pool_path=pool_path,
            managed=managed,
            read_only=False,
            trial=False,
            probe=probe,
            list_devices=list_devices,
            receiver_factories=receiver_factories,
            record_transmission=record_transmission,
            ppm_measure=ppm_measure,
            backfill_stamps=_run_startup_backfill,
            attach_reception_hooks=_attach_hooks,
            replay_factory=replay_factory,
        )
        try:
            yield
        finally:
            await shutdown_console_state(app.state, trial=False)

    # The framework's own pages load scripts and fonts from the internet; nothing here uses them.
    app = FastAPI(title="SIGINT 101", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    build_info = {
        **read_build(BASE_DIR.parent),
        "started_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    app.state.attempt_registry = {}
    app.state.reveal_exposed_lessons = set()
    app.state.solos = active_solos
    app.state.solo_audits = active_solo_audits
    app.state.boot_id = uuid4().hex
    app.state.rx_order = 0
    app.state.order_lock = threading.Lock()
    app.add_middleware(_Arrival)
    app.add_middleware(_UncachedPages)
    app.add_middleware(_OwnRequests)    # in front of every route and static file
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

    def _audited_solo_by_id(solo_id: str):
        for item in app.state.solos:
            if item.id == solo_id and solo_is_audited(item, app.state.solo_audits):
                return item
        return None

    def _audited_solo_for_unit(unit_id: int):
        for item in app.state.solos:
            if item.unit_id == unit_id and solo_is_audited(item, app.state.solo_audits):
                return item
        return None

    def _audited_capstone():
        for item in app.state.solos:
            if item.unit_id is None and solo_is_audited(item, app.state.solo_audits):
                return item
        return None

    @app.exception_handler(StarletteHTTPException)
    async def error_page(request: Request, exc: StarletteHTTPException):
        """A browser asking for a screen gets the console's own themed error page.

        The kiosk renders raw JSON as a full white sheet, which at night is the one thing
        red-night exists to prevent. Only a request that asks for HTML outside /api/ gets the page;
        the panels' fetch() calls read the JSON reason, so /api/ and non-browser clients keep it.
        """
        wants_page = (not request.url.path.startswith("/api/")
                      and "text/html" in request.headers.get("accept", ""))
        if not wants_page:
            return await http_exception_handler(request, exc)
        heading = "Not found" if exc.status_code == 404 else f"Error {exc.status_code}"
        return templates.TemplateResponse(
            request=request, name="error.html", status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
            context={"title": heading, "back_href": "/", "back_label": "Home",
                     "status": exc.status_code, "heading": heading, "detail": exc.detail},
        )

    def _require_lesson(lesson_id: int):
        """Refuse an unknown lesson id the same way from every lesson route."""
        if lesson_id not in app.state.lessons:
            raise HTTPException(status_code=404, detail=f"lesson {lesson_id} not found")

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        """The front page: a tile per curriculum unit, with how far the learner has got.

        The exam bar is told whether the pool stands refused, so it does not invite the learner
        to practise on a trainer that is off.
        """
        tiles = _unit_tiles(app.state.lessons, app.state.progress)
        capstone = _audited_capstone()
        if capstone is not None:
            cap_state = _solo_payload(capstone)
            tiles.append({
                "kind": "solo",
                "solo_id": capstone.id,
                "unit_id": None,
                "code": "CAPSTONE",
                "name": "Solo capstone",
                "glyph": "decode",
                "status": "",
                "href": "/capstone",
                "solo_state": cap_state["state"],
                "remaining_s": cap_state["remaining_s"],
            })
        return templates.TemplateResponse(
            request=request,
            name="home.html",
            context={"title": "SIGINT 101", "back_href": "/", "back_label": "Home",
                     "exit_to_desktop": True, "tiles": tiles,
                     "exam_disabled": app.state.exam_disabled_reason is not None},
        )

    @app.get("/bands", response_class=HTMLResponse)
    def bands_view(request: Request):
        """Where each lesson tunes on the radio dial, read-only: touches no radio or progress."""
        return templates.TemplateResponse(
            request=request,
            name="bands.html",
            context={
                "title": "Band map",
                "back_href": "/",
                "back_label": "Home",
                "caption": BANDMAP_CAPTION,
                "key_line": BANDMAP_KEY_LINE,
                "bandmap": app.state.band_map,
            },
        )

    @app.post("/api/kiosk/exit")
    def kiosk_exit_route(request: Request):
        """Exit SIGINT 101: close the full-screen course window, leaving the learner on the desktop.

        The kiosk browser is usually gone before it reads the answer. Any other browser that asked
        lands home once the kiosk is closed, or gets a themed page saying there was nothing to close
        (the dev server has no kiosk at all), never a raw JSON sheet.
        """
        wants_page = "text/html" in request.headers.get("accept", "")
        gate = nullcontext() if managed else legacy_exit_gate(home=kiosk_home)
        try:
            with gate:
                result = kiosk_exit()
                log_event(app.state.events_path, "kiosk_exit",
                          {"closed": list(result.closed), "reason": result.reason})
        except KioskExitBlocked as exc:
            if wants_page:
                heading = "Exit unavailable"
                return templates.TemplateResponse(
                    request=request, name="error.html", status_code=exc.status,
                    context={"title": heading, "back_href": "/", "back_label": "Home",
                             "status": exc.status, "heading": heading, "detail": str(exc)},
                )
            return JSONResponse(status_code=exc.status, content={
                "exited": False, "closed": [], "reason": str(exc),
            })
        if result.exited:
            if wants_page:
                return RedirectResponse("/", status_code=303)
            return {"exited": True, "closed": list(result.closed)}
        if wants_page:
            heading = "Nothing to close"
            return templates.TemplateResponse(
                request=request, name="error.html", status_code=409,
                context={"title": heading, "back_href": "/", "back_label": "Home",
                         "status": 409, "heading": heading, "detail": result.reason},
            )
        return JSONResponse(status_code=409, content={"exited": False, "closed": [],
                                                      "reason": result.reason})

    @app.get("/unit/{unit_id}", response_class=HTMLResponse)
    def unit_view(request: Request, unit_id: int):
        """One unit's page: the lessons it contains, each drilling into the lesson itself.

        An unknown unit is a 404, the same shape a lesson route uses. A real unit with nothing
        built yet renders with an empty grid and says so plainly — it is not locked (D16).
        """
        unit = get_unit(unit_id)
        if unit is None:
            raise HTTPException(status_code=404, detail=f"unit {unit_id} not found")
        tiles = _lesson_tiles(unit, app.state.lessons, app.state.progress)
        if tiles and challenge_for(unit.id) is not None:
            find = _challenge_payload(unit.id)
            tiles.append({
                "kind": "find",
                "unit_id": unit.id,
                "code": "FIND",
                "name": "Live find",
                "glyph": unit.glyph,
                "status": "",
                "href": f"/unit/{unit.id}/challenge",
                "find_state": find["state"],
                "remaining_s": find["remaining_s"],
            })
        bench = bench_for(unit.id)
        if tiles and bench is not None:
            bench_data, bench_mark = _bench_view_payload(bench, include_snap=False)
            tiles.append({
                "kind": "bench",
                "unit_id": unit.id,
                "code": "BENCH",
                "name": "Bench (replay)",
                "glyph": "decode",
                "status": "",
                "href": f"/unit/{unit.id}/bench",
                "bench_mark": bench_mark,
                "clip_available": bench_data["clip_available"],
            })
        solo = _audited_solo_for_unit(unit.id)
        if tiles and solo is not None:
            solo_state = _solo_payload(solo)
            tiles.append({
                "kind": "solo",
                "solo_id": solo.id,
                "unit_id": unit.id,
                "code": "SOLO",
                "name": "Solo",
                "glyph": unit.glyph,
                "status": "",
                "href": f"/unit/{unit.id}/solo",
                "solo_state": solo_state["state"],
                "remaining_s": solo_state["remaining_s"],
            })
        return templates.TemplateResponse(
            request=request,
            name="unit.html",
            context={"title": unit.title, "back_href": "/", "back_label": "Home",
                     "unit": unit, "tiles": tiles},
        )

    def _discard_outgoing_carry(at: float | None = None) -> None:
        """Drop a pending post-completion carry snapshot after a newer retune or rack change."""
        with app.state.boundary_lock:
            snap = app.state.outgoing_carry
            if snap is not None and (at is None or at >= snap.at):
                app.state.outgoing_carry = None

    def _capture_radio_state(from_lesson: int, at: float) -> _CarrySnapshot:
        """Read current live tuner settings in memory before a lesson boundary resets them."""
        sweeper = app.state.sweeper
        low, high, bin_size = sweeper.low, sweeper.high, sweeper.bin_size
        target = getattr(sweeper, "target", None)
        center = target if target is not None else (low + high) // 2
        decoders = {
            inst.api: getattr(app.state, inst.receiver).freq_hz
            for inst in INSTRUMENTS
            if inst.band
        }
        return _CarrySnapshot(
            from_lesson=from_lesson,
            at=at,
            sweep_center_hz=center,
            sweep_span_hz=high - low,
            sweep_bin_hz=bin_size,
            sweep_gain=getattr(sweeper, "gain", None),
            decoder_hz=decoders,
        )

    def _restore_decoder(inst, receiver, want):
        if want is None or receiver.freq_hz == want:
            return None
        # Leave an in-progress finite capture (SSTV) running so a lesson boundary never
        # silently discards a pass picture; the restore reports it and the next open restores.
        if getattr(getattr(receiver, "watch", None), "finite", False) and receiver.running:
            return CAPTURING
        _retune_decoder(inst, receiver, want)
        return None

    def _apply_sweeper_target(sweeper, low, high, bin_size, target, gain):
        freq_changed = (
            (sweeper.low, sweeper.high, sweeper.bin_size) != (low, high, bin_size)
            or getattr(sweeper, "target", None) != target
        )
        gain_changed = getattr(sweeper, "gain", None) != gain
        if not freq_changed and not gain_changed:
            return
        if gain_changed:
            sweeper.retune(low, high, bin_size, target=target, gain=gain)
        elif target is None:
            sweeper.retune(low, high, bin_size)
        else:
            sweeper.retune(low, high, bin_size, target=target)

    def _resolve_entry_sweep(lesson, source_snapshot):
        carried = (
            set(lesson.carries_radio_state.settings)
            if source_snapshot is not None and lesson.carries_radio_state is not None
            else set()
        )
        want_gain = LESSON_RADIO_BASELINE["sweep_gain"]
        if lesson.sweep_gain is not None:
            want_gain = lesson.sweep_gain
        if "sweep_gain" in carried:
            want_gain = source_snapshot.sweep_gain
        sweep_carried = carried & {"sweep_center_hz", "sweep_span_hz", "sweep_bin_hz"}
        plan_center = (
            configured_rds_hz() if lesson.uses_rds else lesson.tune["center_hz"]
        ) if lesson.tune else None

        def destination_plan():
            if lesson.tune:
                low, high, bin_size = _planned_sweep_bounds(lesson)
                return low, high, bin_size, plan_center
            return (
                LESSON_RADIO_BASELINE["sweep_low_hz"],
                LESSON_RADIO_BASELINE["sweep_high_hz"],
                LESSON_RADIO_BASELINE["sweep_bin_hz"],
                LESSON_RADIO_BASELINE["sweep_target_hz"],
            )

        if not sweep_carried:
            low, high, bin_size, target = destination_plan()
            return low, high, bin_size, target, want_gain

        base_low = LESSON_RADIO_BASELINE["sweep_low_hz"]
        base_high = LESSON_RADIO_BASELINE["sweep_high_hz"]
        base_center = plan_center if plan_center is not None else (base_low + base_high) // 2
        base_span = (
            lesson.tune["high_hz"] - lesson.tune["low_hz"]
            if lesson.tune
            else base_high - base_low
        )
        base_bin = (
            lesson.tune["bin_hz"]
            if lesson.tune
            else LESSON_RADIO_BASELINE["sweep_bin_hz"]
        )
        c_center = (
            source_snapshot.sweep_center_hz
            if "sweep_center_hz" in carried
            else base_center
        )
        c_span = (
            source_snapshot.sweep_span_hz
            if "sweep_span_hz" in carried
            else base_span
        )
        c_bin = (
            source_snapshot.sweep_bin_hz
            if "sweep_bin_hz" in carried
            else base_bin
        )
        c_target = c_center if ("sweep_center_hz" in carried or lesson.tune is not None) else None
        try:
            if c_target is not None:
                low, high, bin_size = validate_target_span(c_center, c_span, c_bin)
                return low, high, bin_size, c_target, want_gain
            low, high, bin_size = validate_span(
                c_center - c_span // 2, c_center + c_span // 2, c_bin
            )
            return low, high, bin_size, None, want_gain
        except TuneError as exc:
            log_event(app.state.events_path, "tuning_refused",
                      {"lesson_id": lesson.id, "reason": str(exc)})
            low, high, bin_size, target = destination_plan()
            return low, high, bin_size, target, want_gain

    def _run_boundary_steps(
        token: float,
        want_decoders: dict[str, int],
        sweep_reset,
        replay_run_id: str | None,
        restore_token: LessonEntryToken | None = None,
    ) -> tuple[dict, str | None]:
        """Run one lesson boundary's gated receiver, sweep and owned-replay reset steps."""
        gate = app.state.tuning_gate
        outcomes, refusal = {}, None
        for inst in INSTRUMENTS:
            if inst.band:
                receiver = getattr(app.state, inst.receiver)
                want = want_decoders.get(inst.api, getattr(receiver, "home_hz", None))
                outcomes[inst.receiver] = gate.restore_step(
                    inst.receiver, token,
                    lambda i=inst, r=receiver, w=want: _restore_decoder(i, r, w),
                )
        try:
            outcomes["sweeper"] = gate.restore_step("sweeper", token, sweep_reset)
        except TuneError as exc:
            refusal = str(exc)
        if replay_run_id is not None and getattr(app.state, "replay", None) is not None:
            def stop_lesson_replay(run_id=replay_run_id, entry_token=restore_token):
                try:
                    app.state.replay.stop_run_id(run_id, token=entry_token)
                except ReplayBusy:
                    return NEWER_LESSON

            outcomes["replay"] = gate.restore_step("replay", token, stop_lesson_replay)
        return outcomes, refusal

    def _restore_lesson_tuning(lesson, at: float) -> tuple[dict, str | None]:
        """Put the radios back where a lesson expects them, whatever the rack left them on.

        Starts from LESSON_RADIO_BASELINE, overlays the pack's planned sweep, then overlays only
        explicitly declared carry-over settings when the immediately preceding lesson matches.
        Stops any lesson-owned replay so a lesson always opens in live mode.
        """
        gate = app.state.tuning_gate
        token = gate.begin_restore(at)
        try:
            with app.state.boundary_cond:
                restore_token = app.state.replay_guard.begin_boundary_locked(lesson.id, at)
                source_snapshot = None
                carry = lesson.carries_radio_state
                if app.state.outgoing_carry is not None:
                    snap = app.state.outgoing_carry
                    app.state.outgoing_carry = None
                    if carry is not None and snap.from_lesson == carry.from_lesson:
                        source_snapshot = snap
                elif (app.state.active_lesson is not None
                      and carry is not None
                      and app.state.active_lesson == carry.from_lesson):
                    source_snapshot = _capture_radio_state(app.state.active_lesson, at)
                app.state.active_lesson = lesson.id
                replay_run_id = app.state.replay_guard.owner_superseded_by_locked(at)

            want_decoders: dict[str, int] = {}
            if source_snapshot is not None and lesson.carries_radio_state is not None:
                for key in lesson.carries_radio_state.settings:
                    if key.startswith("decoder:"):
                        api = key.split(":", 1)[1]
                        if api in source_snapshot.decoder_hz:
                            want_decoders[api] = source_snapshot.decoder_hz[api]

            def sweep_reset():
                low, high, bin_size, target, gain = _resolve_entry_sweep(lesson, source_snapshot)
                _apply_sweeper_target(app.state.sweeper, low, high, bin_size, target, gain)

            return _run_boundary_steps(
                token, want_decoders, sweep_reset, replay_run_id, restore_token=restore_token,
            )
        finally:
            gate.end_restore()

    def _schedule_completion_restore(lesson_id: int, at: float) -> None:
        """Register a completion baseline reset synchronously, then run receiver I/O in background.

        Captures the outgoing carry snapshot before resetting, so a newer lesson entry can
        supersede the physical reset without losing the snapshot it declared to carry.
        """
        gate = app.state.tuning_gate
        try:
            token = gate.begin_restore(at, wait=False)
        except Superseded:
            return
        try:
            with app.state.boundary_cond:
                restore_token = app.state.replay_guard.begin_boundary_locked(lesson_id, at)
                app.state.outgoing_carry = _capture_radio_state(lesson_id, at)
                app.state.active_lesson = None
                replay_run_id = app.state.replay_guard.owner_superseded_by_locked(
                    at, only_lesson_id=lesson_id,
                )

            def baseline_sweep():
                _apply_sweeper_target(
                    app.state.sweeper,
                    LESSON_RADIO_BASELINE["sweep_low_hz"],
                    LESSON_RADIO_BASELINE["sweep_high_hz"],
                    LESSON_RADIO_BASELINE["sweep_bin_hz"],
                    LESSON_RADIO_BASELINE["sweep_target_hz"],
                    LESSON_RADIO_BASELINE["sweep_gain"],
                )

            def _run():
                try:
                    gate.wait_for_claims()
                    _run_boundary_steps(
                        token, {}, baseline_sweep, replay_run_id, restore_token=restore_token,
                    )
                finally:
                    gate.end_restore()

            daemon(_run, name="sigint101-complete-restore")
        except Superseded:
            gate.end_restore()
        except BaseException:
            gate.end_restore()
            raise

    def _recall_sources() -> list[int]:
        """Loaded lessons that carry a check block and have been completed."""
        sources = []
        for lid, item in app.state.lessons.items():
            if not item.check:
                continue
            row = app.state.progress.get(lid)
            if (
                row
                and row["completed"]
                and app.state.progress.get_latest_check(lid, lesson=item) is not None
            ):
                sources.append(lid)
        return sources

    def _parse_int_param(value: str | None) -> int | None:
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    def _recall_response(request: Request, lesson, unit, sources: list[int], now: float):
        """Render a pre-lesson recall card or feedback when applicable, else None."""
        recall_mode = request.query_params.get("recall")
        if recall_mode in ("skip", "done"):
            return None

        back_href = f"/unit/{unit.id}" if unit else "/"
        back_label = f"Unit {unit.number}" if unit else "Home"
        skip_url = f"/lesson/{lesson.id}?recall=skip"
        rows = app.state.progress.get_retrieval(sources)

        if recall_mode is None:
            due_ids = recall_due(rows, now=now, exclude=lesson.id)
            if not due_ids:
                return None
            source = app.state.lessons[due_ids[0]]
            return templates.TemplateResponse(
                request=request,
                name="recall.html",
                context={
                    "title": lesson.title,
                    "back_href": back_href,
                    "back_label": back_label,
                    "source": source,
                    "card_num": 1,
                    "card_total": min(MAX_CARDS, len(due_ids)),
                    "commit_url": f"/api/recall?lesson_id={lesson.id}&source={source.id}&card=1",
                    "skip_url": skip_url,
                    "recall_choice": None,
                    "recall_feedback": None,
                },
            )

        if recall_mode == "answered":
            src_id = _parse_int_param(request.query_params.get("source"))
            card = _parse_int_param(request.query_params.get("card"))
            if card not in (1, 2) or src_id not in sources or src_id == lesson.id:
                return None
            ret_row = rows.get(src_id)
            src_lesson = app.state.lessons[src_id]
            choice = ret_row["last_choice"] if ret_row else None
            valid_choices = [c["key"] for c in src_lesson.check["choices"]]
            if choice not in valid_choices:
                return None
            remaining = recall_due(rows, now=now, exclude=lesson.id)
            if card == 1 and remaining:
                card_total = MAX_CARDS
                next_label = "Next card"
                next_url = f"/lesson/{lesson.id}?recall=card&card=2"
            else:
                card_total = card
                next_label = "Start lesson"
                next_url = f"/lesson/{lesson.id}?recall=done"
            return templates.TemplateResponse(
                request=request,
                name="recall.html",
                context={
                    "title": lesson.title,
                    "back_href": back_href,
                    "back_label": back_label,
                    "source": src_lesson,
                    "card_num": card,
                    "card_total": card_total,
                    "skip_url": skip_url,
                    "recall_choice": choice,
                    "recall_feedback": src_lesson.check_feedback(choice),
                    "next_label": next_label,
                    "next_url": next_url,
                },
            )

        if recall_mode == "card":
            card = _parse_int_param(request.query_params.get("card"))
            if card != 2:
                return None
            due_ids = recall_due(rows, now=now, exclude=lesson.id)
            if not due_ids:
                return None
            source = app.state.lessons[due_ids[0]]
            return templates.TemplateResponse(
                request=request,
                name="recall.html",
                context={
                    "title": lesson.title,
                    "back_href": back_href,
                    "back_label": back_label,
                    "source": source,
                    "card_num": 2,
                    "card_total": MAX_CARDS,
                    "commit_url": f"/api/recall?lesson_id={lesson.id}&source={source.id}&card=2",
                    "skip_url": skip_url,
                    "recall_choice": None,
                    "recall_feedback": None,
                },
            )

        return None

    _UNSCORED_NOTICE = "Saved progress unavailable — reading in unscored mode"
    _NOT_SAVED_NOTICE = "Answer not saved — try again"
    _STALE_CHOICE_NOTICE = (
        "That answer is no longer offered — choose one of the options shown."
    )
    _REVEAL_COOKIE_MAX_AGE = 10 * 365 * 86400

    def _reveal_cookie_name(lesson_id: int) -> str:
        return f"s101_rv_{lesson_id}"

    def _store_id() -> str | None:
        return getattr(app.state, "store_id", None)

    def _matches_store_id(value: str | None) -> bool:
        store_id = _store_id()
        return bool(store_id) and value == store_id

    def _has_server_reveal_exposure(request: Request, lesson_id: int) -> bool:
        return (
            _matches_store_id(request.cookies.get(_reveal_cookie_name(lesson_id)))
            or lesson_id in app.state.reveal_exposed_lessons
        )

    def _set_reveal_cookie(response, lesson_id: int) -> None:
        store_id = _store_id()
        if not store_id:
            return
        response.set_cookie(
            _reveal_cookie_name(lesson_id),
            store_id,
            max_age=_REVEAL_COOKIE_MAX_AGE,
            path="/",
            samesite="strict",
            httponly=True,
        )

    def _wants_json(request: Request) -> bool:
        return (
            "application/json" in request.headers.get("accept", "")
            or "application/json" in request.headers.get("content-type", "")
        )

    def _valid_predict_choice(lesson, value: str | None) -> str | None:
        clean = (value or "").strip()
        if clean and clean in {c["key"] for c in lesson.choices}:
            return clean
        return None

    def _render_lesson_response(
        request: Request,
        lesson,
        *,
        forced_stage: str | None = None,
        exposure_unverified: bool = False,
        progress_notice: str | None = None,
        predict_notice: str | None = None,
        check_notice: str | None = None,
        allow_recall: bool = True,
        status_code: int = 200,
        unlocked_choice: str | None = None,
        unsaved_call: str | None = None,
        unsaved_answer: str | None = None,
    ):
        lesson_id = lesson.id
        unit = unit_for_lesson(lesson_id)
        saved_stage = None
        latest_prediction = None
        has_any = False
        answered_check = None
        read_failed = False
        try:
            saved_stage = app.state.progress.get_effective_stage(lesson)
            latest_prediction = app.state.progress.get_latest_prediction(lesson_id, lesson=lesson)
            has_any = app.state.progress.has_any_response(lesson_id)
            if lesson.check:
                answered_check = app.state.progress.get_latest_check(lesson_id, lesson=lesson)
            if allow_recall and saved_stage is None and not has_any:
                # Read-only: completed check lessons enrol on /api/complete, /api/check, or startup.
                sources = _recall_sources()
                recall_page = _recall_response(request, lesson, unit, sources, clock())
                if recall_page is not None:
                    return recall_page
        except sqlite3.Error:
            read_failed = True
            exposure_unverified = True
            progress_notice = progress_notice or _UNSCORED_NOTICE
            saved_stage = None
            latest_prediction = None
            answered_check = None

        if forced_stage is not None and forced_stage in lesson.stage_order:
            current = forced_stage
            reached = max(
                saved_stage["furthest"] if saved_stage else 0,
                lesson.stage_order.index(forced_stage),
            )
        else:
            current, reached = _resume_stage(lesson, saved_stage)

        committed = latest_prediction is not None
        committed_choice = latest_prediction["choice"] if latest_prediction else None
        unlocked = None if committed else _valid_predict_choice(lesson, unlocked_choice)
        open_screen = _open_screen(
            lesson,
            forced_stage=forced_stage,
            saved_stage=saved_stage,
            read_failed=read_failed,
            unlocked=unlocked,
        )
        if open_screen is not None:
            open_step = lesson.screens[open_screen - 1].step
            if open_step != current:
                current = open_step
                reached = max(reached, lesson.stage_order.index(open_step))

        predict_idx = lesson.stage_order.index(COMMIT_STAGE)
        server_exposed = _has_server_reveal_exposure(request, lesson_id)
        # Durable/known reveal exposure only — a failed GET progress read on an unrevealed lesson
        # keeps reveal_exposed False so lesson-nav.js never persists a permanent localStorage mark.
        reveal_exposed = (
            (reached > predict_idx)
            or (answered_check is not None)
            or server_exposed
        )
        revealed = lesson.reveal(prediction_committed=committed)
        context = {
            "title": lesson.title,
            "back_href": f"/unit/{unit.id}" if unit else "/",
            "back_label": f"Unit {unit.number}" if unit else "Home",
            "lesson": lesson,
            "current_stage": current,
            "open_screen": open_screen,
            "reached": reached,
            "complete_href": _after_complete_href(lesson_id, app.state.lessons),
            "prediction_committed": committed,
            "committed_choice": committed_choice,
            "unlocked_choice": unlocked,
            "unsaved_call": unsaved_call,
            "unsaved_answer": unsaved_answer,
            "prediction_has_fresh": bool(latest_prediction and latest_prediction["has_fresh"]),
            "prediction_after_reveal": bool(
                latest_prediction and latest_prediction["after_reveal"]
            ),
            "prediction_revised": bool(latest_prediction and latest_prediction["revised"]),
            "reveal_exposed": reveal_exposed,
            "exposure_unverified": exposure_unverified,
            "record_id": _store_id() or "",
            "progress_notice": progress_notice,
            "predict_notice": predict_notice,
            "check_notice": check_notice,
            "predict_choices": lesson.choices,
            "commit_url": f"/api/predict?lesson_id={lesson.id}",
            "revealed": revealed,
            "safety_notice": notice_for(lesson=lesson),
        }
        if lesson.screens:
            pos = teaching_position(lesson.id)
            context["bar_hide_ppm"] = pos is not None and pos < 4
            context["bar_hide_snr"] = pos is not None and pos < 2
        if lesson.id == 28 and lesson.requires_tx and lesson.uses_lora:
            context["lora_send_permit"] = lora_send_permits["lesson-28"]
        if lesson.check:
            context["check_url"] = f"/api/check?lesson_id={lesson.id}"
            check_answer = answered_check["choice"] if answered_check else None
            if check_answer not in {c["key"] for c in lesson.check["choices"]}:
                check_answer = None
            context["check_answer"] = check_answer
            context["check_feedback"] = (
                lesson.check_feedback(check_answer) if check_answer is not None else None
            )
        if lesson.field_instrument:
            events, earned, field_error = _read_field_sources()
            context["field_row"] = field_row_for(
                lesson.field_instrument, app.state, events, earned
            )
            context["field_lesson_prompt"] = LESSON_PROMPT_LINE
            context["field_error"] = field_error
        if lesson.tune:
            if lesson.uses_rds:
                rds_center = configured_rds_hz()
                rds_low, rds_high, rds_bin = _planned_sweep_bounds(lesson)
                context["tuned_hz"] = rds_center
                context["step_hz"] = lesson.tune["step_hz"]
                context["tune_band"] = {
                    **lesson.tune,
                    "center_hz": rds_center,
                    "low_hz": rds_low,
                    "high_hz": rds_high,
                    "bin_hz": rds_bin,
                }
            else:
                context["tuned_hz"] = lesson.tune["center_hz"]
                context["step_hz"] = lesson.tune["step_hz"]
                context["tune_band"] = lesson.tune
        context["planned_sweep"] = _planned_sweep_context(lesson)
        if "ook-pulse-time" in lesson.visuals.values():
            pulse = load_pulse_view(recordings_dir)
            context["pulse_view"] = {**pulse, "stem": display_stem(pulse["stem"])}
        else:
            context["pulse_view"] = None
        return templates.TemplateResponse(
            request=request, name="console.html", context=context, status_code=status_code
        )

    @app.get("/lesson/{lesson_id}", response_class=HTMLResponse)
    def lesson_view(request: Request, lesson_id: int, unlocked: str | None = None):
        """Render one lesson with every stage reachable and a predict-first nudge.

        Opening a lesson writes no learner state and touches no receiver: POST /api/opened and
        POST /api/tuning run from the page once shown. If saved progress cannot be read, the
        lesson still renders in readable unscored mode and never defaults to fresh scoring.
        """
        _require_lesson(lesson_id)
        return _render_lesson_response(
            request, app.state.lessons[lesson_id], unlocked_choice=unlocked
        )

    @app.post("/api/predict")
    async def predict(lesson_id: int, request: Request):
        """Record the learner's prediction with atomic fresh vs. after-reveal classification.

        Fails closed on a blank guess (400) or unreadable exposure state (503). When a post-predict
        stage was already exposed — durably in stages.furthest, via a check answer, via lesson
        completion, via the record-scoped server reveal cookie or in-memory set, or via a
        same-record form exposure field or page reveal mark — records `prediction_after_reveal`
        without writing a fresh row. Native form posts on storage faults land on a readable lesson
        screen with the reason and a way on, never raw JSON.
        """
        _require_lesson(lesson_id)
        lesson = app.state.lessons[lesson_id]
        body = await _field(request, "prediction")
        raw_choice = (body or "").strip()
        clean_choice = _valid_predict_choice(lesson, body)
        if raw_choice and lesson.choices and clean_choice is None:
            reason = f"'{raw_choice}' is not one of the lesson's predict choices"
            if _wants_json(request):
                return JSONResponse(status_code=400, content={
                    "recorded": False, "reason": reason})
            return _render_lesson_response(
                request,
                lesson,
                forced_stage=COMMIT_STAGE,
                predict_notice=_STALE_CHOICE_NOTICE,
                allow_recall=False,
                status_code=400,
            )
        form_record_id = (await _field(request, "record_id")).strip()
        same_record_form = (not form_record_id) or _matches_store_id(form_record_id)
        exposure_flag = (await _field(request, "exposure_unverified")).strip().lower()
        revealed_mark = (await _field(request, "revealed")).strip()
        exposure_unverified = (
            (
                same_record_form
                and (
                    exposure_flag in ("1", "true", "yes")
                    or _matches_store_id(revealed_mark)
                )
            )
            or _has_server_reveal_exposure(request, lesson_id)
        )
        correct = lesson.is_correct((body or "").strip())
        predict_idx = lesson.stage_order.index(COMMIT_STAGE)
        try:
            if (body or "").strip():
                app.state.progress.migrate_stage_layout(lesson, now=clock())
            outcome = app.state.progress.record_prediction(
                lesson_id,
                body,
                correct=correct,
                predict_position=predict_idx,
                exposure_unverified=exposure_unverified,
                lesson=lesson,
                archive_now=clock(),
            )
        except ValueError as exc:
            log_event(app.state.events_path, "prediction_refused",
                      {"lesson": lesson_id, "reason": str(exc)})
            return JSONResponse(status_code=400, content={"recorded": False, "reason": str(exc)})
        except sqlite3.Error as exc:
            if _wants_json(request):
                return JSONResponse(status_code=503, content={
                    "recorded": False, "reason": f"progress store unavailable: {exc}"})
            return _render_lesson_response(
                request,
                lesson,
                forced_stage=COMMIT_STAGE,
                exposure_unverified=True,
                progress_notice=_UNSCORED_NOTICE,
                allow_recall=False,
                status_code=503,
                unlocked_choice=clean_choice,
                unsaved_call=clean_choice,
            )
        try:
            log_event(
                app.state.events_path,
                "prediction",
                {
                    "lesson": lesson_id,
                    "correct": correct,
                    "after_reveal": outcome["after_reveal"],
                    "revised": outcome["revised"],
                },
                sync=managed,
            )
        except OSError as exc:
            reason = f"event log {'sync' if managed else 'write'} failed: {exc}"
            if _wants_json(request):
                return JSONResponse(status_code=500, content={
                    "recorded": True, "event_logged": False, "reason": reason})
            return _render_lesson_response(
                request,
                lesson,
                forced_stage=COMMIT_STAGE,
                predict_notice=(
                    "Call saved, but the event log could not be written"
                    " — tap Next step to continue"
                ),
                allow_recall=False,
                status_code=500,
            )
        first_sealed = lesson.sealed_stages[0]
        try:
            app.state.progress.record_stage(lesson_id, first_sealed,
                                            lesson.stage_order.index(first_sealed))
        except sqlite3.Error as exc:
            app.state.reveal_exposed_lessons.add(lesson_id)
            if _wants_json(request):
                resp = JSONResponse(status_code=503, content={
                    "recorded": True, "stage_recorded": False,
                    "reason": f"progress store unavailable: {exc}"})
            else:
                resp = _render_lesson_response(
                    request,
                    lesson,
                    forced_stage=first_sealed,
                    exposure_unverified=True,
                    progress_notice=(
                        "Call saved, but stage progress could not be saved"
                        " — reading in unscored mode"
                    ),
                    allow_recall=False,
                    status_code=503,
                )
            _set_reveal_cookie(resp, lesson_id)
            return resp
        return RedirectResponse(f"/lesson/{lesson_id}", status_code=303)

    @app.post("/api/check")
    async def check(lesson_id: int, request: Request):
        """Record the learner's answer to a lesson's check, scored, then reopen on its feedback.

        Allowed with or without a prior prediction. Commits the check row and advances
        stages.furthest atomically in the same SQLite transaction so viewing check feedback
        always marks post-predict exposure durably. If the lesson was already completed before its
        check was answered, enrols recall here once the fresh check exists.
        """
        _require_lesson(lesson_id)
        lesson = app.state.lessons[lesson_id]
        if not lesson.check:
            return JSONResponse(status_code=404, content={
                "recorded": False, "reason": f"lesson {lesson_id} has no check"})
        choice = (await _field(request, "choice")).strip()
        if choice not in [c["key"] for c in lesson.check["choices"]]:
            reason = f"'{choice}' is not one of the check's choices"
            if _wants_json(request):
                return JSONResponse(status_code=400, content={
                    "recorded": False, "reason": reason})
            return _render_lesson_response(
                request,
                lesson,
                check_notice=_STALE_CHOICE_NOTICE,
                allow_recall=False,
                status_code=400,
            )
        correct = choice == lesson.check["answer"]
        try:
            has_fresh = app.state.progress.get_prediction(lesson_id, lesson=lesson) is not None
            outcome = app.state.progress.record_check(
                lesson_id,
                choice,
                correct=correct,
                stage=CHECK_STAGE,
                stage_position=lesson.stage_order.index(CHECK_STAGE),
                lesson=lesson,
                archive_now=clock(),
            )
        except sqlite3.Error as exc:
            if _wants_json(request):
                return JSONResponse(status_code=503, content={
                    "recorded": False, "reason": f"progress store unavailable: {exc}"})
            return _render_lesson_response(
                request,
                lesson,
                forced_stage=CHECK_STAGE,
                exposure_unverified=True,
                progress_notice=_UNSCORED_NOTICE,
                check_notice=_NOT_SAVED_NOTICE,
                allow_recall=False,
                status_code=503,
                unsaved_answer=choice,
            )
        try:
            if ((app.state.progress.get(lesson_id) or {}).get("completed")
                    and app.state.progress.get_latest_check(lesson_id, lesson=lesson) is not None):
                app.state.progress.enroll_recall([lesson_id], now=clock())
        except sqlite3.Error as exc:
            logging.getLogger(__name__).warning("recall enrolment after check: %s", exc)
        try:
            log_event(
                app.state.events_path,
                "check",
                {
                    "lesson": lesson_id,
                    "correct": correct,
                    "predicted_first": has_fresh,
                    "retry": outcome["retry"],
                },
                sync=managed,
            )
        except OSError as exc:
            reason = f"event log {'sync' if managed else 'write'} failed: {exc}"
            if _wants_json(request):
                return JSONResponse(status_code=500, content={
                    "recorded": True, "event_logged": False, "reason": reason})
            return _render_lesson_response(
                request,
                lesson,
                forced_stage=CHECK_STAGE,
                check_notice=(
                    "Answer saved, but the event log could not be written"
                    " — tap Complete lesson to continue"
                ),
                allow_recall=False,
                status_code=500,
            )
        return RedirectResponse(f"/lesson/{lesson_id}", status_code=303)

    @app.post("/api/recall")
    async def recall_answer(lesson_id: int, source: int, card: int, request: Request):
        """Record one pre-lesson retrieval-card answer into the retrieval table only."""
        _require_lesson(lesson_id)
        if card not in (1, 2):
            return JSONResponse(status_code=400, content={
                "recorded": False, "reason": f"recall card must be 1 or 2, got {card}"})
        src_lesson = app.state.lessons.get(source)
        src_progress = app.state.progress.get(source) if src_lesson is not None else None
        src_check = (
            app.state.progress.get_latest_check(source, lesson=src_lesson)
            if src_lesson is not None
            else None
        )
        if (src_lesson is None or not src_lesson.check or source == lesson_id
                or not src_progress or not src_progress["completed"] or src_check is None):
            return JSONResponse(status_code=400, content={
                "recorded": False, "reason": f"lesson {source} is not a recall source"})
        choice = (await _field(request, "choice")).strip()
        valid_choices = [c["key"] for c in src_lesson.check["choices"]]
        if choice not in valid_choices:
            return JSONResponse(status_code=400, content={
                "recorded": False, "reason": f"'{choice}' is not one of the check's choices"})
        feedback_url = f"/lesson/{lesson_id}?recall=answered&source={source}&card={card}"
        progress = app.state.progress
        # A restored pre-lesson form must not count again after the lesson has moved on,
        # even if the source is due again. The lesson view resumes the saved stage.
        if (progress.get_stage(lesson_id) is not None
                or progress.get_prediction(lesson_id) is not None):
            return RedirectResponse(feedback_url, status_code=303)
        correct = choice == src_lesson.check["answer"]
        try:
            new_box = progress.record_recall(source, choice, correct=correct, now=clock())
        except RecallNotDue as exc:
            saved = progress.get_retrieval([source]).get(source, {})
            if saved.get("last_choice") in valid_choices:
                return RedirectResponse(feedback_url, status_code=303)
            return JSONResponse(status_code=409, content={"recorded": False, "reason": str(exc)})
        try:
            log_event(
                app.state.events_path,
                "recall",
                {"lesson": lesson_id, "source": source, "correct": correct, "box": new_box},
                sync=managed,
            )
        except OSError as exc:
            if not managed:
                raise
            return JSONResponse(status_code=500, content={
                "recorded": False, "reason": f"event log sync failed: {exc}"})
        return RedirectResponse(feedback_url, status_code=303)

    def _safe_back(back: str | None) -> tuple[str, str]:
        """Resolve an optional internal back path for /operate, refusing external URLs."""
        if back == "/capture":
            return back, "Capture"
        if back == "/operate/lora":
            return back, "LoRa rack"
        if back and back.startswith("/") and not back.startswith("//"):
            if re.fullmatch(r"/lesson/\d+", back):
                position = teaching_position(int(back.rsplit("/", 1)[-1]))
                return back, f"Lesson {position}" if position is not None else "Lesson"
            if re.fullmatch(r"/unit/\d+", back):
                unit = get_unit(int(back.rsplit("/", 1)[-1]))
                return back, f"Unit {unit.number}" if unit else "Unit"
            if re.fullmatch(r"/unit/\d+/challenge", back):
                return back, "Live find"
            if re.fullmatch(r"/unit/\d+/solo", back):
                return back, "Solo"
            if back == "/capstone":
                return back, "Capstone"
        return "/", "Home"

    @app.get("/capture", response_class=HTMLResponse)
    def capture_view(request: Request):
        return templates.TemplateResponse(request=request, name="capture.html", context={
            "capture_status": capture_status(),
            "back_href": "/operate/waterfall", "back_label": "Waterfall",
        })

    @app.get("/api/tuning")
    def lesson_tuning_state():
        """Whether a lesson's restore is under way, and whether it waits on a ppm calibration.

        Read-only: the lesson page asks once its panels stop waiting for a slow restore, so its
        rail names what really holds the radio ("measuring", not "tuning").
        """
        return app.state.tuning_gate.state()

    @app.post("/api/tuning")
    def lesson_tuning(request: Request, lesson_id: int, epoch: str | None = None,
                      at: str | None = None):
        """Put the radios where this lesson expects them, whatever the rack left them on.

        The lesson page posts this as it loads, ahead of its panel scripts (lesson-tuning.js), so
        the panels' first polls find their receivers on the lesson's frequencies. Loading the page
        retunes nothing, so a render check or a prefetch cannot move a running receiver. An
        unknown lesson is refused (404) like every lesson route.

        `epoch` and `at` stamp the learner's action on the console's clock (action-clock.js), so
        a request that arrives late is ordered by when the learner acted. The answer says what
        happened, never more: {"tuned": true} only when every receiver is on the lesson's
        frequency; {"tuned": false, "skipped": {receiver: why}} when a step gave way to a newer
        action; 409 with "stale" when a newer lesson's restore already ran; 422 with the sweep's
        own reason when the lesson's band is one it cannot take.
        """
        _require_lesson(lesson_id)
        gate = app.state.tuning_gate
        try:
            outcomes, refusal = _restore_lesson_tuning(app.state.lessons[lesson_id],
                                                       gate.stamp(epoch, at, arrival_ms(request)))
        except Superseded as exc:
            return JSONResponse(status_code=409, content={
                "tuned": False, "lesson_id": lesson_id, "stale": True, "reason": str(exc)})
        if refusal is not None:
            log_event(app.state.events_path, "tuning_refused",
                      {"lesson_id": lesson_id, "reason": refusal})
            return JSONResponse(status_code=422, content={
                "tuned": False, "lesson_id": lesson_id, "reason": refusal})
        skipped = {name: outcome for name, outcome in outcomes.items() if outcome != TUNED}
        if skipped:
            return {"tuned": False, "lesson_id": lesson_id, "skipped": skipped}
        return {"tuned": True, "lesson_id": lesson_id}

    @app.post("/api/opened")
    def opened(lesson_id: int):
        """Mark a lesson opened: the lesson page posts this once it is shown (lesson-nav.js).

        Loading the page records nothing, so a render check, a prefetch or a crawler cannot mark
        a lesson opened. An unknown lesson is refused (404) like every lesson route.
        """
        _require_lesson(lesson_id)
        app.state.progress.mark_opened(lesson_id)
        return {"opened": True, "lesson_id": lesson_id}

    @app.post("/api/stage")
    async def stage(lesson_id: int, request: Request, redirect: bool = False):
        """Remember the stage the learner is on, so a reload or a power cut resumes there.

        Any stage in the lesson's order is allowed with or without a prediction. When `redirect=1`
        (the native no-JS Next button), commits durably before redirecting 303 to the lesson; if
        the save fails, renders the requested stage directly in readable unscored mode and sets a
        persistent server cookie plus in-memory mark whenever the stage is past predict.
        """
        _require_lesson(lesson_id)
        lesson = app.state.lessons[lesson_id]
        name = (await _field(request, "stage")).strip()
        further = (await _field(request, "furthest")).strip() or name
        raw_prediction = (await _field(request, "prediction")).strip()
        unlocked = _valid_predict_choice(lesson, raw_prediction)
        for told in (name, further):
            if told not in lesson.stage_order:
                return JSONResponse(status_code=400, content={
                    "recorded": False, "reason": f"lesson {lesson_id} has no stage '{told}'"})
        if raw_prediction and lesson.choices and unlocked is None:
            reason = f"'{raw_prediction}' is not one of the lesson's predict choices"
            if _wants_json(request):
                return JSONResponse(status_code=400, content={
                    "recorded": False, "reason": reason})
            return _render_lesson_response(
                request,
                lesson,
                forced_stage=COMMIT_STAGE,
                predict_notice=_STALE_CHOICE_NOTICE,
                allow_recall=False,
                status_code=400,
            )
        # A page whose earlier saves failed also tells how far the learner went (`furthest`).
        pos = max(lesson.stage_order.index(name), lesson.stage_order.index(further))
        predict_idx = lesson.stage_order.index(COMMIT_STAGE)
        try:
            app.state.progress.migrate_stage_layout(lesson, now=clock())
            app.state.progress.record_stage(lesson_id, name, pos)
            furthest = app.state.progress.get_stage(lesson_id)["furthest"]
        except sqlite3.Error as exc:
            if pos > predict_idx:
                app.state.reveal_exposed_lessons.add(lesson_id)
            if redirect:
                resp = _render_lesson_response(
                    request,
                    lesson,
                    forced_stage=name,
                    exposure_unverified=True,
                    progress_notice=_UNSCORED_NOTICE,
                    allow_recall=False,
                    unlocked_choice=unlocked,
                )
            else:
                resp = JSONResponse(status_code=503, content={
                    "recorded": False, "reason": f"progress store unavailable: {exc}"})
            if pos > predict_idx:
                _set_reveal_cookie(resp, lesson_id)
            return resp
        if redirect:
            dest = f"/lesson/{lesson_id}"
            if unlocked and app.state.progress.get_latest_prediction(lesson_id) is None:
                dest = f"{dest}?unlocked={unlocked}"
            return RedirectResponse(dest, status_code=303)
        return {
            "recorded": True,
            "stage": name,
            "furthest": furthest,
            "reveal_exposed": furthest > predict_idx,
        }

    @app.post("/api/complete")
    def complete(request: Request, lesson_id: int, epoch: str | None = None,
                 at: str | None = None):
        """Mark a lesson finished, recording whether a fresh prediction was made."""
        _require_lesson(lesson_id)
        lesson = app.state.lessons[lesson_id]
        has_fresh = app.state.progress.get_prediction(lesson_id, lesson=lesson) is not None
        app.state.progress.mark_completed(lesson_id)
        # Enrol in pre-lesson recall only once the lesson's own check has been answered, so recall
        # never reveals the check's answer before the learner's first fresh check.
        if (lesson.check
                and app.state.progress.get_latest_check(lesson_id, lesson=lesson) is not None):
            app.state.progress.enroll_recall([lesson_id], now=clock())
        try:
            log_event(
                app.state.events_path,
                "completed",
                {"lesson": lesson_id, "predicted": has_fresh},
                sync=managed,
            )
        except OSError as exc:
            if not managed:
                raise
            return JSONResponse(status_code=500, content={
                "completed": False, "reason": f"event log sync failed: {exc}"})
        gate = app.state.tuning_gate
        _schedule_completion_restore(lesson_id, gate.stamp(epoch, at, arrival_ms(request)))
        return {"completed": True, "lesson": lesson_id}

    def _require_trainer():
        """Refuse every exam route the same way while the pool stands refused (see the lifespan).

        Nothing is served from a pool the console could not vouch for: no question, no answer
        recorded, no practice exam drawn or cleared.
        """
        reason = app.state.exam_disabled_reason
        if reason is not None:
            raise _TrainerDisabled(reason)

    @app.exception_handler(_TrainerDisabled)
    async def trainer_disabled(request: Request, exc: _TrainerDisabled):
        """The page every exam route answers with then: the trainer is disabled, and why.

        The console's own refusal page, for the form posts too: they come from the trainer's own
        screens, so a stale one lands on the reason, never on a raw JSON sheet.
        """
        return templates.TemplateResponse(
            request=request, name="error.html", status_code=503,
            context={"title": "Exam Trainer", "back_href": "/", "back_label": "Home",
                     "status": 503, "heading": "Trainer disabled", "detail": str(exc)},
        )

    def _next_card_id() -> str:
        """The id of the card to study next: the weakest one due now, else the first in the pool.

        `due` ranks never-seen and lapsed cards weakest-first, so a fresh learner walks the pool in
        order and a returning one meets their shakiest cards first. The fallback only bites when
        every card is in its waiting interval, which is a good problem — any card then serves.
        """
        pool = app.state.exam_pool
        due = app.state.exam_store.due([q.id for q in pool.questions], now=time.time())
        return due[0] if due else pool.questions[0].id

    @app.get("/exam", response_class=HTMLResponse)
    def exam_card(request: Request):
        """The exam trainer's study card: the weakest card due now, tapped to answer.

        The correct answer is never placed in the question HTML — commit-before-reveal, the same
        rule the lesson predict gate keeps. The reveal lives on /exam/review, after an answer is in.
        """
        _require_trainer()
        question = app.state.exam_pool.get(_next_card_id())
        return templates.TemplateResponse(
            request=request,
            name="exam.html",
            context={"title": "Exam Trainer", "back_href": "/", "back_label": "Home",
                     "question": question, "reviewed": False},
        )

    @app.post("/api/exam/answer")
    async def exam_answer(question_id: str, request: Request):
        """Record one tap answer and redirect to its review — no JS, like the predict gate."""
        _require_trainer()
        question = app.state.exam_pool.get(question_id)
        if question is None:
            raise HTTPException(status_code=404, detail=f"question {question_id} not found")
        choice = (await _field(request, "choice")).strip().upper()
        correct = choice == question.answer
        app.state.exam_store.record(question_id, correct)
        try:
            log_event(app.state.events_path, "exam_answer",
                      {"question": question_id, "choice": choice, "correct": correct},
                      sync=managed)
        except OSError as exc:
            if not managed:
                raise
            return JSONResponse(status_code=500, content={
                "recorded": False, "reason": f"event log sync failed: {exc}"})
        return RedirectResponse(f"/exam/review/{question_id}?choice={choice}", status_code=303)

    @app.get("/exam/review/{question_id}", response_class=HTMLResponse)
    def exam_review(request: Request, question_id: str, choice: str = ""):
        """Show the answered card with the right option revealed and the learner's choice marked."""
        _require_trainer()
        question = app.state.exam_pool.get(question_id)
        if question is None:
            raise HTTPException(status_code=404, detail=f"question {question_id} not found")
        chosen = choice.strip().upper()
        return templates.TemplateResponse(
            request=request,
            name="exam.html",
            context={"title": "Exam Trainer", "back_href": "/", "back_label": "Home",
                     "question": question, "reviewed": True, "note": study_note(question.id),
                     "chosen": chosen, "correct": chosen == question.answer},
        )

    # --- scored 35-question practice exam (answer-then-advance) ---------------------------

    def _sim_progress(sim):
        """From a sim dict: (the question to serve now or None, its 1-based sheet position,
        correct-so-far). The question to serve is the first unanswered, passing over skipped
        ones until only they are left (next_sim_question)."""
        pool = app.state.exam_pool
        ids, answers = sim["question_ids"], sim["answers"]
        correct = sum(1 for qid, c in answers.items()
                      if pool.get(qid) is not None and c == pool.get(qid).answer)
        current = next_sim_question(ids, answers, sim["skipped"])
        pos = (ids.index(current) + 1) if current is not None else len(ids)
        return current, pos, correct

    def _sim_skipped(sim):
        """How many skipped questions are still waiting for an answer."""
        return sum(1 for qid in sim["skipped"] if qid not in sim["answers"])

    def _sim_breakdown(questions, answers):
        """Per-subelement correct/total for the results screen, in exam order (T1..T9, T0 last)."""
        rows: dict = {}
        for q in questions:
            cell = rows.setdefault(
                q.subelement,
                {
                    "subelement": q.subelement,
                    "title": SUBELEMENT_TITLES.get(q.subelement, ""),
                    "correct": 0,
                    "total": 0,
                },
            )
            cell["total"] += 1
            if answers.get(q.id) == q.answer:
                cell["correct"] += 1
        order = sorted(rows, key=lambda s: (10 if s[1] == "0" else int(s[1]), s))
        return [rows[k] for k in order]

    @app.get("/exam/sim", response_class=HTMLResponse)
    def exam_sim(request: Request):
        """Serve the current question of a scored practice exam, starting one if none is active.

        The current question is the first unanswered on the drawn sheet, passing over skipped
        ones until only they remain; once all 35 are in, this hands off to the results screen.
        Skip is offered while another question is still waiting. The correct answer is never in
        the question HTML — commit-before-reveal, like the study card and the lesson predict gate.
        """
        _require_trainer()
        store = app.state.exam_store
        sim = store.sim()
        if sim is None:
            store.start_sim([q.id for q in build_exam(app.state.exam_pool)])
            sim = store.sim()
        current, pos, correct = _sim_progress(sim)
        if current is None:
            return RedirectResponse("/exam/sim/results", status_code=303)
        waiting = len(sim["question_ids"]) - len(sim["answers"])
        return templates.TemplateResponse(
            request=request,
            name="exam_sim.html",
            context={"title": "Practice Exam", "back_href": "/exam", "back_label": "Exam",
                     "question": app.state.exam_pool.get(current), "reviewed": False,
                     "position": pos, "total": len(sim["question_ids"]),
                     "score": correct, "answered": len(sim["answers"]), "pass_mark": PASS_MARK,
                     "skipped": _sim_skipped(sim), "skipped_earlier": current in sim["skipped"],
                     "can_skip": waiting > 1},
        )

    @app.post("/api/exam/sim/answer")
    async def exam_sim_answer(question_id: str, request: Request):
        """Record one sim answer and redirect to its review — no JS, like the study card.

        An answer is final: a second POST for a question already answered (browser history, a
        resubmit) changes nothing and is not credited again; it just lands on the review. So a
        choice that is not one of the question's options is never stored — it goes back to the
        question rather than locking it in as wrong.
        """
        _require_trainer()
        question = app.state.exam_pool.get(question_id)
        if question is None:
            raise HTTPException(status_code=404, detail=f"question {question_id} not found")
        choice = (await _field(request, "choice")).strip().upper()
        if choice not in question.options:
            return RedirectResponse("/exam/sim", status_code=303)
        correct = choice == question.answer
        if app.state.exam_store.record_sim_answer(question_id, choice):
            # Also credit the Leitner history so the sim feeds the study card's weak-first order.
            app.state.exam_store.record(question_id, correct)
            try:
                log_event(app.state.events_path, "exam_sim_answer",
                          {"question": question_id, "choice": choice, "correct": correct},
                          sync=managed)
            except OSError as exc:
                if not managed:
                    raise
                return JSONResponse(status_code=500, content={
                    "recorded": False, "reason": f"event log sync failed: {exc}"})
        return RedirectResponse(f"/exam/sim/review/{question_id}", status_code=303)

    @app.post("/api/exam/sim/skip")
    def exam_sim_skip(question_id: str):
        """Defer a sim question until the others are done; it stays answerable, and the results
        wait for it (a skip never leaves a question blank)."""
        _require_trainer()
        if app.state.exam_pool.get(question_id) is None:
            raise HTTPException(status_code=404, detail=f"question {question_id} not found")
        app.state.exam_store.skip_sim_question(question_id)
        return RedirectResponse("/exam/sim", status_code=303)

    @app.get("/exam/sim/review/{question_id}", response_class=HTMLResponse)
    def exam_sim_review(request: Request, question_id: str):
        """Show an answered sim question revealed, with Next pointing at the next question or,
        once the sheet is done, the results screen.

        Only an answered question is revealed, and the choice shown is the stored one: a question
        not yet answered goes back to the sim, so the review can never leak an answer early.
        """
        _require_trainer()
        question = app.state.exam_pool.get(question_id)
        if question is None:
            raise HTTPException(status_code=404, detail=f"question {question_id} not found")
        sim = app.state.exam_store.sim()
        if sim is None or question_id not in sim["answers"]:
            return RedirectResponse("/exam/sim", status_code=303)
        ids = sim["question_ids"]
        nxt, _, correct = _sim_progress(sim)
        chosen = sim["answers"][question_id]
        return templates.TemplateResponse(
            request=request,
            name="exam_sim.html",
            context={"title": "Practice Exam", "back_href": "/exam", "back_label": "Exam",
                     "question": question, "reviewed": True, "note": study_note(question.id),
                     "chosen": chosen, "correct": chosen == question.answer,
                     "position": ids.index(question_id) + 1, "total": len(ids),
                     "score": correct, "answered": len(sim["answers"]), "pass_mark": PASS_MARK,
                     "skipped": _sim_skipped(sim), "skipped_earlier": question_id in sim["skipped"],
                     "next_href": "/exam/sim" if nxt is not None else "/exam/sim/results",
                     "last": nxt is None},
        )

    @app.get("/exam/sim/results", response_class=HTMLResponse)
    def exam_sim_results(request: Request):
        """Score the finished practice exam: total, pass/fail at 26/35, and a per-subelement
        breakdown. An unfinished or absent sim is sent back to answer the rest."""
        _require_trainer()
        sim = app.state.exam_store.sim()
        if sim is None:
            return RedirectResponse("/exam/sim", status_code=303)
        current, _, _ = _sim_progress(sim)
        if current is not None:
            return RedirectResponse("/exam/sim", status_code=303)
        questions = [app.state.exam_pool.get(qid) for qid in sim["question_ids"]]
        result = score_exam(questions, sim["answers"])
        return templates.TemplateResponse(
            request=request,
            name="exam_results.html",
            context={"title": "Practice Exam", "back_href": "/exam", "back_label": "Exam",
                     "result": result, "pass_mark": PASS_MARK, "total": EXAM_SIZE,
                     "pct": round(100 * result.correct / result.total),
                     "pass_pct": round(100 * PASS_MARK / EXAM_SIZE),
                     "breakdown": _sim_breakdown(questions, sim["answers"])},
        )

    @app.post("/api/exam/sim/restart")
    def exam_sim_restart():
        """Discard the finished (or abandoned) sim and start a fresh one."""
        _require_trainer()
        app.state.exam_store.clear_sim()
        return RedirectResponse("/exam/sim", status_code=303)

    def _reading():
        """The sweep's newest row and the settings it was swept under, lazily starting the sweep.

        Mirrors /api/spectrum's lazy start so the provenance panel works on its own: a reference
        level can only be read from a sweep the hardware actually produced, never invented. The
        row is None with no radio, and until the sweep running now has finished a pass: a row kept
        from before a gain step, a retune or a restart was swept under other settings. It is None,
        too, while the newest row is stale: too old to be a reading, or one of the first two rows
        after a stall (Sweeper.newest). Respect a prior release to another receiver when polling.
        """
        sweeper = app.state.sweeper
        if not sweeper.running and not getattr(sweeper, "released", False):
            try:
                _claim_sdr("sweeper", sweeper.start, reclaim=False)
            except SpectrumUnavailable:
                pass
            else:
                _started("spectrum", {"command": sweeper.live_command(),
                                      "command_from": "process"})
        return sweeper.reading()

    def _snapshot():
        """The radio's account of itself now — None fields where the hardware cannot answer.

        The settings come from the sweep with the row they were swept under, so a sample never
        names one gain, span or radio for a level read at another. The serial is the string the
        bus survey listed for the radio the sweep opened, not an environment setting.
        """
        row, settings = _reading()
        return gather_provenance(row=row, **settings)

    @app.get("/api/provenance")
    def provenance_view():
        """The instrument's state plus how its reference level compares to the captured baseline.

        A degraded verdict is the deaf-vs-empty signal of M3: the reference has dropped well below
        the baseline while nothing else moved. Only samples taken under the current set-up (serial,
        gain, reference station, bin size, span) count, since a change in any of them can move the
        level on its own. With no baseline for this set-up, the comparison says so rather than
        guessing a verdict.
        """
        snapshot = _snapshot()
        verdict = compare_to_baseline(snapshot["ref_db"], app.state.baseline.samples(),
                                      setup=snapshot)
        return {"provenance": snapshot, "baseline": verdict}

    @app.post("/api/provenance/baseline")
    def provenance_baseline():
        """Record one baseline sample — refused when the sweep has no reference level to record.

        A baseline against a reference the hardware never read would be a number to trust later
        that was never measured; the honest answer is to refuse, the same way the spectrum route
        refuses to fake a sweep. That includes the seconds after a gain step, a retune or a
        restart, before the sweep has finished a pass under the settings the sample would name,
        a sweep that has stopped finishing passes without exiting, whose last row has grown too
        old to be a reading, and the first two rows after such a stall, which carry levels from
        before it. The refusal says which.
        """
        snapshot = _snapshot()
        if snapshot["ref_db"] is None:
            sweeper = app.state.sweeper
            _, stale, age = sweeper.newest()
            if stale == "stalled":
                reason = f"no reference — the sweep has not finished a pass for {age:.0f} s"
            elif stale == "resuming":
                reason = ("no reference yet — the sweep's first passes after a stall carry levels "
                          "from before it")
            elif sweeper.running and age is None:
                reason = "no reference yet — the sweep has not finished a pass since it started"
            else:
                reason = "no reference level — the sweep must cover the reference before a baseline"
            log_event(app.state.events_path, "baseline_refused", {"reason": reason})
            return JSONResponse(status_code=400, content={"recorded": False, "reason": reason})
        record_baseline_sample(app.state.events_path, snapshot)
        return {"recorded": True, "ref_db": snapshot["ref_db"]}

    @app.post("/api/ppm/measure")
    def ppm_measure_route(hz: int = 98_100_000):
        """Measure the receiver's crystal error against a station's 19 kHz stereo pilot.

        rtl_fm needs the dongle to itself, so the measurement claims it like any other tenant and
        holds the reservation during capture. A waterfall poll that arrives mid-capture waits,
        and an unconfirmed exit blocks subsequent claims until reap. ppm is
        None with a reason whenever no pilot is there to measure against — a mono station carries
        none, and a weak one reads the same — never a guessed ppm. It is None with a reason, too,
        when the capture held nothing to measure: rtl_fm stalled and was cut off at its deadline,
        or it sent only exact zeros. A capture that cannot run at all (no rtl_fm, a pinned radio
        that is not on the bus) is a 503 with the reason.
        """
        def measure():
            return app.state.ppm_measure(hz=hz, seconds=PPM_SECONDS, device=_pinned_index())

        try:
            result = _claim_sdr("ppm", measure, explicit=True)
        except (PpmUnavailable, DeviceSelectionError) as exc:
            reason = str(exc)
            log_event(app.state.events_path, "ppm_measure",
                      {"hz": hz, "ppm": None, "reason": reason})
            return JSONResponse(status_code=503, content={
                "available": False, "hz": hz, "ppm": None, "reason": reason})
        log_event(app.state.events_path, "ppm_measure",
                  {"hz": hz, "ppm": result.get("ppm"), "reason": result.get("reason")})
        if result.get("ppm") is not None:
            app.state.last_ppm = result["ppm"]
        return result

    def _pinned_index():
        """The index rtl_fm's -d needs for the pinned radio, or None to take the only one.

        A serial cannot go to -d directly: rtl_fm reads "00000001" as index 1, which on a bus
        with two radios is the wrong one. It is looked up the way the decoders look it up.
        """
        serial = os.environ.get(RTLSDR_SERIAL_ENV)
        if not serial:
            return None
        return select_rtlsdr_index(serial, devices=list_devices())

    # The RTL-SDR has one antenna input, so only one of these consumers can hold it at a time;
    # each opens the dongle exclusively and would fight the others for it. A route takes the radio
    # by naming only itself to _claim_sdr, which stands every other consumer down (release) and
    # clears any prior stand-down on the caller (resume). LoRa (meshtasticd) and Flock (wlan1
    # monitor) ride their own radios and are deliberately absent from this set.
    unavailable = {
        "ppm": PpmUnavailable, "sweeper": SpectrumUnavailable, "decoder": DecodeUnavailable,
        "rds": RDSUnavailable, "adsb": AdsbUnavailable, "aprs": AprsUnavailable,
        "pocsag": PocsagUnavailable, "acars": AcarsUnavailable, "ais": AisUnavailable,
        "dmr": DmrUnavailable, "apt": AptUnavailable, "sstv": SstvUnavailable,
        "meteor": MeteorUnavailable, "capture": CaptureUnavailable,
        "solo": SoloStandDownError,
    }

    def _next_order() -> int:
        """Allocate one strictly monotonic process-wide run/attempt order (leaf lock)."""
        with app.state.order_lock:
            app.state.rx_order += 1
            return app.state.rx_order

    claim_receipt_lock = threading.Lock()
    claim_receipts: OrderedDict[str, OwnedRun] = OrderedDict()
    request_claim_var: contextvars.ContextVar[list[tuple[str, OwnedRun]] | None] = (
        contextvars.ContextVar("sigint101_request_claims", default=None)
    )

    @app.middleware("http")
    async def _attach_claim_receipt_header(request: Request, call_next):
        box: list[tuple[str, OwnedRun]] = []
        tok = request_claim_var.set(box)
        try:
            with owned_run_scope(None):
                response = await call_next(request)
        finally:
            request_claim_var.reset(tok)
        if box:
            response.headers["X-Sigint-Claim"] = box[-1][0]
        return response

    def _record_owned_claim(handle: OwnedRun | None) -> OwnedRun | None:
        if handle is None:
            return None
        register_owned_run(handle)
        req_box = request_claim_var.get()
        if req_box is not None:
            claim_id = uuid4().hex
            with claim_receipt_lock:
                claim_receipts[claim_id] = handle
                while len(claim_receipts) > 256:
                    claim_receipts.popitem(last=False)
            req_box.append((claim_id, handle))
        return handle

    def _owned_run_for_response(response) -> OwnedRun | None:
        """Return the OwnedRun attached to an HTTP claim response, or None if borrowed."""
        headers = getattr(response, "headers", None)
        if not headers:
            return None
        receipt_id = headers.get("x-sigint-claim")
        if not receipt_id:
            return None
        with claim_receipt_lock:
            return claim_receipts.get(receipt_id)

    def _claim_sdr_owned(
        target: str, start=None, *, reclaim=True, explicit=False
    ) -> tuple[object, OwnedRun | None]:
        """Reserve the radio through stand-down and start, without holding the arbiter mutex.

        Returns (result, owned_run) where owned_run is an OwnedRun iff this claim actually
        spawned a new receiver run, or None when it borrowed an already-running receiver or
        ran a synchronous one-shot action.
        """
        refusal = unavailable[target]
        consumers = {name: getattr(app.state, name) for name in SDR_CONSUMERS}
        receiver = consumers.get(target)
        prepare = getattr(receiver, "prepare_start", None)
        calibration = app.state.ppm_calibration
        gate = app.state.tuning_gate
        def protect_capture():
            if target != "capture" and not explicit:
                retry_in = app.state.capture.protection()
                if retry_in is not None:
                    exc = refusal("Capturing a SigMF clip")
                    exc.capture_retry = retry_in
                    raise exc

        # A lesson's tuning restore must not run while a receiver launches, or the tool opens on
        # the frequency the rack left (C81). The claim's waits on restores share one budget.
        budget = gate.claim_budget()
        sent_back = False
        while True:
            intent = None
            try:
                if reason := calibration.release_failure():
                    raise refusal(reason)
                for consumer in consumers.values():
                    failure = getattr(consumer, "release_failure", None)
                    if failure and (reason := failure()):
                        raise refusal(reason)
                protect_capture()
                # Then any restore under way, bounded and refused with the reason. It comes after
                # the refusals above, which need no wait, and before the queue's own deadline
                # starts, so it is not taken from the arbiter's wait. A failure that arises
                # meanwhile is caught by the checks under the arbiter below.
                try:
                    gate.wait_idle(until=budget)
                except TuningBusy as exc:
                    raise refusal(str(exc)) from exc
                # A claim a restore sent back tries again only while its deadline lasts, checked
                # once its gate wait is over and before any new arbiter wait: an idle gate after
                # the deadline does not let it through, whenever the restore ended.
                if sent_back and gate.past(budget):
                    raise refusal(gate.busy_reason())
                deadline = time.monotonic() + CLAIM_QUEUE_WAIT_S
                if prepare is not None:
                    intent = prepare(for_claim=True, deadline=deadline)
                with app.state.radio_arbiter.reserve(target, refusal, deadline):
                    # PPM may have failed to reap since this request joined the queue.
                    if reason := calibration.release_failure():
                        raise refusal(reason)
                    protect_capture()
                    # A replay of a recording holds the ISM panel; live decoder and solo wait.
                    if target in ("decoder", "solo"):
                        if reason := app.state.replay_guard.live_refusal(include_start=True):
                            raise refusal(reason)
                    if not reclaim and getattr(receiver, "released", False):
                        raise refusal("the radio was released to another program")
                    # The last admission: a launch (a receiver, or the ppm calibration's rtl_fm)
                    # happens under the gate's permit, which no restore begins under. A restore
                    # that began while this claim queued sends it back, letting the radio go, to
                    # wait for the restore and try again. ppm holds the permit for its whole
                    # capture, as it holds the radio, so a restore waits for it to finish.
                    permitted = gate.admit_claim(target)
                    sent_back = not permitted
                    if permitted:
                        try:
                            if prepare is not None:
                                receiver.validate_start(intent)
                            for name, consumer in consumers.items():
                                if name != target:
                                    getattr(consumer, "release_for_claim", consumer.release)()
                                    failure = getattr(consumer, "release_failure", None)
                                    if failure and (reason := failure(pending=True)):
                                        raise refusal(reason)
                            if prepare is not None:
                                if intent is not None:
                                    run_order = _next_order()
                                    intent.order = run_order
                                    intent.token = f"{app.state.boot_id}:{run_order}"
                                launched = receiver.launch_start(intent, claimed=True)
                                if intent is None or intent.run is None:
                                    return launched, None
                                exact_run = intent.run
                                handle = OwnedRun(
                                    name=target,
                                    run_id=exact_run,
                                    stop=lambda rx=receiver, r=exact_run: rx.stop_owned_run(r),
                                    result=launched,
                                    order=exact_run.order,
                                    token=exact_run.token,
                                )
                                _record_owned_claim(handle)
                                return launched, handle
                            if receiver is not None and reclaim:
                                receiver.resume()
                            if (
                                receiver is not None
                                and hasattr(receiver, "start_owned")
                                and start is not None
                                and start == getattr(receiver, "start", None)
                            ):
                                handle = receiver.start_owned(name=target)
                                _record_owned_claim(handle)
                                return (
                                    handle.result if handle is not None else None,
                                    handle,
                                )
                            if start is None:
                                return None, None
                            return start(), None
                        finally:
                            gate.end_claim(target)
            finally:
                if intent is not None:
                    receiver.discard_start(intent)

    def _claim_sdr(target: str, start=None, *, reclaim=True, explicit=False):
        """Reserve the radio through stand-down and start, returning the start result."""
        return _claim_sdr_owned(target, start, reclaim=reclaim, explicit=explicit)[0]

    # The last refusal logged per route. A route that cannot start answers every poll, and logging
    # every identical refusal is how events.jsonl grew by 42 lines a minute behind a dead Flock. A
    # refusal is logged when it changes, and again after the next successful start.
    last_refusal = {}
    refusal_lock = threading.Lock()
    capture_refusal_lock = threading.Lock()

    def _receiver_cause(kind, exc, reason):
        """Classify the refusal that actually fired, without polling hardware again."""
        if kind == "rayhunter":
            return {"cause": "unavailable", "next_step": "Check the Orbic's power and Wi-Fi."}
        if reason == REPLAY_RUNNING:
            return {"cause": "replaying"}
        if reason.startswith("no RTL-SDR on the USB bus"):
            return {"cause": "no_radio", "message": "No RTL-\u2060SDR on the USB bus.",
                    "next_step": "Plug in the RTL-\u2060SDR."}
        if isinstance(exc, PortOccupied):
            label = "ADS-B" if kind == "adsb" else "AIS"
            return {"cause": "unavailable", "next_step": f"Free the port, then retry {label}."}
        if reason == "no Flipper on USB":
            return {"cause": "no_radio", "message": "No Flipper on USB.",
                    "next_step": "Connect the Flipper over USB."}
        if reason == "no Flipper attached":
            return {"cause": "no_radio", "next_step": "Connect the Flipper over USB."}
        if reason.startswith("no monitor radio:"):
            return {"cause": "no_radio"}  # This refusal already says how to seat the devboard.
        if reason.startswith(("no Wi-Fi radio", "Wi-Fi radio is off", "no managed Wi-Fi device")):
            return {"cause": "no_radio"}

        missing = re.match(r"(?:cannot survey the bus: )?([\w.+-]+) is not installed\b", reason)
        tool = missing[1] if missing else None
        if (kind == "spectrum" and reason.startswith("cannot run rtl_power:")
                and isinstance(exc.__cause__, FileNotFoundError)
                and exc.__cause__.filename == "rtl_power"):
            tool = "rtl_power"
        if tool:
            command = "Run deploy/provision.sh"
            if tool in {"dsd-fme", "satdump", "sstv"}:
                command += " --with-optional"
            if tool == "nmcli":
                # nmcli ships with NetworkManager, so it is missing only where something else runs
                # the network (dhcpcd, ifupdown). Installing NetworkManager there takes over the
                # interfaces and can drop a Wi-Fi SSH link, so no one-line command: say why.
                command = ("NetworkManager doesn't run this box's network, so the survey can't "
                           "read Wi-Fi here. Switching is a bench job for the box's owner.")
            return {"cause": "missing_tool", "message": f"{tool} is not installed.",
                    "next_step": command}
        return {"cause": "unavailable"}

    def _refused(kind: str, exc, empty: dict, watch=None):
        """A 503 that says why. A tool that died on its own reads as stopped, with its retry.

        Only the death itself reads stopped: the refusal that carries the death's own reason.
        The watch keeps that record until the next spawn, and any other refusal in that time (no
        radio, two radios, a tool that cannot run) is what it says. Badged stopped, it read
        "retrying now" for as long as the radio stayed away, though nothing was retrying.
        """
        reason = str(exc)
        if (retry_in := getattr(exc, "capture_retry", None)) is not None:
            return JSONResponse(status_code=503, content={
                "available": False, "reason": reason, "command": None, **empty,
                "cause": "capturing", "retry_in": retry_in,
            })
        with refusal_lock:
            death = watch.reason if watch is not None else None
            # str(exc) strips the exit identity carried by the original reason.
            original = exc.args[0] if len(exc.args) == 1 else reason
            claimed = (watch.claim_death_log(original)
                       if watch is not None and hasattr(watch, "claim_death_log")
                       else None)
            should_log = last_refusal.get(kind) != reason if claimed is None else claimed
            if should_log:
                last_refusal[kind] = reason
        if should_log:
            log_event(app.state.events_path, f"{kind}_blocked", {"reason": reason})
        body = {"available": False, "reason": reason, "command": None, **empty}
        sweep_died = kind == "spectrum" and reason.startswith(
            ("the sweep stopped (", "the sweep was killed mid-pass (",
             "rtl_power closed its output but did not exit"))
        if (death is not None and reason == death) or sweep_died:
            retry = (app.state.sweeper if sweep_died else watch).retry_in()
            body["cause"] = body["state"] = "stopped"
            body["retry_in"] = round(retry, 1) if retry is not None else 0
        else:
            body.update(_receiver_cause(kind, exc, reason))
        return JSONResponse(status_code=503, content=body)

    def _started(kind: str, payload: dict) -> None:
        with refusal_lock:
            last_refusal.pop(kind, None)
        log_event(app.state.events_path, f"{kind}_start", payload)

    def _retune_decoder(inst, receiver, hz: int) -> None:
        old_hz = getattr(receiver, "freq_hz", None)
        receiver.retune(hz)
        watch = getattr(receiver, "watch", None)
        if watch is None or not hasattr(watch, "take_dropped_death"):
            return
        with refusal_lock:
            dropped = watch.take_dropped_death()
        if dropped is not None:
            log_event(app.state.events_path, f"{inst.api}_stopped",
                      {"freq_hz": old_hz, "reason": dropped})

    def _live_state(watch) -> str:
        """"starting" until a fresh tool has held on a moment, then "running"."""
        return "starting" if watch.settling() else "running"

    @app.get("/api/spectrum")
    def spectrum(request: Request, limit: int | None = None):
        """Recent real sweeps. No radio is an answer (503 with the reason), never a fake row."""
        sweeper = app.state.sweeper
        gate = app.state.tuning_gate
        # The rack reads whichever band is running. Lesson polls (and callers without page
        # context) still wait for a restore before reading, even if there are old rows in hand.
        rack_poll = request.headers.get("referer", "").partition("?")[0] in {
            str(request.url_for("operate_view", key=inst.key))
            for inst in INSTRUMENTS if inst.api == "spectrum"
        }
        budget = gate.claim_budget()
        just_claimed = False
        while True:
            # Start lazily on first request, not at boot: the service comes up before the USB bus
            # settles after a power cut, and a boot-time start would wrongly conclude "no radio" and
            # stay dark until a restart.
            if not sweeper.running and not just_claimed:
                # The decoder, the RDS pipeline and the waterfall share one dongle. Taking it back
                # from the SDR-exclusive tools (release) and clearing any prior release on the
                # sweeper lets the sweep start after an M10/M12 lesson handed the radio to rtl_433
                # or rtl_fm. A refusal is logged once per streak, like every decoder's: a sweep that
                # cannot start answers every poll, and an identical line per poll is how the log
                # fills up.
                try:
                    _claim_sdr("sweeper", sweeper.start)
                except SpectrumUnavailable as exc:
                    return _refused("spectrum", exc, {"rows": []})
                _started("spectrum", {"command": sweeper.live_command(), "command_from": "process"})
                just_claimed = True
            if not rack_poll:
                try:
                    gate.wait_idle(until=budget)
                except TuningBusy as exc:
                    return _refused("spectrum", SpectrumUnavailable(str(exc)), {"rows": []})
                if not gate.admit_claim("sweeper"):
                    if gate.past(budget):
                        return _refused("spectrum", SpectrumUnavailable(gate.busy_reason()),
                                        {"rows": []})
                    just_claimed = False
                    continue
            try:
                if not rack_poll and not sweeper.running and not just_claimed:
                    # The restore stopped the sweeper to retune it; loop to claim and start on the
                    # restored band.
                    continue
                # The span rides along with every response because the waterfall cannot label its
                # axis (or spot a retune) from bare rows of dB values. bin_size is the requested bin
                # — a maximum rtl_power may undercut — while each row's freq_step reports what the
                # hardware actually delivered. gain is None while the tuner runs automatic. center
                # is what the dial reads: the frequency tuned to when the span was built around one
                # (offset off it so the target is measured), else the span's middle.
                target = getattr(sweeper, "target", None)
                # Judged before the rows are read, so a row published in between is judged on the
                # next poll.
                newest_row, stale, _ = sweeper.newest()
                if newest_row is None and stale is None:
                    stale = "waiting"
                return {
                    "available": True,
                    "freq_low": sweeper.low,
                    "freq_high": sweeper.high,
                    "center": target if target is not None else (sweeper.low + sweeper.high) // 2,
                    "bin_size": sweeper.bin_size,
                    "gain": sweeper.gain,
                    # The exact rtl_power line running now, for the panel's command strip.
                    "command": sweeper.live_command(),
                    # Whether the newest row is still a reading, by the rule the baseline panel's
                    # reading follows (Sweeper.newest): null while it is; "stalled" once rtl_power
                    # has gone too long without a pass; "resuming" for the first two passes after,
                    # which carry levels from before the stall; "restarting" from a Restart sweep
                    # press until a run after it has swept a pass. With neither a row nor a state,
                    # the current run is "waiting" for its first pass. The rows are served either
                    # way: they are real.
                    "stale": stale,
                    "rows": [row.as_dict() for row in sweeper.rows(limit)],
                }
            finally:
                if not rack_poll:
                    gate.end_claim("sweeper")

    @app.post("/api/spectrum/restart")
    def spectrum_restart():
        """The waterfall's Restart sweep key: stop a stalled rtl_power; the next poll starts anew.

        An rtl_power that stops sweeping without exiting still reads as running, and nothing else
        would end it. Only a stalled sweep is stopped (Sweeper.restart); any other press is a 409
        that changes nothing, and never takes the radio back from another tool. The answer and the
        log carry the reason the stopped run had recorded, or the stop's own ("survived kill"),
        since the poll that starts the next run reports it only once and the provenance poll can
        use that report up unseen. restart() reads it under its own lock: a poll waiting through
        the stop runs the moment that lock is let go, and could clear it before this route read it.
        A plain def, so the stop (up to 9 s) runs in the threadpool, not on the event loop every
        page's polls share.
        """
        sweeper = app.state.sweeper
        try:
            stalled_for, error = sweeper.restart()
        except SweepNotStalled as exc:
            log_event(app.state.events_path, "spectrum_restart_refused", {"state": exc.state})
            return JSONResponse(status_code=409, content={
                "restarted": False, "state": exc.state,
                "reason": f"the sweep is not stalled ({exc.state}); nothing was changed"})
        payload = {"stalled_for_s": round(stalled_for, 1), "error": error}
        log_event(app.state.events_path, "spectrum_restart", payload)
        return {"restarted": True, **payload}

    @app.get("/api/decode")
    def decode(limit: int | None = None):
        """Recent rtl_433 decodes on the ISM band. No radio or no rtl_433 is a 503 with the reason.

        The decoder holds the dongle rtl_power otherwise sweeps, so _claim_sdr runs its supervised
        preflight, stands the other consumers down, and starts it via a claimed launch that clears
        any prior release, keeping turn-taking with the sweep working.
        """
        decoder = app.state.decoder
        if reason := app.state.replay_guard.live_refusal():
            return _refused("decode", DecodeUnavailable(reason), {"decodes": []})
        if not decoder.running:
            try:
                _claim_sdr("decoder", decoder.start)
            except DecodeUnavailable as exc:
                return _refused("decode", exc, {"decodes": []}, decoder.watch)
            _started("decode", {"command": decoder.live_command(), "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "decodes": [d.as_dict() for d in decoder.recent(limit)],
        }

    @app.get("/api/replay/recordings")
    def replay_recordings():
        recordings, refused = list_recordings(recordings_dir)
        fields = ("stem", "instrument", "frequency_hz", "sample_rate", "datetime",
                  "hw", "license", "source", "bytes")
        return {
            "recordings": [{key: getattr(recording, key) for key in fields}
                           for recording in recordings],
            "refused": [{"stem": stem, "reason": reason} for stem, reason in refused],
        }

    def _replay_refusal(status, reason):
        return JSONResponse(status_code=status, content={
            **app.state.replay.snapshot(), "reason": str(reason),
        })

    @app.post("/api/replay/{instrument}/start")
    def replay_start(request: Request, instrument: str, payload: dict = Body(default={})):
        if instrument != "ism":
            return _replay_refusal(404, "this instrument has no replay")
        lesson_id = payload.get("lesson_id")
        entry_token = None
        start_at = None
        if lesson_id is not None:
            if type(lesson_id) is not int or lesson_id not in app.state.lessons:
                return _replay_refusal(400, "unknown lesson_id")
            epoch = payload.get("epoch")
            raw_at = payload.get("at")
            if raw_at is not None and epoch == app.state.tuning_gate.epoch:
                start_at = app.state.tuning_gate.stamp(epoch, raw_at, arrival_ms(request))
            try:
                entry_token = app.state.replay_guard.issue_start_token(
                    lesson_id=lesson_id, at=start_at,
                )
            except ReplayBusy as exc:
                return _replay_refusal(409, exc)
        try:
            recording = load_recording(recordings_dir, payload.get("recording"))
            handle = start_replay(
                app.state,
                recording,
                lesson_id=lesson_id,
                token=entry_token,
                start_at=start_at,
            )
        except RecordingNotFound as exc:
            return _replay_refusal(404, exc)
        except RecordingRefused as exc:
            return _replay_refusal(400, exc)
        except ReplayBusy as exc:
            return _replay_refusal(409, exc)
        except ReplayUnavailable as exc:
            return _refused("replay", exc, {**app.state.replay.snapshot(), "reason": str(exc)})
        body = app.state.replay.snapshot(include_run_id=True)
        if entry_token is not None:
            if body["run_id"] != handle.result.run_id:
                return _replay_refusal(409, STALE_REASON)
            body["entry_token"] = entry_token.encode(app.state.tuning_gate.epoch)
        return body

    @app.post("/api/replay/{instrument}/stop")
    def replay_stop(request: Request, instrument: str, payload: dict = Body(default={})):
        if instrument != "ism":
            return _replay_refusal(404, "this instrument has no replay")
        replay = app.state.replay
        recover = payload.get("recover") is True
        stop_token = None
        if "entry_token" in payload and payload.get("entry_token") is not None:
            raw_token = payload.get("entry_token")
            if not isinstance(raw_token, str) or not raw_token:
                return _replay_refusal(400, "invalid entry_token")
            try:
                stop_token = LessonEntryToken.decode(raw_token, app.state.tuning_gate.epoch)
            except ValueError as exc:
                return _replay_refusal(400, exc)
            if stop_token is None:
                return _replay_refusal(409, STALE_REASON)
        raw_at = payload.get("at")
        epoch = payload.get("epoch")
        if raw_at is not None:
            if epoch != app.state.tuning_gate.epoch:
                return _replay_refusal(409, STALE_REASON)
            stop_at = app.state.tuning_gate.stamp(epoch, raw_at, arrival_ms(request))
            if stop_token is None:
                with app.state.boundary_cond:
                    stop_token = LessonEntryToken(
                        seq=app.state.lesson_boundary_seq,
                        at=stop_at,
                        lesson_id=payload.get("lesson_id")
                        if type(payload.get("lesson_id")) is int else None,
                    )
            elif stop_token.at is None or stop_at < stop_token.at:
                stop_token = LessonEntryToken(
                    seq=stop_token.seq,
                    at=stop_at,
                    lesson_id=stop_token.lesson_id,
                )
        try:
            if "run_id" in payload:
                run_id = payload.get("run_id")
                if not isinstance(run_id, str) or not run_id:
                    return _replay_refusal(400, "invalid run_id")
                if recover and stop_token is None:
                    return _replay_refusal(400, "replay recovery requires entry_token")
                if reason := replay.stop_run_id(run_id, token=stop_token, recover=recover):
                    raise ReplayUnavailable(reason)
            else:
                if "lesson_id" in payload or stop_token is not None or recover:
                    return _replay_refusal(400, "lesson stop requires run_id")
                replay.stop()
                if reason := replay.release_failure(pending=True):
                    raise ReplayUnavailable(reason)
        except ReplayBusy as exc:
            return _replay_refusal(409, exc)
        except ReplayUnavailable as exc:
            return _refused("replay", exc, {**replay.snapshot(), "reason": str(exc)})
        return replay.snapshot(include_run_id=True)

    @app.get("/api/replay/{instrument}")
    def replay_state(instrument: str):
        if instrument != "ism":
            return _replay_refusal(404, "this instrument has no replay")
        return app.state.replay.snapshot(include_run_id=True)

    @app.get("/api/lora")
    def lora(limit: int | None = None):
        """Recent LoRa packets the Nomad received, each with the SNR it decoded at.

        A packet below the noise floor (negative SNR) is the lesson. meshtasticd not reachable is a
        503 with the reason, never an empty panel pretending the radio heard nothing. The LoRa radio
        is separate from the RTL-SDR, so this never disturbs a sweep or a decode.
        """
        listener = app.state.lora
        if not listener.running:
            run_order = _next_order()
            run_ref = RunRef(order=run_order, token=f"{app.state.boot_id}:{run_order}")
            try:
                if hasattr(listener, "start_run"):
                    opened = listener.start_run(run_ref)
                else:
                    listener._run = run_ref
                    listener.start()
                    opened = True
            except LoRaUnavailable as exc:
                return _refused("lora", exc, {"packets": [], **listener.send_state()})
            if opened:
                _started("lora", {
                    "host": listener.hostname, "port": listener.port, "run_id": run_ref.token,
                })
        return {
            "available": True,
            # meshtasticd is a daemon the console reads, not a tool it runs: no command line.
            "command": None,
            "host": listener.hostname,
            "port": listener.port,
            "packets": [p.as_dict() for p in listener.recent(limit)],
            **listener.send_state(),
        }

    @app.post("/api/lora/send")
    def lora_send(request: Request, payload: dict = Body(default={})):
        """One explicit Send tap hands one fixed text to the local radio."""
        try:
            with lora_send_request(request, lora_send_permits) as surface:
                if "surface" in payload:
                    return JSONResponse(status_code=422, content={
                        "reason": "The send permit determines the surface."})
                send = app.state.lora.send(f"SIGINT 101 test {token_hex(2)}",
                                          destination=payload.get("destination", "^all"))
        except LoRaDestinationRefused as exc:
            reason = str(exc)
            record_transmission("transmission_refused", {"surface": surface, "reason": reason})
            return JSONResponse(status_code=422, content={"reason": reason})
        except PermissionError as exc:
            return JSONResponse(status_code=403, content={"reason": str(exc)})
        except LoRaTxDisabled as exc:
            return JSONResponse(status_code=409, content={"reason": str(exc)})
        except LoRaSendLost as exc:
            return JSONResponse(status_code=503, content={"reason": str(exc), "send": exc.send})
        except LoRaUnavailable as exc:
            return JSONResponse(status_code=503, content={"reason": str(exc)})
        return {"send": send}

    @app.get("/api/flock")
    def flock(limit: int | None = None):
        """Flock ALPR cameras heard on wlan1 in monitor mode, strongest-evidence devices first.

        The detector reads 802.11 management frames off a separate WiFi radio, so this never
        disturbs a sweep or a decode. No monitor interface / no tcpdump is a 503 with the reason,
        never an empty panel pretending to clear the area — no alert never means no camera.
        """
        detector = app.state.flock
        if not detector.running:
            try:
                detector.start()
            except FlockUnavailable as exc:
                return _refused("flock", exc, {"detections": []}, detector.watch)
            tool = getattr(detector, "tool", None)
            _started("flock", {"interface": detector.interface, "tool": tool,
                                "command": detector.live_command(), "command_from": "process"})
        return {
            "available": True,
            "command": detector.live_command(),
            "state": _live_state(detector.watch),
            "interface": detector.interface,
            "detections": detector.detections(limit),
        }

    @app.get("/api/rayhunter")
    def rayhunter(limit: int | None = None):
        """The Orbic's Rayhunter recording line + heuristic findings, newest finding first.

        The monitor polls an Orbic over WiFi, read-only — a separate device from the RTL-SDR, so
        this never disturbs a sweep or a decode. No Orbic reachable is a 503 with the reason, never
        a clean line pretending the air was checked — a quiet line never proves no catcher was near.
        """
        monitor = app.state.rayhunter
        was_running = monitor.running
        try:
            snapshot = monitor.snapshot(limit)
        except RayhunterUnavailable as exc:
            if not was_running and monitor.running:
                _started("rayhunter", {"base_url": monitor.base_url})
            return _refused("rayhunter", exc, {"status": "off", "warnings": []})
        if not was_running and monitor.running:
            _started("rayhunter", {"base_url": monitor.base_url})
        return {
            "available": True,
            # The Orbic is polled over HTTP, not run as a tool: no command line.
            "command": None,
            "host": monitor.host,
            "port": monitor.port,
            **snapshot,
        }

    @app.get("/api/flipper")
    def flipper():
        """The attached Flipper's identity, read over its USB serial CLI for the M29 panel.

        The Flipper is its own USB device, so this never disturbs a sweep or a decode. No Flipper
        attached, two on the bus, or an app open on the device is a 503 with the reason — never a
        fabricated device line pretending one is plugged into the nomad.
        """
        console = app.state.flipper
        try:
            device = console.device()
        except (FlipperError, FlipperSelectionError) as exc:
            return _refused("flipper", exc, {"device": None})
        # A good read ends the refusal episode, so losing the device again is logged as news.
        last_refusal.pop("flipper", None)
        # Each read is one short CLI session, not a tool left running: no command line.
        return {"available": True, "command": None, "device": device}

    @app.get("/api/survey")
    def survey():
        """One read-only Wi-Fi metadata census per channel via nmcli.

        Reads SSID, BSSID, channel, signal and security only — never connects and carries no
        payload field. Uses the host Wi-Fi radio, so it never disturbs an SDR sweep or decoder.
        Missing nmcli, no Wi-Fi radio or a scan failure is a 503 with the reason, never an
        invented network.
        """
        scanner = app.state.survey
        try:
            result = scanner.scan()
        except SurveyUnavailable as exc:
            return _refused("survey", exc, {"total": 0, "channels": [], "networks": []})
        last_refusal.pop("survey", None)
        return {"available": True, **result}

    @app.get("/api/rds")
    def rds():
        """The RDS station assembled off the tuned FM frequency. No radio / no redsea is a 503.

        rtl_fm|redsea holds the dongle the waterfall otherwise sweeps, so the sweep and the rtl_433
        decoder are released first and stay released until a /api/spectrum poll takes the radio.
        """
        decoder = app.state.rds
        if not decoder.running:
            try:
                _claim_sdr("rds", decoder.start)
            except RDSUnavailable as exc:
                return _refused("rds", exc, {"station": None}, decoder.watch)
            _started("rds", {"freq_hz": decoder.freq_hz, "command": decoder.live_command(),
                             "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "station": decoder.station().as_dict(),
        }

    @app.get("/api/adsb")
    def adsb():
        """The aircraft dump1090 is decoding at 1090 MHz, each with range/bearing when located.

        dump1090 holds the dongle the waterfall otherwise sweeps, so the sweep, the rtl_433 decoder
        and the RDS pipeline are released first and stay released until a /api/spectrum poll takes
        the radio. No radio, no dump1090, or no planes overhead is an honest empty sky — a 503 with
        the reason when the feed cannot be read, never a fabricated contact.
        """
        decoder = app.state.adsb
        if not decoder.running:
            try:
                _claim_sdr("adsb", decoder.start)
            except AdsbUnavailable as exc:
                return _refused("adsb", exc, {"aircraft": []}, decoder.watch)
            _started("adsb", {"freq_hz": DEFAULT_ADSB_HZ, "command": decoder.live_command(),
                              "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": DEFAULT_ADSB_HZ,
            "receiver_located": decoder.receiver.known,
            "aircraft": decoder.aircraft(),
        }

    @app.get("/api/aprs")
    def aprs():
        """The APRS stations multimon-ng is decoding on the 2m packet channel, latest packet each.

        rtl_fm|multimon-ng holds the dongle the waterfall otherwise sweeps, so the sweep and the
        other SDR tools are released first and stay released until a /api/spectrum poll takes the
        radio. No radio, no multimon-ng, or a quiet channel is an honest empty roster — a 503 with
        the reason when the pipeline cannot be read, never a fabricated station.
        """
        decoder = app.state.aprs
        if not decoder.running:
            try:
                _claim_sdr("aprs", decoder.start)
            except AprsUnavailable as exc:
                return _refused("aprs", exc, {"stations": []}, decoder.watch)
            _started("aprs", {"freq_hz": decoder.freq_hz, "command": decoder.live_command(),
                              "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "stations": decoder.stations(),
        }

    @app.get("/api/pocsag")
    def pocsag(limit: int | None = None):
        """The pager messages multimon-ng is decoding on the POCSAG channel, newest first.

        rtl_fm|multimon-ng holds the dongle the waterfall otherwise sweeps, so the sweep and the
        other SDR tools are released first and stay released until a /api/spectrum poll takes the
        radio. No radio, no multimon-ng, or a silent channel is an honest empty log — a 503 with the
        reason when the pipeline cannot be read, never a fabricated page.
        """
        decoder = app.state.pocsag
        if not decoder.running:
            try:
                _claim_sdr("pocsag", decoder.start)
            except PocsagUnavailable as exc:
                return _refused("pocsag", exc, {"pages": []}, decoder.watch)
            _started("pocsag", {"freq_hz": decoder.freq_hz, "command": decoder.live_command(),
                                "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "pages": decoder.pages(limit),
        }

    @app.get("/api/acars")
    def acars(limit: int | None = None):
        """The ACARS messages acarsdec is decoding on the VHF channel, newest first.

        acarsdec opens the dongle the waterfall otherwise sweeps, so the sweep and the other SDR
        tools are released first and stay released until a /api/spectrum poll takes the radio. No
        radio, no acarsdec, or a quiet channel is an honest empty log — a 503 with the reason when
        the process cannot be read, never a fabricated message.
        """
        decoder = app.state.acars
        if not decoder.running:
            try:
                _claim_sdr("acars", decoder.start)
            except AcarsUnavailable as exc:
                return _refused("acars", exc, {"messages": []}, decoder.watch)
            _started("acars", {"freq_hz": decoder.freq_hz, "command": decoder.live_command(),
                               "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "messages": decoder.messages(limit),
        }

    def _log_foreign_ais(count, source_port):
        try:
            log_event(app.state.events_path, "ais_foreign_datagrams",
                      {"count": count, "source_port": source_port})
        except OSError as exc:
            logging.getLogger(__name__).warning("could not log rejected AIS datagrams: %s", exc)

    @app.get("/api/ais")
    def ais(limit: int | None = None):
        """The vessels rtl_ais is decoding on the marine AIS channels, freshest contact first.

        rtl_ais opens the dongle the waterfall otherwise sweeps, so the sweep and the other SDR
        tools are released first and stay released until a /api/spectrum poll takes the radio. No
        radio, no rtl_ais, or an inland empty sea is an honest empty roster — a 503 with the reason
        when the feed cannot be read, never a fabricated vessel.
        """
        decoder = app.state.ais
        if not decoder.running:
            try:
                _claim_sdr("ais", decoder.start)
            except AisUnavailable as exc:
                return _refused("ais", exc, {"vessels": []}, decoder.watch)
            _started("ais", {"channel_a_hz": AIS_CHANNEL_A_HZ, "channel_b_hz": AIS_CHANNEL_B_HZ,
                             "command": decoder.live_command(), "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "channel_a_hz": AIS_CHANNEL_A_HZ,
            "channel_b_hz": AIS_CHANNEL_B_HZ,
            "vessels": decoder.vessels(limit),
        }

    @app.get("/api/dmr")
    def dmr(limit: int | None = None):
        """The DMR/P25 calls dsd-fme is decoding on the digital-voice channel, newest first.

        dsd-fme opens the dongle the waterfall otherwise sweeps, so the sweep and the other SDR
        tools are released first and stay released until a /api/spectrum poll takes the radio. No
        radio, no dsd-fme, or a quiet channel is an honest empty log — a 503 with the reason when
        the process cannot be read, never a fabricated call.
        """
        decoder = app.state.dmr
        if not decoder.running:
            try:
                _claim_sdr("dmr", decoder.start)
            except DmrUnavailable as exc:
                return _refused("dmr", exc, {"calls": []}, decoder.watch)
            _started("dmr", {"freq_hz": decoder.freq_hz, "command": decoder.live_command(),
                             "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "calls": decoder.calls(limit),
        }

    @app.get("/api/apt")
    def apt(limit: int | None = None):
        """The NOAA APT weather images satdump has decoded, newest pass first.

        satdump opens the dongle the waterfall otherwise sweeps, so the sweep and the other SDR
        tools are released first; a pass holds the radio for its ~15-minute duration. No radio, no
        satdump, or no pass decoded yet is an honest empty gallery — a 503 with the reason when the
        capture cannot start, never a placeholder picture.
        """
        decoder = app.state.apt
        if not decoder.running:
            try:
                _claim_sdr("apt", decoder.start)
            except AptUnavailable as exc:
                return _refused("apt", exc, {"images": []}, decoder.watch)
            _started("apt", {"freq_hz": DEFAULT_APT_HZ, "command": decoder.live_command(),
                             "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "images": decoder.images(limit),
        }

    @app.get("/api/sstv")
    def sstv(limit: int | None = None):
        """The SSTV pictures the rtl_fm|sox|sstv pipeline has decoded, newest first.

        The pipeline opens the dongle the waterfall otherwise sweeps, so the sweep and the other SDR
        tools are released first. No radio, no tools, or nothing decoded yet is an honest empty
        gallery — a 503 with the reason when the pipeline cannot start, never a placeholder picture.
        """
        decoder = app.state.sstv
        if not decoder.running:
            try:
                _, handle = _claim_sdr_owned("sstv", decoder.start)
            except SstvUnavailable as exc:
                return _refused("sstv", exc, {"images": []}, decoder.watch)
            run = handle.run_id if handle is not None else None
            capture = (run.args[0] if run is not None and run.args
                       else getattr(decoder, "_capture", None))
            launched_hz = capture.freq_hz if capture is not None else decoder.freq_hz
            cmd = command_line(run.proc) if run is not None else decoder.live_command()
            _started("sstv", {"freq_hz": launched_hz, "command": cmd,
                              "command_from": "process"})
        return {
            "available": True,
            "command": decoder.live_command(),
            "state": _live_state(decoder.watch),
            "freq_hz": decoder.freq_hz,
            "images": decoder.images(limit),
        }

    @app.get("/api/capture")
    def capture_status():
        state = app.state
        return {
            **state.capture.snapshot(state.sweeper.capture_settings()),
            "clips": state.capture.store.catalog(),
        }

    @app.post("/api/capture/start")
    def capture_start(payload=Body(default={})):
        state = app.state
        try:
            result = state.capture.request_start(
                payload, settings=state.sweeper.capture_settings,
                ppm=lambda: state.last_ppm,
                claim=lambda: _claim_sdr("capture", explicit=True),
            )
        except CaptureUnavailable as exc:
            reason = str(exc)
            with capture_refusal_lock:
                if last_refusal.get("capture") != reason:
                    last_refusal["capture"] = reason
                    state.capture.on_event("capture_refused", {"reason": reason})
            return JSONResponse(status_code=exc.status, content={
                **capture_status(), "reason": reason,
            })
        with capture_refusal_lock:
            last_refusal.pop("capture", None)
        return {**result, "clips": state.capture.store.catalog()}

    @app.post("/api/capture/stop")
    def capture_stop():
        try:
            app.state.capture.stop()
        except CaptureUnavailable as exc:
            return JSONResponse(status_code=exc.status, content={
                **capture_status(), "reason": str(exc),
            })
        if app.state.capture.release_failure(pending=True):
            return JSONResponse(status_code=503, content=capture_status())
        return capture_status()

    @app.post("/api/capture/delete")
    def capture_delete(payload=Body(default={})):
        state = app.state
        clip_id = payload.get("id") if isinstance(payload, dict) else None
        try:
            receipt = state.capture.delete(clip_id)
        except CaptureUnavailable as exc:
            return JSONResponse(status_code=exc.status, content={
                "deleted": None,
                "reason": str(exc),
                "clips": state.capture.store.catalog(),
            })
        return {"deleted": receipt["id"], "clips": state.capture.store.catalog()}

    def _radio_absent() -> bool:
        radio = probe()
        return radio.known and not radio.present

    @app.get("/api/meteor")
    def meteor_status():
        snap = app.state.meteor.snapshot()
        if snap.get("state") == "idle" and _radio_absent():
            reason = "no RTL-SDR on the USB bus — plug in the RTL-SDR"
            return {
                **snap,
                "available": False,
                "reason": reason,
                **_receiver_cause("meteor", None, reason),
            }
        return snap

    @app.post("/api/meteor/listen")
    def meteor_listen():
        decoder = app.state.meteor
        if decoder.running and not decoder.handoff_in_progress():
            return decoder.snapshot()
        try:
            if decoder.handoff_in_progress():
                raise MeteorUnavailable(
                    decoder.release_failure(pending=True)
                    or "SatDump is still releasing the radio"
                )
            launched = _claim_sdr("meteor", explicit=True)
        except MeteorUnavailable as exc:
            empty = decoder.snapshot()
            for key in ("available", "reason", "command", "retry_in"):
                empty.pop(key, None)
            return _refused("meteor", exc, empty, decoder.watch)
        status = decoder.snapshot()
        if launched:
            _started("meteor", {"freq_hz": status["freq_hz"], "mode": status["mode"]})
        return status

    # The image decoders (APT, SSTV, Meteor) write their decoded PNGs under data/; this serves
    # those files to the panels and nothing else. Meteor images are restricted to files named by
    # each pass's verified manifest and opened with O_NOFOLLOW descriptor traversal.
    media_roots = tuple((Path(data_dir) / name).resolve() for name in ("apt", "sstv"))

    @app.get("/media/{path:path}")
    def media(path: str):
        if path.startswith("meteor/"):
            data = app.state.meteor.read_media(path)
            if data is not None:
                return Response(content=data, media_type="image/png")
            raise HTTPException(status_code=404, detail="no such image")
        target = (Path(data_dir) / path).resolve()
        if (target.suffix.lower() == ".png" and target.is_file()
                and any(target.is_relative_to(root) for root in media_roots)):
            return FileResponse(target)
        raise HTTPException(status_code=404, detail="no such image")

    @app.get("/api/hardware")
    def hardware():
        """Report the current USB probe and whether the console is using the RTL-SDR."""
        radio = probe()
        if not radio.known:
            state = "unknown"
        elif not radio.present:
            state = "absent"
        else:
            busy = (app.state.radio_arbiter.busy
                    or app.state.ppm_calibration.release_failure() is not None)
            for name in SDR_CONSUMERS:
                if busy:
                    break
                receiver = getattr(app.state, name)
                release_failure = getattr(receiver, "release_failure", None)
                if receiver.running or (release_failure and release_failure(pending=True)):
                    busy = True
            state = "busy" if busy else "present"
        return {"present": radio.present, "method": radio.method, "detail": radio.detail,
                "state": state, "ppm": app.state.last_ppm}

    @app.get("/api/battery")
    def battery_reading():
        """The pack as the status bar shows it, for the bar's own refresh: a reading, or absent
        with the reason (missing adapter, I2C error, or incomplete conversion)."""
        reading = battery.read()
        if reading is None:
            return {"present": False, "reason": battery.reason}
        return reading.as_dict()

    @app.get("/api/power")
    def power_notice():
        """Read-only low-battery shutdown notice written by sigint101-power.service.

        Reads only notice.json (never touches I2C, SQLite, or the event log) and returns
        {"active": False} whenever the file is absent, stale, corrupt, or non-regular.
        """
        return read_power_notice(power_notice_path, clock=power_clock)

    @app.get("/api/version")
    def version():
        """Report the checked-out commit read at app creation and when the console started."""
        return JSONResponse(
            status_code=200,
            content=build_info,
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/tune")
    def tune(request: Request, payload: dict = Body(default={})):
        """Point the sweep at a learner-chosen span, failing closed with the reason.

        The span meets validate_span first, so a span this radio cannot reach is refused (400)
        with the gate's own words, whether or not a dongle is attached. A valid span with no radio
        to drive is a 503 — honest about why nothing retuned, rather than reporting a success the
        hardware never performed.

        A request may name its span by its edges (low/high) or by the frequency to tune to
        (center, with the span's width as `span`). A centred request is offset so the target is
        measured rather than lost in a hop's unmeasured centre bin (spectrum.target_span), and
        the answer's `center` is that target: what the dial reads.
        """
        centred = payload.get("center") is not None
        try:
            if centred:
                low, high, bin_size = validate_target_span(
                    payload.get("center"), payload.get("span"), payload.get("bin_size"))
                center = int(float(payload["center"]))
            else:
                low, high, bin_size = validate_span(
                    payload.get("low"), payload.get("high"), payload.get("bin_size"))
                center = (low + high) // 2
        except TuneError as exc:
            log_event(app.state.events_path, "tune_rejected", {"reason": str(exc)})
            return JSONResponse(status_code=400, content={"tuned": False, "reason": str(exc)})

        radio = probe()
        if not radio.present:
            reason = f"no RTL-SDR to tune — {radio.detail}"
            log_event(app.state.events_path, "tune_blocked", {"reason": reason})
            return JSONResponse(status_code=503, content={"tuned": False, "reason": reason})

        # Through the tuning gate, so a lesson's restore still running cannot undo it afterwards.
        def retune():
            if centred:
                app.state.sweeper.retune(low, high, bin_size, target=center)
            else:
                app.state.sweeper.retune(low, high, bin_size)

        gate = app.state.tuning_gate
        stamp = gate.stamp(payload.get("epoch"), payload.get("at"), arrival_ms(request))
        try:
            gate.tune("sweeper", stamp, retune)
        except (TuningBusy, Superseded) as exc:
            log_event(app.state.events_path, "tune_blocked", {"reason": str(exc)})
            return JSONResponse(status_code=409, content={"tuned": False, "reason": str(exc)})
        _discard_outgoing_carry(stamp)
        tuned = {"low": low, "high": high, "bin_size": bin_size, "center": center}
        log_event(app.state.events_path, "tune", tuned)
        return {"tuned": True, **tuned}

    @app.post("/api/gain")
    def gain(request: Request, payload: dict = Body(default={})):
        """Set the tuner gain in dB, or null for automatic, failing closed with the reason.

        The gain meets validate_gain first, so a gain this tuner cannot do is refused (400) with
        the gate's own words. A valid gain with no radio is a 503 and changes nothing, like a tune.
        The sweep stands down and the next spectrum poll restarts it with `-g` at the new gain.
        """
        try:
            value = validate_gain(payload.get("gain"))
        except TuneError as exc:
            log_event(app.state.events_path, "gain_rejected", {"reason": str(exc)})
            return JSONResponse(status_code=400, content={"set": False, "reason": str(exc)})

        radio = probe()
        if not radio.present:
            reason = f"no RTL-SDR to set the gain on — {radio.detail}"
            log_event(app.state.events_path, "gain_blocked", {"reason": reason})
            return JSONResponse(status_code=503, content={"set": False, "reason": reason})

        gate = app.state.tuning_gate
        try:
            gate.tune(
                "sweeper",
                gate.stamp(payload.get("epoch"), payload.get("at"), arrival_ms(request)),
                lambda: app.state.sweeper.set_gain(value),
            )
        except (TuningBusy, Superseded) as exc:
            log_event(app.state.events_path, "gain_blocked", {"reason": str(exc)})
            return JSONResponse(status_code=409, content={"set": False, "reason": str(exc)})
        log_event(app.state.events_path, "gain", {"gain": value})
        return {"set": True, "gain": value}

    # --- operator mode: the rack ---------------------------------------------------------------
    # The course's instruments with the lesson script removed: a picker down the left, the chosen
    # panel at full size, free tuning, the command strip, and a reception log. Every receiver's
    # live receptions are logged to events with their provenance, whichever screen is open — the
    # substrate later badges cite. A replay or sample has no receiver behind it, so it never logs.

    reception_lock = threading.Lock()
    app.state.reception_lock = reception_lock

    def _stamp_window():
        try:
            identity = app.state.events_path.stat()
        except FileNotFoundError:
            return None
        return identity.st_dev, identity.st_ino

    def _stamp_failed(exc):
        app.state.stamp_error = f"a reception badge could not be saved: {exc}"
        app.state.stamp_retry_at = monotonic() + STAMP_RETRY_S

    def _set_attempt_error(kind: AttemptKind, message: str | None) -> None:
        if message is None:
            app.state.attempt_errors.pop(kind.kind, None)
        else:
            app.state.attempt_errors[kind.kind] = message
        if kind.kind == CHALLENGE_KIND.kind:
            app.state.challenge_error = message

    def _set_attempt_start_error(kind: AttemptKind, key, message: str | None) -> None:
        if message is None:
            app.state.attempt_start_errors.pop((kind.kind, key), None)
        else:
            app.state.attempt_start_errors[(kind.kind, key)] = message
        if kind.kind == CHALLENGE_KIND.kind:
            if message is None:
                app.state.challenge_start_errors.pop(key, None)
            else:
                app.state.challenge_start_errors[key] = message

    def _register_attempt_kind(
        kind: AttemptKind,
        *,
        qualifies=None,
        backfill_gate=None,
    ) -> None:
        if kind.credit == "live_reception" and qualifies is None:
            raise ValueError(
                f"live_reception attempt kind {kind.kind!r} requires a qualifies callback"
            )
        app.state.attempt_registry[kind.kind] = _RegisteredAttemptKind(
            kind=kind,
            qualifies=qualifies,
            backfill_gate=backfill_gate,
        )

    _reserved_event_flags = RESERVED_EVENT_FLAGS

    def _finalize_event_payload(kind: AttemptKind, payload: dict) -> dict:
        """Reserve replay/source across every payload source and derive them strictly from kind."""
        for flag in _reserved_event_flags:
            payload.pop(flag, None)
        payload.update(kind.replay_flags())
        return payload

    def _start_event_payload(
        kind: AttemptKind,
        key,
        started_at: float,
        window_s: int,
        extra_cols: dict,
        *,
        attempt_id: str | None = None,
        event_fields: dict | None = None,
    ) -> dict:
        payload: dict = {
            kind.payload_key: key,
            "started_at": started_at,
            "window_s": window_s,
        }
        if kind.identity_column is not None and attempt_id is not None:
            payload[kind.identity_column] = attempt_id
        for col, val in extra_cols.items():
            if col not in _reserved_event_flags and col not in payload:
                payload[col] = val
        if event_fields:
            reserved = set(payload.keys()) | _reserved_event_flags
            for field_key, field_val in event_fields.items():
                if field_key not in reserved:
                    payload[field_key] = field_val
        return _finalize_event_payload(kind, payload)

    def _pass_event_payload(
        kind: AttemptKind,
        key,
        started_at: float,
        slot,
        pass_row: dict,
        *,
        attempt_id: str | None = None,
        event_fields: dict | None = None,
    ) -> dict:
        payload: dict = {
            kind.payload_key: key,
            "started_at": started_at,
        }
        if kind.identity_column is not None:
            resolved_id = (
                attempt_id if attempt_id is not None else pass_row.get(kind.identity_column)
            )
            if resolved_id is not None:
                payload[kind.identity_column] = resolved_id
        if kind.slot_column is not None and kind.slot_column not in _reserved_event_flags:
            payload[kind.slot_column] = slot
        json_cols = set(kind.json_pass_columns)
        for col in kind.pass_columns:
            if col == "passed_at" or col in json_cols or col in _reserved_event_flags:
                continue
            payload[col] = pass_row[col]
        if kind.credit == "live_reception":
            payload["event_id"] = pass_row.get("event_id")
        if event_fields:
            reserved = set(payload.keys()) | _reserved_event_flags
            for field_key, field_val in event_fields.items():
                if field_key not in reserved:
                    payload[field_key] = field_val
        return _finalize_event_payload(kind, payload)

    def _challenge_qualifies(attempt: dict, stamp: dict) -> bool:
        ch = challenge_for(attempt["unit_id"])
        return ch is not None and challenge_qualifies(ch, attempt, stamp)

    def _credit_attempts(kind: AttemptKind, progress, stamps, *, qualifies_fn) -> None:
        if kind.credit != "live_reception":
            raise ValueError(
                f"_credit_attempts only accepts live_reception kinds, got {kind.credit!r}"
            )
        label = kind.display_label
        try:
            if kind == CHALLENGE_KIND:
                credited = progress.credit_challenges(stamps, qualifies_fn)
            else:
                credited = progress.credit_attempts(kind, stamps, qualifies_fn)
        except (OSError, sqlite3.Error) as exc:
            _set_attempt_error(kind, f"a {label} pass could not be saved: {exc}")
            return
        _set_attempt_error(kind, None)
        for passed in credited:
            slot = passed.get(kind.slot_column) if kind.slot_column is not None else None
            aid = (
                passed.get(kind.identity_column)
                if kind.identity_column is not None
                else None
            )
            payload = _pass_event_payload(
                kind,
                passed[kind.key_column],
                passed["started_at"],
                slot,
                passed,
                attempt_id=aid,
            )
            try:
                log_event(
                    app.state.events_path,
                    kind.pass_event,
                    payload,
                    sync=managed,
                )
            except OSError as exc:
                _set_attempt_error(kind, f"a {label} pass could not be logged: {exc}")

    def _credit_live_attempts(progress, stamps) -> None:
        for entry in tuple(app.state.attempt_registry.values()):
            if entry.kind.credit != "live_reception" or entry.qualifies is None:
                continue
            _credit_attempts(entry.kind, progress, stamps, qualifies_fn=entry.qualifies)

    def _claim_sdr_run(
        target: str, start=None, *, reclaim: bool = True, explicit: bool = False
    ) -> OwnedRun | None:
        """Claim an SDR receiver and return its OwnedRun handle, or None if borrowed."""
        return _claim_sdr_owned(target, start, reclaim=reclaim, explicit=explicit)[1]

    app.state.claim_sdr = _claim_sdr_run
    app.state.owned_run_for_response = _owned_run_for_response

    def _start_attempt(
        kind: AttemptKind,
        key,
        window_s: int,
        *,
        extra: dict | None = None,
        extra_from_launch=None,
        expected_prior_id=_UNSET,
        event_fields: dict | None = None,
        pre_start=None,
        launch=None,
        cleanup=None,
        return_outcome: bool = False,
    ):
        """Stage a new attempt and log its start event, stopping any owned runs on failure.

        `launch` runs synchronously in the calling thread inside `owned_run_scope`, so
        ContextVar registration captures every `OwnedRun` acquired during launch. Callers must
        not launch receivers from an unpropagated background thread.
        """
        label = kind.display_label
        start_error = None
        failure_kind: str | None = None
        failure_exc: BaseException | None = None
        extra_cols = dict(extra or {})
        if extra_from_launch is None:
            Progress._validate_attempt_extra(kind, extra_cols)
        elif launch is None:
            raise ValueError("extra_from_launch requires a launch callable")
        # Run pre_start and launch before acquiring reception_lock so standing down or claiming a
        # receiver (which joins reader threads via release_for_claim) cannot deadlock an in-flight
        # _heard callback, and a failed launch never writes an eligible attempt row to SQLite.
        if pre_start is not None:
            pre_start()
        if reason := app.state.progress.quarantined_reason:
            started_at = round(clock(), 3)
            start_error = f"the {label} could not be started: {reason}"
            with app.state.reception_lock:
                _set_attempt_start_error(kind, key, start_error)
            if return_outcome:
                return _AttemptStartOutcome(started_at, start_error, failure_kind="quarantined")
            return started_at, start_error
        if app.state.progress.closed:
            started_at = round(clock(), 3)
            start_error = f"the {label} store is closed"
            with app.state.reception_lock:
                _set_attempt_start_error(kind, key, start_error)
            if return_outcome:
                return _AttemptStartOutcome(started_at, start_error, failure_kind="storage")
            return started_at, start_error

        # Install the owned-run cleanup boundary BEFORE invoking launch so every run acquired
        # during launch registers immediately, and every later failure (hook exception, handle
        # check, derived-column validation, clock exception, INSERT/event/COMMIT error, or any
        # BaseException) unwinds both locks and atomically compare-and-stops only the runs owned
        # by this Start.
        owned_handles: list[OwnedRun] = []
        extra_cleanups: list = []
        if cleanup is not None:
            extra_cleanups.append(cleanup)

        def _register_handle(handle: OwnedRun) -> None:
            if not any(
                existing.run_id is handle.run_id
                or (existing.name == handle.name and existing.run_id == handle.run_id)
                for existing in owned_handles
            ):
                owned_handles.append(handle)

        def _collect_returned(launched) -> None:
            if launched is None:
                return
            if isinstance(launched, OwnedRun):
                _register_handle(launched)
                return
            if (
                isinstance(launched, (list, tuple))
                and all(isinstance(item, OwnedRun) for item in launched)
            ):
                for item in launched:
                    _register_handle(item)
                return
            if hasattr(launched, "headers"):
                receipt = _owned_run_for_response(launched)
                if receipt is not None:
                    _register_handle(receipt)
                return
            if callable(launched):
                extra_cleanups.append(launched)
                return
            raise TypeError(
                f"launch hook returned unsupported handle {type(launched).__name__}; "
                "return an OwnedRun, HTTP response receipt, cleanup callable, or None"
            )

        def _run_owned_cleanup() -> str | None:
            failures: list[str] = []
            for cb in extra_cleanups:
                try:
                    res = cb()
                    if isinstance(res, str) and res.strip():
                        failures.append(res.strip())
                except Exception as exc:  # noqa: BLE001
                    failures.append(str(exc) or exc.__class__.__name__)
            for handle in owned_handles:
                try:
                    err = handle.stop()
                    if isinstance(err, str) and err.strip():
                        failures.append(err.strip())
                except Exception as exc:  # noqa: BLE001
                    failures.append(str(exc) or exc.__class__.__name__)
            return "; ".join(failures) if failures else None

        succeeded = False
        caught_exc: BaseException | None = None
        launch_failed_msg: str | None = None
        started_at = 0.0
        try:
            launched = None
            if launch is not None:
                with owned_run_scope(_register_handle):
                    try:
                        launched = launch()
                    except Exception as exc:  # noqa: BLE001
                        failure_kind = "launch"
                        failure_exc = exc
                        launch_failed_msg = f"the {label} could not be launched: {exc}"
                if launch_failed_msg is None:
                    _collect_returned(launched)
                    if extra_from_launch is not None:
                        derived = extra_from_launch(launched)
                        if not isinstance(derived, dict):
                            raise TypeError(
                                "extra_from_launch must return a dict of attempt columns"
                            )
                        extra_cols = dict(derived)
                        Progress._validate_attempt_extra(kind, extra_cols)

            if launch_failed_msg is not None:
                start_error = launch_failed_msg
                started_at = round(clock(), 3)
                with app.state.reception_lock:
                    _set_attempt_start_error(kind, key, start_error)
            else:
                # Hold reception_lock across reading the clock, staging the attempt, and appending
                # the start event so log order matches what live receptions see, while preserving
                # lock order (reception_lock -> Progress._lock -> events._WRITE_LOCK).
                with app.state.reception_lock:
                    started_at = round(clock(), 3)

                    def _log_start(issued_id: str | None = None) -> None:
                        payload = _start_event_payload(
                            kind,
                            key,
                            started_at,
                            window_s,
                            extra_cols,
                            attempt_id=issued_id,
                            event_fields=event_fields,
                        )
                        log_event(
                            app.state.events_path,
                            kind.start_event,
                            payload,
                            sync=managed,
                        )

                    if kind == CHALLENGE_KIND and "start_challenge" in app.state.progress.__dict__:
                        # Preserve monkeypatch hook used by existing Tier B unit tests.
                        previous = None
                        try:
                            previous = app.state.progress.challenge(key)["attempt"]
                            saved = app.state.progress.start_challenge(key, started_at, window_s)
                        except (OSError, sqlite3.Error) as exc:
                            saved = False
                            failure_kind = "storage"
                            failure_exc = exc
                            start_error = f"the {label} could not be started: {exc}"
                        if saved:
                            try:
                                current = app.state.progress.challenge(key)["attempt"]
                                issued_id = (
                                    (current.get(kind.identity_column) or None)
                                    if (
                                        current is not None
                                        and current != previous
                                        and kind.identity_column is not None
                                    )
                                    else None
                                )
                                _log_start(issued_id)
                            except (OSError, sqlite3.Error) as exc:
                                failure_kind = "storage"
                                failure_exc = exc
                                start_error = f"the {label} start could not be logged: {exc}"
                                try:
                                    app.state.progress.restore_challenge(key, previous)
                                except (OSError, sqlite3.Error):
                                    pass
                            except BaseException:
                                try:
                                    app.state.progress.restore_challenge(key, previous)
                                except (OSError, sqlite3.Error):
                                    pass
                                raise
                        elif start_error is None:
                            failure_kind = "storage"
                            start_error = f"the {label} store is closed"
                    else:
                        try:
                            saved = app.state.progress.stage_attempt(
                                kind,
                                key,
                                started_at,
                                window_s,
                                extra=extra_cols,
                                on_staged=_log_start,
                                expected_prior_id=expected_prior_id,
                            )
                        except AttemptSuperseded as exc:
                            failure_kind = "superseded"
                            failure_exc = exc
                            start_error = str(exc)
                        except RollbackQuarantineError as exc:
                            failure_kind = "quarantined"
                            failure_exc = exc
                            start_error = f"the {label} could not be started: {exc}"
                        except OSError as exc:
                            failure_kind = "storage"
                            failure_exc = exc
                            start_error = f"the {label} start could not be logged: {exc}"
                        except sqlite3.Error as exc:
                            failure_kind = (
                                "quarantined"
                                if app.state.progress.quarantined_reason
                                else "storage"
                            )
                            failure_exc = exc
                            start_error = f"the {label} could not be started: {exc}"
                        else:
                            if not saved:
                                failure_kind = "storage"
                                start_error = f"the {label} store is closed"
                    if failure_kind != "superseded":
                        _set_attempt_start_error(kind, key, start_error)
                    succeeded = start_error is None
        except BaseException as exc:
            caught_exc = exc
        # Both reception_lock and Progress._lock are released before running owned cleanup so
        # stopping a receiver that joins its reader thread cannot deadlock _heard.
        if not succeeded and (extra_cleanups or owned_handles):
            cleanup_err = _run_owned_cleanup()
            if caught_exc is not None:
                if cleanup_err:
                    if isinstance(caught_exc, Exception):
                        if caught_exc.args and isinstance(caught_exc.args[0], str):
                            caught_exc.args = (
                                f"{caught_exc.args[0]}; {cleanup_err}",
                                *caught_exc.args[1:],
                            )
                        else:
                            caught_exc.args = (*caught_exc.args, cleanup_err)
                        if hasattr(caught_exc, "add_note"):
                            caught_exc.add_note(cleanup_err)
                    else:
                        logging.getLogger(__name__).error(
                            "Owned-run cleanup failed while unwinding %s during %s start: %s",
                            type(caught_exc).__name__,
                            label,
                            cleanup_err,
                        )
            elif cleanup_err:
                start_error = f"{start_error}; {cleanup_err}"
                if failure_kind != "superseded":
                    with app.state.reception_lock:
                        _set_attempt_start_error(kind, key, start_error)
        if caught_exc is not None:
            with app.state.reception_lock:
                _set_attempt_start_error(
                    kind, key, f"the {label} start failed: {caught_exc}",
                )
            raise caught_exc
        if return_outcome:
            return _AttemptStartOutcome(
                started_at,
                start_error,
                failure_kind=failure_kind,
                failure_exc=failure_exc,
            )
        return started_at, start_error

    def _record_attempt_pass(
        kind: AttemptKind,
        key,
        started_at: float,
        slot,
        pass_row: dict,
        *,
        attempt_id: str | None = None,
        event_fields: dict | None = None,
        tries_from_attempt: bool = False,
    ):
        if kind.credit != "replay_answer":
            raise ValueError(
                f"_record_attempt_pass only accepts replay_answer kinds, got {kind.credit!r}"
            )
        label = kind.display_label
        with app.state.reception_lock:
            try:
                if tries_from_attempt:
                    inserted, recorded_tries = app.state.progress.record_attempt_pass(
                        kind,
                        key,
                        started_at,
                        slot,
                        pass_row,
                        attempt_id=attempt_id,
                        tries_from_attempt=True,
                    )
                else:
                    inserted = app.state.progress.record_attempt_pass(
                        kind, key, started_at, slot, pass_row, attempt_id=attempt_id,
                    )
                    recorded_tries = None
            except (OSError, sqlite3.Error) as exc:
                err = f"a {label} pass could not be saved: {exc}"
                _set_attempt_error(kind, err)
                return (False, None, err) if tries_from_attempt else (False, err)
            _set_attempt_error(kind, None)
            if not inserted:
                return (False, None, None) if tries_from_attempt else (False, None)
            event_row = (
                {**pass_row, "tries": recorded_tries}
                if tries_from_attempt
                else pass_row
            )
            payload = _pass_event_payload(
                kind,
                key,
                started_at,
                slot,
                event_row,
                attempt_id=attempt_id,
                event_fields=event_fields,
            )
            try:
                log_event(app.state.events_path, kind.pass_event, payload, sync=managed)
            except OSError as exc:
                err = f"a {label} pass could not be logged: {exc}"
                _set_attempt_error(kind, err)
                return (True, recorded_tries, err) if tries_from_attempt else (True, err)
            return (True, recorded_tries, None) if tries_from_attempt else (True, None)

    def _parse_run_token(token) -> tuple[str, int] | None:
        if not isinstance(token, str) or ":" not in token:
            return None
        boot, sep, order_text = token.rpartition(":")
        if not boot or not sep or not order_text.isdecimal():
            return None
        return boot, int(order_text)

    def _lora_send_pending(lora_listener) -> bool:
        if hasattr(lora_listener, "has_pending_send"):
            return bool(lora_listener.has_pending_send())
        if getattr(lora_listener, "running", False) and hasattr(lora_listener, "send_state"):
            return any(
                row.get("status") == "handed"
                for row in lora_listener.send_state().get("sends", ())
            )
        return False

    def _stand_down_for_solo() -> int:
        """Stop every running SDR consumer via _claim_sdr, stop LoRa, and mint attempt order.

        Runs outside reception_lock so joining a receiver's reader thread cannot deadlock an
        in-flight reception callback, and assigns the attempt's order via leaf order_lock.
        Refuses with SoloSendBusyError before any stand-down while a LoRa send is pending.
        """
        lora_listener = app.state.lora
        if _lora_send_pending(lora_listener):
            raise SoloSendBusyError("a LoRa send is in progress, try again in a moment")
        _claim_sdr("solo", start=None, reclaim=False)
        if lora_listener.running:
            try:
                if hasattr(lora_listener, "stop_if_idle"):
                    if not lora_listener.stop_if_idle():
                        raise SoloSendBusyError(
                            "a LoRa send is in progress, try again in a moment"
                        )
                else:
                    lora_listener.stop()
            except LoRaUnavailable as exc:
                raise SoloStandDownError(str(exc)) from exc
        return _next_order()

    def _solo_qualifies(attempt: dict, stamp: dict) -> int | None:
        solo = _audited_solo_by_id(attempt["solo_id"])
        if solo is None:
            return None
        slot = solo_qualifies_slot(solo, attempt, stamp)
        if slot is None:
            return None
        # Match the exact receiver run that heard this reception (never the instrument's latest
        # order). Both attempt_order and run_id are immutable values assigned at admission, so
        # no lock is acquired here. Fail closed whenever either side lacks a valid run identity.
        attempt_boot = attempt.get("boot_id") or ""
        attempt_order = int(attempt.get("attempt_order") or 0)
        if not attempt_boot or attempt_order <= 0:
            return None
        prov = stamp.get("provenance") or {}
        parsed = _parse_run_token(prov.get("run_id"))
        if parsed is None:
            return None
        rx_boot, rx_order = parsed
        # A reception token from a different boot qualifies because each console lifespan mints a
        # fresh boot_id and starts fresh receivers after restart (and on backfill _backfill_stamps
        # enforces log_pos > start_pos so earlier-boot receptions before solo_start cannot match).
        if rx_boot == attempt_boot and not (rx_order > attempt_order):
            return None
        return slot

    def _solo_backfill_gate(
        attempt: dict,
        stamp: dict,
        events_list: list[dict],
        start_pos: dict,
    ) -> bool:
        # Fail closed unless both the attempt and the reception carry exact run identities;
        # _solo_qualifies already verified same-boot order and _backfill_stamps verified
        # log_pos > start_pos by attempt_id.
        if not (attempt.get("boot_id") or "") or int(attempt.get("attempt_order") or 0) <= 0:
            return False
        prov = stamp.get("provenance") or {}
        return _parse_run_token(prov.get("run_id")) is not None

    def _solo_payload(solo) -> dict:
        read_error = None
        saved = None
        passed_before_ts = None
        if (reason := app.state.progress.quarantined_reason) is not None:
            read_error = f"the solo state could not be read: {reason}"
        elif app.state.progress.closed:
            read_error = "the solo state could not be read: progress store is closed"
        else:
            try:
                saved = app.state.progress.attempt(SOLO_KIND, solo.id)
                passed_before_ts = app.state.progress.latest_solo_complete_pass_ts(
                    solo.id, len(solo.legs)
                )
            except (OSError, sqlite3.Error) as exc:
                saved = None
                passed_before_ts = None
                read_error = f"the solo state could not be read: {exc}"
        error = (
            read_error
            or app.state.attempt_start_errors.get((SOLO_KIND.kind, solo.id))
            or app.state.attempt_errors.get(SOLO_KIND.kind)
        )
        if saved is None:
            return {
                "id": solo.id,
                "unit_id": solo.unit_id,
                "title": solo.title,
                "window_s": solo.window_s,
                "state": "unreadable",
                "attempt_id": None,
                "started_at": None,
                "remaining_s": 0,
                "reason": "store_unreadable",
                "error": error,
                "notice": None,
                "passed_before_date": None,
                "legs": [
                    {
                        "slot": leg.slot,
                        "band_label": leg.band_label,
                        "clue": leg.clue,
                        "hardware_note": leg.hardware_note,
                        "passed": False,
                    }
                    for leg in solo.legs
                ],
            }
        now = round(clock(), 3)
        payload = format_solo_payload(
            solo,
            saved["attempt"],
            saved.get("attempt_passes", []),
            passed_before_ts,
            now,
            error=error,
        )
        needs_rtl = any(leg.instrument != "lora" for leg in solo.legs)
        payload["notice"] = (
            _NO_RTL_HUNT_NOTICE
            if payload["state"] == "active" and needs_rtl and _radio_absent()
            else None
        )
        return payload

    _register_attempt_kind(CHALLENGE_KIND, qualifies=_challenge_qualifies)
    _register_attempt_kind(
        SOLO_KIND,
        qualifies=_solo_qualifies,
        backfill_gate=_solo_backfill_gate,
    )
    app.state.register_attempt_kind = _register_attempt_kind
    app.state.start_attempt = _start_attempt
    app.state.record_attempt_pass = _record_attempt_pass

    def _challenge_payload(unit_id: int) -> dict:
        ch = challenge_for(unit_id)
        if ch is None or get_unit(unit_id) is None:
            raise HTTPException(status_code=404, detail=f"unit {unit_id} has no live find")
        allowed = [
            {"key": key, "label": rack_label(key),
             "href": f"/operate/{key}?back=/unit/{unit_id}/challenge"}
            for key in ch.allowed
        ]
        read_error = None
        saved = None
        if (reason := app.state.progress.quarantined_reason) is not None:
            read_error = f"the live find state could not be read: {reason}"
        elif app.state.progress.closed:
            read_error = "the live find state could not be read: progress store is closed"
        else:
            try:
                saved = app.state.progress.challenge(unit_id)
            except (OSError, sqlite3.Error, ValueError) as exc:
                read_error = f"the live find state could not be read: {exc}"
        if saved is None:
            history = app.state.progress.challenge_history(unit_id)
            return {
                "unit_id": unit_id,
                "state": "unreadable",
                "prompt": ch.prompt,
                "allowed": allowed,
                "window_s": ch.window_s,
                "started_at": None,
                "remaining_s": 0,
                "reason": "store_unreadable",
                "latest_pass": format_pass_summary(history["latest_pass"]) if history else None,
                "passes": history["passes"] if history else None,
                "error": (
                    read_error
                    or app.state.challenge_start_errors.get(unit_id)
                    or app.state.challenge_error
                ),
                "notice": None,
            }
        now = round(clock(), 3)
        st = challenge_status(
            ch, saved["attempt"], saved["latest_pass"], now,
            attempt_pass=saved["attempt_pass"],
        )
        shown_pass = (
            saved["attempt_pass"]
            if st["state"] == "passed" and saved["attempt_pass"] is not None
            else saved["latest_pass"]
        )
        needs_rtl = any(key != "lora" for key in ch.allowed)
        return {
            "unit_id": unit_id,
            "state": st["state"],
            "prompt": ch.prompt,
            "allowed": allowed,
            "window_s": st["window_s"],
            "started_at": st["started_at"],
            "remaining_s": st["remaining_s"],
            "reason": st["reason"],
            "latest_pass": format_pass_summary(shown_pass),
            "passes": saved["passes"],
            "error": (
                read_error
                or app.state.challenge_start_errors.get(unit_id)
                or app.state.challenge_error
            ),
            "notice": (
                _NO_RTL_HUNT_NOTICE
                if st["state"] == "active" and needs_rtl and _radio_absent()
                else None
            ),
        }

    def _backfill_stamps(progress, window, appended=()):
        # In append order, including rotations. Remembering each credited event tolerates a
        # clock reset. Compact the watermark when the log rolls without removing earned badges.
        live_entries = [
            entry for entry in app.state.attempt_registry.values()
            if entry.kind.credit == "live_reception" and entry.qualifies is not None
        ]
        start_events: dict[str, list[AttemptKind]] = {}
        for entry in live_entries:
            start_events.setdefault(entry.kind.start_event, []).append(entry.kind)
        events_list = read_events(app.state.events_path)
        start_pos: dict[tuple[str, int | str, float | str], int] = {}
        legacy: Counter[str] = Counter()
        stamps_list = []
        live_stamps = []
        for idx, event in enumerate(events_list):
            if isinstance(event, dict):
                ev_kind = event.get("kind")
                if isinstance(ev_kind, str) and ev_kind in start_events:
                    pl = event.get("payload")
                    if isinstance(pl, dict) and type(pl.get("started_at")) in (int, float):
                        for kind in start_events[ev_kind]:
                            key_val = pl.get(kind.payload_key)
                            if type(key_val) is not kind.key_type:
                                continue
                            ev_id = pl.get(kind.identity_column) if kind.identity_column else None
                            if isinstance(ev_id, str) and ev_id:
                                start_pos[(kind.kind, key_val, ev_id)] = idx
                            elif kind.identity_column is None or kind == CHALLENGE_KIND:
                                # Starts issued before live-find identities used the clock anchor.
                                start_pos[(kind.kind, key_val, pl["started_at"])] = idx
            if (stamp := mint(event)) is None:
                continue
            if "event_id" not in event:
                digest = stamp["digest"]
                legacy[digest] += 1
                if legacy[digest] > 1:
                    # Occurrence belongs in the watermark only; the evidence hash stays canonical.
                    stamp["watermark"] = f"{digest}{legacy[digest]:016x}"
            stamps_list.append(stamp)
            live_stamps.append(
                {**stamp, "event_id": event.get("event_id"), "_log_pos": idx}
            )
        tail_pos = len(events_list)
        for s in appended:
            stamps_list.append(s)
            live_stamps.append({**s, "_log_pos": tail_pos})

        for entry in live_entries:
            kind = entry.kind
            qualifies = entry.qualifies
            extra_gate = entry.backfill_gate

            def _make_backfill_qualifies(k=kind, q=qualifies, gate=extra_gate):
                reject = None if k.slot_column is not None else False

                def _backfill_qualifies(attempt: dict, stamp: dict):
                    match = q(attempt, stamp)
                    if k.slot_column is not None:
                        if match is None or match is False:
                            return None
                    elif not match:
                        return False
                    # Only receptions logged after the attempt's own start line can satisfy it
                    # during backfill, so a backward clock step cannot credit a pre-Start
                    # reception. If the start line has rotated out of the retained log, every
                    # retained event arrived after it and stays eligible.
                    identity = attempt[k.identity_column] if k.identity_column else None
                    if k.identity_column is None or (k == CHALLENGE_KIND and identity == ""):
                        identity = attempt["started_at"]
                    pos_key = (k.kind, attempt[k.key_column], identity)
                    pos = start_pos.get(pos_key)
                    log_pos = stamp.get("_log_pos")
                    if pos is not None and log_pos is not None and not (log_pos > pos):
                        return reject
                    if gate is not None and not gate(attempt, stamp, events_list, start_pos):
                        return reject
                    return match

                return _backfill_qualifies

            _credit_attempts(kind, progress, live_stamps, qualifies_fn=_make_backfill_qualifies())
        # A different log writer may already have rotated out the event this hook just appended.
        # When it is still in the snapshot its event ID makes the second credit a no-op.
        if progress.record_stamps(stamps_list, backfill=True):
            app.state.stamp_window = window
            app.state.stamp_error = None

    def _radio(inst, receiver) -> dict:
        """The radio a reception came in on: an RTL-SDR's serial and index, or the other radio."""
        if inst.radio == "rtl-sdr":
            index = getattr(receiver, "device", None)
            serial = os.environ.get(RTLSDR_SERIAL_ENV) or next(
                (d.serial for d in radio_census if d.index == index), None)
            return {"kind": "rtl-sdr", "serial": serial or None, "index": index}
        if inst.radio == "lora":
            return {"kind": "meshtasticd", "host": f"{getattr(receiver, 'hostname', None)}:"
                                                   f"{getattr(receiver, 'port', None)}"}
        if inst.radio == "wlan1":
            return {"kind": "wifi", "interface": getattr(receiver, "interface", None)}
        return {"kind": "orbic", "host": f"{getattr(receiver, 'host', None)}:"
                                         f"{getattr(receiver, 'port', None)}"}

    def _heard(inst, receiver):
        """The on_reception hook for one receiver: log each live reception with its provenance.

        Called from the receiver's reader thread. It never raises: a reception that cannot be
        written is reported through /api/receptions rather than ending the live decode.
        """
        progress = app.state.progress
        sink = app.state.reception_sink

        def hook(item: dict, *, command: str | None = None, freq_hz=None,
                 radio: dict | None = None) -> None:
            freq = freq_hz if freq_hz is not None else getattr(receiver, "freq_hz", None)
            if freq is None and inst.fixed_hz:
                freq = inst.fixed_hz[0] if len(inst.fixed_hz) == 1 else list(inst.fixed_hz)
            if command is None:
                live_command = getattr(receiver, "live_command", None)
                command = live_command() if live_command else None
            is_bound, active_run = bound_receiver_run()
            if not is_bound and not isinstance(receiver, (SupervisedReceiver, LoRaListener)):
                active_run = getattr(receiver, "_run", None)
            run_token = getattr(active_run, "token", None)
            record = reception_record(
                inst, item, freq_hz=freq,
                command=command,
                # A receiver that names its own tool (the Flock detector's source) is logged
                # under it, so the record names the tool that ran its command.
                tool=getattr(receiver, "tool", None),
                # No tool is ever handed a ppm correction, so every reception is uncorrected;
                # the last measurement this run rides along for whoever reads the record.
                ppm={"correction": "raw", "measured_ppm": app.state.last_ppm},
                radio=radio if radio is not None else _radio(inst, receiver))
            if isinstance(run_token, str) and run_token:
                record["run_id"] = run_token
            # Keep the log order through badge credit. The lock order is reception_lock
            # before Progress's lock. Progress.close() only needs the latter.
            with app.state.reception_lock:
                if app.state.progress is not progress or not sink.allows_log():
                    return
                try:
                    event = log_event(app.state.events_path, "reception", record,
                                      event_id=uuid4().hex, sync=managed)
                except OSError as exc:
                    app.state.reception_error = f"a reception could not be logged: {exc}"
                    return
                app.state.reception_error = None
                if app.state.receptions is not None:
                    app.state.receptions.append(without_page_words(event))
                stamp = mint(event)
                if stamp is not None:
                    _credit_live_attempts(
                        progress, ({**stamp, "event_id": event.get("event_id")},)
                    )
                if monotonic() < app.state.stamp_retry_at:
                    # The log retains this reception for the next recovery pass in append order.
                    return
                if stamp is None:
                    return
                try:
                    window = _stamp_window()
                    if window != app.state.stamp_window or app.state.stamp_error is not None:
                        # Recover an earlier logged reception before giving a later one credit.
                        _backfill_stamps(progress, window, (stamp,))
                    else:
                        progress.record_stamps((stamp,))
                except (OSError, sqlite3.Error) as exc:
                    _stamp_failed(exc)

        return hook

    def _recent_receptions() -> list:
        """The newest receptions, oldest first, read in from the log the first time asked.

        The log can hold a pager reception with the page's text and the line built from it.
        On readback, without_page_words withholds the item's text and replaces the stored summary
        with a line built from the framing for the response and the rack's LOG. Other item fields
        and receptions from other instruments pass through as stored, and the file is left alone.
        """
        with app.state.reception_lock:
            if app.state.receptions is None:
                logged = (without_page_words(e) for e in read_events(app.state.events_path)
                          if e.get("kind") == "reception")
                app.state.receptions = deque(logged, maxlen=RECEPTION_MEMORY)
            return list(app.state.receptions)

    @app.get("/api/receptions")
    def receptions(instrument: str | None = None, limit: int = 20):
        """The receptions logged with provenance, newest first, optionally for one instrument."""
        rows = [event for event in reversed(_recent_receptions())
                if instrument is None or event["payload"].get("instrument") == instrument]
        return {"receptions": rows[:max(limit, 0)],
                "error": app.state.reception_error or app.state.stamp_error}

    def _stamp_catalog():
        error = app.state.stamp_error
        try:
            earned = {stamp["instrument"]: stamp for stamp in app.state.progress.stamps()}
            replayed = app.state.progress.replays_seen()
        except (OSError, sqlite3.Error) as exc:
            return [], error or f"the logbook could not be read: {exc}"
        empty = {"first_ts": None, "count": 0, "provenance": None, "digest": None}
        rows = [{"instrument": inst.key, "label": inst.label, **earned.get(inst.key, empty),
                 "replayed": replayed.get(inst.key)}
                for inst in INSTRUMENTS if inst.key in STAMP_INSTRUMENTS]
        return rows, error

    @app.get("/api/stamps")
    def stamps():
        """List the reception badges and the provenance of each first reception."""
        rows, error = _stamp_catalog()
        return {"stamps": rows, "error": error}

    @app.get("/logbook", response_class=HTMLResponse)
    def logbook(request: Request):
        """Show what the learner has heard and how each first reception was recorded."""
        rows, error = _stamp_catalog()
        for row in rows:
            if row["count"]:
                row["first_heard"] = datetime.fromtimestamp(row["first_ts"], tz=timezone.utc)
            if row["replayed"]:
                row["first_seen"] = datetime.fromtimestamp(row["replayed"]["first_ts"],
                                                           tz=timezone.utc)
        bench_passes = []
        if not app.state.progress.quarantined_reason and not app.state.progress.closed:
            for bench in BENCH_CATALOG:
                try:
                    saved_bench = app.state.progress.attempt(BENCH_KIND, bench.unit_id)
                except (OSError, sqlite3.Error):
                    continue
                latest = saved_bench.get("latest_pass")
                if latest and saved_bench.get("passes", 0) > 0:
                    bench_passes.append({
                        "unit_id": bench.unit_id,
                        "recording": latest["recording"],
                        "tries": latest["tries"],
                        "passes": saved_bench["passes"],
                        "latest_heard": datetime.fromtimestamp(
                            latest["passed_at"], tz=timezone.utc
                        ),
                    })
        return templates.TemplateResponse(
            request=request, name="logbook.html",
            context={"title": "Logbook", "back_href": "/operate", "back_label": "Rack",
                     "stamps": rows, "stamp_error": error, "bench_passes": bench_passes},
        )

    def _read_field_sources():
        """Read events and earned stamps for /field and field-command lessons without mutations."""
        error = app.state.stamp_error
        try:
            events = read_events(app.state.events_path)
        except OSError as exc:
            events = []
            error = error or f"the event log could not be read: {exc}"
        try:
            earned = app.state.progress.stamps()
        except (OSError, sqlite3.Error) as exc:
            earned = []
            error = error or f"the logbook could not be read: {exc}"
        return events, earned, error

    @app.get("/field", response_class=HTMLResponse)
    def field_card(request: Request):
        """Show each rack instrument's real tool and the exact command the console ran.

        Strictly read-only: starts nothing, claims nothing, logs nothing, never calls .command(),
        and leaves the rack's remembered instrument untouched.
        """
        events, earned, error = _read_field_sources()
        rows = build_field_rows(app.state, events, earned)
        return templates.TemplateResponse(
            request=request, name="field.html",
            context={"title": "Field card", "back_href": "/operate", "back_label": "Rack",
                     "rows": rows, "field_error": error},
        )

    def _bench_recording_state(bench, attempt: dict | None):
        """Metadata-only clip availability and pair-identity staleness check (zero IQ hashing)."""
        try:
            recording = load_recording(recordings_dir, bench.recording)
        except (RecordingNotFound, RecordingRefused):
            return None, False, attempt is not None
        if recording.instrument != bench.instrument:
            return None, False, attempt is not None
        pair_id = canonical_pair_identity(recording.pair_identity)
        clip_stale = attempt is not None and attempt.get("recording_identity") != pair_id
        return recording, True, clip_stale

    _BENCH_MSG_UNREADABLE = "The progress store is unreadable."
    _BENCH_MSG_REPLAY_DOWN = "Replay is unavailable."
    _BENCH_MSG_CLIP_MISSING = "The bench recording is missing."
    _BENCH_MSG_CLIP_INVALID = "The bench recording could not be verified."
    _BENCH_MSG_CLIP_MISMATCH = "The bench recording does not match this unit."
    _BENCH_MSG_CLIP_CHANGED = "The bench recording changed on disk. Run the clip again."
    _BENCH_MSG_BUSY = "Another replay is already running. Try again in a moment."
    _BENCH_MSG_REPLAY_UNAVAIL = "The bench replay is unavailable right now."
    _BENCH_MSG_START_FAILED = "The bench replay could not start."
    _BENCH_MSG_STORE_START_FAILED = "The bench challenge could not be started."
    _BENCH_MSG_SUPERSEDED = "Another bench run started first. Try again."
    _BENCH_MSG_REPLAY_ERROR = "The bench replay stopped with an error."
    _BENCH_MSG_BAD_ANSWER = "Choose one of the listed answers."
    _BENCH_MSG_REPLACED = "This bench run was replaced. Run the clip again."
    _BENCH_MSG_ALREADY_PASSED = "This bench run already passed."
    _BENCH_MSG_NO_DECODE = "Wait for the matching sensor row to decode first."
    _BENCH_MSG_ANSWER_SAVE_FAILED = "The bench answer could not be saved."
    _BENCH_MSG_ANSWER_CONFLICT = "This bench run already passed or was replaced."
    _BENCH_MSG_LOG_WARNING = "Practice saved, but the event log could not be written."

    def _bench_mark_key(body: dict) -> str:
        if body["state"] == "unreadable":
            return "unreadable"
        if body["passed_ever"] or body["practice_badge"] == "PRACTICE" or body["state"] == "passed":
            return "passed"
        if not body["clip_available"]:
            return "no_clip"
        if body["state"] == "replaying":
            return "replaying"
        return "idle"

    def _bench_payload_dict(
        bench,
        *,
        state_override: str | None = None,
        error: str | None = None,
        save_warning: str | None = None,
        evidence_override: str | None = None,
        saved: dict | None = None,
        snap: dict | None = None,
        clip_info: tuple | None = None,
        fetch_snap: bool = True,
    ) -> dict:
        """Build the strict 18-key Tier A bench payload with fixed learner-safe messages."""
        store_unreadable = state_override == "unreadable"
        if saved is None and not store_unreadable:
            if app.state.progress.quarantined_reason is not None or app.state.progress.closed:
                store_unreadable = True
                error = error or _BENCH_MSG_UNREADABLE
            else:
                try:
                    saved = app.state.progress.attempt(BENCH_KIND, bench.unit_id)
                except (OSError, sqlite3.Error):
                    store_unreadable = True
                    error = error or _BENCH_MSG_UNREADABLE

        attempt = saved["attempt"] if saved is not None else None
        attempt_passed = bool(saved and saved["attempt_passes"])
        pass_count = int(saved["passes"]) if saved is not None else 0
        passed_ever = pass_count > 0
        shown_pass = (
            saved["attempt_pass"]
            if saved is not None and attempt_passed and saved["attempt_pass"] is not None
            else (saved["latest_pass"] if saved is not None else None)
        )
        latest_pass = format_bench_pass_summary(shown_pass)

        if clip_info is None:
            _, clip_available, clip_stale = _bench_recording_state(bench, attempt)
        else:
            _, clip_available, clip_stale = clip_info

        if fetch_snap and snap is None and not store_unreadable and app.state.replay is not None:
            snap = app.state.replay.snapshot(consume_error=False, include_run_id=True)

        owned_snap = (
            attempt is not None
            and not clip_stale
            and snap is not None
            and snap.get("run_id") == attempt["replay_run_id"]
            and snap.get("recording") == attempt["recording"]
            and snap.get("digest") == attempt["digest"]
        )
        decodes = list(snap["decodes"]) if owned_snap else []
        can_answer = (
            not store_unreadable
            and attempt is not None
            and not clip_stale
            and not attempt_passed
            and owned_snap
            and any(has_bench_display_value(bench, row) for row in decodes)
        )

        if store_unreadable:
            state = "unreadable"
        elif state_override is not None:
            state = state_override
        elif attempt_passed:
            state = "passed"
        elif owned_snap:
            snap_state = snap.get("state")
            state = (
                snap_state
                if snap_state in ("idle", "replaying", "finished", "stopped", "error")
                else "error"
            )
            if state == "error" and error is None:
                error = _BENCH_MSG_REPLAY_ERROR
        else:
            state = "idle"

        if evidence_override is not None:
            evidence = evidence_override
        elif state == "unreadable":
            evidence = _BENCH_MSG_UNREADABLE
        elif error:
            evidence = str(error)
        elif not clip_available:
            evidence = _BENCH_MSG_CLIP_MISSING
        elif clip_stale:
            evidence = _BENCH_MSG_CLIP_CHANGED
        elif state == "passed" and latest_pass:
            tries_n = latest_pass["tries"]
            word = "try" if tries_n == 1 else "tries"
            ts_str = datetime.fromtimestamp(
                latest_pass["passed_at"], tz=timezone.utc
            ).strftime("%Y-%m-%d %H:%M:%S UTC")
            evidence = f"Practice passed in {tries_n} {word} · {ts_str}"
        else:
            evidence = ""

        attempt_view = (
            {
                "attempt_id": attempt["attempt_id"],
                "run_id": attempt["replay_run_id"],
                "started_at": attempt["started_at"],
                "window_s": attempt["window_s"],
                "tries": attempt["tries"],
                "passed": attempt_passed,
            }
            if attempt is not None
            else None
        )
        return {
            "unit_id": bench.unit_id,
            "mode": "bench",
            "state": state,
            "prompt": bench.prompt,
            "display_field": bench.display_field,
            "choices": [{"id": c.id, "label": c.label} for c in bench.choices],
            "clip_available": clip_available,
            "clip_stale": clip_stale,
            "can_answer": can_answer,
            "attempt": attempt_view,
            "decodes": decodes,
            "passed_ever": passed_ever,
            "pass_count": pass_count,
            "latest_pass": latest_pass,
            "practice_badge": "PRACTICE" if (passed_ever or attempt_passed) else None,
            "evidence": evidence,
            "error": str(error) if error is not None else None,
            "save_warning": str(save_warning) if save_warning is not None else None,
        }

    def _bench_view_payload(bench, *, include_snap: bool = True) -> tuple[dict, str]:
        """Strictly read-only bench state for HTML templates (/unit/4 tile and /unit/4/bench)."""
        body = _bench_payload_dict(bench, fetch_snap=include_snap)
        return body, _bench_mark_key(body)

    def _bench_response(
        bench,
        *,
        status_code: int = 200,
        state_override: str | None = None,
        error: str | None = None,
        save_warning: str | None = None,
        evidence_override: str | None = None,
        saved: dict | None = None,
        snap: dict | None = None,
        clip_info: tuple | None = None,
    ) -> JSONResponse:
        """Build every Tier A bench JSON reply through one strict allowlisted projection."""
        body = _bench_payload_dict(
            bench,
            state_override=state_override,
            error=error,
            save_warning=save_warning,
            evidence_override=evidence_override,
            saved=saved,
            snap=snap,
            clip_info=clip_info,
        )
        return JSONResponse(status_code=status_code, content=body)

    def _require_bench_unit(unit_id: int):
        bench = bench_for(unit_id)
        if bench is None or get_unit(unit_id) is None:
            raise HTTPException(
                status_code=404, detail=f"No bench challenge for unit {unit_id}",
            )
        return bench

    @app.get("/api/challenges/{unit_id}/bench")
    def bench_get(unit_id: int):
        """Strictly read-only state for one unit's Tier A bench challenge."""
        bench = _require_bench_unit(unit_id)
        if app.state.progress.quarantined_reason is not None or app.state.progress.closed:
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        if app.state.replay is None:
            return _bench_response(
                bench, status_code=503, state_override="error",
                error=_BENCH_MSG_REPLAY_DOWN,
            )
        try:
            saved = app.state.progress.attempt(BENCH_KIND, unit_id)
        except (OSError, sqlite3.Error):
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        clip_info = _bench_recording_state(bench, saved["attempt"])
        snap = app.state.replay.snapshot(consume_error=False, include_run_id=True)
        return _bench_response(
            bench, status_code=200, saved=saved, snap=snap, clip_info=clip_info,
        )

    @app.post("/api/challenges/{unit_id}/bench/start")
    def bench_start(unit_id: int):
        """Start or restart one unit's Tier A bench challenge (Phase A1 -> A2 -> B)."""
        bench = _require_bench_unit(unit_id)
        if app.state.progress.quarantined_reason is not None or app.state.progress.closed:
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        if app.state.replay is None:
            return _bench_response(
                bench, status_code=503, state_override="error",
                error=_BENCH_MSG_REPLAY_DOWN,
            )
        try:
            saved_prior = app.state.progress.attempt(BENCH_KIND, unit_id)
        except (OSError, sqlite3.Error):
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        prior = saved_prior["attempt"]
        expected_prior_id = prior["attempt_id"] if prior is not None else None
        prior_run_id = prior["replay_run_id"] if prior is not None else None

        # Phase A1: non-mutating clip + replay preflight before any stand-down or stop.
        try:
            recording = load_recording(recordings_dir, bench.recording)
        except RecordingNotFound:
            return _bench_response(
                bench, status_code=409, saved=saved_prior, error=_BENCH_MSG_CLIP_MISSING,
            )
        except RecordingRefused:
            return _bench_response(
                bench, status_code=409, saved=saved_prior, error=_BENCH_MSG_CLIP_INVALID,
            )
        if recording.instrument != bench.instrument:
            return _bench_response(
                bench, status_code=409, saved=saved_prior, error=_BENCH_MSG_CLIP_MISMATCH,
            )
        try:
            app.state.replay.preflight_replay(recording, allow_run_id=prior_run_id)
        except RecordingRefused:
            return _bench_response(
                bench, status_code=409, saved=saved_prior, error=_BENCH_MSG_CLIP_INVALID,
            )
        except ReplayBusy:
            return _bench_response(
                bench, status_code=409, saved=saved_prior, error=_BENCH_MSG_BUSY,
            )
        except ReplayUnavailable:
            return _bench_response(
                bench, status_code=503, saved=saved_prior, error=_BENCH_MSG_REPLAY_UNAVAIL,
            )

        if prior_run_id:
            # Let the current claim finish before stopping the prior replay. A later claim
            # may still win the radio before start_replay takes its reservation.
            deadline = time.monotonic() + CLAIM_QUEUE_WAIT_S
            try:
                app.state.radio_arbiter.wait_available(ReplayUnavailable, deadline)
            except ReplayUnavailable:
                return _bench_response(
                    bench, status_code=409, saved=saved_prior, error=_BENCH_MSG_REPLAY_UNAVAIL,
                )

        # Phase A2 + Phase B: exact-run Restart teardown, shared launch, and guarded persistence.
        def _launch_bench() -> OwnedRun:
            if prior_run_id:
                stop_err = app.state.replay.stop_run_id(prior_run_id)
                if stop_err:
                    raise ReplayUnavailable(stop_err)
            return start_replay(app.state, recording)

        def _bench_extra(handle) -> dict:
            if not isinstance(handle, OwnedRun) or not isinstance(handle.result, LaunchedReplay):
                raise RuntimeError("bench launch did not return a LaunchedReplay handle")
            launched = handle.result
            return {
                "replay_run_id": launched.run_id,
                "recording": launched.recording,
                "digest": launched.digest,
                "recording_identity": launched.recording_identity,
                "tries": 0,
            }

        outcome = _start_attempt(
            BENCH_KIND,
            unit_id,
            bench.window_s,
            launch=_launch_bench,
            extra_from_launch=_bench_extra,
            expected_prior_id=expected_prior_id,
            return_outcome=True,
        )
        if outcome.failure_kind is None:
            return _bench_response(bench, status_code=200)
        if outcome.failure_kind == "superseded":
            return _bench_response(bench, status_code=409, error=_BENCH_MSG_SUPERSEDED)
        if outcome.failure_kind == "quarantined":
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        if outcome.failure_kind == "launch":
            if isinstance(outcome.failure_exc, RecordingRefused):
                return _bench_response(bench, status_code=409, error=_BENCH_MSG_CLIP_CHANGED)
            if isinstance(outcome.failure_exc, ReplayBusy):
                return _bench_response(bench, status_code=409, error=_BENCH_MSG_BUSY)
            return _bench_response(bench, status_code=503, error=_BENCH_MSG_START_FAILED)
        return _bench_response(bench, status_code=503, error=_BENCH_MSG_STORE_START_FAILED)

    @app.post("/api/challenges/{unit_id}/bench/answer")
    def bench_answer(unit_id: int, payload: object = Body(default=None)):
        """Score one bench answer against the owned replay run and record PRACTICE on pass."""
        bench = _require_bench_unit(unit_id)
        if app.state.progress.quarantined_reason is not None or app.state.progress.closed:
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        if app.state.replay is None:
            return _bench_response(
                bench, status_code=503, state_override="error",
                error=_BENCH_MSG_REPLAY_DOWN,
            )
        if not isinstance(payload, dict):
            return _bench_response(
                bench, status_code=400, error=_BENCH_MSG_BAD_ANSWER,
            )
        choice_id = payload.get("choice")
        attempt_id = payload.get("attempt_id")
        run_id = payload.get("run_id")
        started_at = payload.get("started_at")
        started_at_val: float | None = None
        if type(started_at) in (int, float):
            try:
                candidate = float(started_at)
            except OverflowError:
                candidate = None
            if candidate is not None and math.isfinite(candidate):
                started_at_val = candidate
        valid_choices = {c.id: c for c in bench.choices}
        if (
            not isinstance(choice_id, str)
            or choice_id not in valid_choices
            or not isinstance(attempt_id, str)
            or not attempt_id.strip()
            or not isinstance(run_id, str)
            or not run_id.strip()
            or started_at_val is None
        ):
            return _bench_response(
                bench, status_code=400, error=_BENCH_MSG_BAD_ANSWER,
            )
        try:
            saved = app.state.progress.attempt(BENCH_KIND, unit_id)
        except (OSError, sqlite3.Error):
            return _bench_response(
                bench, status_code=503, state_override="unreadable",
                error=_BENCH_MSG_UNREADABLE,
            )
        attempt = saved["attempt"]
        if (
            attempt is None
            or attempt["attempt_id"] != attempt_id
            or attempt["replay_run_id"] != run_id
            or float(attempt["started_at"]) != started_at_val
        ):
            return _bench_response(
                bench, status_code=409, saved=saved, error=_BENCH_MSG_REPLACED,
            )
        if saved["attempt_passes"]:
            return _bench_response(
                bench, status_code=409, saved=saved, error=_BENCH_MSG_ALREADY_PASSED,
            )
        clip_info = _bench_recording_state(bench, attempt)
        _, clip_available, clip_stale = clip_info
        if not clip_available or clip_stale:
            return _bench_response(
                bench, status_code=409, saved=saved, clip_info=clip_info,
                error=_BENCH_MSG_CLIP_CHANGED,
            )
        snap = app.state.replay.snapshot(consume_error=False, include_run_id=True)
        owned_rows = (
            snap["decodes"]
            if (
                snap.get("run_id") == attempt["replay_run_id"]
                and snap.get("recording") == attempt["recording"]
                and snap.get("digest") == attempt["digest"]
            )
            else []
        )
        if not any(matches_bench_decode(bench, row) for row in owned_rows):
            return _bench_response(
                bench, status_code=409, saved=saved, snap=snap, clip_info=clip_info,
                error=_BENCH_MSG_NO_DECODE,
            )
        chosen = valid_choices[choice_id]
        is_correct = (
            type(chosen.value) is type(bench.expected_value)
            and chosen.value == bench.expected_value
        )
        if not is_correct:
            try:
                new_tries = app.state.progress.increment_attempt_tries(
                    BENCH_KIND,
                    unit_id,
                    attempt["started_at"],
                    attempt_id=attempt["attempt_id"],
                    replay_binding={
                        "recording": attempt["recording"],
                        "digest": attempt["digest"],
                    },
                )
            except (OSError, sqlite3.Error) as exc:
                _set_attempt_error(
                    BENCH_KIND, f"a {BENCH_KIND.display_label} answer could not be saved: {exc}",
                )
                unreadable = bool(
                    app.state.progress.quarantined_reason or app.state.progress.closed
                )
                return _bench_response(
                    bench,
                    status_code=503,
                    state_override="unreadable" if unreadable else None,
                    error=_BENCH_MSG_UNREADABLE if unreadable else _BENCH_MSG_ANSWER_SAVE_FAILED,
                )
            if new_tries is None:
                return _bench_response(
                    bench, status_code=409, error=_BENCH_MSG_ANSWER_CONFLICT,
                )
            return _bench_response(
                bench, status_code=200,
                evidence_override="Not quite — check the decoded row and try again.",
            )

        pass_row = {
            "passed_at": round(clock(), 3),
            "window_s": attempt["window_s"],
            "recording": attempt["recording"],
            "digest": attempt["digest"],
            "answer_field": bench.answer_field,
            "choice": chosen.id,
        }
        inserted, _tries, save_err = _record_attempt_pass(
            BENCH_KIND,
            unit_id,
            attempt["started_at"],
            None,
            pass_row,
            attempt_id=attempt["attempt_id"],
            tries_from_attempt=True,
        )
        if not inserted:
            if save_err is not None:
                unreadable = bool(
                    app.state.progress.quarantined_reason or app.state.progress.closed
                )
                return _bench_response(
                    bench,
                    status_code=503,
                    state_override="unreadable" if unreadable else None,
                    error=_BENCH_MSG_UNREADABLE if unreadable else _BENCH_MSG_ANSWER_SAVE_FAILED,
                )
            return _bench_response(
                bench, status_code=409, error=_BENCH_MSG_ANSWER_CONFLICT,
            )
        return _bench_response(
            bench,
            status_code=200,
            save_warning=_BENCH_MSG_LOG_WARNING if save_err is not None else None,
        )

    @app.get("/unit/{unit_id}/bench", response_class=HTMLResponse)
    def bench_view(request: Request, unit_id: int):
        """Interactive Tier A bench (recorded-replay) challenge screen reusing challenge.html."""
        unit = get_unit(unit_id)
        bench = bench_for(unit_id)
        if unit is None or bench is None:
            raise HTTPException(
                status_code=404, detail=f"No bench challenge for unit {unit_id}",
            )
        bench_payload, bench_mark = _bench_view_payload(bench, include_snap=True)
        return templates.TemplateResponse(
            request=request,
            name="challenge.html",
            status_code=503 if bench_payload["state"] == "unreadable" else 200,
            context={
                "title": f"Unit {unit.number} · Bench (replay)",
                "back_href": f"/unit/{unit.id}",
                "back_label": f"Unit {unit.number}",
                "unit": unit,
                "mode": "bench",
                "bench": bench_payload,
                "bench_mark": bench_mark,
                "bench_match_model": bench.match_model,
            },
        )

    @app.get("/api/challenges/{unit_id}")
    def challenge_get(unit_id: int):
        """Return one unit's live-find challenge state, countdown, rack links, and pass history."""
        payload = _challenge_payload(unit_id)
        if payload["state"] == "unreadable":
            return JSONResponse(status_code=503, content=payload)
        return payload

    @app.post("/api/challenges/{unit_id}/start")
    def challenge_start(unit_id: int):
        """Start or restart one unit's live-find attempt without altering earned passes (D16)."""
        ch = challenge_for(unit_id)
        if ch is None or get_unit(unit_id) is None:
            raise HTTPException(status_code=404, detail=f"unit {unit_id} has no live find")
        _, start_error = _start_attempt(
            CHALLENGE_KIND,
            unit_id,
            ch.window_s,
            event_fields={"allowed": list(ch.allowed)},
        )
        payload = _challenge_payload(unit_id)
        if start_error is not None:
            payload["error"] = start_error
            return JSONResponse(status_code=500, content=payload)
        return payload

    @app.get("/unit/{unit_id}/challenge", response_class=HTMLResponse)
    def challenge_view(request: Request, unit_id: int):
        """Interactive Tier B live-find screen for a receiving unit."""
        unit = get_unit(unit_id)
        if unit is None or challenge_for(unit_id) is None:
            raise HTTPException(status_code=404, detail=f"unit {unit_id} has no live find")
        payload = _challenge_payload(unit_id)
        return templates.TemplateResponse(
            request=request,
            name="challenge.html",
            status_code=503 if payload["state"] == "unreadable" else 200,
            context={
                "title": f"Unit {unit.number} · Live find",
                "back_href": f"/unit/{unit.id}",
                "back_label": f"Unit {unit.number}",
                "unit": unit,
                "challenge": payload,
                "evidence_text": format_evidence(payload),
            },
        )

    @app.get("/api/solos/{solo_id}")
    def solo_get(solo_id: str):
        """Return one audited solo's leak-free state, legs, and call result."""
        solo = _audited_solo_by_id(solo_id)
        if solo is None:
            raise HTTPException(status_code=404, detail=f"solo {solo_id!r} not found")
        payload = _solo_payload(solo)
        if payload["state"] == "unreadable":
            return JSONResponse(status_code=503, content=payload)
        return payload

    @app.post("/api/solos/{solo_id}/start")
    def solo_start(solo_id: str):
        """Start or restart an audited solo after standing down running receivers."""
        solo = _audited_solo_by_id(solo_id)
        if solo is None:
            raise HTTPException(status_code=404, detail=f"solo {solo_id!r} not found")
        try:
            attempt_order = _stand_down_for_solo()
        except SoloSendBusyError as exc:
            err = str(exc)
            payload = _solo_payload(solo)
            payload["error"] = err
            payload["reason"] = err
            return JSONResponse(status_code=409, content=payload)
        except SoloStandDownError as exc:
            err = f"the solo could not stand down a running receiver: {exc}"
            _set_attempt_start_error(SOLO_KIND, solo.id, err)
            payload = _solo_payload(solo)
            payload["error"] = err
            return JSONResponse(status_code=503, content=payload)
        _, start_error = _start_attempt(
            SOLO_KIND,
            solo.id,
            solo.window_s,
            extra={"boot_id": app.state.boot_id, "attempt_order": attempt_order},
        )
        payload = _solo_payload(solo)
        if start_error is not None:
            payload["error"] = start_error
            return JSONResponse(status_code=500, content=payload)
        return payload

    @app.get("/unit/{unit_id}/solo", response_class=HTMLResponse)
    def unit_solo_view(request: Request, unit_id: int):
        """Interactive Tier C solo screen for an audited unit solo."""
        unit = get_unit(unit_id)
        solo = _audited_solo_for_unit(unit_id)
        if unit is None or solo is None:
            raise HTTPException(status_code=404, detail=f"unit {unit_id} has no solo")
        payload = _solo_payload(solo)
        return templates.TemplateResponse(
            request=request,
            name="solo.html",
            status_code=503 if payload["state"] == "unreadable" else 200,
            context={
                "title": f"Unit {unit.number} · Solo",
                "back_href": f"/unit/{unit.id}",
                "back_label": f"Unit {unit.number}",
                "solo": payload,
                "back_self": f"/unit/{unit.id}/solo",
            },
        )

    @app.get("/capstone", response_class=HTMLResponse)
    def capstone_view(request: Request):
        """Interactive Tier C multi-band capstone solo screen."""
        solo = _audited_capstone()
        if solo is None:
            raise HTTPException(status_code=404, detail="capstone solo not available")
        payload = _solo_payload(solo)
        return templates.TemplateResponse(
            request=request,
            name="solo.html",
            status_code=503 if payload["state"] == "unreadable" else 200,
            context={
                "title": "Capstone · hear all 3 bands",
                "back_href": "/",
                "back_label": "Home",
                "solo": payload,
                "back_self": "/capstone",
            },
        )

    @app.get("/operate")
    def operate_home(back: str | None = None):
        """The rack opens on the instrument last used, or the waterfall the first time."""
        last = app.state.progress.get_place(RACK_PLACE)
        key = last if rack_instrument(last or "") else DEFAULT_INSTRUMENT
        back_href, _ = _safe_back(back)
        query = f"?back={back_href}" if back_href != "/" else ""
        return RedirectResponse(f"/operate/{key}{query}", status_code=303)

    @app.post("/api/rack/place")
    def rack_place(payload: dict = Body(default={})):
        """Remember the instrument the learner picked, so /operate reopens on it.

        The picker posts this when tapped (operate.js). Showing a rack page records nothing, so a
        render check, a prefetch or a crawler cannot move the learner's place. A key the rack
        does not have is refused (404) and changes nothing.
        """
        key = payload.get("instrument")
        inst = rack_instrument(key) if isinstance(key, str) else None
        if inst is None:
            raise HTTPException(status_code=404, detail=f"the rack has no instrument {key!r}")
        app.state.progress.record_place(RACK_PLACE, inst.key)
        with app.state.boundary_lock:
            app.state.outgoing_carry = None
            app.state.active_lesson = None
        return {"place": inst.key}

    @app.get("/operate/{key}", response_class=HTMLResponse)
    def operate_view(request: Request, key: str, back: str | None = None):
        """One instrument in the rack. Showing it writes nothing; the picker records the place.

        The panel's own poll claims the dongle through _claim_sdr exactly as a lesson's does, so
        switching instruments hands the radio over the same way. The page renders the receiver's
        current frequency; a tunable decoder carries its band for the tune keys.
        """
        inst = rack_instrument(key)
        if inst is None:
            raise HTTPException(status_code=404, detail=f"the rack has no instrument '{key}'")
        receiver = getattr(app.state, inst.receiver) if inst.receiver else None
        freq_hz = None
        if inst.api == "spectrum":
            target = getattr(receiver, "target", None)
            freq_hz = target if target is not None else (receiver.low + receiver.high) // 2
        elif receiver is not None:
            freq_hz = getattr(receiver, "freq_hz", None)
        if freq_hz is None and len(inst.fixed_hz) == 1:
            freq_hz = inst.fixed_hz[0]
        out_of_band, band_note = decoder_band_note(inst, freq_hz)
        back_href, back_label = _safe_back(back)
        back_query = f"?back={back_href}" if back_href != "/" else ""
        return templates.TemplateResponse(
            request=request,
            name="operate.html",
            context={"title": "Operator mode", "back_href": back_href, "back_label": back_label,
                     "back_query": back_query,
                     "instruments": INSTRUMENTS, "inst": inst, "freq_hz": freq_hz,
                     "out_of_band": out_of_band, "band_note": band_note,
                     # The pager shows framing only wherever it is tuned; its dial says so.
                     "text_withheld": inst.key == "pager",
                     "lora_send_permit": lora_send_permits["rack"] if inst.key == "lora" else None,
                     "safety_notice": notice_for(instrument=inst)},
        )

    @app.post("/api/{api}/tune")
    def decoder_tune(request: Request, api: str, payload: dict = Body(default={})):
        """Point a single-channel decoder anywhere inside the RTL-SDR's 24-1766 MHz range.

        Refused (400) with the reason outside the tuner's hardware range, and (503) with no radio
        to drive, changing nothing either way — like /api/tune. Inside the hardware range but
        outside the decoder's usual band, the tune succeeds and returns a short note saying so.
        Otherwise the running child stops and the panel's next poll restarts it on the new
        frequency. The pager's text rule stays the decoder's own: wherever it is tuned it shows
        framing only.
        """
        inst = tunable(api)
        if inst is None:
            raise HTTPException(status_code=404, detail=f"/api/{api} takes no frequency override")
        try:
            hz = validate_decoder_hz(inst, payload.get("freq_hz"))
        except TuneError as exc:
            log_event(app.state.events_path, "decoder_tune_rejected",
                      {"instrument": inst.key, "reason": str(exc)})
            return JSONResponse(status_code=400, content={"tuned": False, "reason": str(exc)})
        radio = probe()
        if not radio.present:
            reason = f"no RTL-SDR to tune — {radio.detail}"
            log_event(app.state.events_path, "decoder_tune_blocked",
                      {"instrument": inst.key, "reason": reason})
            return JSONResponse(status_code=503, content={"tuned": False, "reason": reason})
        gate = app.state.tuning_gate
        stamp = gate.stamp(payload.get("epoch"), payload.get("at"), arrival_ms(request))
        try:
            gate.tune(inst.receiver, stamp,
                      lambda: _retune_decoder(inst, getattr(app.state, inst.receiver), hz))
        except (TuningBusy, Superseded) as exc:
            log_event(app.state.events_path, "decoder_tune_blocked",
                      {"instrument": inst.key, "reason": str(exc)})
            return JSONResponse(status_code=409, content={"tuned": False, "reason": str(exc)})
        _discard_outgoing_carry(stamp)
        out_of_band, note = decoder_band_note(inst, hz)
        event = {"instrument": inst.key, "freq_hz": hz}
        if out_of_band:
            event["out_of_band"] = True
        log_event(app.state.events_path, "decoder_tune", event)
        return {
            "tuned": True,
            "instrument": inst.key,
            "freq_hz": hz,
            "out_of_band": out_of_band,
            "note": note,
        }

    return app


app = create_app()
