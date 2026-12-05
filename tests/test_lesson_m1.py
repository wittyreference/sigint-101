# ABOUTME: Tests the M1 "See the Invisible" lesson pack — the first shipped curriculum file —
# ABOUTME: loads as a valid six-stage intro lesson that needs a real radio on the bench.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file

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
        "times a second; that rate is its frequency, counted in hertz (Hz). kHz means thousands "
        "and MHz means millions. The waterfall is a live picture of the radio waves around you. "
        "Your first skill is to see a real signal as a shape on it."
    )
    assert _collapse(lesson.stages["try"]) == (
        "Tap a different bright stripe and the dial jumps to it, or step there with \u2212 and +. "
        "Read its frequency off the dial. That's it: you just tuned a radio."
    )


def test_m1_predict_asks_where_the_next_stripe_reads_on_the_dial():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["predict"]) == (
        "You read one stripe's frequency off the dial. Tap the next bright stripe to its right: "
        "will the dial read HIGHER, LOWER or the SAME?"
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
        "Tap the next bright stripe to its right and read the dial."
    )


def test_m1_explain_and_verdict_answer_first_on_the_three_axes():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["explain"]) == (
        "Higher: frequency runs low to high, left to right. Down is time, newest at top. "
        "Brightness is power: a brighter stripe is a stronger station, not a wider one."
    )
    assert _collapse(lesson.verdict) == "Higher: frequency runs low to high, left to right."


def test_m1_check_asks_about_the_time_axis():
    lesson = load_lesson_file(PACK)
    check = lesson.check
    assert check is not None
    assert _collapse(check["prompt"]) == (
        "A bright stripe has a dark gap partway down, then carries on. What happened?"
    )
    assert [(choice["key"], choice["label"]) for choice in check["choices"]] == [
        ("gap", "Nothing arrived for a while"),
        ("moved", "It changed frequency"),
        ("weaker", "A weaker station"),
    ]
    assert check["answer"] == "gap"
    for choice in check["choices"]:
        why = choice["why"]
        assert why.strip(), f"check choice {choice['key']!r} must keep a non-empty why"
        assert "\n" not in why, f"check choice {choice['key']!r} why must be one line"


def test_m1_says_noise_floor_or_nothing_never_grass_or_hd():
    lesson = load_lesson_file(PACK)
    texts = [
        ("concept", lesson.concept),
        *((f"stage:{stage}", body) for stage, body in lesson.stages.items()),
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
