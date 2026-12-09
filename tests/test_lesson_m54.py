# ABOUTME: Tests the host-mode and update lesson's text-only path and exact hardware guidance.
# ABOUTME: Checks the frame's transmit teaching against both fair and defective restatements.

import re

import yaml

from sigint101.lessons import load_lesson_file
from tests.test_legal_surfaces_retired import RETIRED_LAW
from tests.test_lesson_m28 import _LOCKOUT_RE
from tests.test_lesson_m49 import (
    PACK_DIR,
    _source_urls,
    assert_in_order,
    assert_text_stage,
    assert_unit_tile,
    check_pack,
    finish_without_reception,
    offline_client,
    page_html,
)

PACK = PACK_DIR / "54-portapack-host-and-updates.yaml"

BENCH_FIRMWARE_VERSION = "v2.4.0"
BENCH_VERSION_LOCATION = "startup corner"
BENCH_HOST_MODE_RETURN = "Reset"
BENCH_HOST_MODE_POWER_SOURCE = "USB"
BENCH_TX_LIMIT_PATH = ("Settings", "TX Limit", "Disable TX")


def _load_pack():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return load_lesson_file(PACK)


# Each item demands the instruction or fact, not just a matching menu label or number.
_TX_FRAME_ITEMS = {
    "course does not key the kit": (
        r"\bcourse\b[^.!?]*\b(?:never|does not|doesn't|will not)\s+"
        r"(?:turns?\s+transmit\s+on|turns?\s+on\s+transmit|enables?\s+(?:TX|transmit)|keys?\s+(?:the\s+)?kit)\b"
    ),
    "antenna or load first": (
        r"\b(?:fit|attach|connect)\b[^.!?]*\b(?:antenna\s+or\s+(?:a\s+)?load|"
        r"load\s+or\s+(?:an?\s+)?antenna)\b[^.!?]*\b(?:first|before\s+(?:sending|transmitting))\b"
        r"|\bbefore\s+(?:sending|transmitting)\b[^.!?]*\b(?:fit|attach|connect)\b"
        r"[^.!?]*\bantenna\s+or\s+(?:a\s+)?load\b"
    ),
    "Settings opens TX Limit and clears Disable TX": (
        r"\bSettings\b[\s\S]*?\bTX Limit\b[\s\S]*?\b(?:clear|uncheck|untick)\s+Disable TX\b"
    ),
    "Replay checks the frequency before Play": (
        r"\b(?:load|open)\b[^!?]*?\bcapture\b[^!?]*?\bReplay\b[^!?]*?"
        r"\b(?:check|confirm|verify)\b[^.!?]*\bfrequency\b[^!?]*?\b(?:press|tap|select)\s+Play\b"
        r"|\bReplay\b[^!?]*?\b(?:load|open)\b[^.!?]*\bcapture\b[^!?]*?"
        r"\b(?:check|confirm|verify)\b[^.!?]*\bfrequency\b[^!?]*?\b(?:press|tap|select)\s+Play\b"
    ),
    "HackRF tuning range": (
        r"\bHackRF\b[^.!?]*\b(?:tunes|covers|range)\b[^.!?]*\b1\s*MHz\s*(?:to|[-–—])\s*6\s*GHz\b"
    ),
    "output ceiling and reduction above the cutoff": (
        r"\b(?:output|power)\b[^.!?]*\b(?:up to|maximum(?: of)?|tops out at|at most)"
        r"\s+(?:(?:about|roughly|approximately)\s+)?15\s*dBm\b[^.!?]*"
        r"\b(?:below|under)\s+2\.7\s*GHz\b[^.!?]*\b(?:less|lower|drops)\b[^.!?]*\babove\b"
    ),
    "separate antennas to avoid overloading the receiver": (
        r"\b(?:sending|transmitting|TX)\s+antenna\b[^.!?]*\b(?:close|near)\b[^.!?]*"
        r"\bRecon\b[^.!?]*\boverload\b[^.!?]*\breceiver\b"
        r"[\s\S]*?\b(?:keep\s+(?:them|the antennas)\s+apart|separate\s+the\s+antennas)\b"
        r"|\b(?:keep\s+(?:them|the antennas)\s+apart|separate\s+the\s+antennas)\b[^.!?]*"
        r"\b(?:sending|transmitting|TX)\s+antenna\b[^.!?]*\b(?:close|near)\b[^.!?]*"
        r"\bRecon\b[^.!?]*\boverload\b[^.!?]*\breceiver\b"
    ),
    "one LEGAL-NOTICE.md pointer": r"(?<![\w-])LEGAL-NOTICE\.md\b",
    "read along and advance without kit": (
        r"(?:\bNo kit(?: today)?\?|\bWithout (?:the )?kit,|\bIf the kit is (?:absent|missing),)"
        r"\s*(?:read along|follow the text)\s+and\s+(?:tap|press)\s+Next step\b"
    ),
}
_COMPLIANCE_RE = re.compile(
    r"\b(?:compliance|complies|compliant|certified|type[- ]approved)\b", re.I,
)
_POWER_TABLE_RE = re.compile(
    r"\bbands?\s*\|[^\n]*(?:power|output|dBm)|"
    r"^\s*\|[^\n]*\b(?:MHz|GHz)\b[^\n]*\b(?:dBm|less|lower)\b", re.I | re.M,
)


