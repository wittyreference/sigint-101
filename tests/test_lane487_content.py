# ABOUTME: Content verification tests for D-487 text updates across lesson packs, templates,
# ABOUTME: solos, quickstart, term registry, and kit manifest, plus offline route rendering.

from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lesson_file
from sigint101.solos import SOLOS

ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = ROOT / "lesson_packs"
PANELS_HTML = ROOT / "sigint101" / "templates" / "_panels.html"
QUICKSTART = ROOT / "docs" / "quickstart.md"
TERM_REGISTRY = ROOT / "docs" / "curriculum" / "term_registry.json"
KIT_MANIFEST = ROOT / "docs" / "curriculum" / "kit_manifest.json"


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _stage(pack_name: str, stage: str) -> str:
    return _collapse(load_lesson_file(PACK_DIR / pack_name).stages[stage])


def _absent_probe() -> RadioProbe:
    return RadioProbe(present=False, reason="test: no radio attached")


LESSON_STAGE_REPLACEMENTS = [
    pytest.param(
        "02-gain-and-snr.yaml",
        "frame",
        "Your ANT500 is the antenna you can extend or shorten.",
        None,
        "The noise floor is faint background hiss",
        None,
        id="change-01-l02-frame-ant500",
    ),
    pytest.param(
        "11-lora.yaml",
        "frame",
        "The Cardputer is a pocket keyboard computer; Unit 11 covers its setup in full. "
        "No Cardputer, or transmit still off? Follow the worked picture.",
        "must match. No Cardputer, or transmit still off? Follow the worked picture.",
        None,
        None,
        id="change-03-l11-frame-unit12",
    ),
    pytest.param(
        "12-rds.yaml",
        "explain",
        "timed by the subcarrier itself; stereo stations lock it to the 19 kHz pilot.",
        "locked to the 19 kHz pilot so the receiver knows where each bit begins.",
        None,
        None,
        id="change-05-l12-explain-rds-timing",
    ),
    pytest.param(
        "08-am-vs-fm.yaml",
        "explain",
        "Takeaway: a still, flickering line is AM; a wide, wiggling band is broadcast FM; "
        "narrow FM is thin too.",
        "Takeaway: a still, flickering line is AM; a wide, wiggling band is FM.",
        None,
        None,
        id="change-06-l08-explain-narrow-fm",
    ),
    pytest.param(
        "09-on-off-keying.yaml",
        "explain",
        "Takeaway: a column blinking clean off in short, repeating bursts is likely OOK.",
        "Takeaway: a column blinking clean off is OOK, anywhere on the dial.",
        None,
        None,
        id="change-07-l09-explain-ook-bursts",
    ),
    pytest.param(
        "13-adsb.yaml",
        "frame",
        "The planes in this exercise are invented.",
        "Plane A was read as it arrived.",
        None,
        None,
        id="change-08-l13-frame-made-up-contact",
    ),
    pytest.param(
        "13-adsb.yaml",
        "explain",
        "Mode S is the radio system that carries these ADS-B reports on 1090 MHz.",
        "has every equipped aircraft",
        None,
        None,
        id="change-09-l13-explain-1090-equipped",
    ),
    pytest.param(
        "14-aprs.yaml",
        "try",
        "or who a message was for. Quiet? Tap Next step.",
        None,
        None,
        "or who a message was for.",
        id="change-10-l14-try-quiet-next",
    ),
    pytest.param(
        "15-pocsag.yaml",
        "demo",
        "Pages decoded here are POCSAG.",
        "These 929 MHz pages are POCSAG.",
        None,
        None,
        id="change-11-l15-demo-pages-decoded",
    ),
    pytest.param(
        "15-pocsag.yaml",
        "observe",
        "Find a “text withheld” row on the page log, or use the predict's 24-character page "
        "if the log is empty. Was anything cryptographic in the way? If not, what is?",
        "The waterfall showed a burst near 929.6; the decoder names the cap code and twenty "
        "characters. Was anything cryptographic in the way? If not, what is?",
        None,
        None,
        id="change-12-l15-observe-page-log",
    ),
    pytest.param(
        "16-acars.yaml",
        "predict",
        "Decoded, what do most bursts hold?",
        "Decoded, what is inside?",
        None,
        None,
        id="change-13-l16-predict-most-bursts",
    ),
    pytest.param(
        "16-acars.yaml",
        "try",
        "to readable airline text. Quiet? Tap Next step.",
        None,
        None,
        "to readable airline text.",
        id="change-14-l16-try-quiet-next",
    ),
    pytest.param(
        "17-counter-surveillance-framing.yaml",
        "explain",
        "Next: a recorded Flock-camera detection, then a recorded fake-tower report.",
        "Next: a real Flock-camera detector on your own radio, then catching fake towers "
        "with a borrowed one.",
        None,
        None,
        id="change-15-l17-explain-recorded-next",
    ),
    pytest.param(
        "20-the-front-end.yaml",
        "predict",
        "Two amplifiers with equal gain go behind the antenna: one quiet, one ordinary.",
        "Two amplifiers go behind the antenna: one quiet, one ordinary.",
        None,
        None,
        id="change-16a-l20-predict-equal-gain",
    ),
    pytest.param(
        "20-the-front-end.yaml",
        "explain",
        "The quiet one first, at equal gain.",
        "The quiet one first — always.",
        None,
        None,
        id="change-16b-l20-explain-equal-gain",
    ),
    pytest.param(
        "24-noaa-apt.yaml",
        "predict",
        "A weak, noisy pass: the tone is faint but still above the hiss.",
        "A weak, noisy pass, the tone buried in hiss.",
        None,
        None,
        id="change-17a-l24-predict-faint-tone",
    ),
    pytest.param(
        "24-noaa-apt.yaml",
        "try",
        "With hiss over a faint tone, what does that picture do?",
        "Buried in hiss, what does that picture do?",
        None,
        None,
        id="change-17b-l24-try-faint-tone",
    ),
    pytest.param(
        "26-ais.yaml",
        "explain",
        "an empty inland roster means no big ships were heard.",
        "an empty inland sea means no ships, not a broken decoder.",
        None,
        None,
        id="change-18-l26-explain-inland-roster",
    ),
    pytest.param(
        "28-meshtastic.yaml",
        "frame",
        "To reach Terminal, exit SIGINT 101 from Home and open Terminal from the desktop menu; "
        "reopen SIGINT 101 from the desktop when done. Fit the LoRa antenna first",
        "with an 8 dBm ceiling. Fit the LoRa antenna first",
        None,
        None,
        id="change-19-l28-frame-reach-terminal",
    ),
    pytest.param(
        "43-send-handheld-text.yaml",
        "frame",
        "Fit the LoRa cap's own antenna on the Cardputer before power or USB.",
        "Fit the 915 MHz whip on the Cardputer's LoRa cap before power or USB.",
        None,
        None,
        id="change-20-l43-frame-cap-antenna",
    ),
    pytest.param(
        "51-portapack-capture.yaml",
        "predict",
        "The kit finishes a save. The Recon shows its own waterfall the whole time, and no cable "
        "joins the two. You want to find the saved capture. Where will you look?",
        "The kit finishes a save. The Recon shows its own waterfall the whole time, and no cable "
        "joins the two. You want to find the saved pairs of signal samples. "
        "Where will you look for both files?",
        None,
        None,
        id="change-22a-l51-predict-saved-capture",
    ),
    pytest.param(
        "51-portapack-capture.yaml",
        "explain",
        "The capture stays on the kit's microSD card. The C16 file holds the sample pairs.",
        None,
        "The C16 file holds the sample pairs.",
        None,
        id="change-22b-l51-explain-microsd",
    ),
    pytest.param(
        "60-baofeng-channel-plan.yaml",
        "operate",
        "Fill a CHIRP CSV, a text table of channels, with those rows.",
        "Fill a CHIRP CSV channel table with those rows.",
        None,
        None,
        id="change-23a-l60-operate-csv-definition",
    ),
    pytest.param(
        "61-baofeng-with-recon.yaml",
        "frame",
        "If CALL2M is saved, select it in Channel (MR) mode, Low power, for simplex.",
        "For a simplex call, select CALL2M in Channel (MR) mode with Low power saved.",
        None,
        None,
        id="change-24-l61-frame-call2m",
    ),
    pytest.param(
        "75-compare-flock-receivers.yaml",
        "explain",
        "The Flock panel shows matches from the Wi-Fi monitor.",
        "The Flock panel shows matches from the Recon's Wi-Fi radio.",
        None,
        None,
        id="change-28-l75-explain-wifi-monitor",
    ),
    pytest.param(
        "73-meet-handheld-detector.yaml",
        "demo",
        "The microSD slot takes a small memory card.",
        "The microSD slot holds a small memory card.",
        None,
        None,
        id="change-29-l73-demo-microsd-takes",
    ),
]


