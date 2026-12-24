# ABOUTME: Loads and validates SIGINT 101 lesson packs (YAML) into Lesson objects.
# ABOUTME: A lesson pack is the unit of curriculum; the console renders one at a time.

from __future__ import annotations

import re
import stat
import textwrap
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from pathlib import Path
from types import SimpleNamespace

import yaml

from .fieldcard import COMMAND_SOURCES
from .operate import tunable
from .safety import notice_for
from .spectrum import (
    MAX_SPAN_HZ,
    MIN_SPAN_HZ,
    TUNER_MAX_HZ,
    TUNER_MIN_HZ,
    TuneError,
    validate_gain,
    validate_span,
)

# A pack declares its shape with `type`. An intro lesson teaches a concept from a blank
# slate, so it opens with frame/demo/try before the learner predicts; a consolidation
# lesson drills a concept the learner has already met, so it goes straight to predict.
# Each type fixes the stages a pack of that type must define, in the order the console
# walks them. A pack that omits `type` is a consolidation pack: that four-stage shape is
# the one every pack had before intro lessons existed, so the default keeps them loading.
DEFAULT_TYPE = "consolidation"
REQUIRED_STAGES = {
    "intro": ("frame", "demo", "try", "predict", "observe", "explain"),
    "consolidation": ("predict", "operate", "observe", "explain"),
}

# The predict stage is the commit point of the teaching loop. Every stage renders on load so
# stepping ahead is never blocked, and entering any stage past predict records reveal exposure
# so only pre-reveal calls count as fresh. Both pack shapes place predict partway through the
# walk, so post-predict stages are derived from each lesson's own order below.
COMMIT_STAGE = "predict"

# The post-lesson check: an optional, scored stage a pack adds with a `check:` block. It walks
# after explain, so answering it also marks post-predict exposure. It poses one new situation
# on the lesson's concept (near transfer), never the predict re-asked; unlike the predict,
# which is a guess before the teaching, the check is scored, because it measures whether the
# teaching landed.
CHECK_STAGE = "check"

# The allowed bucket keys on an optional `sort:` card deck (M5's 12-card law sort).
SORT_ANSWERS = ("legal", "illegal", "depends")

# Outer bound on a sort card's why; the browser check judges each card's full feedback
# (verdict, answer label, why and its own cite) against the 800x480 viewport.
SORT_WHY_MAX_CHARS = 78

# An instrument predict asks what the radio will show or do. A knowledge predict asks what
# is true. Both reveal the answer under "In fact". A lesson that needs a radio is an instrument
# predict unless its pack says `predict_kind: knowledge`; a lesson with no radio is a knowledge
# predict.
REVEAL_LABELS = {"instrument": "In fact", "knowledge": "In fact"}

# Panels the console can actually render. The waterfall and tune panel are the baseline
# every lesson gets; a pack turns extras on by name. Anything else refuses to load,
# because a panel that silently rendered nothing would fail mid-lesson, in front of
# the learner. "decode" and "lora" are the odd ones out: each is not an overlay on the waterfall
# but a different instrument (rtl_433, and the LoRa radio), and each REPLACES the waterfall, so an
# instrument panel cannot share the screen with the gain/provenance/ppm overlays — or with each
# other (there is one instrument per stage).
OVERLAY_PANELS = ("gain", "provenance", "ppm")
DECODE_PANEL = "decode"
LORA_PANEL = "lora"
RDS_PANEL = "rds"
ADSB_PANEL = "adsb"
APRS_PANEL = "aprs"
POCSAG_PANEL = "pocsag"
ACARS_PANEL = "acars"
AIS_PANEL = "ais"
DMR_PANEL = "dmr"
APT_PANEL = "apt"
SSTV_PANEL = "sstv"
FLOCK_PANEL = "flock"
RAYHUNTER_PANEL = "rayhunter"
FLIPPER_PANEL = "flipper"
SURVEY_PANEL = "survey"
INSTRUMENT_PANELS = (DECODE_PANEL, LORA_PANEL, RDS_PANEL, ADSB_PANEL, APRS_PANEL,
                     POCSAG_PANEL, ACARS_PANEL, AIS_PANEL, DMR_PANEL, APT_PANEL, SSTV_PANEL,
                     FLOCK_PANEL, RAYHUNTER_PANEL, FLIPPER_PANEL, SURVEY_PANEL)
KNOWN_PANELS = (*OVERLAY_PANELS, *INSTRUMENT_PANELS)

# The tune buttons step by this much when a pack declares a band but not its own step. A
# lesson on a narrow signal can ask for a finer step; 100 kHz is the FM-band default.
DEFAULT_TUNE_STEP_HZ = 100_000

# Optional band-map metadata on a lesson pack (e.g. M24's NOAA APT replay-only marker).
BAND_MAP_STATUSES = ("replay-only",)
BAND_MAP_NOTE_MAX_CHARS = 44

