# ABOUTME: Tests the Unit 6 receiver lessons (M20-M23) teach one consistent signal path — antenna,
# ABOUTME: front end, mixer, sampler, FFT — with a clean M22 concept and no alias terms.

import re
from decimal import Decimal
from pathlib import Path

import pytest

from sigint101.lessons import load_lessons
from tests.test_item_lint import content_words
from tests.test_lessons_unit1 import (
    DENIED,
    HEDGE,
    MEASURED,
    ONE_CRYSTAL,
    OWN,
    SAMPLE_CLOCK,
    _clauses,
    _makes_the_figure_the_dials_error,
)
from tests.test_lessons_unit1 import (
    _sentences as _unit1_sentences,
)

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


# --- Unit 6 worked examples, observation evidence, and the two clocks --------------------------

# Numbers as whole tokens (decimals stay intact so "2.4" never splits into "2" and "4", while a
# sentence-ending full stop after "0.1." still reads as 0.1).
_NUMBER_RE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?!\d|\.\d)")

# Lesson 21 names the LO as the dial's clock; lessons 21 and 22 each give the dial an error of its
# own, and lesson 22's six stages tie the FM pilot's ppm figure to the sample clock.
_LO_RE = re.compile(r"\bLOs?\b")
_DIAL_RE = re.compile(r"\bdial\b", re.I)
_CLOCK_RE = re.compile(r"\bclocks?\b", re.I)
_ERROR_RE = re.compile(r"\berrors?\b", re.I)
_PILOT_OR_PPM_RE = re.compile(r"\b(?:pilot|ppm)\b", re.I)


def _numbers(text: str) -> set[Decimal]:
    """Every numeric value in `text`, normalised so 100 and 100.0 compare equal."""
    return {Decimal(match) for match in _NUMBER_RE.findall(text)}


def _unit6_learner_lines(lesson) -> list[str]:
    """Every sentence and chip label the learner reads in a lesson, including its check."""
    texts = [lesson.title, lesson.concept, *lesson.stages.values(), lesson.verdict]
    labels = [choice["label"] for choice in lesson.choices]
    if lesson.check:
        texts.append(lesson.check["prompt"])
        for choice in lesson.check["choices"]:
            labels.append(choice["label"])
            texts.append(choice["why"])
    return [sentence for text in texts for sentence in _unit1_sentences(text)] + labels


@pytest.mark.parametrize("lesson_id", UNIT6_IDS)
def test_u6_try_works_its_own_case(unit6_lessons, lesson_id):
    lesson = unit6_lessons.get(lesson_id)
    assert lesson is not None, f"lesson {lesson_id} is missing from lesson_packs/"

    try_text = lesson.stages["try"]
    predict_text = lesson.stages["predict"]
    try_nums = _numbers(try_text)
    predict_nums = _numbers(predict_text)
    shared_nums = sorted(try_nums & predict_nums)

    by_key = {choice["key"]: choice["label"] for choice in lesson.choices}
    try_words = content_words(try_text)
    leaked_words = sorted(
        {
            word
            for key in lesson.answer
            for word in content_words(by_key[key]) & try_words
        }
    )

    problems = []
    if "?" in try_text:
        problems.append("try must not ask a question")
    if not try_nums:
        problems.append("try must hold at least one number")
    if shared_nums:
        problems.append(f"try shares predict numbers {[str(n) for n in shared_nums]}")
    if leaked_words:
        problems.append(f"try shares key-chip content words {leaked_words}")

    assert not problems, f"lesson {lesson_id} try ({try_text!r}): {'; '.join(problems)}"


@pytest.mark.parametrize("lesson_id", UNIT6_IDS)
def test_u6_observe_shows_evidence_not_a_question(unit6_lessons, lesson_id):
    lesson = unit6_lessons.get(lesson_id)
    assert lesson is not None, f"lesson {lesson_id} is missing from lesson_packs/"

    observe_text = lesson.stages["observe"]
    problems = []
    if "?" in observe_text:
        problems.append("observe must not ask a question")
    if not _numbers(observe_text):
        problems.append("observe must hold at least one number")

    assert not problems, f"lesson {lesson_id} observe ({observe_text!r}): {'; '.join(problems)}"


def test_m21_names_the_lo_as_the_dials_clock_with_its_own_error(unit6_lessons):
    lesson = unit6_lessons.get(21)
    assert lesson is not None, "lesson 21 is missing from lesson_packs/"

    sentences = [s for text in lesson.stages.values() for s in _unit1_sentences(text)]
    lo_clock = [
        s
        for s in sentences
        if _LO_RE.search(s)
        and _DIAL_RE.search(s)
        and _CLOCK_RE.search(s)
        and not DENIED.search(s)
    ]
    assert lo_clock, "M21 must name the LO as the dial's clock in a sentence"
    dial_error = [
        s
        for s in sentences
        if _DIAL_RE.search(s)
        and OWN.search(s)
        and _ERROR_RE.search(s)
        and not DENIED.search(s)
    ]
    assert dial_error, "M21 must give the dial an error of its own (or a separate error)"


def test_m22_ties_the_pilots_ppm_to_the_sample_clock_and_gives_the_dial_its_own(unit6_lessons):
    lesson = unit6_lessons.get(22)
    assert lesson is not None, "lesson 22 is missing from lesson_packs/"

    # Read only the six stages, never the check: the teaching must land before the check asks it.
    sentences = [s for text in lesson.stages.values() for s in _unit1_sentences(text)]
    sample_clock = [
        clause
        for s in sentences
        for clause in _clauses(s)
        if SAMPLE_CLOCK.search(clause)
        and MEASURED.search(clause)
        and _PILOT_OR_PPM_RE.search(clause)
        and not DENIED.search(clause)
    ]
    assert sample_clock, (
        "M22's six stages must tie the pilot's ppm figure to the sample clock in a clause"
    )
    dial_error = [
        s
        for s in sentences
        if _DIAL_RE.search(s)
        and OWN.search(s)
        and _ERROR_RE.search(s)
        and not DENIED.search(s)
    ]
    assert dial_error, (
        "M22's six stages must give the dial or the dial's LO an error of its own"
    )


@pytest.mark.parametrize("lesson_id", (21, 22))
def test_m21_and_m22_never_state_one_crystal_or_clock_for_both_parts(unit6_lessons, lesson_id):
    lesson = unit6_lessons.get(lesson_id)
    assert lesson is not None, f"lesson {lesson_id} is missing from lesson_packs/"

    claims = [
        clause
        for line in _unit6_learner_lines(lesson)
        for clause in _clauses(line)
        if ONE_CRYSTAL.search(clause) and not HEDGE.search(clause)
    ]
    assert not claims, (
        f"lesson {lesson_id} states one crystal or clock for both parts as fact: {claims}"
    )


@pytest.mark.parametrize("lesson_id", (21, 22))
def test_m21_and_m22_never_make_the_pilots_figure_the_dials_error(unit6_lessons, lesson_id):
    lesson = unit6_lessons.get(lesson_id)
    assert lesson is not None, f"lesson {lesson_id} is missing from lesson_packs/"

    prompt = [lesson.check["prompt"]] if lesson.check else []
    tied = [
        line
        for line in _unit6_learner_lines(lesson) + prompt
        if _makes_the_figure_the_dials_error(line)
    ]
    assert not tied, f"lesson {lesson_id} makes the pilot's figure the dial's error: {tied}"
