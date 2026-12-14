# ABOUTME: Pins the Unit 13 opener's kit setup, separate receivers and badge-free text path.
# ABOUTME: Shares pack and offline route assertions for the Unit 13 lesson tests.

import re
from html import unescape
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lesson_file
from sigint101.units import teaching_position
from tests.test_instrument_fit import wrapped_lines
from tests.test_item_lint import lint_pack
from tests.test_legal_surfaces_retired import RETIRED_LAW
from tests.test_lesson_m28 import _LOCKOUT_RE
from tests.test_lesson_reading_load import _SEALED_PROSE_CLAIM
from tests.test_predict_prompt_chips import prompt_option_mismatch
from tests.test_templates import _section
from tests.test_voice import COMRADE_RE

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
PACK = PACK_DIR / "49-meet-portapack.yaml"

# Reference values for bench acceptance, not observations of delivered hardware.
BENCH_HARDWARE_REVISION = "R10C"
BENCH_USB_JACK = "USB-C"
BENCH_TELESCOPIC_EXTENDED_CM = 27
BENCH_TELESCOPIC_COLLAPSED_CM = 9.5
BENCH_SHORT_700_2700_SHAPE = "suction-base"

_TILE_BADGES = {49: [], 50: ["PortaPack"], 51: ["PortaPack"], 52: ["PortaPack"], 53: [], 54: []}
_CAPS = {"frame": 141, "demo": 60, "try": 60, "predict": 45, "operate": 60, "observe": 60,
         "explain": 120}


def _load_pack():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return load_lesson_file(PACK)


def check_pack(path, lesson, *, identity, hardware, panels, choices, answer, verdict, fit=()):
    assert (lesson.id, lesson.slug, lesson.title, lesson.type) == identity
    assert (lesson.hardware, lesson.panels) == (hardware, panels)
    assert lesson.predict_kind == "knowledge"
    assert lesson.requires_tx is False
    assert lesson.check is None
    order = (("frame", "demo", "try", "predict", "observe", "explain") if lesson.type == "intro"
             else ("predict", "operate", "observe", "explain"))
    assert lesson.stage_order == order
    assert lesson.concept.strip()
    assert [(c["key"], c["label"]) for c in lesson.choices] == choices
    assert lesson.answer == (answer,)
    assert lesson.verdict == verdict
    assert len(lesson.verdict) <= 150 and len(lesson.verdict.splitlines()) == 1
    for stage in order:
        copy = lesson.stages[stage]
        assert 0 < len(copy.split()) <= _CAPS[stage], (lesson.id, stage, copy)
        if stage in ("demo", "try", "operate", "observe"):
            for width, max_lines in fit:
                lines = wrapped_lines(copy, width)
                assert len(lines) <= max_lines, (lesson.id, stage, width, lines)

    explain = lesson.stages["explain"].strip()
    assert explain.count("Takeaway:") == 1
    assert re.search(r"Takeaway:\s+\S[^\n]*[.!?]$", explain)
    for copy in (lesson.title, lesson.concept, lesson.verdict, *lesson.stages.values(),
                 *(label for _, label in choices)):
        for guard in (RETIRED_LAW, _SEALED_PROSE_CLAIM, _LOCKOUT_RE):
            assert guard.search(copy) is None, copy
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert lint_pack(raw) == []
    assert prompt_option_mismatch(lesson.stages["predict"], lesson.choices) is None
    _source_urls(raw)


def _source_urls(raw):
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "cite sources in the pack"
    urls = []
    for source in sources:
        value = source.get("url") if isinstance(source, dict) else source
        assert isinstance(value, str), source
        url = urlsplit(value)
        assert url.scheme in {"http", "https"} and url.netloc, source
        urls.append(url)
    return urls


def assert_in_order(copy, *phrases):
    for phrase in phrases:
        _, found, copy = copy.partition(phrase)
        assert found, f"expected {phrase!r} in the remaining copy: {copy!r}"


def offline_client(tmp_path, **factories):
    return TestClient(create_app(pack_dir=PACK_DIR, data_dir=tmp_path,
                                 probe=lambda: RadioProbe(False, "test", "none"),
                                 list_devices=lambda: [], **factories))


def page_html(client, href):
    response = client.get(href)
    assert response.status_code == 200, (href, response.status_code)
    return response.text


def assert_unit_tile(html, lesson_id):
    tiles = re.findall(r'<a class="tile\b[^"]*" href="/lesson/(\d+)">(.*?)</a>', html, re.S)
    assert [int(n) for n, _ in tiles] == list(_TILE_BADGES)
    tile = dict(tiles)[str(lesson_id)]
    assert f'<span class="tile__code">L{teaching_position(lesson_id)}</span>' in tile
    badges = re.findall(r'<span class="tile__need">([^<]+)</span>', tile)
    assert badges == _TILE_BADGES[lesson_id]


def assert_text_stage(html, stage):
    section = _section(html, stage)
    assert section, stage
    assert not re.search(r'stage-panel--instrument|class="instrument\b|<canvas\b', section)
    return section


def _button(section, attribute, label):
    buttons = re.findall(r"<button\b([^>]*)>(.*?)</button>", section, re.S)
    matches = [attrs for attrs, body in buttons
               if re.search(attribute, attrs) and body.strip() == label]
    assert len(matches) == 1, (attribute, label, matches)
    assert not re.search(r"\s(?:disabled|hidden)(?:\s|=|$)", matches[0])
    return matches[0]