# What a lesson tile says the learner must bring, keyed by the pack's `hardware:` names. The
# RTL-SDR and host Wi-Fi radio are built into the Recon, so they earn no badge. LoRa's radio is
# built in too, but its lessons need the Cardputer with its LoRa cap, so that is the badge.
BUILT_IN_HARDWARE = ("rtl-sdr", "wifi")
HARDWARE_BADGES = {
    # The site's Flock source is wlan1's USB adapter or the Flipper's Wi-Fi devboard: both are a
    # Wi-Fi radio in monitor mode, and the tile reads the same for either.
    "wifi-monitor": "Wi-Fi monitor",
    "marauder-wifi": "Marauder Wi-Fi board",
    "orbic-rayhunter": "Orbic",
    "lora": "Cardputer",
    "flipper": "Your own Flipper",
    "baofeng": "Baofeng",
    "portapack": "PortaPack",
}
KNOWN_HARDWARE = (*BUILT_IN_HARDWARE, *HARDWARE_BADGES)

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Worked diagrams a pack may attach to a text stage (`frame`, `demo` on no-hardware/no-panel
# lessons, or `explain`), plus stage figures (worked pictures and recorded screenshots) that may
# also attach to `try` and `observe`.
VISUAL_STAGES = ("frame", "demo", "explain")
STAGE_FIGURE_STAGES = frozenset({"frame", "demo", "explain", "try", "observe"})
KNOWN_VISUALS = (
    "am-fm-rows",
    "ook-burst-gap",
    "ook-pulse-time",
    "fsk-bin-width",
    "lora-dechirp",
    "phase-clock-hand",
    "mixer-difference",
    "iq-clock-window",
    "nyquist-foldback",
    "overload-smear",
    "flock-detections-recording",
    "orbic-rayhunter-recording",
    "flipper-marauder-recording",
    "aprs-rack-stopped",
)
STAGE_FIGURES = {
    "aprs-rack-stopped": {
        "kind": "worked-picture",
        "panel": "aprs",
        "caption": "Worked picture · APRS rack panel",
        "alt": (
            "Course server runs the APRS rack panel. STOPPED. The receiver could not be opened "
            "because another program holds it."
        ),
        "labels": [
            "Course server runs this rack panel",
            "APRS",
            "STOPPED",
            "Receiver could not open",
            "Another program holds the dongle",
        ],
    },
    "flock-detections-recording": {
        "kind": "recording",
        "caption": "Recording · Flock detections",
        "alt": "A prefix-only flag beside a strong hit with both clues matched.",
        "labels": ["Prefix only", "Full match", "STRONG HIT"],
    },
    "orbic-rayhunter-recording": {
        "kind": "recording",
        "caption": "Recording · Rayhunter on the Orbic",
        "alt": (
            "Green recording line, yellow dotted warning, orange dashed warning, solid red "
            "warning, white paused line, and low, medium and high warning tags."
        ),
        "labels": [
            "Green · recording, no warning",
            "Yellow dots · warning",
            "Orange dashes · warning",
            "Solid red · warning",
            "White · paused",
            "Low",
            "Medium",
            "High",
        ],
    },
    "flipper-marauder-recording": {
        "kind": "recording",
        "caption": "Recording · Flipper Zero and Marauder",
        "alt": (
            "Flipper Zero alone with a short-range signal and wired contact, and the Marauder "
            "board monitoring Wi-Fi probes."
        ),
        "labels": [
            "Flipper Zero alone",
            "Short-range signal",
            "Wired connection",
            "Marauder board alone",
            "Wi-Fi probes",
        ],
    },
}


class LessonError(ValueError):
    """Raised when a lesson pack is missing required fields or is malformed."""


CARRY_SWEEP_SETTINGS = frozenset({
    "sweep_gain", "sweep_center_hz", "sweep_span_hz", "sweep_bin_hz",
})
_RECORDING_STEM_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class CarriesRadioState:
    """Explicit radio-state carry-over from the immediately preceding lesson."""

    from_lesson: int
    settings: tuple[str, ...]


# Screen kinds produced for any lesson that asks for screens (via `## ` headings or `cues`).
SCREEN_KINDS = ("text", "picture", "instrument", "question", "result", "takeaway", "check")
INSTRUMENT_STAGES = ("demo", "try", "operate", "observe")
CUE_MODES = ("picture", "controls")
CUE_LINE_WIDTH = 35
CUE_MAX_LINES = 2
_INLINE_SCREEN_HEADING_RE = re.compile(r"(?<!^)(?<!#)## ")


@dataclass(frozen=True)
class Screen:
    """One rendered screen in a lesson's ordered screen list."""

    number: int
    step: str
    kind: str
    heading: str
    text: str
    authored_heading: bool = False
    mode: str | None = None


@dataclass(frozen=True)
class Lesson:
    """One lesson, loaded from a YAML pack.

    Frozen because a lesson is curriculum, not state: nothing at runtime should be able
    to quietly rewrite what the learner was asked to do.
    """

    id: int
    slug: str
    title: str
    concept: str
    type: str
    requires_tx: bool
    hardware: list
    stages: dict
    hints: list
    quiz: list
    artifact: str
    panels: list
    choices: list
    tune: dict | None
    answer: tuple = ()
    verdict: str = ""
    check: dict | None = None
    predict_kind: str = "instrument"
    sort: list | None = None
    band_map: dict | None = None
    field_instrument: str | None = None
    carries_radio_state: CarriesRadioState | None = None
    sweep_gain: float | None = None
    recordings: dict[str, str] = dataclass_field(default_factory=dict)
    visuals: dict[str, str] = dataclass_field(default_factory=dict)
    cues: dict[str, dict[str, str]] = dataclass_field(default_factory=dict)
    screens: tuple[Screen, ...] = ()

    @property
    def predict_prompt(self) -> str:
        """The question text of the predict stage (the `## Question` screen when split)."""
        for screen in self.screens:
            if screen.kind == "question":
                return screen.text
        return self.stages[COMMIT_STAGE]

    @property
    def uses_stage_recording(self) -> bool:
        """True when any stage declares a recorded stage figure instead of a live panel."""
        return any(
            STAGE_FIGURES.get(vid, {}).get("kind") == "recording"
            for vid in self.visuals.values()
        )

    def stage_figure(self, stage: str) -> dict | None:
        """Return figure metadata for `stage`, resolving any recording file at render time."""
        visual_id = self.visuals.get(stage)
        if not visual_id or visual_id not in STAGE_FIGURES:
            return None
        spec = STAGE_FIGURES[visual_id]
        if spec["kind"] == "recording":
            ref = self.recordings.get(stage, "")
            rel = ref.removeprefix("static:") if ref.startswith("static:") else ""
            src = None
            if rel:
                try:
                    info = (STATIC_DIR / rel).stat(follow_symlinks=False)
                    if stat.S_ISREG(info.st_mode) and info.st_size > 0:
                        src = f"/static/{rel}"
                except OSError:
                    src = None
            return {**spec, "id": visual_id, "src": src}
        return {**spec, "id": visual_id, "src": None}

    @property
    def reveal_label(self) -> str:
        """How the explain header names the answer: what the radio does, or a plain fact."""
        return REVEAL_LABELS[self.predict_kind]

    def sort_feedback(self, card_key: str, choice: str) -> dict:
        """Score one card-sort tap and return its key, answer, correctness, why, and citation."""
        by_key = {card["key"]: card for card in (self.sort or ())}
        card = by_key[card_key]
        return {
            "card": card["key"],
            "choice": choice,
            "answer": card["answer"],
            "correct": sort_choice_is_correct(card["answer"], choice),
            "why": card["why"],
            "cite": card["cite"],
        }

    def check_feedback(self, key: str) -> dict:
        """Whether a check answer was the key, with the chosen chip's and the key's label and why.

        The screen shows the chosen why, and the key's why too when they differ, so a miss is
        answered with the reason, not just the right letter.
        """
        by_key = {choice["key"]: choice for choice in self.check["choices"]}

        def _side(k):
            return {"label": by_key[k]["label"], "why": by_key[k]["why"]}

        answer = self.check["answer"]
        return {"correct": key == answer, "chosen": _side(key), "key": _side(answer)}

    def is_correct(self, key: str):
        """Was this committed chip key right? None when the pack names no answer to score."""
        if not self.answer:
            return None
        return key in self.answer

    def score(self, key: str):
        """What the learner said and what the answer was, by label, for the explain header.

        None when the pack names no answer. A key the pack never offered is echoed back as-is
        rather than dropped, so the header still says what was committed.
        """
        if not self.answer:
            return None
        labels = {choice["key"]: choice["label"] for choice in self.choices}
        return {
            "said": labels.get(key, key),
            "answer": [labels[k] for k in self.answer],
            "correct": self.is_correct(key),
            "verdict": self.verdict,
        }

    @property
    def needs_hardware(self) -> bool:
        """Does this lesson require a radio to be attached before it can be worked?"""
        return bool(self.hardware)

    @property
    def hardware_badges(self) -> list:
        """The kit this lesson needs beyond the built-in radio, as the learner should read it.

        Shown on the lesson tile so a need is known before the lesson starts, not mid-demo. A name
        with no label is shown as written rather than dropped: an unlabelled need is still a need.
        """
        return [HARDWARE_BADGES.get(name, name)
                for name in self.hardware if name not in BUILT_IN_HARDWARE]

    @property
    def uses_decoder(self) -> bool:
        """True when the instrument is rtl_433 (the decode panel) instead of the waterfall.

        The two cannot run at once on one dongle, so this is how the console knows to render
        the decode panel and poll /api/decode rather than the sweep.
        """
        return DECODE_PANEL in self.panels

    @property
    def uses_lora(self) -> bool:
        """True when the instrument is the LoRa radio (the lora panel) instead of the waterfall.

        It reads meshtasticd, not the SDR, so the console renders the lora panel and polls
        /api/lora. The LoRa radio is separate, so there is no contention with a sweep.
        """
        return LORA_PANEL in self.panels

    @property
    def uses_rds(self) -> bool:
        """True when the instrument is the RDS decoder (the rds panel) instead of the waterfall.

        It runs rtl_fm|redsea on the SDR, so the console renders the rds panel and polls /api/rds;
        like the rtl_433 decoder it takes turns with the sweep on the one dongle.
        """
        return RDS_PANEL in self.panels

    @property
    def uses_adsb(self) -> bool:
        """True when the instrument is the ADS-B radar (the adsb panel) instead of the waterfall.

        It runs dump1090 at 1090 MHz on the SDR, so the console renders the radar scope and polls
        /api/adsb; like the other SDR instruments it takes turns with the sweep on the one dongle.
        """
        return ADSB_PANEL in self.panels

    @property
    def uses_aprs(self) -> bool:
        """True when the instrument is the APRS decoder (the aprs panel) instead of the waterfall.

        It runs rtl_fm|multimon-ng on the 2m packet channel, so the console renders the station
        roster and polls /api/aprs; like the other SDR instruments it takes turns with the sweep.
        """
        return APRS_PANEL in self.panels

    @property
    def uses_pocsag(self) -> bool:
        """True when the instrument is the POCSAG decoder (the pocsag panel), not the waterfall.

        It runs rtl_fm|multimon-ng on the pager band, so the console renders the page log and polls
        /api/pocsag; like the other SDR instruments it takes turns with the sweep on the one dongle.
        """
        return POCSAG_PANEL in self.panels

    @property
    def uses_acars(self) -> bool:
        """True when the instrument is the ACARS decoder (the acars panel), not the waterfall.

        It runs acarsdec on the VHF ACARS channel, so the console renders the message log and polls
        /api/acars; like the other SDR instruments it takes turns with the sweep on the one dongle.
        """
        return ACARS_PANEL in self.panels

    @property
    def uses_ais(self) -> bool:
        """True when the instrument is the AIS decoder (the ais panel), not the waterfall.

        It runs rtl_ais on the marine AIS channels, so the console renders the vessel roster and
        polls /api/ais; like the other SDR instruments it takes turns with the sweep on the dongle.
        """
        return AIS_PANEL in self.panels

    @property
    def uses_dmr(self) -> bool:
        """True when the instrument is the DMR/P25 decoder (the dmr panel), not the waterfall.

        It runs dsd-fme on the digital-voice channel, so the console renders the call log and polls
        /api/dmr; like the other SDR instruments it takes turns with the sweep on the one dongle.
        """
        return DMR_PANEL in self.panels

    @property
    def uses_apt(self) -> bool:
        """True when the instrument is the NOAA APT decoder (the apt panel), not the waterfall.

        It runs satdump on a ~137 MHz pass and writes a weather image, so the console renders the
        decoded picture and polls /api/apt, sharing the one dongle like the other SDR instruments.
        """
        return APT_PANEL in self.panels

    @property
    def uses_sstv(self) -> bool:
        """True when the instrument is the SSTV decoder (the sstv panel), not the waterfall.

        It runs rtl_fm|sox|sstv on 2m and writes a picture, so the console renders the decoded image
        and polls /api/sstv, sharing the one dongle like the other SDR instruments.
        """
        return SSTV_PANEL in self.panels

    @property
    def uses_flock(self) -> bool:
        """True when the instrument is the Flock detector (the flock panel), not the waterfall.

        It runs tcpdump on wlan1 in monitor mode, a separate radio from the SDR dongle, so the
        console renders the detections list and polls /api/flock with no contention with the sweep.
        """
        return FLOCK_PANEL in self.panels

    @property
    def uses_rayhunter(self) -> bool:
        """True when the instrument is the Rayhunter monitor (the rayhunter panel), not a waterfall.

        It polls an Orbic running EFF's Rayhunter over WiFi — a separate device, read-only — so
        the console renders the recording state + warnings from /api/rayhunter, never the SDR.
        """
        return RAYHUNTER_PANEL in self.panels

    @property
    def uses_flipper(self) -> bool:
        """True when the instrument is the attached Flipper (the flipper panel), not a waterfall.

        The console reads the Flipper over its USB serial CLI — a separate device, like the Flock
        detector and the Rayhunter monitor — so it renders the device/capture from /api/flipper and
        never touches the SDR.
        """
        return FLIPPER_PANEL in self.panels

    @property
    def uses_survey(self) -> bool:
        """True when the instrument is the read-only Wi-Fi survey (survey panel), not a waterfall.

        It runs a read-only nmcli scan on the host's Wi-Fi radio and groups visible beacons into a
        per-channel metadata census from /api/survey, never touching the SDR.
        """
        return SURVEY_PANEL in self.panels

    @property
    def stage_order(self) -> tuple:
        """The stages this lesson walks, in order: fixed by its type, then its check if any."""
        return REQUIRED_STAGES[self.type] + ((CHECK_STAGE,) if self.check else ())

    @property
    def sealed_stages(self) -> tuple:
        """The post-predict stages in this lesson's order: stepping into them marks reveal exposure.

        Intro and consolidation packs place predict at different points in the walk, so the
        post-predict set is read off this lesson's own order rather than hard-coded — the one
        definition that stays correct as pack shapes are added.
        """
        order = self.stage_order
        return order[order.index(COMMIT_STAGE) + 1:]

    def reveal(self, *, prediction_committed: bool = False) -> dict:
        """Hand back the post-predict material for this lesson, noting whether a call was made.

        The console nudges the learner to predict first and never blocks stepping ahead;
        `predicted` records whether a prediction was committed so callers can render the
        appropriate call summary or nudge.
        """
        return {
            "predicted": bool(prediction_committed),
            "stages": {stage: self.stages[stage] for stage in self.sealed_stages
                       if stage != CHECK_STAGE},
            "hints": list(self.hints),
            "quiz": list(self.quiz),
            "artifact": self.artifact,
            "answer": list(self.answer),
            "verdict": self.verdict,
            "check": self.check,
        }


def sort_choice_is_correct(answer: str | list[str], choice: str) -> bool:
    return choice == answer if isinstance(answer, str) else choice in answer


def _require(data: dict, key: str, ctx: str):
    """Fetch a field a pack cannot omit, naming the pack and field if it is missing.

    Treats empty string and empty list as missing too: a lesson with a blank title is
    malformed in the same way as one with no title at all.
    """
    if key not in data or data[key] in (None, "", []):
        raise LessonError(f"{ctx}: missing required field '{key}'")
    return data[key]


def _parse_tune(data: dict, ctx: str) -> dict | None:
    """Validate an optional `tune` band and normalise it to centre/span/step + edges.

    A pack names where its instrument should start — `tune: {center_hz, span_hz, step_hz?,
    bin_hz?}` — because the eight FM-band lessons predate any need to leave 88-108 MHz, and a
    lesson on a signal elsewhere (OOK at 433.92 MHz) cannot be hand-tuned there a hundred kHz at
    a time. The band is checked against what the radio can actually reach and what the sweeper
    can sweep, at load, so an unreachable pack fails here rather than mid-lesson in front of a
    learner. A pack with no `tune` returns None and keeps the default FM sweep. `bin_hz` is the
    sweep's bin size; without one the sweep keeps its FM-sized default bin.
    """
    raw = data.get("tune")
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict):
        raise LessonError(f"{ctx}: 'tune' must be a mapping of center_hz/span_hz/step_hz")

    def _positive_int(key: str, *, required: bool, default: int | None = None) -> int:
        if key not in raw or raw[key] is None:
            if required:
                raise LessonError(f"{ctx}: 'tune' needs an integer '{key}'")
            return default
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise LessonError(f"{ctx}: 'tune.{key}' must be a positive integer in Hz")
        return value

    center = _positive_int("center_hz", required=True)
    span = _positive_int("span_hz", required=True)
    step = _positive_int("step_hz", required=False, default=DEFAULT_TUNE_STEP_HZ)
    bin_hz = _positive_int("bin_hz", required=False)

    if span < MIN_SPAN_HZ or span > MAX_SPAN_HZ:
        raise LessonError(
            f"{ctx}: 'tune.span_hz' is {span / 1e6:.3f} MHz — the sweep spans "
            f"{MIN_SPAN_HZ // 1000} kHz to {MAX_SPAN_HZ // 1_000_000} MHz"
        )
    low = center - span // 2
    high = center + span // 2
    if low < TUNER_MIN_HZ or high > TUNER_MAX_HZ:
        raise LessonError(
            f"{ctx}: 'tune' band {low / 1e6:.3f}-{high / 1e6:.3f} MHz is outside the radio's "
            f"{TUNER_MIN_HZ // 1_000_000}-{TUNER_MAX_HZ // 1_000_000} MHz range"
        )
    if bin_hz is not None:
        # The same gate /api/tune applies, so a pack can never name a sweep the console refuses.
        try:
            validate_span(low, high, bin_hz)
        except TuneError as exc:
            raise LessonError(f"{ctx}: 'tune.bin_hz' {bin_hz} Hz: {exc}") from exc
    return {"center_hz": center, "span_hz": span, "step_hz": step, "bin_hz": bin_hz,
            "low_hz": low, "high_hz": high}


