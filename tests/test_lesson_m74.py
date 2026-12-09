# ABOUTME: Unit and end-to-end tests for Lesson 74 "Read the alert" (Unit 16).
# ABOUTME: Covers single-match outputs, count vs camera count, conditional BLE/outputs, and routes.

from __future__ import annotations

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES
from tests.test_lesson_m41 import _assert_ordered, _check_teaching_order
from tests.test_lesson_m73 import (
    PACK_DIR,
    check_common_pack_contracts,
    drive_lesson_through_routes,
    learner_texts,
)
from tests.test_lesson_m73 import read_pack as _read_pack
from tests.test_lesson_m73 import read_raw as _read_raw
from tests.test_templates import _console, _section

PACK = PACK_DIR / "74-read-handheld-alert.yaml"

# Documented bench reference baselines (not measurements of an installed device).
CORE2_SEARCH_FIELDS = ("channel", "mode name", "detection count", "uptime", "recent activity")
CORE2_ALERT_REASON = "match reason"
CORE2_ALERT_OUTPUTS = ("screen", "sound", "buzz")
CORE2_SOUND_DEFAULT = "not documented; firmware-dependent"
CORE2_VIBRATION_DEFAULT = "not documented; firmware-dependent"
CORE2_BLE_TARGET = "m5stack-core2-aws-ble"
CORE2_COUNT_BEHAVIOUR = "repeated matches can group into one record"
CORE2_WIFI_BAND_GHZ = 2.4


def read_pack(pack: Path = PACK, lesson_id: int = 74):
    return _read_pack(pack, lesson_id)


def read_raw(pack: Path = PACK, lesson_id: int = 74) -> dict:
    return _read_raw(pack, lesson_id)


# Exported per shared helper contract.
__all__ = ["PACK_DIR", "PACK", "read_pack", "read_raw", "learner_texts"]


# --- semantic validators (paired fair rewordings vs false claims) -----------------------------

_SINGLE_MATCH_THREE_OUT_RE = re.compile(
    r"\b(?:one|same)\s+(?:wi-?fi\s+)?(?:match|alert)\b",
    re.I,
)
_FALSE_CUE_COUNT_RE = re.compile(
    r"\b(?:two|three)\s+(?:separate|distinct)\s+(?:readings|matches|detections|cameras)\b"
    r"|\bscreen(?:,\s*(?:chirp|sound))?\s+and\s+buzz\s+(?:are|report|count as)\s+(?:two|three)\b",
    re.I,
)


def _check_m74_single_match_outputs(predict: str, explain: str, verdict: str) -> list[str]:
    issues = []
    for label, pattern in (
        ("screen", r"\bscreen\b"),
        ("match reason", r"\bmatch\s+reason\b"),
        ("sound off", r"\b(?:sound|audio)\s+(?:is\s+)?(?:off|muted|disabled)\b"),
        ("buzz", r"\bbuzz(?:es|ing)?\b"),
    ):
        if not re.search(pattern, predict, re.I):
            issues.append(f"predict missing output cue: {label}")
    if not _SINGLE_MATCH_THREE_OUT_RE.search(predict):
        issues.append("predict must tie all cues to one hypothetical alert")
    for output in CORE2_ALERT_OUTPUTS:
        if not re.search(rf"\b{re.escape(output)}\b", explain, re.I):
            issues.append(f"explain missing alert output: {output}")
    if not re.search(r"\b(?:same\s+match|one\s+(?:radio\s+)?match|one\s+reading)\b", explain, re.I):
        issues.append("explain must tie outputs to the same match")
    if not re.search(r"\bone\s+(?:radio\s+)?match\b[^.?!]*\bscreen\s+and\s+buzz\b"
                     r"|\bscreen\s+and\s+buzz\b[^.?!]*\bone\s+(?:radio\s+)?match\b", verdict, re.I):
        issues.append("verdict must tie screen and buzz to one match")
    if not re.search(r"\b(?:sound off|muting (?:sound|audio))\b[^.?!]*\b(?:only|just)\b"
                     r"[^.?!]*\b(?:removes?|drops?)\b[^.?!]*\bcue\b", verdict, re.I):
        issues.append("verdict must explain that sound off only removes a cue")
    if _FALSE_CUE_COUNT_RE.search(" ".join((predict, explain, verdict))):
        issues.append("falsely counts output cues as separate matches")
    return issues


