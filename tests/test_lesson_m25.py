# ABOUTME: Tests the M25 "A Picture in the Air" pack loads as a valid six-stage intro — id 25, the
# ABOUTME: sstv image instrument on 2m (145.8 MHz), and the real-photo answer at the predict gate.

from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.sstv import DEFAULT_SSTV_HZ
from tests.test_lesson_m13 import assert_pack_remainder, assert_stage_copy
from tests.test_lessons_unit4 import _has, _mentions

PACK = (Path(__file__).resolve().parent.parent / "lesson_packs" / "25-sstv.yaml")


def test_m25_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 25
    assert lesson.slug == "sstv"


def test_m25_has_all_six_intro_stages_non_empty():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m25_uses_the_sstv_image_instrument_on_the_iss_downlink():
    # ARISS has run ISS SSTV on 437.550 MHz FM (Robot36) since 2026; the dial shows the pack's band
    # and the decoder runs DEFAULT_SSTV_HZ, so the two must agree.
    lesson = load_lesson_file(PACK)
    assert lesson.uses_sstv is True
    assert lesson.panels == ["sstv"]
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False
    assert lesson.tune is not None
    assert lesson.tune["center_hz"] == 437_550_000 == DEFAULT_SSTV_HZ


def test_m25_offers_the_real_photo_answer_as_a_predict_choice():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M25 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        assert isinstance(choice.get("key"), str) and choice["key"]
        assert isinstance(choice.get("label"), str) and choice["label"]
    # Mid-pass line sync cannot recover the format announced at the start.
    assert any(c["key"] == "vis-format" for c in lesson.choices)
    assert all(c["key"] != "photo" for c in lesson.choices)


def test_m25_explains_the_vis_header_and_tone_sweep_in_the_reveal():
    lesson = load_lesson_file(PACK)
    assert "explain" in lesson.sealed_stages
    reveal = lesson.stages["explain"].lower()
    assert "vis" in reveal
    assert "tone" in reveal


def test_m25_defines_a_ham_at_first_use():
    first = next(_mentions(load_lesson_file(PACK), "hams?"), None)
    assert first is not None, "Lesson 25 has no learner sentence naming a ham"
    where, sentence = first
    assert _has("amateur", sentence), (
        f"Lesson 25 {where} must say 'amateur' in its first ham sentence: {sentence!r}"
    )


def test_m25_says_the_vis_header_names_the_picture_format():
    first = next(_mentions(load_lesson_file(PACK), "VIS", case_sensitive=True), None)
    assert first is not None, "Lesson 25 has no learner sentence naming VIS"
    where, sentence = first
    assert _has("format", sentence), (
        f"Lesson 25 {where} must say 'format' in its first VIS sentence: {sentence!r}"
    )


def test_m25_defines_doppler_shift():
    mentions = list(_mentions(load_lesson_file(PACK), "Doppler"))
    assert mentions, "Lesson 25 has no learner sentence naming Doppler"
    undefined = [(where, sentence) for where, sentence in mentions
                 if not (_has("shift", sentence) and _has("toward|away", sentence))]
    assert not undefined, (
        "Lesson 25 must say 'shift' and 'toward' or 'away' in every Doppler sentence: "
        f"{undefined!r}"
    )


