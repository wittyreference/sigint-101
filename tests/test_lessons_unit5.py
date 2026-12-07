# ABOUTME: Contract tests for Unit 5 decode lessons (13-16, 26, 27) under ED21 copy rules: no
# ABOUTME: field-card terms, each program named once, one new term a sentence, one aircraft ID.

import re
from functools import lru_cache
from pathlib import Path

import pytest

from sigint101.lessons import load_lessons

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"

UNIT5_IDS = (13, 14, 15, 16, 26, 27)
STAGE_ORDER = ("frame", "demo", "try", "predict", "observe", "explain")
NARRATION_STAGES = ("frame", "demo", "try", "observe")

CUT_TERMS = ("HDLC", "CRC", "TNC2", "AMBE+2", "IMBE", "mbelib")
PROGRAMS = ("dump1090", "rtl_fm", "multimon-ng", "acarsdec", "rtl_ais", "DSD-FME")
DECODERS = {
    13: "dump1090",
    14: "multimon-ng",
    15: "multimon-ng",
    16: "acarsdec",
    26: "rtl_ais",
    27: "DSD-FME",
}
PROTOCOL_TERMS = (
    "ADS-B",
    "Mode S",
    "APRS",
    "AX.25",
    "POCSAG",
    "FLEX",
    "ACARS",
    "AIS",
    "DMR",
    "P25",
    "AFSK",
    "AFSK1200",
    "GMSK",
    "C4FM",
    "AIVDM",
)
TERMS = PROGRAMS + PROTOCOL_TERMS + CUT_TERMS

AIRCRAFT_ADDRESS_PLACES = ((13, "explain"), (26, "concept"))

# Legal-removal rewrites lessons 15 and 16's explains, so this rule skips them.
PROGRAM_RULE_SKIPS = {(15, "explain"), (16, "explain")}

PROGRAM_WORD_RE = re.compile(r"\bprograms?\b", re.IGNORECASE)
ICAO_HEX_RE = re.compile(r"(?<![\w.+-])ICAO[\s-]+hex(?![\w+-])", re.IGNORECASE)
AIRCRAFT_ADDRESS_RE = re.compile(r"(?<![\w.+-])aircraft\s+address(?![\w+-])", re.IGNORECASE)


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _sentences(text: str) -> list[str]:
    """Collapse whitespace, then split after a full stop, question mark or bang and a space."""
    collapsed = _collapse(text)
    if not collapsed:
        return []
    return [sentence for sentence in re.split(r"(?<=[.?!]) ", collapsed) if sentence]


@lru_cache(maxsize=None)
def _token_pattern(name: str) -> re.Pattern[str]:
    """Match a name case-sensitively as a whole token (trailing '.' allowed)."""
    return re.compile(rf"(?<![\w.+-]){re.escape(name)}(?![\w+-])")


def _has_token(text: str, name: str) -> bool:
    return _token_pattern(name).search(text) is not None


def _ordered_stages(lesson) -> list[tuple[str, str]]:
    """Return a lesson's stages in teaching order (frame through explain, plus any extras)."""
    ordered = [(stage, lesson.stages[stage]) for stage in STAGE_ORDER if stage in lesson.stages]
    extras = [(stage, text) for stage, text in lesson.stages.items() if stage not in STAGE_ORDER]
    return ordered + extras


def _check_fields(lesson) -> list[tuple[str, str]]:
    """Return (where, text) pairs for a lesson's optional check block."""
    if not lesson.check:
        return []
    fields = [("check prompt", lesson.check["prompt"])]
    for choice in lesson.check["choices"]:
        fields.append((f"check {choice['key']} label", choice["label"]))
        fields.append((f"check {choice['key']} why", choice["why"]))
    return fields


def _stage_sentences(lesson) -> list[tuple[str, str]]:
    """Sentences from stages in teaching order (frame to explain), followed by any check."""
    fields = _ordered_stages(lesson) + _check_fields(lesson)
    return [(where, sentence) for where, text in fields for sentence in _sentences(text)]


def _learner_sentences(lesson) -> list[tuple[str, str]]:
    """All learner-facing sentences: title, concept, stages, verdict, chip labels, and check."""
    fields = [("title", lesson.title), ("concept", lesson.concept)]
    fields.extend(_ordered_stages(lesson))
    if lesson.verdict:
        fields.append(("verdict", lesson.verdict))
    for choice in lesson.choices:
        fields.append((f"chip {choice['key']}", choice["label"]))
    fields.extend(_check_fields(lesson))
    return [(where, sentence) for where, text in fields for sentence in _sentences(text)]


