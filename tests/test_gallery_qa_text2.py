# ABOUTME: Pins the second batch of learner copy fixes from the 800x480 gallery QA pass.
# ABOUTME: Checks wording updates, no-break characters, and 800x480 line wrapping in Chromium.

import json
import re
from collections import Counter
from pathlib import Path

import pytest

from sigint101.app import PACK_DIR
from sigint101.lessons import load_lessons
from tests.test_platform_layout import (
    THEMES,
    _open,
    _panel_order,
    _probe,
    _report_errors,
    _seek,
)
from tests.test_platform_layout import browser as browser
from tests.test_platform_layout import course as course

ACCEPT_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "kit_rating_accept.json"
NBSP = "\u00a0"
WJ = "\u2060"


@pytest.fixture(scope="module")
def lessons():
    return load_lessons(PACK_DIR)


def _learner_text(lesson):
    yield "title", lesson.title
    yield "concept", lesson.concept
    yield from lesson.stages.items()
    yield "verdict", lesson.verdict
    for choice in lesson.choices:
        yield f"predict.{choice['key']}.label", choice["label"]
    if lesson.check:
        yield "check.prompt", lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            yield f"check.{choice['key']}.label", choice["label"]
            yield f"check.{choice['key']}.why", choice["why"]


def _choice_pairs(lesson):
    return [(choice["key"], choice["label"]) for choice in lesson.choices]


def test_l15_predict_maps_shorter_and_longer_to_the_pages_q30(lessons):
    lesson = lessons[15]
    assert lesson.stages["predict"] == (
        "Two pages reach the console. One shows “(tone only),” the other “text withheld · 24 "
        "chars.” The tone-only page is the shorter one; the other is the longer one. "
        "Which one had words for the console to drop? Lock it in."
    )
    assert _choice_pairs(lesson) == [
        ("shorter", "The shorter one"),
        ("longer", "The longer one"),
        ("both", "Both of them"),
    ]
    assert lesson.answer == ("longer",)


def test_l11_frame_says_where_the_cardputer_setup_is_covered_q32(lessons):
    frame = lessons[11].stages["frame"]
    assert "The Cardputer is a pocket keyboard computer;" in frame
    assert "covers its setup in full." in frame
    assert "introduces the Cardputer" not in frame


def test_l4_observe_names_the_predicts_worked_case_q33(lessons):
    observe = lessons[4].stages["observe"]
    assert "190\xa0kHz is ten lots of 19\xa0kHz" in observe
    assert "Each lot contributes 3\xa0Hz of error. Ten lots give you 30\xa0Hz." in observe
    assert "the clock example" not in observe


def test_l3_predict_gives_readings_not_the_answer_q35(lessons):
    lesson = lessons[3]
    assert " ".join(lesson.predict_prompt.split()) == (
        "Two setups use the same receiver settings and the same station. "
        "Their pictures show much the same colors. "
        "Left: REF −50 dB, base −50 dB. Right: REF −70 dB, base −50 dB. "
        "Which one gets less power from the station?"
    )
    assert _choice_pairs(lesson) == [
        ("lower-left", "The left one"),
        ("lower-right", "The right one"),
        ("undecided", "Can't tell"),
    ]
    assert lesson.answer == ("lower-right",)
    assert lesson.verdict.startswith("The right one gets less power from the station.")


def test_l6_frame_names_what_comes_before_both_q36(lessons):
    frame = lessons[6].stages["frame"]
    assert (
        "You set the gain and checked the clock; now the part that comes before both: the antenna."
    ) in frame
    assert "in front of them" not in frame


def test_l3_try_supplies_worked_readings_q37(lessons):
    assert "If REF shows a dash" in lessons[3].stages["try"]
    assert lessons[3].stages["try"].endswith("REF −43\xa0dB · base −43\xa0dB.")


