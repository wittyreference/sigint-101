# ABOUTME: Tests the M9 "The Carrier That Vanishes" OOK lesson pack loads as a valid intro.
# ABOUTME: Covers its final check, non-empty teaching stages, choices, and 433.92 MHz tune.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.spectrum import SPAN_GUARD_BINS, hop_plan, target_span

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "09-on-off-keying.yaml"


def test_m9_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 9
    assert lesson.slug == "on-off-keying"


def test_m9_has_all_intro_stages_and_a_final_check():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m9_needs_a_radio_and_does_not_transmit():
    # M9 watches a 433 MHz OOK carrier blink on the waterfall, so it needs a real RTL-SDR; the
    # console only receives (the Flipper does any transmitting), so it must not flag requires_tx.
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m9_starts_the_instrument_on_the_433_ism_band():
    # The whole lesson is "watch the carrier vanish" at 433.92 MHz; a learner cannot hand-tune the
    # FM default across to it, so the pack must point the sweep at the ISM band itself.
    lesson = load_lesson_file(PACK)
    assert lesson.tune is not None, "M9 must declare its own tune band"
    assert lesson.tune["center_hz"] == 433_920_000
    assert lesson.tune["low_hz"] < 433_920_000 < lesson.tune["high_hz"]


def test_m9s_carrier_lands_on_measured_bins_close_to_the_middle_of_the_waterfall():
    # Centred exactly, the 2 MHz span is one rtl_power hop whose centre bin (433.92 itself) is never
    # measured, so the carrier vanished for the wrong reason. The console offsets the sweep a few
    # bins (spectrum.target_span); with bins fine enough, that offset stays a sliver of the span,
    # so the carrier still reads as the middle of the waterfall.
    lesson = load_lesson_file(PACK)
    tune = lesson.tune
    low, high, bin_size = target_span(tune["center_hz"], tune["span_hz"], tune["bin_hz"])
    plan = hop_plan(low, high, bin_size)
    assert all(abs(hop - 433_920_000) >= SPAN_GUARD_BINS * plan.step for hop in plan.centres)
    offset = abs((low + high) // 2 - 433_920_000)
    assert offset <= 0.05 * tune["span_hz"], f"the carrier sits {offset} Hz off the middle"


def test_m9_predict_choices_are_well_formed_string_key_label():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M9 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"


# The console renders no Markdown: stage text reaches the page as plain text, so a word wrapped in
# asterisks for emphasis shows the learner the asterisks themselves.
EMPHASIS = re.compile(r"\*[^\s*][^*]*?\*")


def _stage_texts(lesson):
    """Each stage's learner text in walk order; the check stage gives its prompt, chips and whys."""
    texts = [(stage, lesson.stages[stage]) for stage in lesson.stage_order
             if stage in lesson.stages]
    if lesson.check:
        texts.append(("check", lesson.check["prompt"]))
        texts += [("check", choice[field]) for choice in lesson.check["choices"]
                  for field in ("label", "why")]
    return texts


def test_m9_wraps_no_word_in_asterisks():
    marked = [f"{stage}: {match.group()}" for stage, text in _stage_texts(load_lesson_file(PACK))
              for match in EMPHASIS.finditer(text)]
    assert not marked, f"M9 shows Markdown emphasis as literal asterisks: {marked}"
