# ABOUTME: Pins the learner copy corrected by the 800x480 gallery review.
# ABOUTME: Checks lesson feedback, APT replay wording, and the overload figure on the kiosk routes.

import re

import pytest

from sigint101.app import PACK_DIR
from sigint101.lessons import load_lessons
from tests.test_platform_layout import THEMES, _open, _probe, _report_errors, _seek
from tests.test_platform_layout import browser as browser
from tests.test_platform_layout import course as course
from tests.test_run40_ledger import _get, _lesson_page, _unit46_client
from tests.test_worked_examples import Markup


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


def test_l1_check_prompt_and_gap_why_q4_q21(lessons):
    check = lessons[1].check
    assert check is not None
    assert " ".join(check["prompt"].split()) == (
        "A stripe blends into the background for a few rows, then returns at the "
        "same frequency. What did the waterfall show during that break?"
    )
    whys = {choice["key"]: choice["why"] for choice in check["choices"]}
    assert whys["gap"] == "Those rows show only noise. The waterfall alone cannot say why."
    for choice in check["choices"]:
        assert not choice["why"].casefold().startswith(choice["label"].casefold()), choice


@pytest.mark.slow
@pytest.mark.parametrize("lid", [1, 2, 3, 4])
def test_pilot_check_result_last_line_visible_at_800x480(course, browser, lid):
    _, pages, _ = course
    offenders = []
    for theme in THEMES:
        for state in ("right", "missed", "retried"):
            _open(browser, pages[lid][state], theme, hold=True)
            _seek(browser, "check")
            snap = _probe(browser, """
              const p = panel(), result = $('.check__result', p), foot = $('.stage-foot', p);
              if (!result || !foot) return {missing: !result ? 'result' : 'footer'};
              const inner = clientBox(result), bottom = rect(result)[3], footTop = rect(foot)[1];
              const out = (line, box) => Math.max(0, box[0] - line[0], box[1] - line[1],
                                                  line[2] - box[2], line[3] - box[3]);
              function pixelsOut(line) {
                let px = Math.max(out(line.box, inner), out(line.box, view));
                for (let el = line.el.parentElement; el; el = el.parentElement) {
                  const css = getComputedStyle(el), box = clientBox(el);
                  if (['inline', 'contents'].includes(css.display)) continue;
                  if (css.overflowX !== 'visible') {
                    px = Math.max(px, box[0] - line.box[0], line.box[2] - box[2]);
                  }
                  if (css.overflowY !== 'visible') {
                    px = Math.max(px, box[1] - line.box[1], line.box[3] - box[3]);
                  }
                }
                return px;
              }
              function excerpt(why, box) {
                const walker = document.createTreeWalker(why, NodeFilter.SHOW_TEXT);
                const range = document.createRange();
                let text = '';
                for (let node = walker.nextNode(); node; node = walker.nextNode()) {
                  for (let i = 0; i < node.length; i++) {
                    range.setStart(node, i);
                    range.setEnd(node, i + 1);
                    const r = range.getBoundingClientRect();
                    if (r.bottom > box[1] && r.top < box[3]) text += node.data[i];
                  }
                }
                return text.trim().slice(0, 40);
              }
              const whys = $$('.verdict__why', result).map(why => {
                const lines = lineRects(why);
                return {
                  count: lines.length,
                  clipped: lines.filter(line =>
                    !inside(line.box, inner) || !unclipped(line.el, line.box)
                  ).map(line => ({text: excerpt(why, line.box), px: pixelsOut(line),
                                  bottom: line.box[3]})),
                };
              });
              return {doc: doc(), bottom, innerBottom: inner[3], footTop, whys};
            """)
            label = f"{state} {theme}"
            if "missing" in snap:
                offenders.append(f"{label}: missing {snap['missing']}")
                continue
            if snap["doc"] != [800, 480]:
                offenders.append(f"{label}: document measures {snap['doc']} px")
            limit = min(snap["footTop"], 480)
            if snap["bottom"] > limit:
                offenders.append(f"{label}: result box is {snap['bottom'] - limit:.2f} px out")
            if len(snap["whys"]) != (1 if state == "right" else 2):
                offenders.append(f"{label}: unexpected number of result explanations")
            for why in snap["whys"]:
                if not why["count"]:
                    offenders.append(f"{label}: result explanation has no rendered lines")
                for line in why["clipped"]:
                    offenders.append(
                        f"{label}: {line['text']!r} {line['px']:.2f} px out "
                        f"(line bottom {line['bottom']:.2f}, "
                        f"result bottom {snap['innerBottom']:.2f})"
                    )
    _report_errors(offenders)


