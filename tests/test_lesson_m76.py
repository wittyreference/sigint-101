# ABOUTME: Unit and end-to-end tests for Lesson 76 "Keep a reading" (Unit 16).
# ABOUTME: Covers saved record vs count/rack LOG, zone A save, USB live reads, and fallback routes.

from __future__ import annotations

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES
from tests.test_lesson_m73 import (
    PACK_DIR,
    check_common_pack_contracts,
    drive_lesson_through_routes,
    learner_texts,
)
from tests.test_lesson_m73 import read_pack as _read_pack
from tests.test_lesson_m73 import read_raw as _read_raw
from tests.test_templates import _console, _section

PACK = PACK_DIR / "76-keep-handheld-reading.yaml"

# Documented bench reference baselines (not measurements of an installed device).
CORE2_SAVE_ZONE = "A"
CORE2_SAVE_LABEL = "Save"
CORE2_SAVE_STORAGE = "internal SPIFFS"
CORE2_SAVE_SESSIONS = ("current", "previous")
CORE2_SAVE_SURVIVES_RESTART = "after a finished save"
CORE2_SCREEN_HISTORY_LIST = False
CORE2_USB_READ_KIND = "live matches"
CORE2_SAVED_SESSION_OPEN_PATH = (
    "no documented on-screen or USB saved-session reader in the public Core2 port"
)


def read_pack(pack: Path = PACK, lesson_id: int = 76):
    return _read_pack(pack, lesson_id)


def read_raw(pack: Path = PACK, lesson_id: int = 76) -> dict:
    return _read_raw(pack, lesson_id)


__all__ = ["PACK_DIR", "PACK", "read_pack", "read_raw", "learner_texts"]


# --- semantic validators (paired fair rewordings vs false claims) -----------------------------

_SAVED_KEEPS_REASON_RE = re.compile(
    r"\bsaved\s+(?:match\s+)?record\b[^.?!]*\b(?:keep|keeps)\b[^.?!]*\b(?:reason|why)\b",
    re.I,
)
_COUNT_NO_REASON_RE = re.compile(
    r"\bscreen\s+count\b[^.?!]*\b(?:does\s+not\s+keep|has\s+no)\b[^.?!]*\breason\b",
    re.I,
)
_RACK_LOG_SEPARATE_RE = re.compile(
    r"\brack\s+log\b[^.?!]*\brecon's\s+radio\b|\brecon's\s+log\b[^.?!]*\bown\s+radio\b",
    re.I,
)
_FALSE_KEY_CLAIMS_RE = re.compile(
    r"\bscreen\s+count\s+keeps\s+(?:the\s+)?(?:match\s+)?reason\b"
    r"|\brack\s+log\s+(?:stores?|keeps?|shows?)\s+(?:the\s+)?handheld(?:'s)?\s+"
    r"(?:saved\s+)?(?:sessions?|history|records?)\b",
    re.I,
)


def _check_m76_saved_record_key(concept: str, explain: str, verdict: str) -> list[str]:
    issues = []
    combined = " ".join((concept, explain, verdict))
    if not (_SAVED_KEEPS_REASON_RE.search(concept) and _SAVED_KEEPS_REASON_RE.search(verdict)):
        issues.append("concept and verdict must state a saved record can keep the reason")
    if not (_COUNT_NO_REASON_RE.search(explain) and _COUNT_NO_REASON_RE.search(verdict)):
        issues.append("explain and verdict must state a screen count does not keep the reason")
    if not (_RACK_LOG_SEPARATE_RE.search(explain) and _RACK_LOG_SEPARATE_RE.search(verdict)):
        issues.append("explain and verdict must distinguish the Recon's rack LOG as its own radio")
    if _FALSE_KEY_CLAIMS_RE.search(combined):
        issues.append("falsely credits screen count or rack LOG with handheld match history")
    return issues


