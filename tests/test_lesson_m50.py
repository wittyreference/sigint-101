# ABOUTME: Pins the PortaPack FM lesson's sweep, WFM comparison and gain guidance.
# ABOUTME: Checks the frozen planned axis independently of the live sweep and dial.

import re
from decimal import Decimal
from html import unescape

from sigint101.lessons import load_lesson_file
from tests.test_lesson_m49 import (
    PACK_DIR,
    assert_in_order,
    assert_unit_tile,
    check_pack,
    finish_without_reception,
    offline_client,
    page_html,
)
from tests.test_templates import _section

PACK = PACK_DIR / "50-portapack-find-hear.yaml"

BENCH_LOOKING_GLASS_MENU = "main menu"
BENCH_WFM_PATH = ("Receive", "Audio", "WFM")
BENCH_WFM_ALT_APP = "Radio"

PLANNED_FM_HZ = (88_000_000, 98_000_000, 108_000_000)


def _load_pack():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return load_lesson_file(PACK)


def planned_axis_hz(section_html):
    """Read the axis's left, middle and right labels, not incidental prose or live ticks."""
    axis = re.search(r'<div\b[^>]*class="waterfall__axis"[^>]*>(.*?)</div>', section_html, re.S)
    assert axis, "the frozen panel is missing its waterfall axis"
    labels = re.findall(r"<(span|b)\b[^>]*>([^<]+)</\1>", axis[1])
    assert [tag for tag, _ in labels] == ["span", "b", "span"]
    texts = [unescape(label).strip() for _, label in labels]
    label, divider, tick = texts[1].partition("·")
    labelled = bool(divider) and label.strip() == "Planned sweep"
    if labelled:
        texts[1] = tick.strip()

    hz = []
    for text in texts:
        match = re.fullmatch(r"(\d+(?:\.\d{1,6})?)\s+MHz", text)
        assert match, f"expected a whole MHz label, got {text!r}"
        hz.append(int(Decimal(match[1]) * 1_000_000))
    return hz, labelled


def assert_fm_chrome(client, html):
    frozen = _section(html, "predict")
    assert "instrument--frozen" in frozen
    assert not re.search(r"<canvas\b|badge--sample|data-sample|data-freq\b", frozen)

    # An actual live sweep and its interactive dial are rendered outside the frozen panel.
    for stage in ("demo", "try", "observe"):
        assert '<canvas class="waterfall"' in _section(html, stage)
    live = _section(html, "try")
    assert "data-freq" in live and "data-stations-open" in live
    assert "data-stations-cancel" in live
    sweep = client.app.state.sweeper
    assert (sweep.low, sweep.high) == (PLANNED_FM_HZ[0], PLANNED_FM_HZ[-1])


def test_m50_reads_a_station_without_retuning_the_sweep():
    lesson = _load_pack()
    check_pack(
        PACK, lesson, identity=(50, "portapack-find-hear", "Find it, then hear it", "intro"),
        hardware=["rtl-sdr", "portapack"], panels=[], fit=((58, 3),),
        choices=[("place", "Station frequency"), ("strength", "Signal strength"),
                 ("sound", "Program sound")],
        answer="sound",
        verdict="The kit plays the program sound. The waterfall shows signal energy.",
    )
    assert lesson.tune is None
    assert "No kit today? Watch the Recon or tap Next step." in lesson.stages["frame"]
    assert_in_order(lesson.stages["demo"], BENCH_LOOKING_GLASS_MENU, "open Looking Glass",
                    "MIN to 88 MHz", "MAX to 108 MHz", "SPECTR, the scrolling waterfall")
    assert_in_order(lesson.stages["try"], "Tap the Recon's dial for stations",
                    "Read a listed frequency", "tap Cancel",
                    "that frequency on the kit's waterfall")


def test_m50_audio_follows_predict_and_distinguishes_no_sound_from_no_stripe():
    lesson = _load_pack()
    receive, audio, wfm = BENCH_WFM_PATH
    assert "WFM" not in lesson.stages["try"]
    assert "same frequency on both waterfalls" in lesson.stages["predict"]
    assert_in_order(lesson.stages["observe"],
                    f"Open {receive}, then {audio} or {BENCH_WFM_ALT_APP}",
                    f"Pick {wfm} (wide FM)", "Tune to that frequency", "Listen",
                    "Look for the stripe")
    assert "No sound and no stripe are different observations." in lesson.stages["explain"]
    assert "Match frequency, not color or brightness." in lesson.stages["explain"]
    assert lesson.answer == ("sound",)


def test_m50_receive_gain_and_passive_antenna_power_are_separate():
    lesson = _load_pack()
    explain = lesson.stages["explain"]
    assert "AMP boosts the signal at the input." in explain
    assert "LNA and VGA set gain later in the receiver." in explain
    assert "Start with AMP off, LNA 16, VGA 16." in explain
    assert "The passive whip uses no antenna-port power." in explain
    assert "The HackRF input limit is −5 dBm." in explain


def test_m50_frozen_predict_axis_uses_planned_88_to_108_mhz_span(tmp_path):
    lesson = _load_pack()
    assert lesson.tune is None
    with offline_client(tmp_path) as client:
        assert_unit_tile(page_html(client, "/unit/13"), lesson.id)
        html = page_html(client, "/lesson/50")
        assert planned_axis_hz(_section(html, "predict")) == (list(PLANNED_FM_HZ), True)
        assert_fm_chrome(client, html)
        finish_without_reception(client, lesson, html)