def _parse_sweep_gain(data: dict, ctx: str) -> float | None:
    """Validate the optional gain in dB that the lesson's sweep starts with; none means AUTO."""
    raw = data.get("sweep_gain")
    if raw is None:
        return None
    if type(raw) not in (int, float):
        raise LessonError(f"{ctx}: 'sweep_gain' must be a number in dB, got {raw!r}")
    try:
        return validate_gain(raw)
    except TuneError as exc:
        raise LessonError(f"{ctx}: 'sweep_gain': {exc}") from exc


def _parse_carries_radio_state(data: dict, ctx: str) -> CarriesRadioState | None:
    """Validate optional `carries_radio_state: {from_lesson, settings}` pack metadata."""
    raw = data.get("carries_radio_state")
    if raw is None:
        return None
    if not isinstance(raw, dict) or not raw:
        raise LessonError(
            f"{ctx}: 'carries_radio_state' must be a mapping of from_lesson and settings"
        )
    extra = set(raw) - {"from_lesson", "settings"}
    if extra:
        raise LessonError(
            f"{ctx}: unknown carries_radio_state field(s): {', '.join(sorted(extra))}"
        )
    from_lesson = raw.get("from_lesson")
    if type(from_lesson) is not int or from_lesson <= 0:
        raise LessonError(
            f"{ctx}: 'carries_radio_state.from_lesson' must be a positive integer"
        )
    raw_settings = raw.get("settings")
    if not isinstance(raw_settings, list) or not raw_settings:
        raise LessonError(
            f"{ctx}: 'carries_radio_state.settings' must be a non-empty list of setting names"
        )
    parsed: list[str] = []
    seen: set[str] = set()
    for item in raw_settings:
        if not isinstance(item, str) or not item:
            raise LessonError(
                f"{ctx}: each carries_radio_state setting must be a non-empty string"
            )
        if item in seen:
            raise LessonError(
                f"{ctx}: duplicate carries_radio_state setting '{item}'"
            )
        if item in CARRY_SWEEP_SETTINGS:
            pass
        elif item.startswith("decoder:"):
            api = item.split(":", 1)[1]
            if not api or tunable(api) is None:
                raise LessonError(
                    f"{ctx}: carries_radio_state setting '{item}' is not a tunable decoder"
                )
        else:
            raise LessonError(
                f"{ctx}: unsupported carries_radio_state setting '{item}'"
            )
        seen.add(item)
        parsed.append(item)
    return CarriesRadioState(from_lesson=from_lesson, settings=tuple(parsed))