def test_no_legal_notice_pointer_in_lesson_text_q22(lessons):
    pointers = [(lesson.id, part) for lesson in lessons.values()
                for part, text in _learner_text(lesson) if "LEGAL-NOTICE" in text]
    assert pointers == [], f"legal notice pointers in lesson text: {pointers}"
    assert lessons[11].stages["frame"].endswith(
        "No Cardputer, or transmit still off? Follow the worked picture."
    )
    assert lessons[43].stages["frame"].endswith("Open Meshtastic from the launcher if shown.")
    assert lessons[61].stages["frame"].endswith("Distance weakens that signal.")
    assert "so keep them apart. No kit today? Read along and tap Next step." in (
        lessons[54].stages["frame"]
    )


def test_lesson_packs_write_wi_fi_q23(lessons):
    unhyphenated = [(lesson.id, part) for lesson in lessons.values()
                    for part, text in _learner_text(lesson) if "WiFi" in text]
    assert unhyphenated == [], f"WiFi in lesson text: {unhyphenated}"
    assert "a Wi-Fi radio" in lessons[17].stages["demo"]
    assert "the camera's Wi-Fi chatter" in lessons[17].stages["try"]


def test_portapack_and_handheld_titles_are_title_case_q24(lessons):
    titles = {
        51: "Save a Signal",
        52: "Two Views of the Sky",
        53: "Two Views of a Page",
        54: "A Computer or the Kit",
        73: "Meet the Handheld",
        74: "Read the Alert",
        76: "Keep a Reading",
    }
    assert {lid: lessons[lid].title for lid in titles} == titles


def test_l12_try_says_the_same_button_reads_decode_rds_q28(lessons):
    assert lessons[12].stages["try"] == (
        "Tap Sweep FM for the FM block; that button then reads Decode RDS. Tap it for program "
        "type and RadioText. No signal or decoder? Use the worked picture in Frame."
    )


def test_l9_predict_puts_the_sensor_on_433_92_q29(lessons):
    lesson = lessons[9]
    assert lesson.stages["predict"] == (
        "An OOK sensor sends on 433.92 MHz. After one burst ends and before the next, what sits "
        "where its column was? Lock it in."
    )
    assert _choice_pairs(lesson) == [
        ("lit", "A lit carrier"),
        ("floor", "Down to the noise floor"),
        ("dim", "A dim half-carrier"),
    ]
    assert lesson.answer == ("floor",)


def test_ads_b_and_ais_are_never_called_radar_q31(lessons):
    adsb, acars, ais = (lessons[lid] for lid in (13, 16, 26))
    assert "a single dot can show you a flight’s callsign, position and height together" \
        in adsb.concept
    assert "The traffic scope is a map of those reports with you at the center." \
        in adsb.stages["frame"]
    assert "The ADS-B scope said" in acars.stages["observe"]
    assert "the sea's twin of the ADS-B scope" in ais.concept
    assert "Tonight you build a vessel roster, the ADS-B scope's twin for the sea." in (
        ais.stages["frame"]
    )
    assert "did the ADS-B scope do anything different?" in ais.stages["observe"]
    for lesson in (adsb, acars, ais):
        for part, text in [("concept", lesson.concept), *lesson.stages.items()]:
            if lesson.id == 13:
                text = re.sub(r"radar query|radar’s query|Where radar fits", "", text, flags=re.I)
            assert not re.search(r"\bradar\b", text, re.I), (lesson.id, part, text)
    assert ("query", "A radar query") in _choice_pairs(adsb)


def test_l41_dbm_is_relative_to_one_milliwatt_q42(lessons):
    trial = lessons[41].stages["try"]
    assert "dBm measures radio power relative to 1 milliwatt" in trial
    assert "dBm measures radio power from 1 milliwatt" not in trial


def test_l60_observe_names_ctcss_q45(lessons):
    observe = lessons[60].stages["observe"]
    assert "CTCSS uses a tone and DCS a code; the radio's menus say R-CTCS and T-CTCS." in observe
    assert "CTCS uses" not in observe


def test_l65_observe_reads_as_one_sentence_q46(lessons):
    assert lessons[65].stages["observe"] == (
        'Read the status line, the strip "Catch the Catcher" taught you to read. It shows if '
        "recording is on, not if the SIM has a paid plan. Only the Orbic talks to towers."
    )


