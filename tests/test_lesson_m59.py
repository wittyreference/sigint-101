# ABOUTME: Contract and claim tests for Lesson 59 ("Programming With CHIRP").
# ABOUTME: Guards text-intro shape, backup loop, UV-5R/5RM/Plus models, fallback, and sources.

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_answers import VERDICT_MAX_CHARS
from tests.test_lesson_reading_load import (
    EXPLAIN_MAX_WORDS,
    NARRATION_MAX_WORDS,
    _check_unsealed_copy,
)
from tests.test_voice import _learner_texts

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "59-baofeng-chirp.yaml"
FRAME_MAX_WORDS = 141

CHIRP_MODELS = ("UV-5R", "5RM", "UV-5RM Plus")
PLUS_DRIVER_COMMIT = "4f2aab8f"  # provenance reference, not a provisioned pin
CABLE = "two-pin (K1) USB serial"
EXAMPLE_ROW = "1 CALL2M 146.520 FM Low"

_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)

# --- claim helper (read-first backup loop, backup scope, read-back compare) ------------------

_ORDERED_LOOP_RE = re.compile(
    r"\bdownload\b.*?\bsave\b[^.?!]*\.img\b.*?\bedit\s+a\s+copy\b.*?"
    r"\bupload\b[^.?!]*\bsame\s+radio\b.*?\b(?:download\s+again|fresh\s+(?:download|read))\b.*?"
    r"\bcompare\b",
    re.I | re.S,
)
_BACKUP_SCOPE_RE = re.compile(
    r"\bcurrent\s+supported\s+channels\s+and\s+settings\b"
    r"|\bcurrent\s+(?:channels\s+and\s+settings|supported\s+settings)\b",
    re.I,
)
_NO_FACTORY_RESET_RE = re.compile(
    r"\b(?:does\s+not|never|not\s+a)\b[^.?!]*\b(?:reset\s+to\s+factory|factory\s+reset)\b",
    re.I,
)
_NO_FIRMWARE_BACKUP_RE = re.compile(
    r"\b(?:does\s+not|never|not)\b[^.?!]*\b(?:saves?|backs?\s*up)\s+firmware\b"
    r"|\bnot\s+a\b[^.?!]*\bfirmware\s+backup\b",
    re.I,
)
_NO_ALIGNMENT_PROMISE_RE = re.compile(
    r"\b(?:does\s+not|never|not)\b[^.?!]*\bguarantee\b[^.?!]*\b(?:factory\s+alignment|calibration)\b",
    re.I,
)
_SENTENCE_NEGATION_RE = re.compile(r"\b(?:does\s+not|doesn't|never|not(?:\s+a)?)\b", re.I)
_FACTORY_RESET_DEFECT_RE = re.compile(
    r"\b(?:restores?\s+factory\s+settings|acts?\s+as\s+a\s+factory\s+reset"
    r"|resets?\s+(?:the\s+radio\s+)?to\s+factory)\b",
    re.I,
)
_FIRMWARE_BACKUP_DEFECT_RE = re.compile(
    r"\b(?:backs?\s+up|saves?)\s+(?:the\s+)?(?:radio(?:'s)?\s+)?firmware\b",
    re.I,
)
_ALIGNMENT_PROMISE_DEFECT_RE = re.compile(
    r"\bguarantees?\s+(?:restoring\s+|that\s+you\s+can\s+restore\s+)?"
    r"(?:factory\s+alignment|calibration)\b",
    re.I,
)
_IN_MEMORY_TABLE_DEFECT_RE = re.compile(
    r"\bcheck(?:ing)?\s+(?:only\s+)?the\s+(?:old\s+)?in-memory\s+table\b"
    r"|\bno\s+need\s+to\s+download\s+again\b",
    re.I,
)


def _has_unnegated_claim(text: str, pattern: re.Pattern[str]) -> bool:
    for clause in re.split(r"[.!?;]+", text):
        match = pattern.search(clause)
        if match and not _SENTENCE_NEGATION_RE.search(clause[: match.start()]):
            return True
    return False


