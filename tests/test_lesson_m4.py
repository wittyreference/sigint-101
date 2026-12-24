# ABOUTME: Tests the M4 "The Number on the Dial" lesson pack wording: plain radio naming,
# ABOUTME: ppm and sample-clock framing, signed reading, takeaway and dial-number check.

import re
from pathlib import Path

from sigint101.lessons import load_lesson_file

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "04-ppm-error.yaml"

_SENTENCE_BREAK = re.compile(r"(?<=[.?!])\s+")
_FORBIDDEN_RADIO_TERMS = re.compile(r"\bbuilt[\s-]+in\b|\bthe\s+(?:raspberry\s+)?pi\b", re.I)
_CUT_EXPLAIN_TERMS = re.compile(r"\bads[\s-]?b\b|\bdump1090\b|\bv3\b|\bppm[\s-]+raw\b", re.I)
_PPM = re.compile(r"\bppm\b", re.I)


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _first_sentence(text: str) -> str:
    return _SENTENCE_BREAK.split(_collapse(text), maxsplit=1)[0]


def _learner_lines(lesson):
    """Every text M4 shows the learner: title, concept, stages, verdict, chips and check."""
    lines = [
        ("title", lesson.title),
        ("concept", lesson.concept),
        *lesson.stages.items(),
        ("verdict", lesson.verdict),
        *(("chip", choice["label"]) for choice in lesson.choices),
    ]
    if lesson.check:
        lines.append(("check.prompt", lesson.check["prompt"]))
        for choice in lesson.check["choices"]:
            lines.append((f"check.{choice['key']}.label", choice["label"]))
            lines.append((f"check.{choice['key']}.why", choice["why"]))
    return lines


def test_m4_says_the_radio_never_built_in_or_the_pi():
    lesson = load_lesson_file(PACK)
    hits = [
        (where, match.group(0))
        for where, text in _learner_lines(lesson)
        for match in _FORBIDDEN_RADIO_TERMS.finditer(_collapse(text))
    ]
    assert not hits, f"M4 must say the radio, never 'built-in' or 'the Pi': {hits}"
    assert re.search(r"\bthe radio\b", _collapse(lesson.stages["frame"]), re.I), (
        f"M4 frame must say 'the radio'; got {lesson.stages['frame']!r}"
    )


def test_m4_screens_and_answers():
    lesson = load_lesson_file(PACK)
    assert [(s.step, s.kind, s.heading) for s in lesson.screens] == [
        ("frame", "text", "A watch that gains time"),
        ("frame", "text", "Counting in millionths"),
        ("frame", "text", "What the radio times"),
        ("frame", "text", "A tone to measure against"),
        ("demo", "text", "Choose a strong station"),
        ("demo", "instrument", "Watch it happen"),
        ("try", "text", "Measure the clock"),
        ("try", "text", "Worked example · a signed reading"),
        ("try", "instrument", "Your turn"),
        ("predict", "question", "Question"),
        ("observe", "text", "Worked example · count the shares"),
        ("observe", "text", "Read the small print"),
        ("observe", "instrument", "Observe"),
        ("explain", "result", "Why the error is bigger"),
        ("explain", "text", "How close is the tone?"),
        ("explain", "text", "Two clocks in this Recon"),
        ("explain", "takeaway", "Takeaway"),
        ("check", "check", "Check"),
    ]
    assert lesson.choices == [
        {"key": "smaller", "label": "Smaller"},
        {"key": "same", "label": "About the same"},
        {"key": "bigger", "label": "Bigger"},
    ]
    assert lesson.answer == ("bigger",)
    assert lesson.check == {
        "prompt": "The dial’s error is a fixed share too. Say it reads 5\xa0kHz high at 100\xa0"
        "MHz. About how far off is it near 400\xa0MHz?",
        "choices": [
            {
                "key": "five",
                "label": "About 5\xa0kHz",
                "why": "A fixed share of a frequency four times higher is four times "
                "as many kHz, not the same.",
            },
            {
                "key": "twenty",
                "label": "About 20\xa0kHz",
                "why": "If 100\xa0MHz is 5\xa0kHz off, 400\xa0MHz is four times that: "
                "about 20\xa0kHz.",
            },
            {
                "key": "one",
                "label": "About 1\xa0kHz",
                "why": "The share stays fixed, so a higher frequency means more kHz, not fewer.",
            },
        ],
        "answer": "twenty",
    }
    assert lesson.cues == {
        "demo": {"picture": "Find a stripe that stays strong."},
        "try": {"controls": "Tap a strong stripe. Tap Measure ppm."},
        "observe": {"controls": "Find RAW beside Measure ppm."},
    }
    assert lesson.verdict == (
        "Bigger. The same share of ten times the frequency gives ten times the error in Hz."
    )
    assert lesson.concept == (
        "A fixed share means more hertz at higher frequencies. Use the pilot to estimate "
        "sample timing and check this Recon’s dial separately."
    )