def _check_m54_tx_frame(text) -> list[str]:
    issues = [name for name, pattern in _TX_FRAME_ITEMS.items()
              if not re.search(pattern, text, re.I)]
    if len(re.findall(_TX_FRAME_ITEMS["one LEGAL-NOTICE.md pointer"], text, re.I)) > 1:
        issues.append("repeated LEGAL-NOTICE.md pointer")
    if _LOCKOUT_RE.search(text):
        issues.append("lockout wording")
    if RETIRED_LAW.search(text) or _COMPLIANCE_RE.search(text):
        issues.append("compliance statement")
    if _POWER_TABLE_RE.search(text) or len(re.findall(r"\bdBm\b", text, re.I)) > 1:
        issues.append("per-band transmit table")
    return issues


def test_m54_frame_teaches_transmit_as_lesson_28_does():
    # Exercise both directions before loading the pack, so this check also runs at red.
    fair = (
        "The course never keys the kit.",
        "Before transmitting, attach an antenna or a load.",
        "In Settings, choose TX Limit and uncheck Disable TX.",
        "In Replay, open the capture, verify the frequency, then tap Play.",
        "The HackRF covers 1 MHz–6 GHz.",
        "Output tops out at roughly 15 dBm under 2.7 GHz, and drops above that.",
        "A transmitting antenna near the Recon can overload its receiver. Keep the antennas apart.",
        "See LEGAL-NOTICE.md.",
        "Without the kit, follow the text and press Next step.",
    )
    good = " ".join(fair)
    assert _check_m54_tx_frame(good) == []
    alternate = (good.replace("never keys the kit", "does not enable transmit")
                 .replace("Before transmitting, attach an antenna or a load",
                          "Connect a load or an antenna first")
                 .replace("Without the kit, follow the text and press Next step",
                          "If the kit is missing, read along and tap Next step"))
    assert _check_m54_tx_frame(alternate) == []

    defects = (
        "The course introduces the kit.",
        "Fit the antenna after transmitting.",
        "In Settings, choose TX Limit and check Disable TX.",
        "In Replay, open the capture, tap Play, then verify the frequency.",
        "The HackRF covers a wide range.",
        "The power stays level across the tuning range.",
        "The transmitting antenna can sit next to the Recon.",
        "See the help page.",
        "Without the kit, come back later.",
    )
    for position, (item, defect) in enumerate(zip(_TX_FRAME_ITEMS, defects, strict=True)):
        omitted = " ".join(fair[:position] + fair[position + 1:])
        restated = " ".join(fair[:position] + (defect,) + fair[position + 1:])
        assert item in _check_m54_tx_frame(omitted)
        assert item in _check_m54_tx_frame(restated)
    for defect, issue in (
        ("You cannot continue.", "lockout wording"),
        ("The kit is certified compliant.", "compliance statement"),
        ("\n| Band | Output |\n| Lower | limited |\n| Upper | reduced |",
         "per-band transmit table"),
    ):
        assert issue in _check_m54_tx_frame(f"{good} {defect}")

    lesson = _load_pack()
    frame = lesson.stages["frame"]
    assert len(frame.split()) <= 141
    assert _check_m54_tx_frame(frame) == []
    assert_in_order(frame, BENCH_TX_LIMIT_PATH[0], BENCH_TX_LIMIT_PATH[1],
                    f"clear {BENCH_TX_LIMIT_PATH[2]}")


