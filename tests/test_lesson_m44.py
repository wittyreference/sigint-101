# ABOUTME: Pins the read-only LoRa comparison lesson and its example when a match is not observed.
# ABOUTME: Exercises the dial markup and existing LoRa routes without a radio or a shipped fixture.

import logging
import re
from unittest.mock import Mock

import yaml
from pubsub import pub

from sigint101.app import PACK_DIR
from sigint101.events import read_events
from sigint101.lessons import parse_lesson
from sigint101.lora import LoRaListener
from sigint101.safety import ANTENNA_NOTICE
from tests.test_instrument_fit import wrapped_lines
from tests.test_lesson_m41 import (
    INTRO,
    _assert_ordered,
    _check_intro,
    _check_predict,
    _check_prose,
    _check_teaching_order,
    _client,
    _enabled_button,
    _matches,
    _page,
    _walk_intro,
)
from tests.test_lesson_m43 import SETTINGS_SOURCES
from tests.test_lesson_m43 import _load_pack as _load_m43
from tests.test_lora_send import LoRaConfig, Radio
from tests.test_templates import _css_decl, _section

PACK = PACK_DIR / "44-match-radios.yaml"
# Targets for accepting the reference Recon, not live observations or learner copy.
BENCH_REGION = "US"
BENCH_PRESET = "Long Turbo"
BENCH_SLOT_MODE = "explicit"
LORA_INFO_SCREEN = "LoRa Info"
AUTO_SLOT_LOG_FIELD = "channel_num"
LIVE_STAGES = ("demo", "try", "observe")
UNAVAILABLE = "LoRa unavailable. Continue with the example."
UNREPORTED = "Settings not reported"


def _load_raw():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def _load_pack():
    return parse_lesson(_load_raw())