_SAVE_ZONE_A_RE = re.compile(
    r"\btouch\s+zone\s+A\s*\(Save\)|\bzone\s+A\b[^.?!]*\bSave\b",
    re.I,
)
_INTERNAL_CURRENT_PREVIOUS_RE = re.compile(
    r"\b(?:this|current)\s+session\b[^.?!]*\bprevious\b[^.?!]*\binternal\s+memory\b"
    r"[^.?!]*\bnot\s+on\s+the\s+card\b",
    re.I,
)
_NO_SCREEN_HISTORY_RE = re.compile(
    r"\bno\s+history\s+list\s+on\s+screen\b|\bscreen\b[^.?!]*\bno\s+history\s+list\b",
    re.I,
)
_USB_LIVE_NOT_SAVED_RE = re.compile(
    r"\busb\b[^.?!]*\blive\s+matches\b[^.?!]*\bnot\s+saved\s+sessions\b",
    re.I,
)
_SURVIVES_FINISHED_SAVE_RE = re.compile(
    r"\bfinished\s+save\b[^.?!]*\b(?:through|across|after)\s+a\s+restart\b",
    re.I,
)
_FALSE_STORAGE_OR_USB_RE = re.compile(
    r"\bsaves?\s+(?:to|on)\s+(?:the\s+)?(?:micro)?sd\s+card\b"
    r"|\bopen\s+(?:the\s+)?history\s+list\s+on\s+screen\b"
    r"|\busb\s+(?:reads?|pulls?|opens?)\s+saved\s+sessions?\b"
    r"|\btouch\s+zone\s+[bc]\s*\(save\)",
    re.I,
)