def test_all_course_long_q38(lessons):
    assert (
        "All course long, the waterfall has painted signals as color across a band."
    ) in lessons[22].stages["frame"]
    assert (
        "All course long you trusted the waterfall but never asked what it is."
    ) in lessons[23].stages["frame"]
    offenders = [
        (lesson.id, part, text)
        for lesson in lessons.values()
        for part, text in _learner_text(lesson)
        if re.search(r"All course(?! long\b)", text)
    ]
    assert offenders == [], f"'All course' without 'long' in learner text: {offenders}"


def test_try_points_back_to_the_demo_figure_q39(lessons):
    l21 = lessons[21]
    l23 = lessons[23]
    assert (
        "In the Demo diagram, an LO at 90.0 MHz slides a 90.2 MHz input down to 0.2 MHz."
    ) in l21.stages["try"]
    assert "diagram above" not in l21.stages["try"]
    assert (
        "Follow the Demo picture: at 2.4 MSPS, a tone 1.3 MHz above center can land 1.1 MHz "
        "below center."
    ) in l23.stages["try"]
    assert l21.visuals == {"demo": "mixer-difference"}
    assert l23.visuals == {"demo": "nyquist-foldback"}


def test_l28_frame_says_who_switches_transmit_on_q40(lessons):
    frame = lessons[28].stages["frame"]
    assert (
        "The box ships with transmit off; the course never turns it on for you; "
        "you switch it on yourself, here."
    ) in frame
    assert "never turns it on. Bench" not in frame


def test_l53_operate_names_the_telescopic_whip_q43(lessons):
    assert (
        "fit a 700–2700 MHz antenna or the telescopic whip for lower UHF"
    ) in lessons[53].stages["operate"]


def test_l52_explain_names_the_recons_ant500_q44(lessons):
    assert (
        "The Recon's ANT500 is rated only to 1 GHz, below ADS-B's 1090 MHz, so the Recon's scope "
        "can stay empty while the kit lists aircraft."
    ) in lessons[52].stages["explain"]
    rows = json.loads(ACCEPT_FIXTURE.read_text(encoding="utf-8"))["accept"]
    expected_id = "lesson:52|2a1bd73ba710293a43ff72168d913041a57fa2cedfc4a2bd35c63d3fda6a673d"
    expected_text = (
        "the recon's ant500 is rated only to 1 ghz, below ads-b's 1090 mhz, so the recon's scope "
        "can stay empty while the kit lists aircraft"
    )
    matches = [row for row in rows if row["id"] == expected_id]
    assert len(matches) == 1, f"missing accept row {expected_id}"
    assert matches[0]["text"] == expected_text


def test_exit_labels_are_quoted_q47(lessons):
    assert "(“Exit SIGINT 101,” then “Tap again to exit”)" in lessons[66].stages["frame"]
    assert (
        "Home, “Exit SIGINT 101,” then “Tap again to exit,” join Wi-Fi, reopen SIGINT 101 "
        "and this lesson."
    ) in lessons[68].stages["operate"]


def test_l66_uses_the_panels_not_recording_words_q49(lessons):
    lesson = lessons[66]
    assert _choice_pairs(lesson) == [
        ("still-recording", "Still recording"),
        ("waiting-report", "Waiting for analysis"),
        ("paused-now", "Not recording"),
    ]
    assert lesson.answer == ("paused-now",)
    assert lesson.stages["explain"].startswith(
        "Not recording is the state between stopping and starting a recording."
    )
    assert lesson.verdict == (
        "Not recording: a connected panel shows it after Stop, and the Orbic line turns white "
        "if enabled."
    )
    assert lesson.stages["observe"].startswith("If recording, tap Stop on the web page.")
    assert lesson.stages["demo"] == (
        "Watch the panel. It checks every few seconds and shows whether the Orbic records. "
        "It cannot start or stop one. It never uses the Recon's SDR."
    )


