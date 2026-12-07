# ABOUTME: Tests plain-word modulation terms across Unit 4 and the later lessons that reuse them.
# ABOUTME: Keeps the decode panel's label recognizable and marks Lesson 9's Flipper steps optional.

import re
from pathlib import Path

import pytest

from sigint101.lessons import REQUIRED_STAGES, load_lessons
from tests.test_lesson_m22 import _sentences

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
UNIT_4 = range(8, 13)


@pytest.fixture(scope="module")
def lessons():
    return load_lessons(PACK_DIR)


def _learner_text(lesson):
    """Pack copy in lesson order, with chips at Predict and the concept after the reveal."""
    yield "title", lesson.title
    for stage in REQUIRED_STAGES["intro"]:
        yield stage, lesson.stages.get(stage, "")
        if stage == "predict":
            for choice in lesson.choices:
                yield "predict chip", choice["label"]
    yield "verdict", lesson.verdict
    yield "concept", lesson.concept
    if lesson.check:
        yield "check prompt", lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            yield "check label", choice["label"]
            yield "check why", choice["why"]


def _learner_sentences(lesson):
    for where, content in _learner_text(lesson):
        for sentence in _sentences(" ".join(content.split())):
            yield where, sentence


def _has(pattern, sentence, *, case_sensitive=False):
    return re.search(rf"\b(?:{pattern})\b", sentence, 0 if case_sensitive else re.I) is not None


def _mentions(lesson, pattern, *, case_sensitive=False):
    return ((where, sentence) for where, sentence in _learner_sentences(lesson)
            if _has(pattern, sentence, case_sensitive=case_sensitive))


def test_u4_says_once_that_height_is_amplitude_and_pitch_is_frequency(lessons):
    terms = ("height", "amplitude", "pitch", "frequency")
    matches = [(lesson_id, where, sentence) for lesson_id in (*UNIT_4, 24, 25, 29)
               for where, sentence in _learner_sentences(lessons[lesson_id])
               if all(_has(term, sentence) for term in terms)]
    frame = lessons[8].stages.get("frame", "")
    assert len(matches) == 1 and matches[0][:2] == (8, "frame"), (
        "Lesson 8 frame must have the only sentence with height, amplitude, pitch and frequency; "
        f"found {matches!r}. Lesson 8 frame: {frame!r}"
    )


def test_u4_ook_is_the_one_name_and_ask_shows_once_as_the_panels_label(lessons):
    # The decode row displays the decoder's own modulation label (static/decode.js).
    matches = [(lesson_id, where, sentence) for lesson_id in UNIT_4
               for where, sentence in _mentions(lessons[lesson_id], "ASK", case_sensitive=True)]
    assert len(matches) == 1 and matches[0][0] == 10, (
        f"Lesson 10 must have the only sentence in lessons 8–12 with ASK; found {matches!r}"
    )
    _, where, sentence = matches[0]
    assert _has("OOK", sentence), f"Lesson 10 {where} must link ASK to OOK: {sentence!r}"


def test_u4_lesson_10_defines_a_bin_where_it_first_names_one(lessons):
    first = next(_mentions(lessons[10], "bins?"), None)
    assert first is not None, "Lesson 10 has no learner sentence naming a bin"
    where, sentence = first
    assert _has("columns?|slices?", sentence), (
        f"Lesson 10 {where} must name a column or slice in the first bin sentence: {sentence!r}"
    )


def test_u4_lesson_10_sensors_send_and_nothing_chirps(lessons):
    lesson = lessons[10]
    chirps = list(_mentions(lesson, r"chirp\w*"))
    assert not chirps, f"Lesson 10 must not use words starting with 'chirp': {chirps!r}"
    attempt = " ".join(lesson.stages.get("try", "").split())
    assert _has("send", attempt), f"Lesson 10 try must say 'send': {attempt!r}"


def test_u4_lesson_9_flipper_steps_are_optional(lessons):
    menus = "Flipper|Sub-GHz|Frequency Analyzer|Read RAW"
    steps = [(where, sentence) for where, sentence in _mentions(lessons[9], menus)
             if where in ("frame", "try")]
    assert steps, "Lesson 9 frame or try must keep a sentence naming the Flipper or its menus"
    required = ("optional", "if you have the Flipper Zero")
    unmarked = [(where, sentence) for where, sentence in steps
                if not all(_has(phrase, sentence) for phrase in required)]
    assert not unmarked, (
        "Lesson 9 must say 'optional' and 'if you have the Flipper Zero' in each Flipper step: "
        f"{unmarked!r}"
    )


