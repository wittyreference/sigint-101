# ABOUTME: Pins the Cardputer transmit lesson's manual setup, text fallback, and receipt evidence.
# ABOUTME: Probes the wording checker in both directions before checking the real lesson pack.

import re

import yaml

from sigint101.app import PACK_DIR
from sigint101.lessons import parse_lesson
from tests.test_lesson_m41 import (
    DEVICE_SOURCES,
    LOCKOUT,
    _check_intro,
    _check_predict,
    _check_prose,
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
TX_ENABLE_PATH = "Settings > LoRa > Transmit Enabled"
TX_APP_PHRASE = "separate Meshtastic app on a paired Android phone"
LAUNCHER_OPEN_PHRASE = "Open Meshtastic from the launcher"

_FIRMWARE = "https://raw.githubusercontent.com/meshtastic/firmware"
SETTINGS_SOURCES = DEVICE_SOURCES | {
    "https://meshtastic.org/docs/configuration/radio/lora/",
    "https://meshtastic.org/docs/configuration/tips/",
    f"{_FIRMWARE}/v2.7.26.54e0d8d/src/graphics/draw/MenuHandler.cpp",
    f"{_FIRMWARE}/v2.7.26.54e0d8d/src/graphics/draw/DebugRenderer.cpp",
    f"{_FIRMWARE}/develop/src/graphics/draw/MenuHandler.cpp",
    f"{_FIRMWARE}/develop/src/modules/AdminModule.cpp",
    *(f"{_FIRMWARE}/{version}/src/mesh/{file}.cpp"
      for version in ("v2.7.26.54e0d8d", "develop") for file in ("RadioInterface", "Channels")),
    "https://www.sdrutah.org/info/techinfo.html",
}


def _load_raw():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def _load_pack():
    return parse_lesson(_load_raw())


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
          r"[^.!?]*\b(?:turns?|switch(?:es)?|enables?)\b[^.!?]*\b(?:on|transmit)\b")
    needs("antenna on each radio before power", r"(?:\bantenna\b[^.!?]*\b(?:each|both) radio[s]?\b"
          r"|\b(?:each|both) radio[s]?\b[^.!?]*\bantenna[s]?\b)"
          r"[^.!?]*\bbefore\b[^.!?]*\b(?:power\w*|switch\w* on)\b")
    load = r"\bmatched load\b"
    needs("matched load only for bench checks", rf"{load}[^.!?]*\bbench (?:checks?|tests?)\b"
          rf"|\bbench (?:checks?|tests?)\b[^.!?]*{load}")
    if re.search(rf"\bantenna\s+(?:or|and/or)\s+(?:a\s+)?{load}|"
                 rf"{load}[^.!?]*\b(?:for (?:the )?on[- ]air|to go on[- ]air)\b|"
                 rf"\b(?:on[- ]air|over the air)\b[^.!?]*\b(?:use|fit|attach)\b[^.!?]*{load}",
                 text, re.I):
        issues.append("matched load offered on air")
    needs("launcher instruction", re.escape(LAUNCHER_OPEN_PHRASE))
    needs("manual app, menu and save in order", re.escape(TX_APP_PHRASE) + r".*?" +
          re.escape(TX_ENABLE_PATH) + r"[^.!?]*(?:[.!?]\s*)?\b(?:then\s+)?save\b")
    dbm = rf"{BENCH_TX_CEILING_DBM}\s*dBm"
    limit = rf"(?:{dbm}\s+or\s+less|(?:at or below|no more than|up to)\s+{dbm})"
    needs("bench power ceiling", rf"\bbench\b[^.!?;,]*\b{limit}\b|\b{limit}\b[^.!?;,]*\bbench\b")
    if re.search(r"\bFCC\b[^.!?]*\b(?:grant|approv\w*|authoriz\w*)\b|"
                 r"\b(?:grant|approv\w*|authoriz\w*)\b[^.!?]*\bFCC\b", text, re.I):
        issues.append("bench power called an FCC grant")
    us_band = r"\b902\s*[–—-]\s*928\s*MHz\b"
    rated_band = r"\b868\s*[–—-]\s*923\s*MHz\b"
    needs("US and add-on overlap", r"\boverlap\b[^.!?]*\bUS\b[^.!?]*" + us_band +
          r"[^.!?]*\badd-on\b[^.!?]*" + rated_band)
    rating = rf"\+{MAKER_MAX_DBM}\s*dBm\b"
    needs("maker's maximum output rating",
          rf"\b(?:add-on|maker)\b[^.!?]*\b(?:rated up to|rates?|maximum)\b"
          rf"[^.!?]*{rating}")
    needs("legal notice pointer", r"\bLEGAL-NOTICE\.md\b")
    if LOCKOUT.search(text):
        issues.append("lockout wording")
    if re.search(r"\bkit[ -]+card\b", text, re.I):
        issues.append("kit card wording")
    return issues