def test_comparison_before_prediction():
    lesson = _load_pack()
    _check_intro(lesson, 44, ("lora",))
    _check_teaching_order(41, 43, 44)
    frame, demo, attempt, _, observe, explain = (lesson.stages[stage] for stage in INTRO)
    _assert_ordered("L44 Frame", frame, "Fit antennas before power",
                    "other radio is the Cardputer with its LoRa cap",
                    "primary chat channel is the default group",
                    "[Primary: default group] [Extra: another group]")
    _assert_ordered("L44 Demo", demo, "frequency slot is a place in the band",
                    "Read region, preset and slot below the LoRa list",
                    "Worked: the Recon's Slot N and LoRa Info (N) mean one slot")
    _assert_ordered("L44 Try", attempt, "Auto picks a slot from the primary chat name",
                    "Compare the numbered slot in LoRa Info and on the Recon",
                    "Auto shows no number; note it and go on")
    prerequisite = _load_m43()
    _check_intro(prerequisite, 43)
    _matches(prerequisite.stages["observe"],
             region=r"\bregion\b[^.]*\b(?:selects?|sets?|is)\b[^.]*\bband\b")
    _matches(prerequisite.stages["explain"],
             preset=r"\bpreset\b[^.]*\b(?:speed\b[^.]*\brange|range\b[^.]*\bspeed)\b")
    _matches(frame, antenna_first=r"\bantennas?\b[^.]*\bbefore\b[^.]*\bpower\b",
             chat=r"\bchat channel\b[^.]*\b(?:groups?|group for)\b[^.]*\btexts\b",
             primary=r"\bprimary chat channel\b[^.]*\bdefault group\b")
    _matches(demo, slot=r"\bfrequency slot\b[^.]*\b(?:place|position)\b[^.]*\bband\b",
             readback=r"\b(?:read|check) region, preset and slot\b[^.]*\bLoRa list\b",
             worked_readback=r"\bWorked:\s*the Recon's Slot N and LoRa Info \(N\) mean one slot\b")
    _matches(attempt,
             auto=r"\bAuto\b[^.]*\b(?:picks?|selects?|chooses?)\b[^.]*\bslot\b[^.]*\bprimary\b[^.]*\bname\b",
             explicit_comparison=rf"\bcompare\b[^.]*\b(?:numbered|explicit) slot\b[^.]*"
             rf"\b{re.escape(LORA_INFO_SCREEN)}\b[^.]*\bthe Recon\b",
             auto_signpost=r"\bAuto\b[^.]*\bno number\b[^.]*\bnote it\b")
    _matches(explain,
             numbered_slot=rf"\b{re.escape(LORA_INFO_SCREEN)}\b[^.]*\bnumbered slot\b[^.]*"
             r"\bparentheses\b.*\bcompare\b[^.]*\bthe Recon readout\b",
             configured_not_chosen=(
                 r"\bAuto\b[^.]*\b(?:isn['’]t|is not|doesn['’]t show|does not show)\b"
                 r"[^.]*\bchosen slot\b"
             ),
             diagnostic_slot=r"\bAuto\b[^.]*\bone[- ]based\b[^.]*\bslot\b[^.]*\bdiagnostic output\b"
             rf"[^.]*\b{re.escape(AUTO_SLOT_LOG_FIELD)}\b[^.]*\bslot[- ]selection line\b",
             compare_chosen=r"\bdiagnostic output\b[^.]*\.\s*compare\b"
             r"[^.]*\b(?:the two|other radio)\b",
             separate_settings=r"\b(?:adjust|set|change) the (?:handheld|Cardputer)\b[^.]*"
             r"\bseparate (?:Meshtastic app|USB client)\b[^.]*\bLoRa settings\b",
             # Missing diagnostics fall under missing readbacks after the slot comparison.
             no_diagnostics_or_app=r"\bdiagnostic output\b.*\bmissing\b[^?]*\breadback\b"
             r"[^?]*\b(?:app|USB client)\b.*\bDemo['’]s worked readback\b",
             primary_name=r"\bAuto\b[^.]*\bprimary chat channel name\b"
             r"[^.]*\bpreset name\b[^.]*\bblank\b",
             extras=r"\bextra chat channels\b[^.]*\b(?:unchanged|no effect)\b",
             unrelated_or_unreadable=r"\bunrelated\b[^.]*\b(?:encrypted|unreadable)\b[^.]*"
             r"\b(?:isn['’]t|is not)\b[^.]*\byour text\b",
             reception_not_path=r"\bfresh matching row\b[^.]*\breceipt\b[^.]*\bnot the path\b")
    _matches(observe, step_away=r"\bset the Recon down and step away\b",
             avoid_earlier_row=r"\b(?:phrase|text)\b[^.]*\bnot in the list\b"
             r"|\bnote the latest row\b",
             new_match=r"\b(?:send|look for)\b[^.]*\bphrase\b.*\bnew row\b",
             unmatched=r"\bNo test text seen\b")
    for stage in LIVE_STAGES:
        lines = wrapped_lines(lesson.stages[stage], 58)
        assert len(lines) <= 3 and all(len(line) <= 58 for line in lines), (stage, lines)

    prose = _check_prose(_load_raw())
    assert BENCH_SLOT_MODE in {"explicit", "auto"}
    assert not re.search(rf"\b{re.escape(BENCH_REGION)}\b", prose)
    assert not re.search(rf"\b{re.escape(BENCH_PRESET)}\b", prose, re.I)
    assert not re.search(r"\b(?:\d+(?:\.\d+)?\s*MHz|slot\s*(?:number\s*|#\s*)?\d+)\b", prose, re.I)
    assert not re.search(r"\b(?:chat )?channel\s+(?:named\s+[^\s]+|[\"“][^\"”]+[\"”])", prose, re.I)


def test_sources_and_predict():
    raw = _load_raw()
    lesson = parse_lesson(raw)
    _check_intro(lesson, 44, ("lora",))
    _check_teaching_order(41, 43, 44)
    _assert_ordered("L44 Predict", lesson.stages["predict"], "Two Auto radios",
                    "share region, preset and primary chat name", "Only an extra chat name differs",
                    "slots?")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("extra-shifts-slot", "They shift apart"), ("primary-keeps-slot", "They stay aligned"),
        ("distance-sets-slot", "Distance picks them"),
    ]
    _check_predict(raw, ("extra-shifts-slot", "primary-keeps-slot", "distance-sets-slot"),
                   "primary-keeps-slot", SETTINGS_SOURCES | {
        "https://meshtastic.org/docs/software/python/cli/",
    })
    _assert_ordered("L44 verdict", lesson.verdict, "slots stay aligned", "primary chat name",
                    "extra chat name leaves the slot alone")


def _fixture_lesson():
    return parse_lesson({
        "id": 44, "slug": "comparison-fixture", "title": "Match the Two Radios",
        "type": "intro", "concept": "Compare radio settings before interpreting a row.",
        "hardware": ["lora"], "panels": ["lora"], "predict_kind": "knowledge",
        "stages": {stage: f"Fixture {stage}" for stage in INTRO},
        "choices": [{"key": "same", "label": "Same"}, {"key": "differ", "label": "Different"}],
        "answer": ["differ"], "verdict": "Compare the configured values.",
    })


