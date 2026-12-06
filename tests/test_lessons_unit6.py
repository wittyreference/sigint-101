# ABOUTME: Tests the Unit 6 receiver lessons (M20-M23) teach one consistent signal path — antenna,
# ABOUTME: front end, mixer, sampler, FFT — with a clean M22 concept and no alias terms.

import re
from pathlib import Path

import pytest

from sigint101.lessons import load_lessons

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
UNIT6_IDS = (20, 21, 22, 23)

# The five-part signal path named once in order across Unit 6 (ED27). Accepts "front-end" here so a
# hyphenated duplicate path sentence is still caught as a second path mention; the canonical-name
# test below forbids "front-end" separately.
SIGNAL_PATH_RE = re.compile(
    r"\bantenna\b.*?\bfront[\s-]+end\b.*?\bmixer\b.*?\bsampler\b.*?\bfft\b",
    re.IGNORECASE | re.DOTALL,
)

ONE_RULE_RE = re.compile(r"\bthe\s+one\s+rule\b", re.IGNORECASE)

# Each part of the signal path defined in the demo of the lesson that teaches it. Lesson 23's FFT
# sentence already opens "The FFT turns each block into one line; ...", so only these four remain.
PATH_PART_LESSONS = (
    (20, "antenna"),
    (20, "front end"),
    (21, "mixer"),
    (22, "sampler"),
)

FORBIDDEN_PATH_NAMES = (
    pytest.param("ADC", re.compile(r"\badcs?\b", re.IGNORECASE), id="ADC"),
    pytest.param(
        "front-end",
        re.compile(r"\bfront[-\u2010\u2011]ends?\b", re.IGNORECASE),
        id="front-end",
    ),
)


def _sentences(text: str) -> list[str]:
    """A text's sentences: split after a full stop, question mark or bang and a space."""
    return [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]


def _learner_text(lesson) -> list[tuple[str, str]]:
    """What the learner reads in a Unit 6 lesson: title, concept, stages, verdict, chip labels."""
    return [
        ("title", lesson.title),
        ("concept", lesson.concept),
        *lesson.stages.items(),
        ("verdict", lesson.verdict),
        *(("choice", choice.get("label", "")) for choice in lesson.choices),
    ]


def _defining_sentence_pattern(term: str) -> re.Pattern:
    """Match a sentence opening with The/An/A/Your followed by the term itself (not possessive)."""
    term_re = r"\s+".join(re.escape(word) for word in term.split())
    return re.compile(
        rf"^(?:the|an|a|your)\s+{term_re}\b(?!['\u2019]s\b).*?\s+\w",
        re.IGNORECASE | re.DOTALL,
    )


@pytest.fixture(scope="module")
def unit6_lessons() -> dict:
    """Load Unit 6 (lessons 20-23) through the course loader."""
    lessons = load_lessons(PACK_DIR)
    return {lesson_id: lessons[lesson_id] for lesson_id in UNIT6_IDS if lesson_id in lessons}


def test_signal_path_appears_once_in_lesson_20_demo(unit6_lessons):
    missing = [lesson_id for lesson_id in UNIT6_IDS if lesson_id not in unit6_lessons]
    assert not missing, f"Unit 6 lessons missing from lesson_packs/: {missing}"

    hits = [
        (lesson_id, where, sentence)
        for lesson_id in UNIT6_IDS
        for where, text in _learner_text(unit6_lessons[lesson_id])
        for sentence in _sentences(text)
        if SIGNAL_PATH_RE.search(sentence)
    ]
    assert len(hits) == 1, (
        f"expected exactly one signal-path sentence across lessons 20-23, found {len(hits)}: {hits}"
    )
    lesson_id, where, _ = hits[0]
    assert (lesson_id, where) == (20, "demo"), (
        f"the signal-path sentence must be in lesson 20's demo, found at ({lesson_id}, {where!r})"
    )