def test_no_screen_size_in_learner_text_q50(lessons):
    assert (
        "newest-first warnings on this screen while leaving the built-in RTL-SDR free for "
        "other bands."
    ) in lessons[68].concept
    hits = [
        (lesson.id, part)
        for lesson in lessons.values()
        for part, text in _learner_text(lesson)
        if "800x480" in text.casefold()
    ]
    assert hits == [], f"800x480 in learner text: {hits}"


def test_flagged_fields_carry_no_break_characters_q67_new19(lessons):
    l1_frame = lessons[1].stages["frame"]
    for token in ("88", "20", "108"):
        assert f"{token}{NBSP}MHz" in l1_frame
        assert not re.search(rf"(?<![0-9.]){token} MHz\b", l1_frame)

    l19_explain = lessons[19].stages["explain"]
    assert f"Wi-{WJ}Fi" in l19_explain
    assert not re.search(rf"Wi-(?!{WJ})", l19_explain)

    l41_try = lessons[41].stages["try"]
    assert f"0{NBSP}dBm" in l41_try
    assert f"1{NBSP}mW" in l41_try
    assert not re.search(r"(?<![0-9.])0 dBm\b", l41_try)
    assert not re.search(r"(?<![0-9.])1 mW\b", l41_try)

    l43_explain = lessons[43].stages["explain"]
    assert f"+22{NBSP}dBm" in l43_explain
    assert l43_explain.count(f"8{NBSP}dBm") == 2
    assert not re.search(r"(?<![0-9.])(?:22|8) dBm\b", l43_explain)

    for lid, stage, tokens in (
        (13, "observe", ("12,350 ft", "20 nm")),
        (57, "try", ("20 MHz", "98 MHz")),
        (58, "predict", ("200 kHz", "400 kHz")),
        (58, "explain", ("146.520 MHz", "446.000 MHz")),
    ):
        for token in tokens:
            assert token.replace(" ", NBSP) in lessons[lid].stages[stage]
            assert token not in lessons[lid].stages[stage]

    l58_title = lessons[58].title
    assert f"Weather{NBSP}and{NBSP}Calling" in l58_title
    assert "Weather and" not in l58_title
    assert "and Calling" not in l58_title

    l59_check = lessons[59].check
    assert l59_check is not None
    prompt = l59_check["prompt"]
    assert re.search(rf"\bUV-{WJ}5R\b", prompt)
    assert re.search(rf"\bUV-{WJ}5RM\b", prompt)
    assert not re.search(rf"UV-(?!{WJ})", prompt)
    l59_labels = {choice["key"]: choice["label"] for choice in l59_check["choices"]}
    for key in ("same-img", "uv5r-model"):
        label = l59_labels[key]
        assert re.search(rf"\bUV-{WJ}5R\b", label), (key, label)
        assert not re.search(rf"UV-(?!{WJ})", label), (key, label)

    l62_operate = lessons[62].stages["operate"]
    assert re.search(rf"\bUV-{WJ}5RM\b", l62_operate)
    assert re.search(rf"\bUV-{WJ}5Rs\b", l62_operate)
    assert not re.search(rf"UV-(?!{WJ})", l62_operate)


def _token_pattern(token: str) -> str:
    prefix = r"(?<![0-9.])" if token[0].isdigit() else r"\b"
    escaped = re.escape(token)
    escaped = escaped.replace(r"\ ", f"[ {NBSP}]")
    escaped = escaped.replace(r"\-", f"-{WJ}?")
    return f"{prefix}{escaped}\\b"


FLAGGED_SCREENS = (
    (1, "walk", "frame", ("88 MHz", "20 MHz", "108 MHz")),
    (19, "walk", "explain", ("Wi-Fi",)),
    (41, "walk", "try", ("0 dBm", "1 mW")),
    (43, "walk", "explain", ("22 dBm", "8 dBm")),
    (13, "walk", "observe", ("12,350 ft", "20 nm")),
    (57, "walk", "try", ("20 MHz", "98 MHz")),
    (58, "walk", "predict", ("200 kHz", "400 kHz")),
    (58, "walk", "explain", ("146.520 MHz", "446.000 MHz", "Weather and Calling")),
    (59, "check", "check", ("UV-5R", "UV-5RM")),
    (59, "missed", "check", ("UV-5R", "UV-5RM")),
    (62, "walk", "operate", ("UV-5RM", "UV-5Rs")),
)


