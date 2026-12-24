# ABOUTME: Contract test over the shipped lesson packs' reading load: the explain fits a short
# ABOUTME: reveal, and narration under a live instrument stays short enough to read while watching.

import re
from pathlib import Path

import pytest
import yaml

from sigint101.lessons import load_lessons

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
LESSONS = load_lessons(PACK_DIR)

# The 800x480 panel holds about 50 words a screen. The explain scrolls, but the 11-02 curriculum
# audit (§6b, U1) found a median of 222 words, four to five screens: the answer, two or three
# lines of why and one line to carry out the door fit in about 120.
EXPLAIN_MAX_WORDS = 120

# An instrument stage's narration reads in a thin band under the live panel while the learner is
# told to watch it: split attention. About 60 words keeps the instruction and drops the lecture.
NARRATION_MAX_WORDS = 60
INSTRUMENT_STAGES = ("demo", "try", "operate", "observe")


def _words(text: str) -> int:
    return len(text.split())


@pytest.mark.parametrize("lesson_id", sorted(LESSONS))
def test_every_explain_fits_a_short_reveal(lesson_id):
    lesson = LESSONS[lesson_id]
    # Keep the original whole-step budget where it fits. Weather and calling
    # now has four separately paced explanations plus the takeaway.
    if lesson_id != 58:
        assert _words(lesson.stages["explain"]) <= EXPLAIN_MAX_WORDS

    parts = [s.text for s in lesson.screens if s.step == "explain"] or [lesson.stages["explain"]]
    for part in parts:
        assert _words(part) <= EXPLAIN_MAX_WORDS, (lesson_id, part)


def _iter_cues(lesson):
    cues = getattr(lesson, "cues", None) or {}
    for stage, entry in cues.items():
        if isinstance(entry, dict):
            for mode, text in entry.items():
                yield f"{stage}:{mode}", text
        else:
            yield stage, entry


@pytest.mark.parametrize("lesson_id", sorted(i for i, lesson in LESSONS.items()
                                             if lesson.needs_hardware))
def test_every_instrument_narration_reads_while_watching(lesson_id):
    lesson = LESSONS[lesson_id]
    # A split step has separately paced screens. Apply the same limit to each one,
    # including every word shown while the instrument is live.
    narration = {
        f"{screen.step}:{screen.number}": screen.text
        for screen in lesson.screens if screen.step in INSTRUMENT_STAGES
    } or {stage: lesson.stages[stage] for stage in INSTRUMENT_STAGES if stage in lesson.stages}
    long = {name: _words(text) for name, text in narration.items()
            if _words(text) > NARRATION_MAX_WORDS}
    long.update({
        f"cue:{label}": _words(text)
        for label, text in _iter_cues(lesson)
        if _words(text) > NARRATION_MAX_WORDS
    })
    assert not long, (
        f"lesson {lesson_id} narration over {NARRATION_MAX_WORDS} words: {long}")


# Never-block copy invariant: lesson packs nudge the learner to predict first, and never claim
# later stages stay hidden or locked until a prediction is submitted.
_SEALED_PROSE_CLAIM = re.compile(
    r"\b(?:stays?|remain[s]?|kept)\s+(?:hidden|locked|sealed)\s+until\b"
    r"|\blocked\s+until\s+you\s+(?:predict|lock|commit|guess)\b"
    r"|\bunlocks?\s+(?:the\s+)?(?:rest|next|later|stages?|reveal|answer)\b"
    r"|\bcan(?:not|'t)\s+(?:see|open|reach|advance|continue)\b[^.?!]*\buntil\s+you\s+"
    r"(?:predict|lock|commit|guess)\b",
    re.I,
)


def _check_unsealed_copy(text: str) -> list[str]:
    return [m.group(0) for m in _SEALED_PROSE_CLAIM.finditer(text)]


@pytest.mark.parametrize("lesson_id", sorted(LESSONS))
def test_no_lesson_pack_claims_stages_stay_hidden_until_prediction(lesson_id):
    lesson = LESSONS[lesson_id]
    texts = [
        lesson.concept,
        lesson.verdict,
        *lesson.stages.values(),
        *(text for _, text in _iter_cues(lesson)),
    ]
    if lesson.check:
        texts.append(lesson.check["prompt"])
        texts.extend(choice["why"] for choice in lesson.check["choices"])
    hits = [hit for text in texts for hit in _check_unsealed_copy(text)]
    assert not hits, f"lesson {lesson_id} claims stages stay hidden/locked until predict: {hits}"


def test_unsealed_copy_claim_guard_rejects_restatements_and_accepts_rewordings():
    defects = [
        "Lock it in — the rest stays hidden until you do.",
        "Later stages remain locked until you commit a guess.",
        "Commit your prediction to unlock the rest of the lesson.",
        "You cannot see the explanation until you predict.",
    ]
    for bad in defects:
        assert _check_unsealed_copy(bad), f"expected defect to fail: {bad!r}"

    fair = [
        "Will its error in kHz be SMALLER, about the SAME, or BIGGER? Lock it in.",
        "Is that legal? Lock it in.",
        "Predict first — it helps the answer stick.",
        "The screen shows no lockouts; step ahead whenever you like.",
    ]
    for good in fair:
        assert _check_unsealed_copy(good) == [], f"expected fair copy to pass: {good!r}"


def _learner_copy(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _learner_copy(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key not in {"answer", "key"}:
                yield from _learner_copy(item)


@pytest.mark.parametrize("lesson_id", [13, 57, 58])
def test_pilot_copy_keeps_the_answer_for_the_question(lesson_id):
    lesson = LESSONS[lesson_id]
    question, = (s for s in lesson.screens if s.kind == "question")
    before = " ".join(f"{s.heading} {s.text}" for s in lesson.screens if s.number < question.number)
    answer, = (c["label"] for c in lesson.choices if c["key"] in lesson.answer)
    assert answer.casefold() not in before.casefold()
    for number in re.findall(r"\d[\d,.]*", answer):
        assert number not in before
    if lesson_id == 13:
        assert not re.search(r"\bB\b|12,?350", before)
    copy = [lesson.title, lesson.concept, lesson.verdict, lesson.stages, lesson.cues,
            lesson.choices, lesson.check]
    assert not re.search(r"\bbright", " ".join(_learner_copy(copy)), re.I)


def _unscoped_bench_power(text):
    for clause in re.split(r"[.!?;()]", text):
        if (re.search(r"\b(?:8|eight)\s*dBm\b", clause, re.IGNORECASE)
                and not re.search(r"\bbench\b", clause, re.IGNORECASE)):
            yield clause.strip()


@pytest.mark.parametrize("pack_name", ["11-lora.yaml", "28-meshtastic.yaml"])
def test_lora_lessons_scope_the_8_dbm_setting_to_bench_setup(pack_name):
    pack = yaml.safe_load((PACK_DIR / pack_name).read_text(encoding="utf-8"))
    fields = ("title", "concept", "stages", "cues", "choices", "verdict", "check")
    unscoped = [clause for text in _learner_copy([pack.get(field) for field in fields])
                for clause in _unscoped_bench_power(text)]
    assert not unscoped, f"8 dBm applies to bench setup: {unscoped}"