def _parse_recordings(data: dict, stage_names: tuple[str, ...], ctx: str) -> dict[str, str]:
    """Validate optional `recordings: {<stage>: 'sigmf:<stem>' | 'static:<path>'}` metadata."""
    raw = data.get("recordings")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise LessonError(f"{ctx}: 'recordings' must be a mapping of stage names to assets")
    out: dict[str, str] = {}
    for stage, ref in raw.items():
        if not isinstance(stage, str) or stage not in stage_names:
            raise LessonError(
                f"{ctx}: recordings stage {stage!r} is not a stage of this lesson"
            )
        if not isinstance(ref, str) or not ref:
            raise LessonError(
                f"{ctx}: recordings[{stage!r}] must be a tagged asset reference string"
            )
        kind, sep, target = ref.partition(":")
        if not sep or not target:
            raise LessonError(
                f"{ctx}: recordings[{stage!r}] {ref!r} must be 'sigmf:<stem>' or 'static:<path>'"
            )
        if kind == "sigmf":
            if not _RECORDING_STEM_RE.fullmatch(target):
                raise LessonError(
                    f"{ctx}: recordings[{stage!r}] has invalid sigmf stem {target!r}"
                )
        elif kind == "static":
            parts = target.split("/")
            if ("\\" in target or target.startswith("/")
                    or not all(part and part not in (".", "..") for part in parts)):
                raise LessonError(
                    f"{ctx}: recordings[{stage!r}] has invalid static path {target!r}"
                )
        else:
            raise LessonError(
                f"{ctx}: recordings[{stage!r}] has unsupported tag {kind!r}"
            )
        out[stage] = ref
    return out


def _parse_band_map(data: dict, ctx: str) -> dict | None:
    """Validate optional `band_map: {status, note}` metadata for the /bands view.

    Currently accepts only `status: replay-only`, paired with a single-line `note` of at most
    44 characters so the row fits cleanly inside 764x76 at 18 px. Both fields are required
    together; returns None when omitted.
    """
    raw = data.get("band_map")
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict):
        raise LessonError(f"{ctx}: 'band_map' must be a mapping of status/note")
    raw_status = raw.get("status")
    raw_note = raw.get("note")
    for field_name, value in (("status", raw_status), ("note", raw_note)):
        if isinstance(value, bool):
            raise LessonError(
                f"{ctx}: band_map {field_name} {value!r} is a YAML boolean — quote it in the pack"
            )
    status = str(raw_status).strip() if raw_status is not None else ""
    note = str(raw_note).strip() if raw_note is not None else ""
    if not status or not note:
        raise LessonError(f"{ctx}: 'band_map' requires both non-empty 'status' and 'note'")
    if status not in BAND_MAP_STATUSES:
        allowed = ", ".join(BAND_MAP_STATUSES)
        raise LessonError(f"{ctx}: band_map status '{status}' must be one of {allowed}")
    if "\n" in note:
        raise LessonError(f"{ctx}: band_map 'note' must be one line")
    if len(note) > BAND_MAP_NOTE_MAX_CHARS:
        raise LessonError(
            f"{ctx}: band_map 'note' is {len(note)} characters; "
            f"keep it to {BAND_MAP_NOTE_MAX_CHARS} or fewer"
        )
    return {"status": status, "note": note}