def test_u4_lesson_10_observe_frames_bin_width_as_an_example(lessons):
    observe = _sentences(" ".join(lessons[10].stages["observe"].split()))
    bins = r"bins?|columns?|slices?"
    assert any(_has(bins, sentence) for sentence in observe), (
        f"Lesson 10 observe must name a bin, column or slice: {observe!r}"
    )

    size = r"\d+(?:[.,]\d+)*[ -]*[km]?Hz"
    extent = r"span|cover|measure|represent"
    modal = rf"(?:could|might|would) (?:be|have|{extent})"
    link = rf"(?:is|are|was|were|has|have|(?:{extent})s?|{modal})"
    qualifier = r"(?:each |about |always |exactly |a (?:fixed )?width of )*"
    width = re.compile(
        rf"\b(?:(?:{bins})(?:, (?:called )?(?:an? )?(?:{bins}),)?"
        rf"(?:['’]s? width| width)? (?:{link} {qualifier}|of ){size}(?: wide| across)?"
        rf"|width of (?:an? |the |each )?(?:{bins}) {link} {qualifier}{size}"
        rf"|{size}(?:[- ]wide)?[- ](?:waterfall )?(?:{bins})"
        rf"|{size} (?:per|for each) (?:{bins})"
        rf"|{size} (?:is|defines) the width of (?:an? |each |the )?(?:{bins}))\b", re.I
    )
    example = r"for (?:example|instance)|(?:in|as) (?:an?|this|our) (?:example|illustration)"
    hypothetical = rf"(?:what )?if|suppos(?:e|ing)|imagine|assum(?:e|ing)|say|{example}"
    for sentence in observe:
        for claim in width.finditer(sentence):
            # The qualifier must govern this width, not the ensuing question about the tones.
            before = sentence[:claim.start()]
            clause = re.split(r"[;:—]|,(?!\s*(?:say|for example|for instance)\b)", before)[-1]
            after = sentence[claim.end():]
            assert (re.match(rf"\s*(?:{hypothetical})\b", clause, re.I)
                    or re.search(rf"\b(?:{example}|say)\s*[:,]?\s*$", before, re.I)
                    or re.match(rf"\s*,?\s*(?:{example})\b", after, re.I)
                    or _has(modal, claim[0])), (
                f"Lesson 10 observe must frame the numeric bin width as hypothetical: {sentence!r}"
            )


def test_u4_lesson_9_keeps_optional_flipper_steps_and_read_raw_compare(lessons):
    lesson = lessons[9]

    def optional_flipper(sentence):
        return (_has(r"optional(?:ly)?", sentence) and _has("Flipper Zero", sentence)
                and not _has("not optional", sentence))

    menus = r"Flipper|Sub[-‐‑]GHz|Frequency Analyzer|Read RAW"
    frame = [sentence for where, sentence in _mentions(lesson, menus) if where == "frame"]
    assert any(optional_flipper(sentence) for sentence in frame), (
        f"Lesson 9 frame must keep an optional Flipper Zero step: "
        f"{frame or lesson.stages['frame']!r}"
    )

    attempt = _sentences(" ".join(lesson.stages["try"].split()))
    comparison = r"match\w*|compar\w*"
    assert any(optional_flipper(sentence)
               and all(_has(cue, sentence) for cue in (
                   r"Sub[-‐‑]GHz", "Read RAW", comparison, r"blinks?|bursts?|pulses?|waterfall"))
               and not _has(rf"(?:do not|don['’]t|never|without) (?:{comparison})", sentence)
               for sentence in attempt), (
        "Lesson 9 try must optionally have Flipper Zero owners match or compare the "
        f"signal in Sub-GHz → Read RAW: {attempt!r}"
    )


def test_u4_lesson_10_try_asks_to_note_the_fsk_tone_gap(lessons):
    attempt = _sentences(" ".join(lessons[10].stages["try"].split()))
    fsk = [sentence for sentence in attempt if _has("FSK", sentence, case_sensitive=True)]
    action = r"inspect|note|check|compare|watch|spot|look at|measure"
    gap = r"gap|spacing|separation|difference|how far apart"
    instructions = [clause for sentence in fsk for clause in
                    re.split(rf"[;:]|\band (?=(?:{action})\b)", sentence, flags=re.I)]
    assert any(_has(rf"(?:{action})\b.*\b(?:{gap})", instruction)
               and _has(r"tones?|frequenc(?:y|ies)", instruction)
               and (not _has("OOK", instruction, case_sensitive=True)
                    or _has("FSK", instruction, case_sensitive=True))
               and not _has(rf"(?:do not|don['’]t|never|no need to) (?:{action})", instruction)
               for instruction in instructions), (
        f"Lesson 10 try must ask the learner to check the gap between FSK tones: {fsk or attempt!r}"
    )


def test_u4_lesson_9_introduces_ook_as_on_off_keying_at_first_use(lessons):
    first = next(_mentions(lessons[9], "OOK", case_sensitive=True), None)
    assert first is not None, "Lesson 9 has no learner sentence naming OOK"
    where, sentence = first
    expansion = r"on[-‐‑– ]off keying"
    assert (where == "frame" and _has(expansion, sentence)
            and not _has(rf"(?:not|unlike) (?:OOK|{expansion})", sentence)), (
        f"Lesson 9 frame must introduce OOK as on-off keying at first use; "
        f"first mention in {where}: {sentence!r}"
    )
