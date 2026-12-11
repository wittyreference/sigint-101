# ABOUTME: Pins the Cardputer transmit lesson's manual setup, text fallback, and receipt evidence.
# ABOUTME: Probes the wording checker in both directions before checking the real lesson pack.

import re
from html import unescape

import yaml
from markupsafe import escape

from sigint101.app import PACK_DIR
from sigint101.events import read_events
from sigint101.lessons import parse_lesson
from sigint101.lora import LoRaListener
from tests.test_lesson_m41 import (
    DEVICE_SOURCES,
    INTRO,
    LOCKOUT,
    _assert_ordered,
    _check_intro,
    _check_predict,
    _check_prose,
    _check_teaching_order,
    _client,
    _matches,
    _page,
    _walk_intro,
)
from tests.test_templates import _section

PACK = PACK_DIR / "43-send-handheld-text.yaml"
HANDOVER_TX_ENABLED = False  # Bench target, not an observed hand-over setting.
BENCH_TX_CEILING_DBM = 8
MAKER_MAX_DBM = 22
CAP_RATED_MHZ = (868, 923)
US_LORA_MHZ = (902, 928)
OVERLAP_MHZ = (902, 923)
CAP_WHIP_MHZ = 915
DOC_CARDPUTER_FIRMWARE = "v2.7.26.54e0d8d"  # Documentation pin, not installed firmware.
MESSAGE_PAGE = "Recent Messages"
LORA_INFO_PAGE = "LoRa Info"
PAGE_FROM_HOME = "G0"
DESTINATION_KEY = "Tab"
NEXT_DESTINATION_KEY = "G0"
CONFIRM_KEY = "Enter"
SEND_KEY = "Enter"
USB_SET_POWER = f"meshtastic --port PORT --set lora.tx_power {BENCH_TX_CEILING_DBM}"
USB_ENABLE = "meshtastic --port PORT --set lora.tx_enabled true"
USB_GET_STATE = "meshtastic --port PORT --get lora.tx_enabled"
LAUNCHER_OPEN_PHRASE = "Open Meshtastic from the launcher"
USB_CLI_SOURCE = "https://meshtastic.org/docs/software/python/cli/"
_PHONE = re.compile(r"\b(?:phone|Android|iOS)\b", re.I)
_NO_COMPUTER = r"\bno computer\s*\?\s*(?:use|read|follow)\s+Explain\b"

_FIRMWARE = "https://raw.githubusercontent.com/meshtastic/firmware"
SETTINGS_SOURCES = DEVICE_SOURCES | {
    "https://meshtastic.org/docs/configuration/radio/lora/",
    "https://meshtastic.org/docs/configuration/tips/",
    f"{_FIRMWARE}/{DOC_CARDPUTER_FIRMWARE}/src/graphics/draw/MenuHandler.cpp",
    f"{_FIRMWARE}/{DOC_CARDPUTER_FIRMWARE}/src/graphics/draw/DebugRenderer.cpp",
    f"{_FIRMWARE}/develop/src/graphics/draw/MenuHandler.cpp",
    f"{_FIRMWARE}/develop/src/modules/AdminModule.cpp",
    *(f"{_FIRMWARE}/{version}/src/mesh/{file}.cpp"
      for version in (DOC_CARDPUTER_FIRMWARE, "develop")
      for file in ("RadioInterface", "Channels")),
    "https://www.sdrutah.org/info/techinfo.html",
}


def _load_raw():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def _load_pack():
    return parse_lesson(_load_raw())


def _band(bounds):
    low, high = bounds
    return rf"\b{low}\s*[–—-]\s*{high}\s*MHz\b"