def _parse_answer(data: dict, choices: list, ctx: str) -> tuple:
    """Validate an optional `answer` (one key or a list) and its one-line `verdict`.

    The answer scores the predict gate, so every key in it must be one of the pack's own choice
    keys: a typo would mark every learner wrong, in front of them, and is caught here instead. A
    list lets a lesson whose explain defends two chips accept either. Answer and verdict travel
    together — a scored gate with no verdict to print, or a verdict with nothing to score, is a
    half-authored pack. Returns (answer tuple, verdict string); () and "" when the pack has none.
    """
    raw_answer = data.get("answer")
    raw_verdict = data.get("verdict")
    if raw_answer in (None, "", []) and raw_verdict in (None, ""):
        return (), ""
    if raw_answer in (None, "", []):
        raise LessonError(f"{ctx}: a 'verdict' needs an 'answer' to score against")
    if raw_verdict in (None, ""):
        raise LessonError(f"{ctx}: an 'answer' needs a one-line 'verdict' for the explain header")
    if not choices:
        raise LessonError(f"{ctx}: an 'answer' needs predict 'choices' to name")
    keys = raw_answer if isinstance(raw_answer, list) else [raw_answer]
    answer = []
    known = [choice["key"] for choice in choices]
    for key in keys:
        # Same YAML 1.1 trap as the choice keys: a bare `no` arrives as False.
        if isinstance(key, bool):
            raise LessonError(
                f'{ctx}: answer {key!r} is a YAML boolean — quote it in the pack (e.g. "no")')
        key = str(key).strip()
        if key not in known:
            raise LessonError(
                f"{ctx}: answer '{key}' is not one of its choice keys ({', '.join(known)})")
        answer.append(key)
    verdict = str(raw_verdict).strip()
    if "\n" in verdict:
        raise LessonError(f"{ctx}: the 'verdict' must be one line")
    return tuple(answer), verdict


def _parse_check(data: dict, ctx: str) -> dict | None:
    """Validate an optional `check:` block: a prompt, tappable choices with a why each, one answer.

    The check is scored in front of the learner, so a half-authored one fails here: every chip needs
    a label to read and a one-line `why` to teach with, and the answer is a single key among the
    chips (a check has one defensible answer; a list would hedge it). Returns None without one.
    """
    raw = data.get("check")
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict):
        raise LessonError(f"{ctx}: 'check' must be a mapping of prompt/choices/answer")
    prompt = str(raw.get("prompt") or "").strip()
    if not prompt:
        raise LessonError(f"{ctx}: a 'check' needs a non-empty 'prompt'")
    choices_in = raw.get("choices")
    if not isinstance(choices_in, list) or len(choices_in) < 2:
        raise LessonError(f"{ctx}: a 'check' needs at least two 'choices'")
    choices = []
    for choice in choices_in:
        choice = choice if isinstance(choice, dict) else {}
        fields = {}
        for field in ("key", "label", "why"):
            value = choice.get(field)
            # The same YAML 1.1 trap as the predict chips: a bare `no` arrives as False.
            if isinstance(value, bool):
                raise LessonError(f"{ctx}: check choice {field} {value!r} is a YAML boolean — "
                                  "quote it in the pack")
            fields[field] = str(value).strip() if value is not None else ""
            if not fields[field]:
                raise LessonError(f"{ctx}: each check choice needs a non-empty '{field}'")
        if "\n" in fields["why"]:
            raise LessonError(f"{ctx}: check choice '{fields['key']}' 'why' must be one line")
        choices.append(fields)
    answer = raw.get("answer")
    if isinstance(answer, list):
        raise LessonError(f"{ctx}: a check 'answer' is a single key, not a list")
    if isinstance(answer, bool):
        raise LessonError(f"{ctx}: check answer {answer!r} is a YAML boolean — "
                          "quote it in the pack")
    answer = str(answer).strip() if answer is not None else ""
    if not answer:
        raise LessonError(f"{ctx}: a 'check' needs an 'answer'")
    known = [choice["key"] for choice in choices]
    if answer not in known:
        raise LessonError(
            f"{ctx}: check answer '{answer}' is not one of its choice keys ({', '.join(known)})")
    return {"prompt": prompt, "choices": choices, "answer": answer}


def _parse_sort(data: dict, ctx: str) -> list | None:
    """Validate an optional `sort:` card deck (key, text, answer, why, cite).

    Each card's answer is a bucket key or a non-empty list of distinct bucket keys, leaving at
    least one incorrect bucket. The why and cite stay single-line, with the why capped at
    SORT_WHY_MAX_CHARS. The browser checks that the feedback fits at 800x480. Returns None when a
    pack declares no sort deck.
    """
    raw = data.get("sort")
    if raw in (None, []):
        return None
    if not isinstance(raw, list):
        raise LessonError(f"{ctx}: 'sort' must be a list of cards")
    cards = []
    seen_keys: set[str] = set()
    for card in raw:
        card = card if isinstance(card, dict) else {}
        fields = {}
        for field in ("key", "text", "why", "cite"):
            value = card.get(field)
            if isinstance(value, bool):
                raise LessonError(
                    f"{ctx}: sort card {field} {value!r} is a YAML boolean — quote it in the pack"
                )
            fields[field] = str(value).strip() if value is not None else ""
            if not fields[field]:
                raise LessonError(f"{ctx}: each sort card needs a non-empty '{field}'")
        if fields["key"] in seen_keys:
            raise LessonError(f"{ctx}: duplicate sort card key '{fields['key']}'")
        seen_keys.add(fields["key"])
        raw_answer = card.get("answer")
        values = raw_answer if isinstance(raw_answer, list) else [raw_answer]
        if any(isinstance(value, bool) for value in values):
            raise LessonError(f"{ctx}: sort card answer is a YAML boolean — quote it in the pack")
        answers = [str(value).strip() for value in values]
        if not answers or any(answer not in SORT_ANSWERS for answer in answers):
            allowed = ", ".join(SORT_ANSWERS)
            raise LessonError(
                f"{ctx}: sort card '{fields['key']}' answer must name one or more of {allowed}, "
                f"got {raw_answer!r}"
            )
        if len(answers) != len(set(answers)):
            raise LessonError(f"{ctx}: sort card '{fields['key']}' answer has duplicate buckets")
        if len(answers) == len(SORT_ANSWERS):
            raise LessonError(
                f"{ctx}: sort card '{fields['key']}' answer must leave "
                "at least one bucket incorrect"
            )
        fields["answer"] = answers if isinstance(raw_answer, list) else answers[0]
        for line_field in ("why", "cite"):
            if "\n" in fields[line_field]:
                raise LessonError(
                    f"{ctx}: sort card '{fields['key']}' '{line_field}' must be one line"
                )
        if len(fields["why"]) > SORT_WHY_MAX_CHARS:
            raise LessonError(
                f"{ctx}: sort card '{fields['key']}' 'why' is {len(fields['why'])} characters; "
                f"keep it to {SORT_WHY_MAX_CHARS} so its feedback fits at 800x480"
            )
        cards.append(fields)
    return cards


def _parse_field_instrument(data: dict, ctx: str) -> str | None:
    """Validate an optional `field_instrument:` key naming a command-backed /field row."""
    raw = data.get("field_instrument")
    if raw in (None, ""):
        return None
    if not isinstance(raw, str) or raw.strip() not in COMMAND_SOURCES:
        known = ", ".join(sorted(COMMAND_SOURCES))
        raise LessonError(
            f"{ctx}: unknown field_instrument {raw!r} — must be a command-backed /field "
            f"instrument ({known})"
        )
    return raw.strip()