def _check_m76_storage_and_usb(operate: str, observe: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((operate, observe, explain))
    if not _SAVE_ZONE_A_RE.search(operate):
        issues.append("operate must name touch zone A (Save) directly")
    if not _INTERNAL_CURRENT_PREVIOUS_RE.search(observe):
        issues.append(
            "observe must state internal memory keeps current and previous session, not the card"
        )
    if not _NO_SCREEN_HISTORY_RE.search(observe):
        issues.append("observe must state public firmware shows no history list on screen")
    if not _USB_LIVE_NOT_SAVED_RE.search(observe):
        issues.append("observe must state USB reads live matches, not saved sessions")
    if not _SURVIVES_FINISHED_SAVE_RE.search(explain):
        issues.append("explain must tie restart persistence to a finished save")
    if _FALSE_STORAGE_OR_USB_RE.search(combined):
        issues.append("falsely claims card save, on-screen history list, or USB saved-session read")
    return issues


_HEDGE_OR_GUIDE_HUNT_RE = re.compile(
    r"\bif\s+your\s+firmware\s+guide\s+names\s+a\s+save\b"
    r"|\bprinted\s+guide\b|\bfirmware\s+guide\b|\bseller\s+or\s+firmware\s+project\s+page\b"
    r"|\bnotes\s+view\b",
    re.I,
)
_COURSE_WRITE_OR_BAD_STORAGE_RE = re.compile(
    r"\bcourse\s+(?:saves?|writes?)\s+(?:to\s+)?(?:the\s+)?handheld\b"
    r"|\btap\s+save\s+on\s+the\s+recon\b"
    r"|\bsaved\s+on\s+the\s+(?:micro)?sd\s+card\b"
    r"|\bsaved\s+in\s+the\s+rack\s+log\b",
    re.I,
)


def _check_m76_optional_and_no_hedge(operate: str, observe: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((operate, observe, explain))
    if not _SAVE_ZONE_A_RE.search(operate):
        issues.append("operate must name touch zone A (Save) on the handheld")
    if not re.search(r"\bquiet,\s*dark\s+or\s+absent\b[^.?!]*\bnext\s+step\b", operate, re.I):
        issues.append("operate must offer Next step when quiet, dark or absent")
    if not (
        re.search(r"\bnote\b", operate, re.I)
        and re.search(r"\buse\s+your\s+note\b[^.?!]*\bor\s+tap\s+next\s+step\b", observe, re.I)
    ):
        issues.append("operate and observe must offer an explicit note or Next step fallback")
    if _HEDGE_OR_GUIDE_HUNT_RE.search(combined):
        issues.append("hedges Save or sends the learner on a firmware/printed guide hunt")
    if _COURSE_WRITE_OR_BAD_STORAGE_RE.search(combined):
        issues.append("claims a course write to the handheld or card/rack storage")
    return issues


# --- tests ------------------------------------------------------------------------------------


def test_saved_record_key_matches_explain():
    fair = (
        "A count reports how many. A saved record can keep why the handheld matched.",
        "A screen count does not keep the match reason. The rack LOG shows the latest reading "
        "logged by the Recon's radio, if it has one.",
        "A saved match record can keep the reason. A screen count has no reason, and the Recon's "
        "log is from its own radio.",
    )
    assert _check_m76_saved_record_key(*fair) == []
    assert _check_m76_saved_record_key(
        fair[0],
        "A screen count keeps the match reason and the rack LOG stores the handheld's history.",
        "A screen count keeps the reason.",
    )

    lesson = read_pack()
    raw = read_raw()

    assert lesson.id == 76
    assert lesson.slug == "keep-handheld-reading"
    assert lesson.title == "Keep a reading"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == REQUIRED_STAGES["consolidation"]
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.needs_hardware is False
    assert lesson.hardware_badges == []

    check_common_pack_contracts(lesson, raw, allow_comrade_in_frame=False)

    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("live-count", "Live screen count"),
        ("recon-log", "Log on the Recon"),
        ("saved-record", "Saved match record"),
    ]
    assert lesson.answer == ("saved-record",)
    assert [c["key"] for c in lesson.choices].index(lesson.answer[0]) == 2

    issues = _check_m76_saved_record_key(lesson.concept, lesson.stages["explain"], lesson.verdict)
    assert issues == [], f"L76 saved-record key issues: {issues}"

    html = _console(
        lesson=lesson,
        current_stage="operate",
        prediction_committed=True,
        predict_choices=lesson.choices,
        committed_choice="saved-record",
    )
    for forbidden in ("<canvas", "data-flock-panel", "DEVICES HIDDEN", "stage-panel--instrument"):
        assert forbidden not in html
    assert ">Try it in hand</h1>" in _section(html, "operate")
    assert ">Check your call</h1>" in _section(html, "observe")
    assert ">Why it holds</h1>" in _section(html, "explain")


def test_internal_save_is_not_card_or_logbook_history():
    fair_op = "Tap touch zone A (Save) to save the session."
    fair_obs = (
        "The public firmware keeps this session with the previous one in the handheld's internal "
        "memory, not on the card. It shows no history list on screen. A computer on USB reads "
        "live matches, not saved sessions."
    )
    fair_exp = "A finished save keeps the session through a restart."
    assert _check_m76_storage_and_usb(fair_op, fair_obs, fair_exp) == []
    assert _check_m76_storage_and_usb(
        "Tap touch zone B (Save) to save to the microSD card.",
        "Open the history list on screen or let USB read saved sessions.",
        fair_exp,
    )

    lesson = read_pack()
    raw = read_raw()
    issues = _check_m76_storage_and_usb(
        lesson.stages["operate"],
        lesson.stages["observe"],
        lesson.stages["explain"],
    )
    assert issues == [], f"L76 storage/USB issues: {issues}"

    # Documented bench reference baselines match raw non-learner firmware source metadata.
    assert CORE2_SAVE_ZONE == "A"
    assert CORE2_SAVE_LABEL == "Save"
    assert CORE2_SAVE_SURVIVES_RESTART == "after a finished save"
    assert CORE2_SCREEN_HISTORY_LIST is False
    assert CORE2_SAVED_SESSION_OPEN_PATH.startswith("no documented on-screen or USB")
    source_titles = " | ".join(entry["title"] for entry in raw["sources"])
    assert f"touch zone {CORE2_SAVE_ZONE.lower()} saves" in source_titles.lower()
    assert CORE2_SAVE_STORAGE.lower() in source_titles.lower()
    for session_kind in CORE2_SAVE_SESSIONS:
        assert session_kind in source_titles.lower()
    assert CORE2_USB_READ_KIND in source_titles.lower()


def test_save_is_device_side_only_and_optional():
    fair_op = (
        "Tap touch zone A (Save) to save the session. You can also note its time and clue. "
        "If the handheld is quiet, dark or absent, tap Next step."
    )
    fair_obs = "Use your note to check the reason later, or tap Next step."
    fair_exp = "A note keeps the reason you saw."
    assert _check_m76_optional_and_no_hedge(fair_op, fair_obs, fair_exp) == []
    assert _check_m76_optional_and_no_hedge(
        "If your firmware guide names a Save button, tap Save on the Recon to write to the "
        "handheld.",
        "Use the printed guide in the kit to open records saved on the microSD card.",
        "Records are saved in the rack LOG.",
    )

    lesson = read_pack()
    issues = _check_m76_optional_and_no_hedge(
        lesson.stages["operate"],
        lesson.stages["observe"],
        lesson.stages["explain"],
    )
    assert issues == [], f"L76 optional/no-hedge issues: {issues}"


def test_no_guide_or_handheld_has_an_explicit_fallback(tmp_path):
    lesson = drive_lesson_through_routes(tmp_path, 76, choice_key=None, case_name="skip")
    assert "guide" not in lesson.stages["operate"].lower()
    assert "guide" not in lesson.stages["observe"].lower()
    assert re.search(r"\bquiet,\s*dark\s+or\s+absent\b[^.?!]*\bnext\s+step\b",
                     lesson.stages["operate"], re.I)
    assert re.search(r"\bnote\b[^.?!]*\bor\s+tap\s+next\s+step\b", lesson.stages["observe"], re.I)

    for choice in lesson.choices:
        drive_lesson_through_routes(
            tmp_path,
            76,
            choice_key=choice["key"],
            case_name=f"chip-{choice['key']}",
        )
