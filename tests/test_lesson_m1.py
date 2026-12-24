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


def test_m1_screens_and_answers():
    lesson = load_lesson_file(PACK)
    assert [(s.step, s.kind, s.heading) for s in lesson.screens] == [
        ("frame", "text", "Your radio"),
        ("frame", "text", "Counting waves"),
        ("frame", "text", "Bands and FM"),
        ("frame", "text", "From left to right"),
        ("demo", "text", "How to read a row"),
        ("demo", "text", "Where time goes"),
        ("demo", "text", "What the colors mean"),
        ("demo", "text", "Black lines and dim seams"),
        ("demo", "instrument", "Watch it happen"),
        ("try", "text", "Read two frequencies"),
        ("try", "instrument", "Your turn"),
        ("predict", "question", "Question"),
        ("observe", "text", "Worked example · one column"),
        ("observe", "text", "Follow a live column"),
        ("observe", "instrument", "Observe"),
        ("explain", "result", "What a gap leaves open"),
        ("explain", "takeaway", "Takeaway"),
        ("check", "check", "Check"),
    ]
    assert lesson.choices == [
        {"key": "earlier", "label": "It was there earlier"},
        {"key": "appeared", "label": "It has just appeared"},
        {"key": "shifted", "label": "It moved in frequency"},
    ]
    assert lesson.answer == ("earlier",)
    assert lesson.check == {
        "prompt": "A stripe blends into the background for a few rows, "
        "then returns at the same frequency. What did the waterfall show during "
        "that break?",
        "choices": [
            {
                "key": "gap",
                "label": "No signal stood out",
                "why": "Those rows show only noise. The waterfall alone cannot say why.",
            },
            {
                "key": "moved",
                "label": "It changed frequency",
                "why": "A detectable move to another frequency would put a stripe "
                "beside the old column.",
            },
            {
                "key": "weaker",
                "label": "A weaker station",
                "why": "A weaker signal can fade into noise. This picture shows no "
                "detectable stripe in those rows.",
            },
        ],
        "answer": "gap",
    }
    assert lesson.cues == {
        "demo": {"picture": "Watch new rows enter at the top."},
        "try": {"controls": "Tap two stripes. Read both in MHz."},
        "observe": {"picture": "Follow one column for two new rows."},
    }
    assert lesson.verdict == (
        "It was there earlier. New rows arrive on top, so the bottom rows are the older ones."
    )
    assert lesson.concept == (
        "Read across for frequency and down into the past. Compare colors within a row to "
        "see which signals stand out from the background."
    )


def test_m1_frame_copy():
    assert load_lesson_file(PACK).stages["frame"] == (
        "## Your radio\n"
        "The Recon is the computer and radio you’re using. Its receiver picks up radio waves "
        "through an antenna. Software does much of the work of reading them. That’s a "
        "software-defined radio (SDR). The one inside is an RTL-SDR.\n"
        "\n"
        "## Counting waves\n"
        "A wave repeats. Its frequency tells you how many times per second. One repeat per "
        "second is one hertz (Hz). A thousand Hz makes one kHz. A million Hz makes one MHz.\n"
        "\n"
        "## Bands and FM\n"
        "A band is a stretch of frequencies. FM is short for frequency modulation. It carries "
        "sound by varying a wave’s frequency.\n"
        "\n"
        "## From left to right\n"
        "You’ll soon see a picture of the US FM broadcast band. It runs from 88\xa0MHz on the "
        "left to 108\xa0MHz on the right. That width, called the span, is 20\xa0MHz."
    )


def test_m1_demo_copy():
    assert load_lesson_file(PACK).stages["demo"] == (
        "## How to read a row\n"
        "Each little block across the picture covers a narrow slice of frequencies called a "
        "bin. One pass across the band, called a sweep, fills one row.\n"
        "\n"
        "## Where time goes\n"
        "The picture moves. It’s called a waterfall. Each new row goes on top and pushes "
        "older rows down. Pick a spot across the top. Follow that column down to look back in "
        "time at the same frequency.\n"
        "\n"
        "## What the colors mean\n"
        "Within a row, color shows power, or signal strength. Dark blue is weak. Then come "
        "turquoise, green, yellow and red. In the red-night theme, read dark red to light "
        "red. A stripe that stands out from the background noise could be a station.\n"
        "\n"
        "## Black lines and dim seams\n"
        "The radio scans the band in eight pieces of 2.5\xa0MHz. A thin black line marks the "
        "middle of a piece, where there’s no reading. A dim seam marks an edge, where the "
        "radio hears less. Neither means that a frequency is quiet."
    )


def test_m1_try_copy():
    assert load_lesson_file(PACK).stages["try"] == (
        "## Read two frequencies\n"
        "Tap the middle of a stripe. The dial below the picture shows its frequency in MHz. "
        "Read it, then tap another stripe and read again. If you see fewer than two stripes, "
        "tap two other places. Without a radio the dial stays put, so read on."
    )


def test_m1_predict_copy():
    assert load_lesson_file(PACK).stages["predict"] == (
        "## Question\n"
        "A stripe stands out in the bottom rows. It’s missing from the top rows. What "
        "does the picture tell you about the signal?"
    )


def test_m1_observe_copy():
    assert load_lesson_file(PACK).stages["observe"] == (
        "## Worked example · one column\n"
        "Imagine five rows and read them from the bottom up: three with a red stripe, then "
        "two with only blue background at that spot. The stripe was there earlier. The last "
        "two sweeps show no signal standing out there.\n"
        "\n"
        "## Follow a live column\n"
        "Pick a stripe or a patch of background. Watch the top of that column for two more "
        "rows. What stayed the same? What changed? No picture? Use the five rows from the "
        "example."
    )


def test_m1_explain_copy():
    assert load_lesson_file(PACK).stages["explain"] == (
        "## What a gap leaves open\n"
        "It was there earlier. New rows arrive on top, so the bottom rows are older. When a "
        "stripe ends, the picture can’t tell you why. Even if a new stripe starts nearby, it "
        "can’t tell you whether that’s the same station."
    )


def test_m1_demo_cue_fits():
    lesson = load_lesson_file(PACK)
    assert len(wrapped_lines(lesson.cues["demo"]["picture"], 35)) <= 2


def test_m1_check_asks_about_the_time_axis():
    lesson = load_lesson_file(PACK)
    check = lesson.check
    assert check is not None
    assert _collapse(check["prompt"]) == (
        "A stripe blends into the background for a few rows, then returns at the "
        "same frequency. What did the waterfall show during that break?"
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