def _panel_label(html):
    panel = re.search(r"<[^<>]+\bdata-lora-panel\b[^<>]*>", html)
    assert panel, "missing the shared LoRa panel"
    label = re.search(r'\baria-label="([^"]+)"', panel[0])
    assert label, "the shared LoRa panel needs an accessible label"
    return label[1]


def _check_read_only(html):
    assert not re.search(r"\bdata-lora-send(?:-permit)?\b", html)
    assert not re.search(r"\bdata-[\w-]*(?:suppress|hide|omit|redact)[\w-]*sender\b|"
                         r"\bdata-[\w-]*sender[\w-]*(?:suppress|hide|omit|redact)\b", html)
    assert "decoder--fits-refusal" not in html
    assert not re.search(r"\bdata-(?:lora-)?(?:diagnostic\w*|settings-write)\b", html)
    assert not re.search(r"<(?:button|a)\b[^>]*>\s*(?:Read |Open )?(?:LoRa )?Diagnostics\b",
                         html, re.I)


def _check_legacy_panels(client, label):
    m11 = _page(client, "/lesson/11")
    m28 = _page(client, "/lesson/28")
    rack = _page(client, "/operate/lora")
    for html in (m11, m28, rack):
        assert "data-lora-settings" not in html and "data-lora-unavailable-text" not in html
    for stage in LIVE_STAGES:
        fixed = [_section(m11, stage)]
        if stage != "try":
            fixed.append(_section(m28, stage))
        for section in fixed:
            assert '<div class="tune__freq">915<span>MHz</span></div>' in section
            assert _panel_label(section) == label
            assert section.count("data-safety-notice") == 1 and ANTENNA_NOTICE in section
            assert section.index("data-lora-panel") < section.index("data-safety-notice")
            assert section.index("data-safety-notice") < section.index("data-lora-list")
            assert "data-lora-send" not in section
    assert "data-lora-send" not in m11
    assert ANTENNA_NOTICE in _section(m28, "predict")
    for html, strip in ((m28, _section(m28, "try")), (rack, rack)):
        assert len(re.findall(r"\bdata-lora-send\b(?!-)", html)) == 1
        assert len(re.findall(r'\bdata-lora-send-permit="[^"]+"', html)) == 1
        _enabled_button(strip, "data-lora-send")
        assert strip.count("data-safety-notice") == 1 and ANTENNA_NOTICE in strip
        assert strip.index("data-lora-list") < strip.index("data-lora-send-permit")
        assert strip.index("data-lora-send-permit") < strip.index("data-safety-notice")
        assert _panel_label(strip) == label


def _check_unavailable(result, caplog):
    assert result.status_code == 503
    assert result.headers["content-type"].startswith("application/json")
    body = result.json()
    assert body["available"] is False and body["cause"] == "unavailable"
    assert body["packets"] == [] and body["radio"]["settings_read"] is False
    assert "(Connection refused)" in body["reason"] and body["reason"] != UNAVAILABLE
    assert any(
        rec.name == "sigint101.lora"
        and rec.levelno == logging.WARNING
        and "fixture receiver missing" in rec.getMessage()
        for rec in caplog.records
    )


def _fixture_radio(channel_num=0, *, use_preset=True):
    return Radio(LoRaConfig(region=LoRaConfig.US, modem_preset=LoRaConfig.LONG_TURBO,
                            use_preset=use_preset, channel_num=channel_num))