@pytest.mark.parametrize(
    ("pack_name", "stage", "new_text", "old_absent", "old_prefix", "old_suffix"),
    LESSON_STAGE_REPLACEMENTS,
)
def test_lesson_stage_content_updates(
    pack_name: str,
    stage: str,
    new_text: str,
    old_absent: str | None,
    old_prefix: str | None,
    old_suffix: str | None,
):
    text = _stage(pack_name, stage)
    assert new_text in text, f"{pack_name} {stage} missing updated text: {new_text!r}"
    if old_absent is not None:
        assert old_absent not in text, f"{pack_name} {stage} still has old text: {old_absent!r}"
    if old_prefix is not None:
        assert not text.startswith(old_prefix), (
            f"{pack_name} {stage} still starts with old prefix: {old_prefix!r}"
        )
    if old_suffix is not None:
        assert not text.endswith(old_suffix), (
            f"{pack_name} {stage} still ends with old suffix: {old_suffix!r}"
        )


def test_change_12_pocsag_observe_matches_full_stage_text():
    expected = (
        "Find a “text withheld” row on the page log, or use the predict's 24-character page "
        "if the log is empty. Was anything cryptographic in the way? If not, what is?"
    )
    assert _stage("15-pocsag.yaml", "observe") == expected


def test_change_19_meshtastic_frame_reaches_terminal_and_ends_on_tx_enable_command():
    frame = _stage("28-meshtastic.yaml", "frame")
    assert (
        "To reach Terminal, exit SIGINT 101 from Home and open Terminal from the desktop menu; "
        "reopen SIGINT 101 from the desktop when done. Fit the LoRa antenna first"
    ) in frame
    assert frame.endswith(
        "~/sigint-101/.venv/bin/meshtastic --host 127.0.0.1 --set lora.tx_enabled true"
    )