_GROUPED_COUNT_RE = re.compile(
    r"\bcount\b[^.?!]*\bgroup\b[^.?!]*\brepeated\s+matches\b"
    r"|\brepeated\s+matches\b[^.?!]*\bgroup\b[^.?!]*\bone\s+record\b",
    re.I,
)
_NOT_CAMERA_COUNT_RE = re.compile(
    r"\b(?:match\s+count|count|it)\b[^.?!]*\bnot\s+a\s+camera\s+count\b",
    re.I,
)
_SCORE_NOT_ID_RE = re.compile(
    r"\b(?:high\s+)?score\b[^.?!]*\bfits?\s+(?:the\s+)?rules\b[^.?!]*"
    r"\bnot\b[^.?!]*\bidentif(?:y|ies)\s+a\s+camera\b",
    re.I,
)
_QUIET_UNKNOWN_RE = re.compile(
    r"\bquiet\s+screen\b[^.?!]*\b(?:presence\s+of\s+a\s+camera\s+unknown|"
    r"does\s+not\s+prove\s+no\s+camera|leaves?\b[^.?!]*\bunknown)\b",
    re.I,
)
_FALSE_CAMERA_CERTAINTY_RE = re.compile(
    r"\beach\s+count\s+(?:is|means|equals)\s+one\s+camera\b"
    r"|\bhigh\s+score\s+(?:proves|confirms|identifies)\s+a\s+camera\b"
    r"|\bquiet\s+screen\s+(?:means|proves)\s+no\s+camera\b",
    re.I,
)