def _check_m43_tx_enable_guidance(text: str) -> list[str]:
    text = " ".join(text.split())
    issues = []

    def needs(claim, pattern):
        if not re.search(pattern, text, re.I):
            issues.append(claim)

    tx_state = r"(?:enabled|on)" if HANDOVER_TX_ENABLED else r"(?:disabled|off)"
    needs("hand-over transmit state",
          rf"\b(?:starts?|ships?|arrives?)\b[^.!?]*\btransmit\b[^.!?]*\b{tx_state}\b"
          rf"|\btransmit\b[^.!?]*\b{tx_state}\b[^.!?]*"
          r"\b(?:at hand-over|out of the box|by default)\b")
    needs("course never enables transmit", r"\bcourse\b[^.!?]*\b(?:never|won['’]t|does not)\b"
          r"[^.!?]*\b(?:(?:turns?|switch(?:es)?|enables?)\b[^.!?]*\b(?:on|transmit)"
          r"|keys? the radio or changes? radio settings)\b")
    if re.search(r"\b(?:course|console)\s+(?:automatically\s+)?"
                 r"(?:keys the radio|changes radio settings|enables transmit|sends for you)\b",
                 text, re.I):
        issues.append("automatic course transmit or settings write")
    needs("antenna on each radio before power",
          r"\b(?:fit|attach)\b[^.!?]*\bLoRa cap['’]s own antenna\b"
          r"[^.!?]*\bCardputer\b[^.!?]*\bbefore\b[^.!?]*\b(?:power\w*|USB)\b"
          r"(?:[^.!?]*[.!?])?[^.!?]*\bother radio['’]s antenna\b[^.!?]*\b(?:fit\w*|attach\w*)\b")
    load = r"\bmatched load\b"
    if re.search(rf"\bantenna\s+(?:or|and/or)\s+(?:a\s+)?{load}|"
                 rf"{load}[^.!?]*\b(?:for (?:the )?on[- ]air|to go on[- ]air)\b|"
                 rf"\b(?:on[- ]air|over the air)\b[^.!?]*\b(?:use|fit|attach)\b[^.!?]*{load}",
                 text, re.I):
        issues.append("matched load offered on air")
    needs("launcher instruction", re.escape(LAUNCHER_OPEN_PHRASE))
    needs("optional computer and separate USB client",
          r"\boptional,?\s+if you have a computer\s*[:,][^.!?]*\bUSB client\b"
          r"[^.!?]*\bseparate program\b")
    commands = [re.escape(command) + r"(?![.,\w])"
                for command in (USB_SET_POWER, USB_ENABLE, USB_GET_STATE)]
    power, enable, readback = commands
    needs("manual USB power, enable, save and readback in order",
          rf"\bPORT is the Cardputer serial port\b.*?{power}.*?{enable}"
          rf".*?\b(?:each command saves|both commands save)\b.*?{readback}")
    needs("missing computer fallback", _NO_COMPUTER)
    if _PHONE.search(text):
        issues.append("phone-only setup")
    dbm = rf"{BENCH_TX_CEILING_DBM}\s*dBm"
    limit = rf"(?:{dbm}\s+or\s+less|(?:at or below|no more than|up to)\s+{dbm})"
    needs("bench power ceiling", rf"\bbench\b[^.!?;,]*\b{limit}\b|\b{limit}\b[^.!?;,]*\bbench\b")
    if re.search(r"\bFCC\b[^.!?]*\b(?:grant|approv\w*|authoriz\w*)\b|"
                 r"\b(?:grant|approv\w*|authoriz\w*)\b[^.!?]*\bFCC\b", text, re.I):
        issues.append("bench power called an FCC grant")
    us_band, rated_band, shared_band = map(_band, (US_LORA_MHZ, CAP_RATED_MHZ, OVERLAP_MHZ))
    needs("US and add-on overlap",
          rf"(?:{shared_band}[^.!?]*\boverlap\b|\boverlap\b[^.!?]*{shared_band})"
          rf"(?:[^.!?]*[.!?])?[^.!?]*\bUS\b[^.!?]*{us_band}"
          rf"[^.!?]*\b(?:cap|add-on)\b[^.!?]*{rated_band}")
    rating = rf"\+{MAKER_MAX_DBM}\s*dBm\b"
    needs("maker's maximum output rating",
          rf"\b(?:cap|add-on|maker)\b[^.!?]*"
          rf"(?:\b(?:rated up to|rates?|maximum)\b[^.!?]*{rating}|{rating}\s+rating\b)")
    needs("legal notice pointer", r"\bLEGAL-NOTICE\.md\b")
    if LOCKOUT.search(text):
        issues.append("lockout wording")
    if re.search(r"\bkit[ -]+card\b", text, re.I):
        issues.append("kit card wording")
    return issues


