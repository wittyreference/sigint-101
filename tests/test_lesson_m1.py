# ABOUTME: Tests the M1 "See the Invisible" lesson pack — the first shipped curriculum file —
# ABOUTME: loads as a valid six-stage intro lesson that needs a real radio on the bench.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_instrument_fit import wrapped_lines

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "01-see-the-invisible.yaml"

_FORBIDDEN_TERMS = re.compile(r"\bgrass\b|\bhd[\s-]+radio\b", re.IGNORECASE)


def _collapse(text: str) -> str:
    return " ".join(text.split())


def test_m1_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 1
    assert lesson.slug == "see-the-invisible"
    assert lesson.title == "See the Invisible"


def test_m1_has_all_six_intro_stages_non_empty():
    # An intro lesson teaches from a blank slate, so the console walks all six stages in
    # order (frame -> demo -> try -> predict -> observe -> explain); any one of them blank
    # would strand a true beginner mid-lesson, which is the one failure the loader exists to
    # catch at load rather than in front of the learner. Unit 1 pilots the post-lesson check,
    # which walks last, after the six.
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m1_needs_a_radio_and_does_not_transmit():
    # M1 is the first thing a learner points at, so it needs a real RTL-SDR attached; it is
    # receive-only (witness-first), so it must never flag itself as a transmit lesson.
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m1_frame_and_try_are_the_editorial_texts():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["frame"]) == (
        "Radio is invisible, comrade, but tonight you will see it. A radio wave repeats many "
        "times a second. That rate is its frequency, counted in hertz (Hz). kHz means thousands "
        "and MHz means millions. The waterfall pictures the FM band. Across is frequency, sliced "
        "into narrow bins. Each pixel is energy in one bin. A new row goes at the top about once "
        "a second. If fewer than three stripes show, use this worked dial: "
        "[left: 88 MHz | middle: 98 MHz | right: 108 MHz]. These are positions, not stations."
    )
    assert _collapse(lesson.stages["try"]) == (
        "Tap a bright stripe at the left and read the frequency dial. Tap the next stripe and "
        "read it too. Fewer than three stripes? Read the first two Frame positions."
    )


def test_m1_demo_text_and_cue_split_the_explanation_from_the_waterfall():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    assert lesson.stages["demo"] == (
        "Next: the waterfall, a live picture of the FM radio band.\n"
        "\n"
        "Left to right is frequency, 88 to 108 MHz.\n"
        "Top to bottom is time, newest row on top.\n"
        "Within a row, color shows power: dark is weak, red is strong.\n"
        "\n"
        "Look for a bright stripe that stays in place as new rows arrive. That can be a station."
    )
    assert lesson.cues == {
        "demo": {"picture": "Watch the top edge. A new row arrives about once a second."},
    }
    assert len(wrapped_lines(lesson.cues["demo"]["picture"], 35)) <= 2


def test_m1_predict_asks_where_the_next_stripe_reads_on_the_dial():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["predict"]) == (
        "Before tapping, compare: what would the frequency dial read for a third stripe to the "
        "right of your second stripe: HIGHER, LOWER or the SAME?"
    )
    assert lesson.choices == [
        {"key": "higher", "label": "Higher"},
        {"key": "lower", "label": "Lower"},
        {"key": "same", "label": "The same"},
    ]
    assert lesson.answer == ("higher",)


def test_m1_observe_has_the_learner_read_the_dial():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["observe"]) == (
        "Tap a third stripe to the right of the second. Read the frequency dial. "
        "With no third stripe, use the right-hand position in Frame."
    )


def test_m1_explain_and_verdict_answer_first_on_the_three_axes():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["explain"]) == (
        "Higher: frequency runs low to high, left to right across the waterfall's bins. Down is "
        "time, newest at top, with a new row about once a second. Brightness is power: each "
        "pixel is energy in one bin, so a brighter stripe is a stronger signal at your antenna, "
        "not a wider one. Worked waterfall, top to bottom: [stripe] [no stripe] [stripe]. "
        "The middle rows show no detectable station at that frequency."
    )
    assert _collapse(lesson.verdict) == "Higher: frequency runs low to high, left to right."


def test_m1_check_asks_about_the_time_axis():
    lesson = load_lesson_file(PACK)
    check = lesson.check
    assert check is not None
    assert _collapse(check["prompt"]) == (
        "A bright stripe on the waterfall goes dark for a few rows, then returns at the same "
        "frequency. What did the waterfall show during that break?"
    )
    assert [(choice["key"], _collapse(choice["label"])) for choice in check["choices"]] == [
        ("gap", "No signal stood out"),
        ("moved", "It changed frequency"),
        ("weaker", "A weaker station"),
    ]
    assert check["answer"] == "gap"
    whys = {
        "gap": "Those rows show only noise. The waterfall alone cannot say why.",
        "moved": "A detectable move to another frequency would put a stripe beside the old column.",
        "weaker": ("A weaker signal can fade into noise. This picture shows no detectable stripe "
                   "in those rows."),
    }
    for choice in check["choices"]:
        why = choice["why"]
        assert why.strip(), f"check choice {choice['key']!r} must keep a non-empty why"
        assert "\n" not in why, f"check choice {choice['key']!r} why must be one line"
        assert _collapse(why) == whys[choice["key"]]


def test_m1_says_noise_floor_or_nothing_never_grass_or_hd():
    lesson = load_lesson_file(PACK)
    texts = [
        ("concept", lesson.concept),
        *((f"stage:{stage}", body) for stage, body in lesson.stages.items()),
        *(
            (f"cue:{stage}:{mode}", body)
            for stage, modes in (getattr(lesson, "cues", None) or {}).items()
            for mode, body in modes.items()
        ),
        ("verdict", lesson.verdict),
        *((f"choice:{choice['key']}", choice["label"]) for choice in lesson.choices),
    ]
    if lesson.check:
        texts.append(("check.prompt", lesson.check["prompt"]))
        for choice in lesson.check["choices"]:
            texts.append((f"check.choice:{choice['key']}.label", choice["label"]))
            texts.append((f"check.choice:{choice['key']}.why", choice["why"]))
    hits = [
        (field, match.group(0))
        for field, text in texts
        for match in _FORBIDDEN_TERMS.finditer(_collapse(text))
    ]
    assert not hits, f"lesson 1 still mentions grass or HD Radio: {hits}"