def _parse_visuals(
    data: dict,
    required_stages: tuple[str, ...],
    hardware: list,
    panels: list,
    recordings: dict[str, str],
    ctx: str,
) -> dict[str, str]:
    """Validate an optional `visuals:` mapping of stage name -> known visual id."""
    if "visuals" not in data or data["visuals"] is None:
        return {}
    raw = data["visuals"]
    if not isinstance(raw, dict):
        raise LessonError(f"{ctx}: 'visuals' must be a mapping of stage to visual id")
    visuals: dict[str, str] = {}
    for stage, visual_id in raw.items():
        if not isinstance(stage, str) or stage not in required_stages:
            raise LessonError(f"{ctx}: visual stage {stage!r} is not a stage of this lesson")
        if not isinstance(visual_id, str) or visual_id not in KNOWN_VISUALS:
            known = ", ".join(KNOWN_VISUALS)
            raise LessonError(
                f"{ctx}: unknown visual {visual_id!r} for stage '{stage}' (known: {known})"
            )
        figure = STAGE_FIGURES.get(visual_id)
        if figure is not None:
            if stage not in STAGE_FIGURE_STAGES:
                allowed = ", ".join(sorted(STAGE_FIGURE_STAGES))
                raise LessonError(
                    f"{ctx}: visual stage {stage!r} is not allowed (allowed: {allowed})"
                )
            if figure["kind"] == "recording":
                ref = recordings.get(stage, "")
                prefix = "static:lesson-recordings/"
                basename = ref.removeprefix(prefix) if ref.startswith(prefix) else ""
                if (not basename or "/" in basename or "\\" in basename
                        or basename in (".", "..")):
                    raise LessonError(
                        f"{ctx}: recording visual {visual_id!r} on stage {stage!r} requires a "
                        f"matching 'static:lesson-recordings/<file>' row in recordings"
                    )
        else:
            if stage not in VISUAL_STAGES:
                allowed = ", ".join(VISUAL_STAGES)
                raise LessonError(
                    f"{ctx}: visual stage {stage!r} is not allowed (allowed: {allowed})"
                )
            if stage == "demo" and (hardware or panels):
                raise LessonError(
                    f"{ctx}: 'demo' visual is only allowed on lessons without hardware or panels"
                )
        visuals[stage] = visual_id
    return visuals


def _cue_fits_two_lines(text: str) -> bool:
    """Whether a single-line cue wraps into at most two lines of 35 characters."""
    lines = textwrap.wrap(
        text,
        width=CUE_LINE_WIDTH,
        break_long_words=False,
        break_on_hyphens=False,
    )
    return 1 <= len(lines) <= CUE_MAX_LINES and all(len(line) <= CUE_LINE_WIDTH for line in lines)


def _step_shows_waterfall(
    hardware: list,
    stage: str,
    panels: list,
    recordings: dict[str, str],
    visuals: dict[str, str],
) -> bool:
    """True when `stage` shows the RTL-SDR waterfall (alone or with overlay panels)."""
    if "rtl-sdr" not in hardware:
        return False
    if any(panel not in OVERLAY_PANELS for panel in panels):
        return False
    return stage not in recordings and stage not in visuals


def _step_shows_worked_scope_13(
    lesson_id: int | None,
    hardware: list,
    stage: str,
    panels: list,
    recordings: dict[str, str],
    visuals: dict[str, str],
) -> bool:
    """True when `stage` shows lesson 13's worked ADS-B scope."""
    return (
        lesson_id == 13
        and "rtl-sdr" in hardware
        and ADSB_PANEL in panels
        and stage not in recordings
        and stage not in visuals
    )


def _parse_cues(
    data: dict,
    required_stages: tuple[str, ...],
    hardware: list,
    panels: list,
    recordings: dict[str, str],
    visuals: dict[str, str],
    lesson_id: int | None,
    requires_tx: bool,
    ctx: str,
) -> dict[str, dict[str, str]]:
    """Validate optional `cues:` mapping for demo, try, operate and observe.

    Supported on waterfall steps (alone or with one of gain, provenance or ppm) without the antenna
    notice, and on lesson 13's worked ADS-B scope (picture only). Each value is a mapping with one
    or both of `picture` and `controls`, each a non-empty single line of at most two lines of 35
    characters. A plain text value means `picture`.
    """
    if "cues" not in data:
        return {}
    raw = data["cues"]
    if not isinstance(raw, dict):
        raise LessonError(f"{ctx}: 'cues' must be a mapping")
    if not raw:
        raise LessonError(f"{ctx}: 'cues' must not be empty")
    has_antenna_notice = bool(
        notice_for(lesson=SimpleNamespace(requires_tx=requires_tx, panels=panels, id=lesson_id))
    )
    overlay_panels = [panel for panel in panels if panel in OVERLAY_PANELS]
    cues: dict[str, dict[str, str]] = {}
    for stage, entry in raw.items():
        if not isinstance(stage, str) or stage not in INSTRUMENT_STAGES:
            raise LessonError(
                f"{ctx}: cues key {stage!r} is not supported — "
                "only demo, try, operate and observe may carry cues"
            )
        if stage not in required_stages:
            raise LessonError(
                f"{ctx}: cues[{stage!r}] is not a step of this lesson type"
            )
        if not hardware:
            raise LessonError(
                f"{ctx}: cues[{stage!r}] requires a step with an instrument"
            )
        if has_antenna_notice:
            raise LessonError(
                f"{ctx}: cues[{stage!r}] is not supported on a lesson that carries the "
                "antenna notice"
            )
        if len(overlay_panels) > 1:
            joined = ", ".join(overlay_panels)
            raise LessonError(
                f"{ctx}: cues[{stage!r}] allows at most one overlay panel "
                f"(gain, provenance or ppm), got: {joined}"
            )
        is_waterfall = _step_shows_waterfall(hardware, stage, panels, recordings, visuals)
        is_scope_13 = _step_shows_worked_scope_13(
            lesson_id, hardware, stage, panels, recordings, visuals
        )
        if not (is_waterfall or is_scope_13):
            raise LessonError(
                f"{ctx}: cues[{stage!r}] is only supported on a waterfall step "
                "(alone or with gain, provenance or ppm) or lesson 13's worked scope"
            )
        if isinstance(entry, str):
            mapping = {"picture": entry}
        elif isinstance(entry, dict):
            if not entry:
                raise LessonError(f"{ctx}: cues[{stage!r}] must not be empty")
            mapping = entry
        else:
            raise LessonError(
                f"{ctx}: cues[{stage!r}] must be text or a mapping of picture/controls"
            )
        parsed: dict[str, str] = {}
        for mode, text in mapping.items():
            if not isinstance(mode, str) or mode not in CUE_MODES:
                raise LessonError(
                    f"{ctx}: cues[{stage!r}] has unsupported key {mode!r} — "
                    "use 'picture' or 'controls'"
                )
            if mode == "controls":
                if stage == "demo":
                    raise LessonError(f"{ctx}: cues['demo'] cannot carry 'controls'")
                if not is_waterfall:
                    raise LessonError(
                        f"{ctx}: cues[{stage!r}]['controls'] is not allowed on a step that "
                        "shows a worked example"
                    )
            if not isinstance(text, str):
                raise LessonError(f"{ctx}: cues[{stage!r}][{mode!r}] must be non-empty text")
            cleaned = text.strip()
            if not cleaned:
                raise LessonError(f"{ctx}: cues[{stage!r}][{mode!r}] must be non-empty text")
            if "\n" in cleaned:
                raise LessonError(f"{ctx}: cues[{stage!r}][{mode!r}] must be a single line")
            if not _cue_fits_two_lines(cleaned):
                raise LessonError(
                    f"{ctx}: cues[{stage!r}][{mode!r}] exceeds "
                    f"{CUE_MAX_LINES} lines of {CUE_LINE_WIDTH} characters"
                )
            parsed[mode] = cleaned
        cues[stage] = parsed
    return cues