def test_manual_transmit_template():
    clauses = {
        "hand-over transmit state": "The setup starts with transmit off.",
        "course never enables transmit": (
            "The course never keys the radio or changes radio settings."
        ),
        "antenna on each radio before power": (
            "Fit the LoRa cap's own antenna on the Cardputer before power or USB. "
            "Keep the other radio's antenna fitted."
        ),
        "launcher instruction": LAUNCHER_OPEN_PHRASE + ".",
        "optional computer and separate USB client": (
            "Optional, if you have a computer: a USB client is a separate program."
        ),
        "manual USB power, enable, save and readback in order": (
            f"PORT is the Cardputer serial port. Run {USB_SET_POWER} first, then {USB_ENABLE} "
            f"since each command saves. Read back with {USB_GET_STATE} before sending."
        ),
        "missing computer fallback": "No computer? Use Explain.",
        "bench power ceiling": f"Set bench power to {BENCH_TX_CEILING_DBM} dBm or less.",
        "US and add-on overlap": (
            "Use the 902–923 MHz overlap. The US band is 902–928 MHz and the cap is rated "
            "for 868–923 MHz."
        ),
        "maker's maximum output rating": f"The add-on is rated up to +{MAKER_MAX_DBM} dBm.",
        "legal notice pointer": "See LEGAL-NOTICE.md.",
    }
    good = " ".join(clauses.values())
    reworded = (
        "The unit ships with transmit disabled. Bench note: this course won't enable transmit. "
        "Attach the LoRa cap's own antenna to the Cardputer before powering it "
        "and keep the other radio's antenna attached. "
        f"{LAUNCHER_OPEN_PHRASE} if shown. Optional, if you have a computer: "
        "a USB client is a separate program that talks to the cap over a data cable. "
        f"Here PORT is the Cardputer serial port. Run {USB_SET_POWER} and then {USB_ENABLE} "
        f"because both commands save. Use {USB_GET_STATE} to check. No computer? Read Explain. "
        f"Keep the bench at or below {BENCH_TX_CEILING_DBM} dBm. "
        "Stay in the overlap at 902-923 MHz between the US 902-928 MHz band "
        "and the add-on's 868-923 MHz rating. "
        f"The cap's +{MAKER_MAX_DBM} dBm rating is separate from the bench. Read LEGAL-NOTICE.md."
    )
    for fair in (good, reworded):
        assert _check_m43_tx_enable_guidance(fair) == []

    for claim, defect in {
        "hand-over transmit state": "Transmit is already enabled out of the box.",
        "course never enables transmit": "The course turns it on when you start.",
        "antenna on each radio before power": (
            f"Fit the {CAP_WHIP_MHZ} MHz whip on the Cardputer's LoRa cap before power or USB."
        ),
        "launcher instruction": "Open the pocket library from the launcher.",
        "optional computer and separate USB client": "Connect the phone to change settings.",
        "manual USB power, enable, save and readback in order": (
            f"PORT is the Cardputer serial port. Run {USB_ENABLE} before {USB_SET_POWER} "
            f"since each command saves. Read back with {USB_GET_STATE} before sending."
        ),
        "missing computer fallback": "No computer? Wait for one.",
        "bench power ceiling": (
            f"For the bench, check the battery. Set power to {BENCH_TX_CEILING_DBM} dBm or less."
        ),
        "US and add-on overlap": (
            "Use the full US 902–928 MHz band, outside the add-on's 868–923 MHz range."
        ),
        "maker's maximum output rating": "The add-on is rated up to +20 dBm.",
        "legal notice pointer": "See the appendix.",
    }.items():
        assert claim in _check_m43_tx_enable_guidance(good.replace(clauses[claim], defect)), claim
    usb_order = "manual USB power, enable, save and readback in order"
    for marker in (USB_SET_POWER, USB_ENABLE, USB_GET_STATE, "each command saves",
                   "PORT is the Cardputer serial port"):
        assert usb_order in _check_m43_tx_enable_guidance(good.replace(marker, "")), marker
    for command in (USB_SET_POWER, USB_ENABLE, USB_GET_STATE):
        for punctuation in ".,":
            issues = _check_m43_tx_enable_guidance(good.replace(command, command + punctuation))
            assert usb_order in issues, command + punctuation
    for claim, defect in {
        "matched load offered on air": "For the on-air setup use a matched load.",
        "bench power called an FCC grant": f"The {BENCH_TX_CEILING_DBM} dBm cap is an FCC grant.",
        "lockout wording": "You may not send a text.",
        "kit card wording": "The kit card has the power setting.",
        "phone-only setup": "Use an Android phone to do this instead.",
        "automatic course transmit or settings write": "The course automatically keys the radio.",
    }.items():
        assert claim in _check_m43_tx_enable_guidance(f"{good} {defect}"), claim

    lesson = _load_pack()
    _check_intro(lesson, 43)
    _check_teaching_order(41, 43, 44)
    prose = _check_prose(_load_raw())
    frame, demo, explain = (lesson.stages[stage] for stage in ("frame", "demo", "explain"))
    _assert_ordered("L43 Frame", frame, "starts with transmit off", "[TX off → no outbound packet]",
                    "course never keys the radio or changes radio settings",
                    "LoRa cap's own antenna", "Cardputer before power or USB",
                    "902–923 MHz overlap",
                    f"{LAUNCHER_OPEN_PHRASE} if shown", "LEGAL-NOTICE.md")
    _assert_ordered("L43 Demo", demo,
                    "Optional, if you have a computer: a USB client is a separate program",
                    "PORT is the Cardputer serial port", USB_SET_POWER, f"then {USB_ENABLE}",
                    "each command saves", USB_GET_STATE, "no computer? Use Explain")
    assert not _PHONE.search(prose), "the Cardputer lesson must not give phone instructions"
    assert "bench use positive power of 8 dBm or less." in " ".join(explain.split())
    assert _check_m43_tx_enable_guidance(" ".join((frame, demo, explain))) == []
    _matches(demo, missing_computer=_NO_COMPUTER)