@pytest.fixture(scope="module")
def unit5_lessons() -> dict:
    """Load the six Unit 5 decode lessons through the course loader."""
    lessons = load_lessons(PACK_DIR)
    missing = [lesson_id for lesson_id in UNIT5_IDS if lesson_id not in lessons]
    assert not missing, f"Unit 5 lessons missing from lesson_packs/: {missing}"
    return {lesson_id: lessons[lesson_id] for lesson_id in UNIT5_IDS}


def test_u5_lessons_leave_the_field_card_terms_out(unit5_lessons):
    failures = []
    for lesson_id in UNIT5_IDS:
        for where, sentence in _learner_sentences(unit5_lessons[lesson_id]):
            found = [term for term in CUT_TERMS if _has_token(sentence, term)]
            if found:
                failures.append(
                    f"lesson {lesson_id} ({where}): cut term(s) {', '.join(found)} in {sentence!r}"
                )
    assert not failures, "Field-card terms remain in Unit 5 lessons:\n" + "\n".join(failures)


def test_u5_each_program_is_named_once_as_a_program(unit5_lessons):
    failures = []
    for lesson_id in UNIT5_IDS:
        stage_sentences = [
            (where, sentence)
            for where, sentence in _stage_sentences(unit5_lessons[lesson_id])
            if (lesson_id, where) not in PROGRAM_RULE_SKIPS
        ]
        decoder = DECODERS[lesson_id]
        for program in PROGRAMS:
            hits = [
                (where, sentence)
                for where, sentence in stage_sentences
                if _has_token(sentence, program)
            ]
            if len(hits) > 1:
                listed = "; ".join(f"{where}: {sentence!r}" for where, sentence in hits)
                failures.append(
                    f"lesson {lesson_id}: {program!r} named in {len(hits)} sentences "
                    f"(at most 1): {listed}"
                )
            for where, sentence in hits:
                if not PROGRAM_WORD_RE.search(sentence):
                    failures.append(
                        f"lesson {lesson_id} ({where}): names {program!r} without "
                        f"'program'/'programs': {sentence!r}"
                    )
            # The M26 fading pilot does not name its decoder (tests/test_lesson_m26.py).
            if program == decoder and not hits and lesson_id != 26:
                failures.append(
                    f"lesson {lesson_id}: own decoder {program!r} is never named in stages"
                )
    assert not failures, "Unit 5 program naming violations:\n" + "\n".join(failures)


def test_u5_narration_brings_in_one_new_term_a_sentence(unit5_lessons):
    failures = []
    for lesson_id in UNIT5_IDS:
        seen: set[str] = set()
        for stage, text in _ordered_stages(unit5_lessons[lesson_id]):
            for sentence in _sentences(text):
                new_terms = [
                    term for term in TERMS if _has_token(sentence, term) and term not in seen
                ]
                if stage in NARRATION_STAGES and len(new_terms) > 1:
                    failures.append(
                        f"lesson {lesson_id} ({stage}): introduces {len(new_terms)} new terms "
                        f"({', '.join(new_terms)}) in {sentence!r}"
                    )
                seen.update(new_terms)
    assert not failures, (
        "Unit 5 narration introduces more than one new term in a sentence:\n"
        + "\n".join(failures)
    )


def test_u5_the_aircraft_id_has_one_name(unit5_lessons):
    failures = []
    for lesson_id in UNIT5_IDS:
        for where, sentence in _learner_sentences(unit5_lessons[lesson_id]):
            if ICAO_HEX_RE.search(sentence):
                failures.append(
                    f"lesson {lesson_id} ({where}): forbidden 'ICAO hex' in {sentence!r}"
                )
    for lesson_id, where in AIRCRAFT_ADDRESS_PLACES:
        lesson = unit5_lessons[lesson_id]
        text = lesson.concept if where == "concept" else lesson.stages[where]
        collapsed = _collapse(text)
        if not AIRCRAFT_ADDRESS_RE.search(collapsed):
            failures.append(
                f"lesson {lesson_id} ({where}): missing 'aircraft address' in {collapsed!r}"
            )
    assert not failures, "Unit 5 aircraft ID naming violations:\n" + "\n".join(failures)