def _check_m59_backup_loop(*, observe: str, explain: str, full: str) -> list[str]:
    issues: list[str] = []
    if not _ORDERED_LOOP_RE.search(observe):
        issues.append(
            "observe must teach ordered download -> save .img -> edit copy -> upload same radio "
            "-> download again -> compare"
        )
    if not _BACKUP_SCOPE_RE.search(explain):
        issues.append("explain must scope .img backup to current supported channels and settings")
    if not _NO_FACTORY_RESET_RE.search(explain):
        issues.append("explain must clarify .img backup is not a factory reset")
    if not _NO_FIRMWARE_BACKUP_RE.search(explain):
        issues.append("explain must clarify .img backup does not save firmware")
    if not _NO_ALIGNMENT_PROMISE_RE.search(explain):
        issues.append("explain must clarify .img backup does not guarantee factory alignment")
    if _has_unnegated_claim(full, _FACTORY_RESET_DEFECT_RE):
        issues.append("copy must not promise .img backup restores factory settings")
    if _has_unnegated_claim(full, _FIRMWARE_BACKUP_DEFECT_RE):
        issues.append("copy must not claim .img backup saves firmware")
    if _has_unnegated_claim(full, _ALIGNMENT_PROMISE_DEFECT_RE):
        issues.append("copy must not promise guaranteed restoration of factory alignment")
    if _IN_MEMORY_TABLE_DEFECT_RE.search(full):
        issues.append(
            "copy must not verify against the old in-memory table instead of a fresh read"
        )
    return issues


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 59 pack ({PACK.name}): must teach Programming With CHIRP"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), (
        f"missing Lesson 59 pack ({PACK.name}): must cite CHIRP beginner guide and drivers"
    )
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def test_m59_pack_is_a_valid_text_intro_lesson():
    lesson = _load_pack()
    assert lesson.id == 59
    assert lesson.slug == "baofeng-chirp"
    assert lesson.title == "Programming With CHIRP"
    assert lesson.type == "intro"
    assert lesson.stage_order == (*REQUIRED_STAGES["intro"], "check")
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.tune is None
    assert lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"

    assert len(lesson.stages["frame"].split()) <= FRAME_MAX_WORDS
    assert len(lesson.stages["explain"].split()) <= EXPLAIN_MAX_WORDS
    for stage in ("demo", "try", "observe"):
        assert len(lesson.stages[stage].split()) <= NARRATION_MAX_WORDS, stage

    keys = [c["key"] for c in lesson.choices]
    assert keys == ["download-again", "reset-all", "upload-img"]
    assert lesson.answer == ("upload-img",)
    assert keys.index(lesson.answer[0]) == 2  # position C
    assert (
        lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= VERDICT_MAX_CHARS
    )

    assert lesson.check is not None
    check_keys = [c["key"] for c in lesson.check["choices"]]
    assert check_keys == ["same-img", "uv5r-model", "own-model"]
    assert lesson.check["answer"] == "own-model"
    assert check_keys.index(lesson.check["answer"]) == 2  # position C
    for choice in lesson.check["choices"]:
        assert choice["why"].strip() and "\n" not in choice["why"]

    for field, text in _learner_texts(lesson):
        assert _check_unsealed_copy(text) == [], f"unsealed copy violation in {field}"
        assert not _LOCKOUT_RE.search(text), f"lockout phrasing in {field}: {text!r}"