def test_m54_reads_installed_version_without_live_release_lookup(tmp_path):
    lesson = _load_pack()
    check_pack(
        PACK, lesson, identity=(54, "portapack-host-and-updates", "A computer or the kit", "intro"),
        hardware=[], panels=[],
        choices=[("unchanged", "The same one"), ("updated", "A newer one"),
                 ("blank", "None shown")],
        answer="unchanged",
        verdict=("The same firmware version. Host mode lets a computer use the receiver without "
                 "rewriting the installed software."),
    )
    assert lesson.tune is None
    assert "find Receive and HackRF" in lesson.stages["demo"]
    assert "from the main menu" in lesson.stages["demo"]
    assert_in_order(lesson.stages["try"],
                    "Read the version you saw in the PortaPack's corner at startup.",
                    "the next time you switch the kit on", "Before a future update",
                    "compare that number with the official stable release")
    assert not re.search(r"https?://|\b(?:fetch|download|look up)\b", lesson.stages["try"], re.I)
    with offline_client(tmp_path) as client:
        assert_unit_tile(page_html(client, "/unit/13"), lesson.id)
        html = page_html(client, "/lesson/54")
        for stage in ("demo", "try", "predict", "observe"):
            assert_text_stage(html, stage)
        finish_without_reception(client, lesson, html)


def test_m54_explains_host_and_update_without_actuating_kit():
    lesson = _load_pack()
    assert lesson.requires_tx is False
    assert not lesson.hardware and not lesson.panels
    assert "No kit today? Read along and tap Next step." in lesson.stages["frame"]
    assert_in_order(lesson.stages["observe"], "the path is HackRF, then Yes",
                    "A USB data cable that fits the kit", "Desktop receive software such as Gqrx",
                    f"The computer supplies {BENCH_HOST_MODE_POWER_SOURCE} power",
                    "app controls pause",
                    f"The physical {BENCH_HOST_MODE_RETURN} button returns the kit to its menu")
    explain = lesson.stages["explain"]
    assert_in_order(explain, "A change of mode keeps the installed software.",
                    "An update rewrites it.",
                    "switching modes and updating software are different jobs")
    assert not re.search(r"\b(?:transmit\w*|TX Limit|Disable TX|Replay)\b", explain, re.I)
    assert lesson.answer == ("unchanged",)


def test_m54_names_backup_and_matching_app_resources_before_write():
    lesson = _load_pack()
    assert_in_order(lesson.stages["explain"], "Back up captures and settings first.",
                    "Match the stable release to the exact hardware.",
                    "In Utilities, Flash Utility",
                    "writes firmware (built-in software) and card apps from a .ppfw.tar package.",
                    "A .bin writes firmware only.", "Check the version and Receive menu afterward.")
    sources = _source_urls(yaml.safe_load(PACK.read_text(encoding="utf-8")))
    assert any(url.hostname == "github.com"
               and url.path.lower().startswith("/portapack-mayhem/mayhem-firmware")
               for url in sources), "cite the Mayhem project for the host and update instructions"


def test_m54_predict_and_reveal_pin_the_firmware_version_after_power_cycle():
    lesson = _load_pack()
    assert lesson.stages["predict"] == (
        "On Monday a laptop tunes the kit in host mode over USB. On Tuesday you power the "
        "kit off and on. Which firmware version appears at startup?"
    )
    assert lesson.verdict == (
        "The same firmware version. Host mode lets a computer use the receiver without "
        "rewriting the installed software."
    )
    assert lesson.stages["explain"].startswith("The same firmware version appears at startup.")


def test_m54_loaded_stages_do_not_promise_the_whole_startup_screen():
    lesson = _load_pack()
    whole_screen = re.compile(
        r"\bexactly as it was\b|\b(?:whole|entire|full|same) startup screen\b"
        r"|\bwhat does (?:its|the) startup screen show\b"
        r"|(?:^|[.!?,]\s+)(?:its|the) startup screen "
        r"(?:stays|remains|is|will look) (?:the same|unchanged)\b",
        re.I,
    )
    for stage, copy in lesson.stages.items():
        assert not whole_screen.search(copy), f"{stage}: {copy}"
