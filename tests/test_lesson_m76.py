# ABOUTME: Unit and end-to-end tests for Lesson 76 "Keep a reading" (Unit 16).
# ABOUTME: Covers saved record vs count/rack LOG, zone A save, USB live reads, and fallback routes.

from __future__ import annotations

import re
import time
from contextlib import closing
from html import unescape
from pathlib import Path

import pytest
import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lessons
from sigint101.progress import PREDICTION, PREDICTION_AFTER_REVEAL, Progress
from tests.test_lesson_m41 import _assert_ordered, _check_teaching_order, _client, _page
from tests.test_lesson_m73 import (
    PACK_DIR,
    check_common_pack_contracts,
    drive_lesson_through_routes,
    learner_texts,
    visible_stage,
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

_NOTE_KEEPS_REASON_RE = re.compile(
    r"\bnote\b[^.?!]*\b(?:of|keeps?|records?)\b[^.?!]*\breason\b",
    re.I,
)
_READABLE_REASON_RE = re.compile(
    r"\b(?:read|open)\b[^.?!]*\b(?:later|tomorrow|after (?:a )?restart)\b",
    re.I,
)
_COUNT_NO_REASON_RE = re.compile(
    r"\bcount\b[^.?!]*\b(?:does\s+not\s+keep|has\s+no)\b[^.?!]*\breason\b",
    re.I,
)
_RACK_LOG_SEPARATE_RE = re.compile(
    r"\brack\s+log\b[^.?!]*\brecon's\s+(?:own\s+)?radio\b"
    r"|\brecon's\s+log\b[^.?!]*\bown\s+radio\b",
    re.I,
)
_FALSE_KEY_CLAIMS_RE = re.compile(
    r"\bscreen\s+count\s+keeps\s+(?:the\s+)?(?:match\s+)?reason\b"
    r"|\brack\s+log\s+(?:stores?|keeps?|shows?)\s+(?:the\s+)?handheld(?:'s)?\s+"
    r"(?:saved\s+)?(?:sessions?|history|records?)\b"
    r"|\b(?:read|open|browse)\s+(?:the\s+)?saved\s+(?:match\s+)?(?:history|sessions?|records?)\s+"
    r"(?:on\s+(?:the\s+)?(?:handheld|screen)|over\s+USB)\b"
    r"|\b(?:screen|USB)\s+(?:shows?|lists?|reads?)\s+(?:the\s+)?saved\s+"
    r"(?:match\s+)?(?:history|sessions?|records?)\b",
    re.I,
)


def _check_m76_saved_record_key(concept: str, explain: str, verdict: str) -> list[str]:
    issues = []
    combined = " ".join((concept, explain, verdict))
    if not all(_NOTE_KEEPS_REASON_RE.search(text) and _READABLE_REASON_RE.search(text)
               for text in (concept, explain, verdict)):
        issues.append("concept, explain and verdict must teach a reason note readable later")
    if not (_COUNT_NO_REASON_RE.search(explain) and _COUNT_NO_REASON_RE.search(verdict)):
        issues.append("explain and verdict must state a screen count does not keep the reason")
    if not (_RACK_LOG_SEPARATE_RE.search(explain) and _RACK_LOG_SEPARATE_RE.search(verdict)):
        issues.append("explain and verdict must distinguish the Recon's rack LOG as its own radio")
    if _FALSE_KEY_CLAIMS_RE.search(combined):
        issues.append("falsely presents an inaccessible handheld history as readable")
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
        "A note of the match reason keeps the clue in a record you can open later.",
        "A screen count does not keep the match reason. A note keeps the reason and is something "
        "you can read later. The rack LOG shows the latest reading logged by the Recon's radio.",
        "A note of the reason can still be read after restart. A count has no reason, and the "
        "rack log is from the Recon's own radio.",
    )
    reworded = (
        "The note records the reason so you can read it tomorrow.",
        "A screen count has no reason. A note records the reason you saw where you can open it "
        "later. The Recon's LOG only keeps readings from its own radio.",
        "Read the note of the reason tomorrow. The count has no reason and the rack log is from "
        "the Recon's radio.",
    )
    assert _check_m76_saved_record_key(*fair) == []
    assert _check_m76_saved_record_key(*reworded) == []
    assert _check_m76_saved_record_key(
        fair[0],
        "A screen count keeps the match reason and the rack LOG stores the handheld's history.",
        "A screen count keeps the reason.",
    )
    false_history = _check_m76_saved_record_key(
        fair[0], fair[1] + " Open the saved match history on screen.", fair[2],
    )
    assert "falsely presents an inaccessible handheld history as readable" in false_history
    save_only = "Save the session instead. " + fair[2].split(". ", 1)[1]
    issues = _check_m76_saved_record_key(fair[0], fair[1], save_only)
    assert "concept, explain and verdict must teach a reason note readable later" in issues

    lesson = read_pack()
    raw = read_raw()

    assert lesson.id == 76
    assert lesson.slug == "keep-handheld-reading"
    assert lesson.title == "Keep a reading"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == REQUIRED_STAGES["consolidation"]
    _check_teaching_order(73, 76)
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.needs_hardware is False
    assert lesson.hardware_badges == []

    check_common_pack_contracts(lesson, raw, allow_comrade_in_frame=False)

    _assert_ordered("L76 Predict", lesson.stages["predict"], "handheld match reason is visible",
                    "before a restart", "read tomorrow", "find that reason")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("count-note", "Note of the count"),
        ("rack-only-log", "Log on the Recon"),
        ("reason-note", "Note of the reason"),
    ]
    assert lesson.answer == ("reason-note",)
    assert [c["key"] for c in lesson.choices].index(lesson.answer[0]) == 2
    _assert_ordered("L76 concept", lesson.concept, "note of the match reason",
                    "record you can open later")
    _assert_ordered("L76 Explain", lesson.stages["explain"],
                    "A screen count does not keep the match reason",
                    "finished save keeps the session through a restart", "USB reads live matches",
                    "A note keeps the reason", "rack LOG", "the Recon's radio")
    _assert_ordered("L76 verdict", lesson.verdict, "A note of the reason", "after restart",
                    "count has no reason", "rack log", "the Recon's own radio")

    issues = _check_m76_saved_record_key(lesson.concept, lesson.stages["explain"], lesson.verdict)
    assert issues == [], f"L76 saved-record key issues: {issues}"

    html = _console(
        lesson=lesson,
        current_stage="operate",
        prediction_committed=True,
        predict_choices=lesson.choices,
        committed_choice="reason-note",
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


# Old item data is fixed even after the shipped packs change.
_REVISED_ITEMS = {
    44: (
        "intro",
        (("same", "They always match"), ("differ", "They might differ"),
         ("close", "They match nearby")),
        "differ",
        ("extra-shifts-slot", "primary-keeps-slot", "distance-sets-slot"),
        "primary-keeps-slot",
    ),
    75: (
        "consolidation",
        (("match-only", "Always match"), ("may-differ", "May differ"),
         ("differ-only", "Always differ")),
        "may-differ",
        ("two-new-cameras", "two-new-matches", "same-row-intact"),
        "two-new-matches",
    ),
    76: (
        "consolidation",
        (("live-count", "Live screen count"), ("recon-log", "Log on the Recon"),
         ("saved-record", "Saved match record")),
        "saved-record",
        ("count-note", "rack-only-log", "reason-note"),
        "reason-note",
    ),
}


@pytest.mark.parametrize("lesson_id,kind,old_key", [
    pytest.param(lesson_id, kind, key, id=f"{lesson_id}-{kind}-{key}")
    for lesson_id, (_, choices, _, _, _) in _REVISED_ITEMS.items()
    for kind in (PREDICTION, PREDICTION_AFTER_REVEAL)
    for key, _ in choices
])
def test_revised_predict_keys_archive_old_calls_without_losing_completion(
    tmp_path, lesson_id, kind, old_key,
):
    lesson_type, old_choices, old_answer, expected_keys, current_answer = _REVISED_ITEMS[lesson_id]
    lesson = load_lessons(PACK_DIR)[lesson_id]
    actual_keys = tuple(c["key"] for c in lesson.choices)
    assert actual_keys == expected_keys, f"L{lesson_id} revised Predict keys"
    assert lesson.answer == (current_answer,)
    assert lesson.type == lesson_type and lesson.stage_order == REQUIRED_STAGES[lesson_type]
    _check_teaching_order(41, 43, 44, 73, 74, 75, 76)

    old_packs = tmp_path / "old-packs"
    old_packs.mkdir()
    pack = next(PACK_DIR.glob(f"{lesson_id}-*.yaml"))
    old_raw = _read_raw(pack, lesson_id)
    old_raw.update(
        choices=[{"key": key, "label": label} for key, label in old_choices],
        answer=[old_answer],
    )
    old_yaml = yaml.safe_dump(old_raw, allow_unicode=True)
    (old_packs / pack.name).write_text(old_yaml, encoding="utf-8")

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    saved_at = time.time()
    completed_at = saved_at + 1
    archived_at = saved_at + 2
    old_correct = old_key == old_answer
    late = kind == PREDICTION_AFTER_REVEAL
    route = f"/lesson/{lesson_id}"
    with closing(Progress(data_dir / "progress.db")) as progress:
        outcome = progress.record_prediction(
            lesson_id, old_key, correct=old_correct, exposure_unverified=late,
            clock=lambda: saved_at,
        )
        assert outcome["after_reveal"] is late
        progress.mark_completed(lesson_id, clock=lambda: completed_at)
        completed = progress.get(lesson_id)
        assert completed.pop("prediction") == (None if late else old_key)

    with _client(data_dir, pack_dir=old_packs, clock=lambda: completed_at) as old:
        active = old.app.state.progress
        old_pack = old.app.state.lessons[lesson_id]
        assert [(c["key"], c["label"]) for c in old_pack.choices] == list(old_choices)
        assert old_pack.answer == (old_answer,)
        assert active.retired_answers() == []
        latest = active.get_latest_prediction(lesson_id)
        assert (latest["choice"], latest["correct"], latest["after_reveal"]) == (
            old_key, old_correct, late,
        )
        assert f'value="{old_key}"' in _section(_page(old, route), "predict")

    def check_startup(client):
        active = client.app.state.progress
        assert active.retired_answers() == [{
            "lesson_id": lesson_id, "kind": kind, "body": old_key, "correct": int(old_correct),
            "updated": saved_at, "archived": archived_at,
        }], f"L{lesson_id} startup archive must preserve {kind} {old_key!r}"
        assert active.get(lesson_id) == {**completed, "prediction": None}
        assert active.get_prediction(lesson_id) is None
        assert active.get_correct(lesson_id) is None
        assert active.get_latest_prediction(lesson_id) is None
        assert not active.has_any_response(lesson_id)

    with _client(data_dir, clock=lambda: archived_at) as updated:
        check_startup(updated)
        html = _page(updated, route)
        assert 'data-prediction-committed="0"' in html
        controls = re.findall(r'name="prediction" value="([^"]+)"', _section(html, "predict"))
        assert tuple(controls) == expected_keys
        explain = updated.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": "explain"})
        assert explain.status_code == 200 and explain.json()["recorded"] is True
        html = _page(updated, route)
        assert visible_stage(html) == "explain"
        assert "No prediction logged" in _section(html, "explain")
        assert "data-complete" in _section(html, "explain")

    with _client(data_dir, clock=lambda: archived_at + 1) as restarted:
        check_startup(restarted)
        predict = restarted.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": "predict"})
        assert predict.status_code == 200 and predict.json()["recorded"] is True
        assert visible_stage(_page(restarted, route)) == "predict"
        commit = restarted.post(
            f"/api/predict?lesson_id={lesson_id}", data={"prediction": current_answer},
        )
        assert commit.status_code == 303 and commit.headers["location"] == route
        html = _page(restarted, route)
        assert visible_stage(html) == lesson.sealed_stages[0]
        assert 'data-prediction-committed="1"' in html
        label = next(c["label"] for c in lesson.choices if c["key"] == current_answer)
        assert f"<b>{label}</b>" in unescape(_section(html, "explain"))
        active = restarted.app.state.progress
        latest = active.get_latest_prediction(lesson_id)
        assert (latest["choice"], latest["correct"], latest["after_reveal"]) == (
            current_answer, True, True,
        )
        assert active.get_prediction(lesson_id) is None
        assert active.get(lesson_id)["completed"] == 1
