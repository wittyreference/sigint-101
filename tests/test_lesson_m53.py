# ABOUTME: Pins the pager comparison to the rack's runtime dial and framing-only evidence.
# ABOUTME: Follows rendered links out and back, then finishes through text-only Observe.

import re
from decimal import Decimal
from html import unescape

from sigint101.lessons import load_lesson_file
from sigint101.pocsag import DEFAULT_POCSAG_HZ
from sigint101.units import unit_for_lesson
from tests.test_lesson_m49 import (
    PACK_DIR,
    advance,
    assert_active,
    assert_in_order,
    assert_text_stage,
    assert_unit_tile,
    attr,
    check_pack,
    finish_without_reception,
    offline_client,
    page_html,
)
from tests.test_templates import _section

PACK = PACK_DIR / "53-portapack-pocsag.yaml"

BENCH_POCSAG_APP_LABEL = "POCSAG"


def _load_pack():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return load_lesson_file(PACK)


def _link(html, *, attrs, label, span_class):
    links = [(a, unescape(text.strip()))
             for a, body in re.findall(r"<a\b([^>]*)>(.*?)</a>", html, re.S)
             if re.search(attrs, a)
             for text in re.findall(r'<(?:span|div) class="' + span_class + r'">([^<]+)', body)]
    matches = [(attr(a, "href"), text) for a, text in links if label is None or text == label]
    assert len(matches) == 1, (attrs, label, matches)
    return matches[0]


def _back(html, label=None):
    return _link(html, attrs=r'\sclass="btn-back"', label=label, span_class="btn-back__label")


def test_m53_uses_runtime_dial_and_only_framing_in_course_evidence():
    lesson = _load_pack()
    check_pack(
        PACK, lesson, identity=(53, "portapack-pocsag", "Two Views of a Page", "consolidation"),
        hardware=[], panels=[],
        choices=[("sweep", "The Recon's waterfall"), ("kit", "Kit message view"),
                 ("framing", "The Recon's page log")],
        answer="framing", verdict="The page log on the Recon shows framing without message words.",
    )
    assert lesson.tune is None
    stages = lesson.stages
    assert not any(re.search(r"\b(?:Hz|kHz|MHz|GHz)\b", text.replace("700–2700 MHz", ""))
                   for text in (lesson.concept, *stages.values(), lesson.verdict))
    assert_in_order(stages["operate"], "No kit? Tap Next step or read the rack",
                    BENCH_POCSAG_APP_LABEL, "Read its dial", "With kit off",
                    "fit a 700–2700 MHz antenna or the telescopic whip for lower UHF", "Switch on",
                    f"Open Receive, then {BENCH_POCSAG_APP_LABEL}", "Match the dial")
    assert "This step shows only the lesson text." in stages["observe"]
    assert_in_order(stages["explain"], "The Recon shows framing", "page type",
                    "speed (bit rate) and length", "The kit can also display the message.",
                    "Compare decoder activity and the kind of evidence, not the words")


def test_m53_completes_rack_round_trip_before_text_observe(tmp_path):
    lesson = _load_pack()
    unit = unit_for_lesson(lesson.id)
    assert unit is not None
    assert lesson.tune is None
    with offline_client(tmp_path) as client:
        html = page_html(client, "/lesson/53")
        unit_href, back_label = _back(html)
        assert unit_href == f"/unit/{unit.id}"
        operate = lesson.stages["operate"]
        assert_in_order(operate, back_label, "Home", "Operator mode", BENCH_POCSAG_APP_LABEL)
        assert_in_order(operate, "Return via Home", unit.title, lesson.title)
        assert operate in unescape(_section(html, "operate"))
        advance(client, lesson, html, "predict")  # saves Operate via the rendered native Next

        unit_page = page_html(client, unit_href)
        assert_unit_tile(unit_page, lesson.id)
        home_href, _ = _back(unit_page, "Home")
        home = page_html(client, home_href)
        rack_href, _ = _link(home, attrs=r'\sclass="tile\b', label="Operator mode",
                             span_class="tile__name")
        assert rack_href == "/operate"
        redirect = client.get(rack_href, follow_redirects=False)
        assert redirect.status_code == 303 and redirect.headers["location"].startswith("/operate/")
        rack = page_html(client, redirect.headers["location"])
        pager_href, _ = _link(rack, attrs=r'\sdata-rack-pick="pager"', label=BENCH_POCSAG_APP_LABEL,
                              span_class="rack__pick-label")
        pager = page_html(client, pager_href)
        dial = re.search(r'<div\b[^>]*data-decoder-tune="pocsag"[^>]*>', pager)
        assert dial
        assert int(attr(dial[0], "data-freq-hz")) == DEFAULT_POCSAG_HZ
        display = re.search(r"\bdata-decoder-freq>([\d.]+)<span>MHz</span>", pager)
        assert display and Decimal(display[1]) * 1_000_000 == DEFAULT_POCSAG_HZ
        assert "framing only" in pager and "text withheld" in pager

        home_href, _ = _back(pager, "Home")
        home = page_html(client, home_href)
        unit_href, _ = _link(home, attrs=r'\sclass="tile\b', label=unit.title,
                             span_class="tile__name")
        unit_page = page_html(client, unit_href)
        lesson_href, _ = _link(unit_page, attrs=r'\sclass="tile\b', label=lesson.title,
                               span_class="tile__name")
        resumed = page_html(client, lesson_href)
        assert_active(resumed, "operate")
        observed = advance(client, lesson, resumed, "operate")
        assert lesson.stages["observe"] in unescape(assert_text_stage(observed, "observe"))
        finish_without_reception(client, lesson, observed, start="observe")