def _check_m74_count_and_epistemics(concept: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((concept, explain))
    if not _GROUPED_COUNT_RE.search(explain):
        issues.append("explain must note repeated matches can group into one record")
    if not (_NOT_CAMERA_COUNT_RE.search(concept) and _NOT_CAMERA_COUNT_RE.search(explain)):
        issues.append("concept and explain must state a count is not a camera count")
    if not _SCORE_NOT_ID_RE.search(explain):
        issues.append("explain must state a high score fits rules, not camera identification")
    if not _QUIET_UNKNOWN_RE.search(explain):
        issues.append("explain must state a quiet screen leaves camera presence unknown")
    if _FALSE_CAMERA_CERTAINTY_RE.search(combined):
        issues.append("falsely equates count, score or quiet screen with camera certainty")
    return issues


_WIFI_24_NOT_5_RE = re.compile(
    r"\b2\.4\s*ghz\b[^.?!]*\bwi-?fi\b[^.?!]*\bnot\s+5\s*ghz\b",
    re.I,
)
_CONDITIONAL_BLE_RE = re.compile(
    r"\bfirmware\s+with\s+bluetooth\s+low\s+energy\s*\(ble\)\s+can\b"
    r"|\bdepending\s+on\s+firmware\b[^.?!]*\bble\b",
    re.I,
)
_SUB_ALERT_THRESHOLD_RE = re.compile(
    r"\bmatches\b[^.?!]*\bbelow\b[^.?!]*\bscore\b[^.?!]*\balert\b",
    re.I,
)
_CONDITIONAL_OUTPUTS_RE = re.compile(
    r"\bdepending\s+on\s+firmware\b[^.?!]*\bsound\b[^.?!]*\bbuzz\b"
    r"|\bsound\s+and\s+buzz\b[^.?!]*\bdepend\s+on\s+firmware\b",
    re.I,
)
_FALSE_DEFAULTS_OR_BAND_RE = re.compile(
    r"\bchecks?\s+(?:both\s+)?2\.4\s*(?:and|&)\s*5\s*ghz\b"
    r"|\bevery\s+(?:handheld|core2|firmware)\s+(?:always\s+)?(?:scans?|runs?)\s+ble\b"
    r"|\bsound\s+and\s+(?:buzz|vibration)\s+(?:are|stay)\s+on\s+by\s+default\b",
    re.I,
)


def _check_m74_conditional_scope(operate: str, observe: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((operate, observe, explain))
    if not _WIFI_24_NOT_5_RE.search(explain):
        issues.append("explain must scope Wi-Fi scanning to 2.4 GHz, not 5 GHz")
    if not _CONDITIONAL_BLE_RE.search(explain):
        issues.append("explain must keep BLE support conditional on firmware")
    if not _SUB_ALERT_THRESHOLD_RE.search(explain):
        issues.append("explain must note some matches stay below the alert score threshold")
    if not _CONDITIONAL_OUTPUTS_RE.search(explain):
        issues.append("explain must keep sound and buzz firmware-dependent")
    if not re.search(r"\bsearch\s+screen\b", operate, re.I):
        issues.append("operate must name the search screen state")
    if not re.search(r"\bmatch\s+reason\b", operate, re.I):
        issues.append("operate must check for a match reason when an alert appears")
    if not re.search(r"\bany\s+sound\s+or\s+buzz\b", operate, re.I):
        issues.append("operate must keep noticed sound or buzz conditional")
    if not (
        re.search(r"\bshows?\s+why\b|\bdisplayed\s+reason\b", observe, re.I)
        and re.search(r"\bshows?\s+no\s+reason\b", observe, re.I)
        and re.search(r"\bsearch\s+screen\s+without\s+an\s+alert\b", observe, re.I)
        and re.search(r"\bdark\s+or\s+absent\b", observe, re.I)
    ):
        issues.append(
            "observe must distinguish search without alert, displayed reason, no reason, and dark"
        )
    if _FALSE_DEFAULTS_OR_BAND_RE.search(combined):
        issues.append("falsely claims 5 GHz scanning, universal BLE or default sound/vibration")
    return issues


# --- tests ------------------------------------------------------------------------------------


def test_one_match_can_drive_three_alert_outputs():
    # Prove semantic validator both directions before loading the pack.
    fair = (
        "The screen shows a match reason and the handheld buzzes for the same alert. Sound is off.",
        "Depending on firmware, sound and buzz can accompany the same match shown on screen.",
        "One match drove the screen and buzz. Turning sound off only removes a cue.",
    )
    reworded = (
        "Audio is muted. One alert shows its match reason on screen and makes the unit buzz.",
        fair[1],
        "The screen and buzz came from one radio match. Muting sound just drops the audible cue.",
    )
    assert _check_m74_single_match_outputs(*fair) == []
    assert _check_m74_single_match_outputs(*reworded) == []
    assert "falsely counts output cues as separate matches" in _check_m74_single_match_outputs(
        fair[0], fair[1], fair[2] + " The screen and buzz count as two separate matches.")
    assert "predict missing output cue: sound off" in _check_m74_single_match_outputs(
        fair[0].replace("Sound is off", "It chirps"), *fair[1:])
    assert "predict missing output cue: match reason" in _check_m74_single_match_outputs(
        fair[0].replace("a match reason", "a warning"), *fair[1:])

    lesson = read_pack()
    raw = read_raw()

    assert lesson.id == 74
    assert lesson.slug == "read-handheld-alert"
    assert lesson.title == "Read the alert"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == REQUIRED_STAGES["consolidation"]
    _check_teaching_order(73, 74)
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.needs_hardware is False
    assert lesson.hardware_badges == []

    check_common_pack_contracts(lesson, raw, allow_comrade_in_frame=False)

    _assert_ordered("L74 Predict", lesson.stages["predict"], "match reason", "buzzes", "same alert",
                    "Sound is off", "How many matches")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("one-reading", "One match"),
        ("two-readings", "Two matches"),
        ("three-readings", "Three matches"),
    ]
    assert lesson.answer == ("one-reading",)
    assert [c["key"] for c in lesson.choices].index(lesson.answer[0]) == 0
    _assert_ordered("L74 verdict", lesson.verdict, "One match", "screen and buzz",
                    "sound off only removes a cue")

    issues = _check_m74_single_match_outputs(
        lesson.stages["predict"],
        lesson.stages["explain"],
        lesson.verdict,
    )
    assert issues == [], f"L74 alert output issues: {issues}"
    assert CORE2_ALERT_REASON in lesson.stages["predict"].lower()

    html = _console(
        lesson=lesson,
        current_stage="operate",
        prediction_committed=True,
        predict_choices=lesson.choices,
        committed_choice="one-reading",
    )
    for forbidden in ("<canvas", "data-flock-panel", "DEVICES HIDDEN", "stage-panel--instrument"):
        assert forbidden not in html
    assert ">Try it in hand</h1>" in _section(html, "operate")
    assert ">Check your call</h1>" in _section(html, "observe")
    assert ">Why it holds</h1>" in _section(html, "explain")


def test_count_is_not_a_camera_count():
    fair_concept = "A match count is not a camera count."
    fair_explain = (
        "A count may group repeated matches into one record. It is not a camera count. "
        "A high score means a clue fits the rules, not that it identifies a camera. "
        "A quiet screen leaves the presence of a camera unknown."
    )
    assert _check_m74_count_and_epistemics(fair_concept, fair_explain) == []
    assert _check_m74_count_and_epistemics(
        "Each count is one camera.",
        "A high score proves a camera is nearby and a quiet screen proves no camera is there.",
    )

    lesson = read_pack()
    assert CORE2_COUNT_BEHAVIOUR == "repeated matches can group into one record"
    issues = _check_m74_count_and_epistemics(lesson.concept, lesson.stages["explain"])
    assert issues == [], f"L74 count/epistemic issues: {issues}"


def test_ble_and_alert_outputs_are_conditional():
    fair_op = (
        "Read its search screen for a count label and check a match reason. "
        "Notice any sound or buzz."
    )
    fair_obs = (
        "Read the reason if the screen shows why it matched. If an alert shows no reason, note "
        "that. A search screen without an alert and a dark or absent handheld are different states."
    )
    fair_exp = (
        "Depending on firmware, sound and buzz can accompany the same match on screen. "
        "It checks 2.4 GHz Wi-Fi, not 5 GHz. Firmware with Bluetooth Low Energy (BLE) can also "
        "match broadcast names. Some matches stay below the score needed for an alert."
    )
    assert _check_m74_conditional_scope(fair_op, fair_obs, fair_exp) == []
    assert _check_m74_conditional_scope(
        fair_op,
        fair_obs,
        "It checks both 2.4 and 5 GHz Wi-Fi. Every handheld always scans BLE and sound and "
        "vibration are on by default.",
    )

    lesson = read_pack()
    raw = read_raw()
    issues = _check_m74_conditional_scope(
        lesson.stages["operate"],
        lesson.stages["observe"],
        lesson.stages["explain"],
    )
    assert issues == [], f"L74 conditional scope issues: {issues}"

    # Documented bench baselines align with raw non-learner display/firmware source metadata.
    assert CORE2_SOUND_DEFAULT == "not documented; firmware-dependent"
    assert CORE2_VIBRATION_DEFAULT == "not documented; firmware-dependent"
    assert CORE2_WIFI_BAND_GHZ == 2.4
    source_titles = " | ".join(entry["title"] for entry in raw["sources"])
    for field in CORE2_SEARCH_FIELDS:
        assert field in source_titles.lower(), f"missing search field {field!r} in source metadata"
    assert CORE2_BLE_TARGET in source_titles
    assert f"{CORE2_WIFI_BAND_GHZ} GHz" in source_titles
    assert "sub-alert" in source_titles.lower()
    assert "aggregate" in source_titles.lower()


def test_quiet_and_absent_paths_continue(tmp_path):
    lesson = drive_lesson_through_routes(tmp_path, 74, choice_key=None, case_name="skip")
    assert re.search(
        r"\bno\s+alert\b[^.?!]*\bdark\s+or\s+absent\b[^.?!]*\bnext\s+step\b",
        lesson.stages["operate"],
        re.I,
    )
    assert re.search(r"\bnext\s+step\b", lesson.stages["observe"], re.I)

    for choice in lesson.choices:
        drive_lesson_through_routes(
            tmp_path,
            74,
            choice_key=choice["key"],
            case_name=f"chip-{choice['key']}",
        )