@pytest.mark.parametrize(("lesson_id", "term"), PATH_PART_LESSONS)
def test_each_path_part_has_a_defining_sentence_in_its_lesson_demo(unit6_lessons, lesson_id, term):
    lesson = unit6_lessons.get(lesson_id)
    assert lesson is not None, f"lesson {lesson_id} is missing from lesson_packs/"

    demo = lesson.stages.get("demo", "")
    pattern = _defining_sentence_pattern(term)
    matches = [sentence for sentence in _sentences(demo) if pattern.search(sentence)]
    assert matches, (
        f"lesson {lesson_id} demo needs a defining sentence opening with "
        f"The/An/A/Your + {term!r}; got: {demo!r}"
    )


def test_lesson_22_concept_describes_each_sample_as_an_i_and_q_pair(unit6_lessons):
    lesson = unit6_lessons.get(22)
    assert lesson is not None, "lesson 22 is missing from lesson_packs/"

    concept = lesson.concept
    problems = []
    if len(_sentences(concept)) != 1:
        problems.append(f"must be one sentence (got {len(_sentences(concept))})")
    if not re.search(r"\beach\s+sample\b", concept, re.IGNORECASE):
        problems.append("must contain 'each sample'")
    if not re.search(r"\bi\s+and\s+q\b", concept, re.IGNORECASE):
        problems.append("must contain 'I and Q'")
    if not re.search(r"\babove\b", concept, re.IGNORECASE):
        problems.append("must contain 'above'")
    if not re.search(r"\bbelow\b", concept, re.IGNORECASE):
        problems.append("must contain 'below'")
    if re.search(r"\bstreams\b", concept, re.IGNORECASE):
        problems.append("must not contain 'streams'")

    assert not problems, f"lesson 22 concept ({concept!r}): {'; '.join(problems)}"


def test_unit6_never_says_the_one_rule(unit6_lessons):
    missing = [lesson_id for lesson_id in UNIT6_IDS if lesson_id not in unit6_lessons]
    assert not missing, f"Unit 6 lessons missing from lesson_packs/: {missing}"

    hits = [
        (lesson_id, where, sentence)
        for lesson_id in UNIT6_IDS
        for where, text in _learner_text(unit6_lessons[lesson_id])
        for sentence in _sentences(text)
        if ONE_RULE_RE.search(sentence)
    ]
    assert not hits, f"lessons 20-23 must not repeat 'the one rule': {hits}"


@pytest.mark.parametrize(("name", "pattern"), FORBIDDEN_PATH_NAMES)
def test_unit6_uses_one_canonical_name_per_path_part(unit6_lessons, name, pattern):
    missing = [lesson_id for lesson_id in UNIT6_IDS if lesson_id not in unit6_lessons]
    assert not missing, f"Unit 6 lessons missing from lesson_packs/: {missing}"

    hits = [
        (lesson_id, where, sentence)
        for lesson_id in UNIT6_IDS
        for where, text in _learner_text(unit6_lessons[lesson_id])
        for sentence in _sentences(text)
        if pattern.search(sentence)
    ]
    assert not hits, f"lessons 20-23 must not use {name!r} for a path part: {hits}"


# Lesson 20's demo is the first place in the course that brings in "noise figure", so it defines
# the term inline via apposition to "hiss" while keeping the Friis-accurate sensitivity wording.
EXPECTED_LESSON_20_DEMO = (
    "Follow the signal path: antenna, front end, mixer, sampler, FFT. "
    "An antenna turns a faint wave into a microvolt whisper. "
    "The front end is the first stage, where the low-noise amplifier (LNA) lifts that whisper. "
    "Each stage adds hiss — its noise figure — but the FIRST stage's does most to set sensitivity."
)


def test_lesson_20_demo_defines_noise_figure_inline(unit6_lessons):
    lesson = unit6_lessons.get(20)
    assert lesson is not None, "lesson 20 is missing from lesson_packs/"

    assert lesson.stages.get("demo", "") == EXPECTED_LESSON_20_DEMO