def test_change_23_csv_defined_in_l60_not_l59_and_registered():
    lesson_59 = load_lesson_file(PACK_DIR / "59-baofeng-chirp.yaml")
    own_model = next(
        choice for choice in lesson_59.check["choices"] if choice["key"] == "own-model"
    )
    assert own_model["why"] == "Download with the matching model."
    assert "A CSV is a text table of channels." not in own_model["why"]

    registry = json.loads(TERM_REGISTRY.read_text(encoding="utf-8"))
    csv_term = registry["terms"]["channel-csv"]
    expected = {
        "anchor": "a text table of channels",
        "field": "text",
        "lesson": 60,
        "stage": "operate",
    }
    assert csv_term["introduce"] == expected
    assert csv_term["define"] == expected


def test_change_25_apt_replay_panel_uses_l27_and_keeps_lesson_24_href():
    source = PANELS_HTML.read_text(encoding="utf-8")
    assert "Use L26 for recorded APT imagery" in source
    assert "Use Lesson 24 for" not in source
    assert 'href="/lesson/24">Open L26</a>' in source
    assert "Open Lesson 24" not in source


def test_change_26_unit4_solo_hardware_note_names_ant500():
    u4 = next(solo for solo in SOLOS if solo.id == "u4-solo")
    note = u4.legs[0].hardware_note
    assert note == "The Recon's ANT500 suffices indoors; no extra antenna needed."
    assert "Stock kit and whip suffice indoors" not in note


def test_change_27_quickstart_documents_flock_source_variable_and_dropin():
    text = QUICKSTART.read_text(encoding="utf-8")
    expected_row = (
        "| SIGINT101_FLOCK_SOURCE | The Flock detector's Wi-Fi monitor. Set marauder for the "
        "kit's Marauder board on your Flipper (Flipper: GPIO → USB-UART Bridge, USB Channel 1) | "
        "not set (a USB Wi-Fi adapter on wlan1, not in this kit) | "
        "L53 and the Operate Flock panel (L24 plays a recording) |"
    )
    assert expected_row in text
    assert "Environment=SIGINT101_FLOCK_SOURCE=marauder" in text