def _stage_heading(
    stage: str,
    *,
    needs_hardware: bool,
    kit_only: bool,
    field_instrument: str | None,
) -> str:
    """Default display heading for `stage`, matching console.html's HEADINGS."""
    if stage == "frame":
        return "The setup"
    if stage == "demo":
        return "Watch it happen" if needs_hardware else "The idea"
    if stage == "try":
        return "Your turn" if needs_hardware else "Think it through"
    if stage == "predict":
        return "Predict first"
    if stage == "operate":
        if kit_only:
            return "Operate the kit"
        if needs_hardware or field_instrument:
            return "Operate the radio"
        return "Try it in hand"
    if stage == "observe":
        return "Observe"
    if stage == "explain":
        return "What happened" if needs_hardware else "Why it holds"
    return "Check"


def _split_stage_text(
    raw_text: str,
    stage: str,
    default_heading: str,
    ctx: str,
) -> list[tuple[str, str, bool]] | None:
    """Split a stage's raw text on `## ` heading lines into `(heading, body, explicit)` tuples.

    Returns None when no line begins with `## `. Raises LessonError naming the lesson on an
    empty heading or empty screen body.
    """
    lines = raw_text.splitlines()
    for line in lines:
        if _INLINE_SCREEN_HEADING_RE.search(line):
            raise LessonError(
                f"{ctx}: stage '{stage}' has '## ' in the middle of a line — "
                "use '|-' instead of '>-' so headings keep their own lines"
            )
    if not any(line.startswith("## ") for line in lines):
        return None

    parts: list[tuple[str, str, bool]] = []
    seen_heading = False
    current_heading = ""
    current_lines: list[str] = []

    for line in lines:
        if line.startswith("## "):
            heading = line[3:].strip()
            if not heading:
                raise LessonError(f"{ctx}: stage '{stage}' has an empty screen heading")
            if seen_heading:
                body = "\n".join(current_lines).strip()
                if not body:
                    raise LessonError(
                        f"{ctx}: stage '{stage}' screen '{current_heading}' has empty text"
                    )
                parts.append((current_heading, body, True))
            else:
                leading = "\n".join(current_lines).strip()
                if leading:
                    parts.append((default_heading, leading, False))
            seen_heading = True
            current_heading = heading
            current_lines = []
        else:
            current_lines.append(line)

    body = "\n".join(current_lines).strip()
    if not body:
        raise LessonError(f"{ctx}: stage '{stage}' screen '{current_heading}' has empty text")
    parts.append((current_heading, body, True))
    return parts


def _parse_screens(
    raw_stages: dict,
    stages: dict[str, str],
    required_stages: tuple[str, ...],
    *,
    concept: str,
    hardware: list,
    field_instrument: str | None,
    visuals: dict[str, str],
    cues: dict[str, dict[str, str]],
    check: dict | None,
    ctx: str,
) -> tuple[Screen, ...]:
    """Build the ordered screen list for a lesson that asks for screens (`## ` or `cues`).

    Returns an empty tuple when no stage splits with `## ` and `cues` is empty so unsplit
    lessons continue rendering through the unchanged legacy path.
    """
    needs_hardware = bool(hardware)
    kit_only = needs_hardware and not field_instrument and "rtl-sdr" not in hardware
    splits: dict[str, list[tuple[str, str, bool]] | None] = {}

    for stage in required_stages:
        default_heading = _stage_heading(
            stage,
            needs_hardware=needs_hardware,
            kit_only=kit_only,
            field_instrument=field_instrument,
        )
        lead_heading = (
            "What you are about to see"
            if (stage == "demo" and stage in cues)
            else default_heading
        )
        parts = _split_stage_text(str(raw_stages[stage]), stage, lead_heading, ctx)
        if parts is not None:
            has_instrument = (
                stage in INSTRUMENT_STAGES
                and (needs_hardware or (stage == "operate" and field_instrument is not None))
            )
            if has_instrument and stage not in cues:
                raise LessonError(
                    f"{ctx}: stage '{stage}' has an instrument and cannot be split with '## '"
                )
            if stage == COMMIT_STAGE:
                question_indices = [
                    idx for idx, (heading, _, explicit) in enumerate(parts)
                    if explicit and heading == "Question"
                ]
                if not question_indices:
                    raise LessonError(
                        f"{ctx}: split 'predict' must end with a '## Question' screen"
                    )
                if len(question_indices) > 1:
                    raise LessonError(
                        f"{ctx}: split 'predict' may have only one '## Question' screen"
                    )
                if question_indices[0] != len(parts) - 1:
                    raise LessonError(
                        f"{ctx}: '## Question' must be the last screen of 'predict'"
                    )
        splits[stage] = parts

    if not cues and all(parts is None for parts in splits.values()):
        return ()

    built: list[Screen] = []

    def add(
        step: str,
        kind: str,
        heading: str,
        text: str,
        *,
        authored_heading: bool = False,
        mode: str | None = None,
    ) -> None:
        built.append(Screen(number=len(built) + 1, step=step, kind=kind,
                            heading=heading, text=text, authored_heading=authored_heading,
                            mode=mode))

    for stage in required_stages:
        default_heading = _stage_heading(
            stage,
            needs_hardware=needs_hardware,
            kit_only=kit_only,
            field_instrument=field_instrument,
        )
        parts = splits[stage]
        if stage in cues:
            stage_cues = cues[stage]
            text_heading = "What you are about to see" if stage == "demo" else default_heading
            if parts is not None:
                for heading, body, explicit in parts:
                    add(stage, "text", heading, body, authored_heading=explicit)
            else:
                add(stage, "text", text_heading, stages[stage])
            if "picture" in stage_cues:
                add(stage, "instrument", default_heading, stage_cues["picture"], mode="picture")
            if "controls" in stage_cues:
                add(stage, "instrument", default_heading, stage_cues["controls"], mode="controls")
        elif stage in INSTRUMENT_STAGES and needs_hardware:
            add(stage, "instrument", default_heading, stages[stage])
        elif stage == COMMIT_STAGE:
            if parts is not None:
                for heading, body, explicit in parts[:-1]:
                    add(COMMIT_STAGE, "text", heading, body, authored_heading=explicit)
                q_heading, q_body, q_explicit = parts[-1]
                add(COMMIT_STAGE, "question", q_heading, q_body, authored_heading=q_explicit)
            else:
                add(COMMIT_STAGE, "question", default_heading, stages[COMMIT_STAGE])
        elif stage == "explain":
            if parts is not None:
                first_heading, first_body, first_explicit = parts[0]
                add("explain", "result", first_heading, first_body,
                    authored_heading=first_explicit)
                for heading, body, explicit in parts[1:]:
                    add("explain", "text", heading, body, authored_heading=explicit)
            else:
                add("explain", "result", default_heading, stages["explain"])
            add("explain", "takeaway", "Takeaway", concept)
        else:
            has_visual = stage in visuals
            if parts is not None:
                for idx, (heading, body, explicit) in enumerate(parts):
                    kind = "picture" if (idx == 0 and has_visual) else "text"
                    add(stage, kind, heading, body, authored_heading=explicit)
            else:
                kind = "picture" if has_visual else "text"
                add(stage, kind, default_heading, stages[stage])

    if check is not None:
        add(CHECK_STAGE, "check", "Check", check["prompt"])

    return tuple(built)