def test_m59_enforces_read_first_backup_scope_and_read_back_compare():
    good_a = {
        "observe": (
            "Download the radio, save an untouched .img backup, then edit a copy. Upload to the "
            "same radio. Download again and compare the two lists."
        ),
        "explain": (
            "The .img backup holds the radio's current supported channels and settings. It does "
            "not reset to factory settings, save firmware or guarantee factory alignment."
        ),
    }
    good_a["full"] = " ".join(good_a.values())
    assert _check_m59_backup_loop(**good_a) == []

    good_b = {
        "observe": (
            "First download current rows, save the original .img file, edit a copy, upload back "
            "to the same radio, and take a fresh download to compare both tables."
        ),
        "explain": (
            "That image keeps your current channels and settings. It is not a factory reset, "
            "never backs up firmware, and does not guarantee restoring factory alignment."
        ),
    }
    good_b["full"] = " ".join(good_b.values())
    assert _check_m59_backup_loop(**good_b) == []

    def _mutate(**changes):
        case = dict(good_a)
        case.update(changes)
        case["full"] = case["observe"] + " " + case["explain"]
        return _check_m59_backup_loop(**case)

    assert any("ordered download" in i for i in _mutate(
        observe="Edit a copy first, upload to the same radio, then save a .img."
    ))
    assert any("in-memory table" in i for i in _mutate(
        observe=good_a["observe"] + " Checking the old in-memory table is enough."
    ))
    assert any("factory settings" in i for i in _mutate(
        explain=good_a["explain"] + " Uploading it restores factory settings."
    ))
    assert any("saves firmware" in i for i in _mutate(
        explain=good_a["explain"] + " The .img file backs up the radio's firmware."
    ))
    assert any("factory alignment" in i for i in _mutate(
        explain=good_a["explain"] + " It guarantees restoring factory alignment."
    ))

    lesson = _load_pack()
    # The factory-reset distractor is an offered action, not a claim about the backup.
    full_text = "\n".join(
        text for field, text in _learner_texts(lesson) if field != "choice:reset-all"
    )
    issues = _check_m59_backup_loop(
        observe=lesson.stages["observe"],
        explain=lesson.stages["explain"],
        full=full_text,
    )
    assert issues == [], f"Lesson 59 backup-loop claim issues: {issues}"
    assert lesson.stages["explain"].startswith(
        "Upload that file: it is the .img you downloaded and saved before any edit."
    )


def test_m59_distinguishes_uv5r_5rm_and_plus_models_and_keeps_fallback():
    lesson = _load_pack()
    full_text = "\n".join(text for _, text in _learner_texts(lesson))

    assert CABLE in lesson.concept
    demo = lesson.stages["demo"]
    try_text = lesson.stages["try"]
    observe = lesson.stages["observe"]
    explain = lesson.stages["explain"]

    assert re.search(r"\bradio\s+off\b[^.?!]*\bseat\b[^.?!]*\bK1\b", demo, re.I)
    assert re.search(r"\bpower\s+off\s+before\s+unplugging\b", demo, re.I)
    assert "CHIRP-next" in demo and "computer" in demo.lower()

    assert "Baofeng" in try_text
    for model in CHIRP_MODELS:
        assert model in try_text, f"missing CHIRP model {model!r} in try"
    assert not re.search(r"\b(?:exit\s+to\s+desktop|reopen\s+SIGINT\s*101)\b", full_text, re.I), (
        "Lesson 59 must not teach a desktop exit/return detour"
    )

    assert re.search(r"\bworked\s+rows\s+in\s+Explain\b", observe, re.I)
    assert f"Saved: {EXAMPLE_ROW}" in explain
    assert f"Read-back: {EXAMPLE_ROW}" in explain


def test_m59_cites_chirp_sources():
    raw = _load_raw()
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "Lesson 59 must declare a non-empty sources list"
    urls: list[str] = []
    for entry in sources:
        assert isinstance(entry, dict)
        assert isinstance(entry.get("title"), str) and entry["title"].strip()
        url = entry.get("url", "")
        assert isinstance(url, str) and url.startswith("https://"), f"non-HTTPS source: {url!r}"
        read_val = entry.get("read")
        assert isinstance(read_val, str), f"source read date must be a quoted ISO string: {entry!r}"
        date.fromisoformat(read_val)
        urls.append(url)

    assert any("chirpmyradio.com" in u and "Beginners_Guide" in u for u in urls), (
        f"missing CHIRP beginner guide source: {urls!r}"
    )
    assert any("uv5r.py" in u for u in urls), f"missing classic UV-5R driver source: {urls!r}"
    assert any("baofeng_uv17Pro.py" in u for u in urls), f"missing 5RM driver source: {urls!r}"
    assert any(PLUS_DRIVER_COMMIT in u and "commit" in u for u in urls), (
        f"missing UV-5RM Plus commit ({PLUS_DRIVER_COMMIT}) source: {urls!r}"
    )