def test_m25_doppler_explains_received_frequency_shift_at_first_use():
    first = next(_mentions(load_lesson_file(PACK), "Doppler"), None)
    assert first is not None, "Lesson 25 has no learner sentence naming Doppler"
    where, sentence = first

    quantity = r"(?:frequency|pitch)"
    receiver = r"(?:the|your|our) (?:receiver|radio)"
    hear = rf"(?:you|we|{receiver}) (?:hears?|receives?|picks? up)"
    at_receiver = rf"(?:at|in|on) {receiver}"
    received = (rf"received (?:signal )?{quantity}|{quantity} (?:"
                rf"(?:that )?{hear}|(?:heard )?{at_receiver})")
    source = r"(?:it|the (?:station|space station|satellite|ISS|source))"
    motion = rf"(?:(?:as|when|while) (?:{source} (?:is )?)?)?"
    moving = r"(?:mov(?:es|ing)|com(?:es|ing)|head(?:s|ing)|speed(?:s|ing)|go(?:es|ing))"
    approach = (rf"(?:on|during) (?:its |the )?approach|{motion}"
                rf"(?:approach(?:es|ing)|{moving} (?:closer|towards? (?:you|us|{receiver})))")
    away = rf"(?:on|during) (?:its |the )?departure|{motion}(?:reced(?:es|ing)|{moving} away)"
    rise = r"higher|ris(?:es|ing)|increas(?:es|ing)|(?:goes|shifts?) up"
    fall = r"lower|falls?|falling|drops?|dropping|decreas(?:es|ing)|(?:goes|shifts?) down"

    def pair(direction, change, *, shared=False):
        # Pair either word order locally. Only the second change can inherit the first subject.
        subject = received + (rf"|it|{quantity}" if shared else "")
        verb = r"(?:(?:is|gets|goes|sounds|will) )?"
        explicit = (rf"(?:the )?(?:{subject}) {verb}(?:{change})"
                    rf"|{at_receiver},? (?:the )?{quantity} {verb}(?:{change})"
                    rf"|{hear} (?:an? |the )?(?:{change}) (?:{quantity}|one)")
        if shared:
            explicit += rf"|(?:{change})(?: (?:{quantity}|one))?"
            explicit += rf"|(?:an?|the) (?:{change}) (?:{quantity}|one)"
        effect = rf"(?:{explicit})"
        return rf"(?:{effect} (?:{direction})|(?:{direction}),? {effect})"

    join = r"(?:\s*[,;—]\s*|\s+)(?:(?:and|but|then) ){0,2}"
    assert any(_has(pair(*first_pair) + join + pair(*second_pair, shared=True), sentence)
               for first_pair, second_pair in (((approach, rise), (away, fall)),
                                               ((away, fall), (approach, rise)))), (
        f"Lesson 25 {where} must explain that Doppler raises the received frequency on approach "
        f"and lowers it moving away: {sentence!r}"
    )


M25_CHOICES = (
    ("vis-format", "The opening code"),
    ("more-sync", "The next line's sync tone"),
    ("more-brightness", "A brighter pixel"),
)
M25_DOPPLER = (
    "ARISS has sent ISS images on 437.550 MHz FM in Robot36 since 2026, with Doppler shift "
    "(about ±10 kHz): the received frequency is higher on approach, lower moving away; "
    "through 2025, 145.800 FM, often PD120."
)
M25_ANSWER = "The header that names the format"


def test_m25_loaded_copy_distinguishes_the_vis_header_from_line_sync():
    lesson = load_lesson_file(PACK)
    assert lesson.id == 25 and lesson.hardware == ["rtl-sdr"]
    assert_stage_copy(lesson, {
        "demo": (
            "Watch — hands off. The worked strip marks the VIS header: it opens a transmission "
            "and names the picture format. A sync tone starts each line. Pitch sets brightness."
        ),
        "try": (
            "Give it a minute or two and watch the gallery build. ARISS events have used 437.550 "
            "since 2026 (ariss.org lists each event's frequency and mode)."
        ),
        "predict": (
            "You join a pass halfway. Line sync is clear, but the decoder cannot tell which "
            "picture format to expect. Which cue did you miss? Lock it in."
        ),
        "observe": (
            "Clear sync lines up each row, but the format came from the header. What did the "
            "missing header leave the decoder unable to name?"
        ),
        "explain": (
            f"{M25_ANSWER}. SSTV hides nothing: no encryption, no key, just a format sender and "
            "receiver agree on. Each line is a sweep of tones, frequency as brightness, opened "
            "by a 1200-hertz sync tone; the VIS header names the mode once, at the start. Join "
            "late and the decoder may wait for a fresh start; the gallery reports the mode it "
            f"detected and has no selector. {M25_DOPPLER} Takeaway: a receiver hears only energy; "
            "a decoder that knows the format turns it into meaning."
        ),
    })
    assert lesson.predict_kind == "knowledge"
    assert tuple((chip["key"], chip["label"]) for chip in lesson.choices) == M25_CHOICES
    assert lesson.answer == ("vis-format",)
    assert lesson.verdict == (
        f"{M25_ANSWER}: sync starts each line, but only the VIS header says which format the "
        "picture is in."
    )
    assert_pack_remainder(
        PACK, "4fe8afd35ab184de9d79e8dde8cd296c191da4f5f27da48eb90a3c63a2afefde",
        stages={"demo", "try", "predict", "observe", "explain"},
        fields={"choices", "answer", "verdict", "predict_kind"},
    )