def parse_lesson(data: dict) -> Lesson:
    """Turn parsed YAML into a Lesson, refusing anything half-defined.

    Validation is strict on purpose. A pack that loads with a missing stage would fail
    silently in front of a learner, mid-lesson, which is the worst place to discover it.
    """
    ctx = f"lesson {data.get('id', '?')}"

    # A pack's type fixes which stages it must define. An absent or blank type means a
    # consolidation pack — the four-stage shape that predates intro lessons — so older
    # packs keep loading unchanged; an unrecognised type is a typo worth catching now.
    lesson_type = data.get("type") or DEFAULT_TYPE
    if lesson_type not in REQUIRED_STAGES:
        known = ", ".join(sorted(REQUIRED_STAGES))
        raise LessonError(f"{ctx}: unknown lesson type '{lesson_type}' (known: {known})")
    required = REQUIRED_STAGES[lesson_type]

    stages_in = _require(data, "stages", ctx)
    if not isinstance(stages_in, dict):
        raise LessonError(f"{ctx}: 'stages' must be a mapping")
    # Every stage this type requires must be present and non-empty. The teaching loop is
    # the lesson: a pack missing Predict would hand the learner the answer before they
    # committed to a guess, which is the one thing the whole console is built to prevent.
    for stage in required:
        if stage not in stages_in or not str(stages_in[stage]).strip():
            raise LessonError(f"{ctx}: stage '{stage}' is required and must be non-empty")

    # Hints are ordered least to most revealing, so their being a *list* is load-bearing
    # rather than incidental — the order is the gradual release.
    hints = data.get("hints", [])
    if not isinstance(hints, list):
        raise LessonError(f"{ctx}: 'hints' must be a list (tiered, least to most revealing)")

    # Panels are console machinery, so the console must recognise every name a pack
    # asks for — checked at load, which is the last moment before a learner sees it.
    panels = data.get("panels", [])
    if not isinstance(panels, list):
        raise LessonError(f"{ctx}: 'panels' must be a list")
    for name in panels:
        if name not in KNOWN_PANELS:
            raise LessonError(f"{ctx}: unknown panel '{name}' — the console has no such panel")
    instruments = [name for name in panels if name in INSTRUMENT_PANELS]
    if instruments and len(panels) > 1:
        raise LessonError(
            f"{ctx}: the '{instruments[0]}' panel is an instrument that replaces the waterfall, so "
            "it cannot be combined with another instrument or the overlay panels "
            "(gain/provenance/ppm)")

    # Choices are the keyboard-free predict options a pack may carry: one tappable chip per
    # entry, each a {key, label}. The key is what the commit records, the label is what the
    # learner reads. Optional — a pack without them renders no chips — but when present every
    # entry needs both, or a chip would be unlabelled or its tap unrecordable.
    choices_in = data.get("choices", [])
    if not isinstance(choices_in, list):
        raise LessonError(f"{ctx}: 'choices' must be a list of predict options")
    choices = []
    for choice in choices_in:
        raw_key = choice.get("key") if isinstance(choice, dict) else None
        raw_label = choice.get("label") if isinstance(choice, dict) else None
        # YAML 1.1 parses bare yes/no/true/false/on/off as booleans, so an unquoted choice word
        # (`key: yes`) arrives here as a Python bool, not a string. str()-coercing it would yield a
        # "True"/"False" chip — a silent wrong label the non-empty check below cannot catch. Refuse
        # the bool and name the fix; a quoted word in the pack stays a string and loads normally.
        for role, value in (("key", raw_key), ("label", raw_label)):
            if isinstance(value, bool):
                raise LessonError(
                    f'{ctx}: predict choice {role} {value!r} is a YAML boolean — quote it in the '
                    f'pack (e.g. {role}: "yes") so it stays text, not True/False'
                )
        key = str(raw_key).strip() if raw_key is not None else ""
        label = str(raw_label).strip() if raw_label is not None else ""
        if not key or not label:
            raise LessonError(f"{ctx}: each predict choice needs a non-empty 'key' and 'label'")
        choices.append({"key": key, "label": label})

    answer, verdict = _parse_answer(data, choices, ctx)

    hardware = list(data.get("hardware", []))
    predict_kind = data.get("predict_kind") or ("instrument" if hardware else "knowledge")
    if predict_kind not in REVEAL_LABELS:
        known = ", ".join(sorted(REVEAL_LABELS))
        raise LessonError(f"{ctx}: unknown predict_kind '{predict_kind}' (known: {known})")

    check = _parse_check(data, ctx)
    stage_names = required + ((CHECK_STAGE,) if check else ())
    recordings = _parse_recordings(data, stage_names, ctx)
    visuals = _parse_visuals(data, required, hardware, panels, recordings, ctx)
    raw_id = data.get("id")
    lesson_id: int | None = None
    if isinstance(raw_id, int) and not isinstance(raw_id, bool):
        lesson_id = raw_id
    elif isinstance(raw_id, str):
        try:
            lesson_id = int(raw_id.strip())
        except ValueError:
            lesson_id = None
    requires_tx = bool(data.get("requires_tx", False))
    cues = _parse_cues(
        data, required, hardware, panels, recordings, visuals, lesson_id, requires_tx, ctx
    )
    field_instrument = _parse_field_instrument(data, ctx)
    concept = str(_require(data, "concept", ctx))
    stages = {stage: str(stages_in[stage]).strip() for stage in required}
    screens = _parse_screens(
        stages_in,
        stages,
        required,
        concept=concept,
        hardware=hardware,
        field_instrument=field_instrument,
        visuals=visuals,
        cues=cues,
        check=check,
        ctx=ctx,
    )

    # Optional fields default to empty rather than None so the templates can iterate them
    # without guarding every one, and a pack can omit what it does not use. Only the stages
    # this type requires are carried onto the Lesson; any extra keys in the pack are dropped.
    return Lesson(
        id=int(_require(data, "id", ctx)),
        slug=str(_require(data, "slug", ctx)),
        title=str(_require(data, "title", ctx)),
        concept=concept,
        type=lesson_type,
        requires_tx=bool(data.get("requires_tx", False)),
        hardware=hardware,
        stages=stages,
        hints=list(hints),
        quiz=list(data.get("quiz", [])),
        artifact=str(data.get("artifact", "")),
        panels=list(panels),
        choices=choices,
        tune=_parse_tune(data, ctx),
        answer=answer,
        verdict=verdict,
        check=check,
        predict_kind=predict_kind,
        sort=_parse_sort(data, ctx),
        band_map=_parse_band_map(data, ctx),
        field_instrument=field_instrument,
        carries_radio_state=_parse_carries_radio_state(data, ctx),
        sweep_gain=_parse_sweep_gain(data, ctx),
        recordings=recordings,
        visuals=visuals,
        cues=cues,
        screens=screens,
    )


def load_lesson_file(path: Path) -> Lesson:
    """Load and validate a single lesson pack from disk."""
    with open(path, "r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise LessonError(f"{path}: top-level YAML must be a mapping")
    return parse_lesson(data)


def load_lessons(pack_dir) -> dict:
    """Load every *.yaml pack in a directory, keyed by lesson id."""
    pack_dir = Path(pack_dir)
    lessons: dict = {}
    for path in sorted(pack_dir.glob("*.yaml")):
        lesson = load_lesson_file(path)
        for hw in lesson.hardware:
            if hw not in KNOWN_HARDWARE:
                known = ", ".join(KNOWN_HARDWARE)
                raise LessonError(
                    f"lesson {lesson.id}: unknown hardware {hw!r} (known: {known})"
                )
        if lesson.id in lessons:
            raise LessonError(f"duplicate lesson id {lesson.id} in {path}")
        lessons[lesson.id] = lesson
    return lessons