def test_m4_frame_copy():
    assert load_lesson_file(PACK).stages["frame"] == (
        "## A watch that gains time\n"
        "Imagine your watch gains one second every hour. Each hour has 3,600\xa0seconds. "
        "Whatever interval you time, the watch adds the same share of it, one part in 3,600. "
        "That’s a fixed share.\n"
        "\n"
        "## Counting in millionths\n"
        "For a smaller error, imagine a watch that gains one second in a million seconds. Its "
        "error is one part per million. You’ll see parts per million written as ppm.\n"
        "\n"
        "## What the radio times\n"
        "Each measurement the radio takes of an incoming wave is a sample. A clock sets the "
        "pace for taking samples. If that pace is off by a fixed share, a tone’s measured "
        "frequency is off by a fixed share too.\n"
        "\n"
        "## A tone to measure against\n"
        "Stereo FM broadcasts carry separate left and right sound. They include a steady tone "
        "called the stereo pilot. Its expected frequency is 19\xa0kHz. It’s in the station’s "
        "sound, not a stripe on the picture. The Recon compares what it measures with that "
        "number."
    )


def test_m4_demo_copy():
    assert load_lesson_file(PACK).stages["demo"] == (
        "## Choose a strong station\n"
        "Look for a stripe that stands out across several rows. Remember where it is. "
        "Color can help you find a strong signal. It can’t tell you whether the station "
        "carries a pilot."
    )


def test_m4_try_copy():
    assert load_lesson_file(PACK).stages["try"] == (
        "## Measure the clock\n"
        "Tap a strong stripe, then tap Measure ppm. Read the number together with its + or − "
        "sign. If you see “no clear pilot”, try another station.\n"
        "\n"
        "## Worked example · a signed reading\n"
        "If you get no result, use +80\xa0ppm. That’s 80 parts in a million above zero. A "
        "minus sign would put the estimate below zero."
    )


def test_m4_predict_copy():
    assert load_lesson_file(PACK).stages["predict"] == (
        "## Question\n"
        "Suppose the clock makes a 19\xa0kHz tone read 3\xa0Hz off. With the same fixed share "
        "of error, would the error in Hz at 190\xa0kHz be smaller, about the same or bigger?"
    )


def test_m4_observe_copy():
    assert load_lesson_file(PACK).stages["observe"] == (
        "## Worked example · count the shares\n"
        "190\xa0kHz is ten lots of 19\xa0kHz. Each lot contributes 3\xa0Hz of error. Ten lots give "
        "you 30\xa0Hz. The share in ppm stayed the same.\n"
        "\n"
        "## Read the small print\n"
        "Look for “correction RAW”. RAW means the Recon leaves the readings uncorrected. "
        "Measuring the clock doesn’t change the dial. If you have a result, find the line "
        "about pilot tolerance, the allowed variation in the tone."
    )


def test_m4_explain_copy():
    assert load_lesson_file(PACK).stages["explain"] == (
        "## Why the error is bigger\n"
        "Bigger. The same share of ten times the frequency gives ten times the error in Hz.\n"
        "\n"
        "## How close is the tone?\n"
        "The panel says “pilot tolerance ±2\xa0Hz (±105\xa0ppm)”. A station may send its tone "
        "up to 2\xa0Hz either side of 19,000\xa0Hz. So a reading between −105 and +105\xa0ppm "
        "could come entirely from the station. A result of +80\xa0ppm can’t tell you whether "
        "the Recon’s clock or the station is off.\n"
        "\n"
        "## Two clocks in this Recon\n"
        "The panel estimates the error of the clock that times your samples. A second clock "
        "sets the frequency you tune to. On this radio, applying the sample estimate to the "
        "dial actually moved stations farther from their expected frequencies."
    )


def test_m4_result_answers_first():
    lesson = load_lesson_file(PACK)
    explain = _collapse(lesson.stages["explain"])
    assert _first_sentence(lesson.verdict) == "Bigger."
    assert "dial" not in lesson.stages["predict"].casefold()
    for field, value in vars(lesson).items():
        assert "1090" not in str(value), f"M4 still mentions 1090 in {field}"
    cut = [match.group(0) for match in _CUT_EXPLAIN_TERMS.finditer(explain)]
    assert not cut, f"M4 explain must drop cut terms: {cut}"


def test_m4_check_is_posed_in_dial_numbers():
    check = load_lesson_file(PACK).check
    assert check is not None
    assert [(choice["key"], choice["label"]) for choice in check["choices"]] == [
        ("five", "About 5\xa0kHz"),
        ("twenty", "About 20\xa0kHz"),
        ("one", "About 1\xa0kHz"),
    ]
    assert check["answer"] == "twenty"
    texts = [("prompt", check["prompt"])]
    for choice in check["choices"]:
        texts.append((f"{choice['key']}.label", choice["label"]))
        texts.append((f"{choice['key']}.why", choice["why"]))
    ppm_hits = [
        (where, match.group(0))
        for where, text in texts
        for match in _PPM.finditer(_collapse(text))
    ]
    assert not ppm_hits, f"M4 check must not mention ppm: {ppm_hits}"