def test_sources_and_predict():
    raw = _load_raw()
    lesson = parse_lesson(raw)
    _check_intro(lesson, 43)
    _check_teaching_order(41, 43)
    _assert_ordered("L43 Predict", lesson.stages["predict"], "fresh reply", "the Recon",
                    "Cardputer", "check the reply")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("draft", "Draft screen"), ("sender", "Sent screen"), ("receiver", MESSAGE_PAGE),
    ]
    _check_predict(raw, ("draft", "sender", "receiver"), "receiver", SETTINGS_SOURCES | {
        "https://meshtastic.org/docs/overview/mesh-algo/#regular-broadcast-intervals",
        USB_CLI_SOURCE,
    })
    assert raw["sources"][-1] == {
        "title": "Meshtastic Python CLI guide (port selection and settings read/write)",
        "url": USB_CLI_SOURCE,
        "read": "2026-12-08",
    }
    _assert_ordered("L43 verdict", lesson.verdict, MESSAGE_PAGE, "fresh reply",
                    "Cardputer", "sent line")


def _check_m43_exchange(attempt, observe):
    attempt, observe = (" ".join(text.split()) for text in (attempt, observe))
    issues = []
    for claim, text, pattern in (
        ("receiver opened before sending", attempt,
         rf"\b{PAGE_FROM_HOME} from Cardputer Home\b.*?\breceived-text view\b"
         r".*?\bOperator mode > LoRa on the Recon before sending\b"),
        ("send keys and order", attempt,
         rf"\b{DESTINATION_KEY}\b[^.]*\b{NEXT_DESTINATION_KEY}\b[^.]*\bshared chat channel\b"
         rf"[^.]*\b{CONFIRM_KEY}\b[^.]*\bconfirm\b[^.]*\b{SEND_KEY}\b[^.]*\bsend\b"),
        ("receipt on the reference Recon without a reply", observe,
         r"\bthe Recon\b[^.?!]*\bfresh phrase in the LoRa list\b"
         r"|\bfresh phrase in the LoRa list on the Recon\b"),
        ("optional incoming reply on the Cardputer", observe,
         rf"\bif (?:a )?reply arrives\b[^.?!]*\b{MESSAGE_PAGE} on the Cardputer\b"),
    ):
        if not re.search(pattern, text, re.I):
            issues.append(claim)
    reply = re.search(r"\bif (?:a )?reply arrives\b", observe, re.I)
    receipt = re.search(r"\bfresh phrase in the LoRa list\b", observe, re.I)
    if reply and receipt and reply.start() < receipt.start():
        issues.append("receipt on the reference Recon without a reply")
    return issues