def test_pack24_dates_are_month_day_year_q13(lessons):
    apt = lessons[24]
    assert apt.band_map is not None
    note = apt.band_map["note"]
    assert "(NESDIS: NOAA-18 on June 6, NOAA-19 on August 13, NOAA-15 on August 19, 2025)" in (
        apt.concept
    )
    assert "a labeled recording from NOAA-19 on June 18, 2021 (decoded with WXtoImg)" in apt.concept
    assert note == "Recorded NOAA-19 APT image, Jun 18, 2021"
    explain = apt.stages["explain"]
    assert "(NESDIS: NOAA-18 June 6, NOAA-19 August 13, NOAA-15 August 19, 2025)" in explain
    assert "a labeled recording (NOAA-19, June 18, 2021)" in explain
    # A satellite ID before a month, such as NOAA-18 June 6, is not a date in day-month order.
    day_month = re.compile(
        r"(?<![\w-])\d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
        r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b",
        re.I,
    )
    for part, text in [("concept", apt.concept), *apt.stages.items(), ("band_map.note", note)]:
        assert not day_month.search(text), (part, text)


def test_commas_and_periods_sit_inside_closing_quotes_q14(lessons):
    pocsag = lessons[15]
    assert 'as in “text withheld · 8 chars.” A tone-only row says “(tone only).”' in (
        pocsag.stages["frame"]
    )
    assert 'Look for “text withheld · 8 chars” or “(tone only).”' in pocsag.stages["try"]
    assert pocsag.stages["predict"] == (
        "Two pages reach the console. One shows “(tone only),” the other “text withheld · 24 "
        "chars.” The tone-only page is the shorter one; the other is the longer one. "
        "Which one had words for the console to drop? Lock it in."
    )
    assert _choice_pairs(pocsag) == [
        ("shorter", "The shorter one"), ("longer", "The longer one"), ("both", "Both of them"),
    ]
    assert pocsag.answer == ("longer",)
    assert 'as "encrypted," its SNR just as real' in lessons[11].stages["explain"]
    assert 'back in "Below the Noise Floor," routing needed no key' in lessons[28].stages["explain"]
    assert 'return to "Listening: Weather and Calling."' in lessons[61].stages["try"]
    assert 'from "The First Inch." That can hide' in lessons[61].stages["explain"]
    for lid in (11, 15, 28, 61):
        for part, text in _learner_text(lessons[lid]):
            assert not re.search(r'[”"][,.]', text), (lid, part, text)


def test_pack24_tunes_the_recordings_137_100_mhz_new12(lessons):
    assert lessons[24].tune["center_hz"] == 137_100_000


def test_band_map_and_logbook_say_replay_only_for_apt_new12(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        bands = _get(client, "/bands")
        logbook = _get(client, "/logbook")

    dial_rows = {row.attrs["href"]: row for row in bands.nodes(tag="a", cls="bandmap__row")
                 if "bandmap__row--off-dial" not in row.attrs["class"].split()}
    assert "/lesson/24" in dial_rows
    apt_band = dial_rows.pop("/lesson/24")
    assert dial_rows
    for href, row in dial_rows.items():
        first_line = row.one(cls="bandmap__line1").words()
        assert re.search(r"\b(?:tunes|sweeps)\b", first_line), (href, first_line)

    apt_log = logbook.one(attr="data-logbook-instrument", value="apt").words()
    ism_log = logbook.one(attr="data-logbook-instrument", value="ism").words()
    assert "Not heard yet" in ism_log

    band_text = apt_band.words()
    band_first_line = apt_band.one(cls="bandmap__line1").words()
    problems = []
    if "recorded 137.100 MHz" not in band_first_line or "tunes" in band_text:
        problems.append(f"/bands lesson 24: {band_first_line!r}, expected recorded 137.100 MHz")
    if "Replay only" not in apt_log or any(
        phrase in apt_log for phrase in ("Not heard yet", "Not heard live yet")
    ):
        problems.append(f"/logbook APT: {apt_log!r}, expected Replay only")
    assert problems == [], "\n".join(problems)


def test_apt_frame_names_the_2400_hz_tone_on_fm_new41(lessons):
    frame = lessons[24].stages["frame"]
    assert (
        "sent down line by line as a 2400-hertz tone riding an FM signal on 137 megahertz, "
        "a signal called APT (Automatic Picture Transmission)."
    ) in frame
    assert "plain tone" not in frame


def test_l61_overload_figure_is_on_explain_not_frame_new37(lessons, tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        frame_page = _get(client, "/lesson/61")
        explain_page = Markup(_lesson_page(client, 61, "explain")).root
    frame = frame_page.one(tag="section", attr="data-stage", value="frame")
    explain = explain_page.one(tag="section", attr="data-stage", value="explain")
    assert lessons[61].visuals == {"explain": "overload-smear"}
    explain.one(tag="figure", attr="data-visual", value="overload-smear")
    assert list(frame.nodes(tag="figure", attr="data-visual")) == []