def test_change_30_quickstart_orbic_row_notes_sim_card_seated():
    text = QUICKSTART.read_text(encoding="utf-8")
    assert "| Orbic hotspot running Rayhunter (SIM card seated) |" in text
    assert "| Orbic hotspot running Rayhunter |" not in text


def test_change_31_kit_manifest_portapack_notes_fitted_microsd_card():
    manifest = json.loads(KIT_MANIFEST.read_text(encoding="utf-8"))
    portapack = manifest["parts"]["portapack-h4m"]
    assert portapack["type"] == "handheld SDR transceiver with a fitted microSD card"
    assert portapack["source"] == "run38-requirements 0.4; owner 2026-12-11 (card fitted)"


def test_changed_routes_render_updated_copy(tmp_path):
    app = create_app(
        pack_dir=PACK_DIR,
        data_dir=tmp_path,
        probe=_absent_probe,
        list_devices=lambda: (),
        power_notice_path=tmp_path / "no-power-notice",
    )
    route_snippets = [
        (2, "Your ANT500 is the antenna you can extend or shorten."),
        (8, "wide, wiggling band is broadcast FM; narrow FM is thin too."),
        (9, "a column blinking clean off in short, repeating bursts is likely OOK."),
        (11, "The Cardputer is a pocket keyboard computer; Unit 11 covers its setup in full."),
        (12, "timed by the subcarrier itself; stereo stations lock it to the 19 kHz pilot."),
        (13, "The planes in this exercise are invented."),
        (14, "Quiet? Tap Next step."),
        (15, "Pages decoded here are POCSAG."),
        (16, "Decoded, what do most bursts hold?"),
        (17, "Next: a recorded Flock-camera detection, then a recorded fake-tower report."),
        (20, "Two amplifiers with equal gain go behind the antenna: one quiet, one ordinary."),
        (24, "A weak, noisy pass: the tone is faint but still above the hiss."),
        (26, "an empty inland roster means no big ships were heard."),
        (28, "To reach Terminal, exit SIGINT 101 from Home and open Terminal"),
        (43, "Fit the LoRa cap's own antenna on the Cardputer before power or USB."),
        (51, "The capture stays on the kit's microSD card."),
        (60, "Fill a CHIRP CSV, a text table of channels, with those rows."),
        (61, "If CALL2M is saved, select it in Channel (MR) mode, Low power, for simplex."),
        (73, "The microSD slot takes a small memory card."),
        (75, "The Flock panel shows matches from the Wi-Fi monitor."),
    ]
    with TestClient(app) as client:
        for lesson_id, snippet in route_snippets:
            resp = client.get(f"/lesson/{lesson_id}")
            assert resp.status_code == 200
            body = _collapse(unescape(re.sub(r"<[^>]+>", " ", resp.text)))
            assert snippet in body, f"GET /lesson/{lesson_id} missing {snippet!r}"

        l59_check = client.post(
            "/api/check?lesson_id=59",
            data={"choice": "own-model"},
            follow_redirects=False,
        )
        assert l59_check.status_code == 303
        l59 = client.get("/lesson/59")
        assert l59.status_code == 200
        l59_body = _collapse(unescape(re.sub(r"<[^>]+>", " ", l59.text)))
        assert "Download with the matching model." in l59_body
        assert "A CSV is a text table of channels." not in l59_body

        apt = client.get("/operate/apt")
        assert apt.status_code == 200
        assert "Use L26 for recorded APT imagery" in apt.text
        assert 'href="/lesson/24">Open L26</a>' in apt.text
        assert "Open Lesson 24" not in apt.text

        solo = client.get("/unit/4/solo")
        assert solo.status_code == 200
        solo_text = _collapse(unescape(solo.text))
        assert "The Recon's ANT500 suffices indoors; no extra antenna needed." in solo_text
        assert "Stock kit and whip suffice indoors" not in solo_text