def test_peer_receipt_and_missing_paths(tmp_path):
    fair_try = (
        f"Use {PAGE_FROM_HOME} from Cardputer Home to open the received-text view. "
        f"Open Operator mode > LoRa on the Recon before sending. Type, then {DESTINATION_KEY}, "
        f"{NEXT_DESTINATION_KEY} for the shared chat channel, "
        f"{CONFIRM_KEY} to confirm, {SEND_KEY} to send."
    )
    fair_observe = (
        f"Look for the fresh phrase in the LoRa list on the Recon. "
        f"If a reply arrives, open {MESSAGE_PAGE} on the Cardputer."
    )
    assert _check_m43_exchange(fair_try, fair_observe) == []
    for attempt, observe, claim in (
        (fair_try.replace("Enter to confirm, Enter to send", "Enter to send, Enter to confirm"),
         fair_observe, "send keys and order"),
        (fair_try.replace("Tab, ", ""), fair_observe, "send keys and order"),
        (fair_try.replace("to open the received-text view", "") + " Read that view after Predict.",
         fair_observe, "receiver opened before sending"),
        (fair_try, f"If a reply arrives, check {MESSAGE_PAGE} on the Cardputer and then look for "
         "the fresh phrase in the LoRa list on the Recon.",
         "receipt on the reference Recon without a reply"),
    ):
        assert claim in _check_m43_exchange(attempt, observe), claim

    lesson = _load_pack()
    _check_intro(lesson, 43)
    _check_teaching_order(41, 43)
    _, demo, attempt, _, observe, explain = (lesson.stages[stage] for stage in INTRO)
    open_rack = "Operator mode > LoRa on the Recon before sending"
    rendered = []
    for prediction in (None, "receiver"):
        data_dir = tmp_path / (prediction or "skip")

        def absent_daemon(_host, _port):
            # Fail at an absent filesystem endpoint without opening any radio connection.
            (data_dir / "missing-meshtasticd.sock").stat()

        with _client(data_dir, lora_factory=lambda: LoRaListener(connect=absent_daemon)) as client:
            html = _page(client, "/lesson/43")
            assert "data-lora-panel" not in html and "data-safety-notice" not in html
            assert "data-lora-send" not in html
            rack = _page(client, "/operate/lora?back=/lesson/43")
            assert 'href="/lesson/43"' in rack
            assert re.search(r"<ul\b[^>]*\bdata-lora-list[^>]*></ul>", rack)
            assert "data-lora-empty" in rack and "Checking receiver…" in rack
            assert 'src="/static/lora.js"' in rack
            script = _page(client, "/static/lora.js")
            assert 'fetch("/api/lora?limit=12"' in script
            assert re.findall(r"""fetch\(["']([^"']+)["']""", script) == [
                "/api/lora/send", "/api/lora?limit=12",
            ]
            writes = [(route.path, route.methods & {"POST", "PUT", "PATCH", "DELETE"})
                      for route in client.app.routes
                      if route.path.startswith("/api/lora") and
                      route.methods & {"POST", "PUT", "PATCH", "DELETE"}]
            assert writes == [("/api/lora/send", {"POST"})]
            unavailable = client.get("/api/lora")
            assert unavailable.status_code == 503
            assert unavailable.json()["available"] is False and unavailable.json()["packets"] == []
            back = _page(client, "/lesson/43")
            assert _section(back, "frame") == _section(html, "frame")
            _walk_intro(client, 43, "/lesson/44", prediction)
            assert not any(event["kind"] in {"transmission", "transmission_outcome", "reception"}
                           for event in read_events(data_dir / "events.jsonl"))
            rendered.append((html, _section(_page(client, "/lesson/43"), "explain")))

    _assert_ordered(
        "L43 Try", attempt, f"{PAGE_FROM_HOME} from Cardputer Home",
        "received-text view shown in Meet the Cardputer",
        open_rack, "Set the Recon down and step away", "With transmit on",
        DESTINATION_KEY, f"{NEXT_DESTINATION_KEY} for the shared chat channel",
        f"{CONFIRM_KEY} to confirm", f"{SEND_KEY} to send", "No Cardputer? Trace the steps",
    )
    _assert_ordered("L43 Observe", observe, LORA_INFO_PAGE, "Region selects a band",
                    "fresh phrase in the LoRa list", "reply arrives",
                    f"{MESSAGE_PAGE} on the Cardputer",
                    "device absent or transmit off? Use Explain")
    _assert_ordered("L43 Explain", explain, "draft or sent line", "old node entry is not a receipt",
                    "Worked exchange:", "[LoRa on the Recon: Check]",
                    f"[Cardputer {MESSAGE_PAGE}: Reply]",
                    "A preset bundles range and speed settings")
    _matches(explain, draft_vs_sent=r"\bdraft\b[^.]*\bsent line\b[^.]*\bCardputer\b")
    assert _check_m43_exchange(attempt, observe) == []
    _matches(demo, missing_computer=_NO_COMPUTER)
    for html, worked in rendered:
        attempt_html = _section(html, "try")
        assert str(escape(open_rack)) in attempt_html
        assert "No Cardputer? Trace the steps" in attempt_html
        assert "device absent or transmit off? Use Explain" in _section(html, "observe")
        _matches(unescape(_section(html, "demo")), missing_computer=_NO_COMPUTER)
        _assert_ordered("L43 rendered worked exchange", unescape(worked),
                        "[LoRa on the Recon: Check]", f"[Cardputer {MESSAGE_PAGE}: Reply]")
        _assert_ordered("L43 rendered no-computer alternative", unescape(worked),
                        "[bench power 8 dBm]", "[transmit enabled]")