def test_read_only_panel_clears_on_failure(tmp_path, caplog):
    radio = _fixture_radio()
    connect = Mock(return_value=radio)
    listener = LoRaListener(connect=connect)
    with _client(tmp_path, lora_factory=lambda: listener) as client:
        client.app.state.lessons[44] = _fixture_lesson()
        html = _page(client, "/lesson/44")
        assert "data-lora-settings" in html, "Lesson 44 settings readout missing from the dial"

        label = _panel_label(_section(_page(client, "/lesson/11"), "demo"))
        assert html.count("data-lora-settings") == len(LIVE_STAGES)
        for stage in LIVE_STAGES:
            section = _section(html, stage)
            scope = re.search(r'<div\b[^>]*class="[^"]*\binstrument--decode\b[^"]*"[^>]*>', section)
            assert scope and f'data-lora-unavailable-text="{UNAVAILABLE}"' in scope[0], stage
            first_child = section[scope.end():].lstrip().split(">", 1)[0]
            assert re.match(r'<div\b[^>]*\bdata-lora-panel\b', first_child), stage
            dial = re.search(r'<div class="[^"]*\btune__dial--lora-settings\b[^"]*"[^>]*>\s*'
                             r'<div class="tune__caption">\s*US LoRa band\s*</div>\s*'
                             rf'<div\b[^>]*\bdata-lora-settings\b[^>]*>\s*{UNREPORTED}\s*</div>',
                             section)
            assert dial, f"{stage} must keep the band caption above the dial readout"
            assert _panel_label(section) == label
            assert section.count("data-safety-notice") == 1 and ANTENNA_NOTICE in section
            assert section.index("data-lora-panel") < section.index("data-safety-notice")
            assert section.index("data-safety-notice") < section.index("data-lora-list")
        _check_read_only(html)

        for selector in (".tune__settings-value", ".tune__dial--lora-settings > .tune__caption"):
            size = _css_decl(selector, "font-size")
            px = re.fullmatch(r"([0-9.]+)px", size or "")
            assert px and float(px[1]) >= 18, f"{selector} needs 18px or larger text"
        row = ".instrument--decode[data-lora-unavailable-text] [data-lora-list] .decoder__item"
        assert _css_decl(row, "padding-block") == "2px"

        before = client.get("/api/lora")
        assert before.status_code == 200 and listener.running
        state = radio.localNode.localConfig.SerializeToString()
        restored = client.post("/api/tuning?lesson_id=44")
        assert restored.status_code == 200
        assert client.app.state.lora is listener and listener.running
        assert not radio.closed and connect.call_count == 1
        assert client.get("/api/lora").json() == before.json()
        assert radio.localNode.localConfig.SerializeToString() == state and radio.calls == []

        _check_legacy_panels(client, label)
        # The paired VM controls pin the shared sender, SNR, summary and floor row fields.
        listener.stop()
        connect.side_effect = ConnectionRefusedError("fixture receiver missing")
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="sigint101.lora"):
            _check_unavailable(client.get("/api/lora"), caplog)


def test_missing_or_unmatched_still_completes(tmp_path, caplog):
    # The positive slot below is synthetic. The hand-over number belongs to acceptance only.
    for mode, options in (("offline", None), ("explicit", {"channel_num": 3}), ("auto", {}),
                          ("custom", {"use_preset": False}), ("unreadable", None)):
        for prediction in (None, "primary-keeps-slot"):
            radio = _fixture_radio(**options) if options is not None else Radio()
            connect = Mock(return_value=radio)
            if mode == "offline":
                connect.side_effect = ConnectionRefusedError("fixture receiver missing")
            listener = LoRaListener(connect=connect)
            data_dir = tmp_path / mode / (prediction or "skip")
            with _client(data_dir, lora_factory=lambda: listener) as client:
                html = _page(client, "/lesson/44")
                before = radio.localNode.localConfig.SerializeToString()
                caplog.clear()
                with caplog.at_level(logging.WARNING, logger="sigint101.lora"):
                    result = client.get("/api/lora")
                if mode == "offline":
                    _check_unavailable(result, caplog)
                else:
                    assert result.status_code == 200 and result.json()["available"] is True
                    assert result.json()["packets"] == []
                    settings = result.json()["radio"]
                    assert settings["settings_read"] is (mode != "unreadable")
                    if mode in {"explicit", "auto"}:
                        assert settings["channel_num"] == options.get("channel_num", 0)
                        assert settings["use_preset"] is True
                    if mode == "custom":
                        assert settings["use_preset"] is False
                    # The listener saw an unrelated row, not a receipt of the learner's phrase.
                    pub.sendMessage("meshtastic.receive", interface=radio, packet={
                        "fromId": "fixture-other", "rxSnr": 2.0,
                        "decoded": {"portnum": "TEXT_MESSAGE_APP", "text": "Unrelated fixture row"},
                    })
                    rows = client.get("/api/lora").json()["packets"]
                    assert [row["summary"] for row in rows] == ["Unrelated fixture row"]
                _check_read_only(html)
                observe = _section(html, "observe")
                assert "No test text seen" in observe
                assert re.findall(r"\bdata-[\w-]*badge\b", observe) == ["data-lora-badge"]
                _walk_intro(client, 44, "/unit/12", prediction)
                assert radio.localNode.localConfig.SerializeToString() == before
                assert radio.calls == []
                assert not any(event["kind"] in {"transmission", "transmission_outcome"}
                               for event in read_events(data_dir / "events.jsonl"))