def test_manual_transmit_template():
    clauses = {
        "hand-over transmit state": "The setup starts with transmit off.",
        "course never enables transmit": "The course never turns it on.",
        "antenna on each radio before power": "Fit an antenna on each radio before applying power.",
        "matched load only for bench checks": "Use a matched load for bench tests.",
        "launcher instruction": LAUNCHER_OPEN_PHRASE + ".",
        "manual app, menu and save in order": (
            f"In the {TX_APP_PHRASE}, choose {TX_ENABLE_PATH}, then save."
        ),
        "bench power ceiling": f"Set bench power to {BENCH_TX_CEILING_DBM} dBm or less.",
        "US and add-on overlap": (
            "Work in the overlap of the US 902–928 MHz band and the add-on's 868–923 MHz range."
        ),
        "maker's maximum output rating": f"The add-on is rated up to +{MAKER_MAX_DBM} dBm.",
        "legal notice pointer": "See LEGAL-NOTICE.md.",
    }
    good = " ".join(clauses.values())
    reworded = (
        "The unit ships with transmit disabled. This course won't enable transmit. "
        "Each radio gets an antenna before power. For bench checks use a matched load. "
        f"{LAUNCHER_OPEN_PHRASE}. Use the {TX_APP_PHRASE}. Open {TX_ENABLE_PATH}. Save the change. "
        f"Keep the bench at or below {BENCH_TX_CEILING_DBM} dBm. "
        "Stay in the overlap between the US 902-928 MHz band and the add-on's 868-923 MHz rating. "
        f"The maker rates the add-on at +{MAKER_MAX_DBM} dBm maximum. Read LEGAL-NOTICE.md."
    )
    for fair in (good, reworded):
        assert _check_m43_tx_enable_guidance(fair) == []

    for claim, defect in {
        "hand-over transmit state": "Transmit is already enabled out of the box.",
        "course never enables transmit": "The course turns it on when you start.",
        "antenna on each radio before power": "Attach one antenna after powering both radios.",
        "matched load only for bench checks": "Put the matched load in the carry case.",
        "launcher instruction": "Open the pocket library from the launcher.",
        "manual app, menu and save in order": (
            f"Save in the {TX_APP_PHRASE}, then open {TX_ENABLE_PATH}."
        ),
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
    app_step = clauses["manual app, menu and save in order"]
    for defect in (app_step.replace(TX_APP_PHRASE, "on-device picker"),
                   app_step.replace(TX_ENABLE_PATH, "Settings > LoRa > Frequency Slot"),
                   app_step.replace(", then save", " and close the app")):
        issues = _check_m43_tx_enable_guidance(good.replace(app_step, defect))
        assert "manual app, menu and save in order" in issues, defect
    for claim, defect in {
        "matched load offered on air": "For the on-air setup use a matched load.",
        "bench power called an FCC grant": f"The {BENCH_TX_CEILING_DBM} dBm cap is an FCC grant.",
        "lockout wording": "You may not send a text.",
        "kit card wording": "The kit card has the power setting.",
    }.items():
        assert claim in _check_m43_tx_enable_guidance(f"{good} {defect}"), claim

    lesson = _load_pack()
    _check_intro(lesson, 43)
    _check_prose(_load_raw())
    combined = lesson.stages["frame"] + "\n" + lesson.stages["demo"]
    assert _check_m43_tx_enable_guidance(combined) == []
    _matches(lesson.stages["demo"], missing_app=r"\bno app\b.*\b(?:follow|read) the text\b")


def test_sources_and_predict():
    raw = _load_raw()
    _check_predict(raw, ("draft", "sender", "receiver"), "receiver", SETTINGS_SOURCES | {
        "https://meshtastic.org/docs/overview/mesh-algo/#regular-broadcast-intervals",
    })
    _matches(raw["verdict"], receiver=r"\bfresh text\b[^.]*\bother handheld\b",
             sender_not_receipt=r"\bsent line\b[^.]*\bnot evidence\b[^.]*\barrived\b")


def test_peer_receipt_and_missing_paths(tmp_path):
    for prediction in (None, "receiver"):
        with _client(tmp_path / (prediction or "skip")) as client:
            html = _page(client, "/lesson/43")
            assert "data-lora-panel" not in html and "data-safety-notice" not in html
            _matches(_section(html, "demo"), old_nodes=r"\bnode list\b.*\b(?:old|stale) entries\b")
            _matches(_section(html, "try"), step_away=r"\bset the Recon down and step away\b",
                     controls=r"\bTab\b[^.]*\bG0\b.*\bEnter\b[^.]*\bconfirm\b[^.]*\bEnter\b[^.]*\bsend\b",
                     text_try=r"\bno pair\b[^?]*\btransmit off\b.*\b(?:trace|read|follow)\b")
            _matches(_section(html, "observe"),
                     receipt=r"\bfresh phrase\b[^.]*\bRecent Messages\b[^.]*\bother handheld\b",
                     reply=r"\breply\b[^.]*\bRecent Messages\b[^.]*\byour Cardputer\b",
                     text_observe=r"\bradio absent\b[^.]*\btransmit still off\b[^.]*\bread\b")
            _matches(_section(html, "explain"),
                     draft_vs_sent=r"\bdraft\b[^.]*\bsent line\b[^.]*\byour Cardputer\b",
                     no_receipt=r"\bold node entry\b[^.]*\bnot a receipt\b")
            _walk_intro(client, 43, "/lesson/44", prediction)