@pytest.mark.slow
def test_no_flagged_token_breaks_across_lines_at_800x480(course, browser):
    lessons, pages, _ = course
    offenders = []
    found = Counter()
    screens = [
        (*flagged, occ)
        for flagged in FLAGGED_SCREENS
        for occ in range(_panel_order(lessons[flagged[0]]).count(flagged[2]))
    ]
    for theme in THEMES:
        for lid, state, stage, tokens, occ in screens:
            _open(browser, pages[lid][state], theme)
            _seek(browser, stage, occ)
            specs = [{"token": tok, "pattern": _token_pattern(tok)} for tok in tokens]
            snap = _probe(
                browser,
                f"const specs = {json.dumps(specs)};\n"
                """
                const roots = [panel(), $('.statusbar__title')].filter(Boolean);
                const range = document.createRange();
                const found = Object.fromEntries(specs.map(s => [s.token, 0]));
                const splits = [];
                for (const root of roots) {
                  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                    if (!node.data || !visible(node.parentElement)) continue;
                    for (const spec of specs) {
                      const re = new RegExp(spec.pattern, 'g');
                      for (const match of node.data.matchAll(re)) {
                        found[spec.token] += 1;
                        range.setStart(node, match.index);
                        range.setEnd(node, match.index + match[0].length);
                        const tops = [...new Set(
                          [...range.getClientRects()]
                            .filter(r => r.width > 0)
                            .map(r => Math.round(r.top))
                        )].sort((a, b) => a - b);
                        if (tops.length > 1) {
                          splits.push({token: spec.token, tops});
                        }
                      }
                    }
                  }
                }
                return {found, splits};
                """,
            )
            for tok in tokens:
                found[f"L{lid} {stage} ({state}, {theme}): token {tok!r}"] += snap["found"][tok]
            for hit in snap["splits"]:
                offenders.append(
                    f"({lid}, {stage!r}, {state!r}, {theme!r}, {hit['token']!r}, {hit['tops']})"
                )
    offenders.extend(f"{where} not found" for where, count in found.items() if not count)
    _report_errors(offenders)


def test_l3_explain_limits_the_claim_new17(lessons):
    explain = lessons[3].stages["explain"]
    assert "You have evidence of less power at the reference frequency." in explain
    assert "Also check whether the station itself changed." in explain
    assert "likelier" not in explain


def test_l1_and_l3_do_not_overclaim_new21(lessons):
    assert "Within a row, color shows power, or signal strength." in lessons[1].stages["demo"]
    assert "the picture can’t tell you why" in lessons[1].stages["explain"]
    assert lessons[3].concept == (
        "Compare a known station with its baseline before you trust an empty picture. "
        "A lower REF shows less power there. It can’t identify a faulty part."
    )


def test_l11_explain_says_the_receiver_multiplies_new24(lessons):
    explain = lessons[11].stages["explain"]
    assert (
        "each symbol a chirp sweeping across the band; "
        "the receiver multiplies it by a reference down-chirp."
    ) in explain
    assert "band, multiplied by" not in explain


def test_l23_teaches_the_half_rate_edge_and_filters_weaken_new32(lessons):
    observe = lessons[23].stages["observe"]
    explain = lessons[23].stages["explain"]
    assert (
        "So a wave more than half your tick rate from center, past the window's edge — "
        "what does it look like?"
    ) in observe
    assert (
        "a false line at the wrong frequency, so receivers filter out-of-window signals before "
        "sampling, which weakens a ghost but rarely erases it."
    ) in explain
    assert "faster than your ticks" not in observe
    assert "every receiver filters it out" not in explain