def attr(attrs, name):
    match = re.search(r'\s' + re.escape(name) + r'="([^"]*)"', attrs)
    assert match, (name, attrs)
    return unescape(match[1])


def assert_active(html, stage):
    section = _section(html, stage)
    assert section, f"{stage} panel is missing"
    assert " hidden" not in section.split(">", 1)[0], f"{stage} is not active"
    return section


def advance(client, lesson, html, stage):
    lesson_id = lesson.id
    next_stage = lesson.stage_order[lesson.stage_order.index(stage) + 1]
    control = _button(assert_active(html, stage), r'\sdata-nav="next"', "Next step")
    assert 'data-prediction-committed="0"' in html
    if stage == "predict":
        assert attr(control, "formmethod") == "post"
        assert attr(control, "name") == "stage"
        assert attr(control, "value") == next_stage
        response = client.post(attr(control, "formaction"), data={"stage": next_stage},
                               follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == f"/lesson/{lesson_id}"
    else:
        response = client.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": next_stage})
        assert response.status_code == 200
        assert response.json()["recorded"] is True and response.json()["stage"] == next_stage
    html = page_html(client, f"/lesson/{lesson_id}")
    assert_active(html, next_stage)
    assert 'data-prediction-committed="0"' in html
    return html


def finish_without_reception(client, lesson, html, *, start=None):
    order = lesson.stage_order
    for stage in order[order.index(start or order[0]):-1]:
        html = advance(client, lesson, html, stage)
    explain = assert_active(html, "explain")
    complete = _button(explain, r"\sdata-complete(?:\s|$)", "Complete lesson")
    assert attr(complete, "data-lesson") == str(lesson.id)
    outcome = client.post(f"/api/complete?lesson_id={lesson.id}")
    assert outcome.status_code == 200
    assert outcome.json() == {"completed": True, "lesson": lesson.id}
    assert client.app.state.progress.get_prediction(lesson.id) is None
    assert client.get("/api/receptions").json()["receptions"] == []
    assert all(stamp["count"] == 0 for stamp in client.get("/api/stamps").json()["stamps"])


def test_m49_identifies_ant_and_fits_antenna_before_power():
    lesson = _load_pack()
    check_pack(PACK, lesson, identity=(49, "meet-portapack", "Meet the PortaPack", "intro"),
               hardware=[], panels=[],
               choices=[("needs-recon", "No, it needs the Recon"),
                        ("works-alone", "Yes, it works alone"),
                        ("cable-only", "Only with a cable")],
               answer="works-alone",
               verdict=("Yes, it works alone: the HackRF inside the kit is its own radio "
                        "and needs no Recon."))
    assert lesson.tune is None
    assert lesson.stages["frame"].startswith("Comrade,")
    assert len(COMRADE_RE.findall(lesson.stages["frame"])) == 1
    assert not COMRADE_RE.search(" ".join(
        [lesson.concept, lesson.verdict, *(c["label"] for c in lesson.choices),
         *(text for stage, text in lesson.stages.items() if stage != "frame")]))
    assert "If the kit is missing or off, read along and tap Next step." in lesson.stages["frame"]
    assert_in_order(lesson.stages["demo"], "port marked ANT", "sliding metal rod", "center pin",
                    "tighten it by hand", "Extend it fully", "microSD card with power off",
                    "Switch on", "startup version, battery and card status")
    assert_in_order(lesson.stages["explain"], "ANT takes that plug",
                    "CLKIN and CLKOUT carry timing signals")
    assert_in_order(lesson.stages["try"], "turn the wheel", "Press the center to open Receive",
                    "tap Receive", "back arrow", "main menu")


def test_m49_separate_charge_and_uncabled_observe_match_prediction():
    lesson = _load_pack()
    assert "a separate charger with the USB cable that fits" in lesson.stages["demo"]
    assert "Imagine the Recon is switched off in its bag." in lesson.stages["predict"]
    assert_in_order(lesson.stages["observe"], "each device has its own antenna",
                    "no cable joins them", "The kit shows its own Receive menu",
                    "The Recon shows this lesson")
    assert lesson.answer == ("works-alone",)
    explain = lesson.stages["explain"]
    antenna_lines = re.split(r"(?<=[.!?])\s+", explain)
    tire_lines = [line for line in antenna_lines if re.search(r"\btire sensors\b", line)]
    assert len(tire_lines) == 1
    tire_line = tire_lines[0]
    assert_in_order(tire_line, "sliding rod", "telescopic whip for FM",
                    "24 cm at 315 MHz", "17 cm at 433.92 MHz")
    assert not re.search(r"\b(?:cabled|short)\b", tire_line, re.I)
    assert "40–860 MHz whip is a small UHF antenna whose quarter wave is near 830 MHz" in explain


def test_m49_text_path_does_not_claim_kit_status(tmp_path):
    lesson = _load_pack()
    with offline_client(tmp_path) as client:
        assert_unit_tile(page_html(client, "/unit/13"), lesson.id)
        html = page_html(client, "/lesson/49")
        for stage in ("demo", "try", "predict", "observe"):
            section = assert_text_stage(html, stage)
            assert "data-adsb-panel" not in section and "data-tune-strip" not in section
        assert "If the kit is missing or off" in _section(html, "frame")
        finish_without_reception(client, lesson, html)
