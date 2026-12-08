# ABOUTME: Guards the offline, explained-only Updating Rayhunter lesson.
# ABOUTME: Pins the documented notice candidate and tests backup-first update wording.

import re

from sigint101.lessons import load_lesson_file
from tests.test_lesson_m19 import _sentences
from tests.test_lesson_m65 import (
    ORBIC_PACKS,
    _assert_cues,
    _assert_key,
    _assert_pack_contract,
    _plain,
    _prose,
)

PACK = ORBIC_PACKS[69]
ORBIC_RAYHUNTER_VERSION = "v0.13.0"


def _update_claims_are_scoped(fields):
    for field in fields:
        for sentence in _sentences(_plain(field)):
            if re.search(r"\b(?:no|lack of|without|absence of)\b.{0,22}\b(?:update )?notice\b"
                         r".{0,35}\b(?:means?|proves?|confirms?|shows?|tells you)\b.{0,33}"
                         r"\b(?:latest|current|up to date|no update)\b", sentence, re.I):
                if not re.search(r"\b(?:not|never|nothing about|whether)\b|n't\b", sentence, re.I):
                    return False
            if re.search(r"\b(?:auto[- ]?updat\w*|updat\w*.{0,24}automatic\w*)\b"
                         r".{0,42}\b(?:cellular|mobile data|(?:cell )?towers?)\b|"
                         r"\b(?:cellular|mobile data)\b.{0,35}\b(?:auto[- ]?updat\w*|"
                         r"automatic\w*.{0,16}updat\w*)\b|"
                         r"\b(?:install\w*|updat\w*|flash\w*)\b.{0,46}"
                         r"\b(?:on|from|through|via|using)\b.{0,14}\b(?:the |this )?Recon\b",
                         sentence, re.I):
                if not re.search(r"\b(?:not|never|no|cannot|rather than|instead of)\b|n't\b",
                                 sentence, re.I):
                    return False
    return True


def test_m69_pack_is_a_valid_intro_lesson_with_no_hardware_required():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=69, slug="updating-rayhunter", live=False)


def test_m69_is_explained_only_and_works_offline():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    frame, demo = (lesson.stages[stage] for stage in ("frame", "demo"))
    _assert_cues(frame, r"(?:Orbic off|offline|no (?:Orbic|hotspot)|without (?:an?|the) Orbic)",
                 r"\b(?:optional|read on|continue|can read)\b",
                 r"\bcourse\b.{0,29}\b(?:not|never|doesn't)\b.{0,20}\b(?:install|update)\w*\b")
    _assert_cues(demo, r"System Information", r"\b(?:installed|running)\s+version\b")
    # This version describes the modern notice path, not an install or a required notice.
    if tuple(map(int, ORBIC_RAYHUNTER_VERSION.lstrip("v").split("."))) >= (0, 12, 0):
        _assert_cues(demo, r"\bsupport\w* (?:build|version|release)", r"\b(?:can|may|might)\b",
                     r"\b(?:update checks?|checks? for updates)\b.{0,22}\benabl\w*|"
                     r"\benabl\w*\b.{0,22}\bupdate checks?\b",
                     r"\b(?:reach|access|connect\w*)\b.{0,22}\b(?:GitHub|upstream|release page)\b")
    _assert_cues(demo, r"\b(?:no|lack of|missing|absence of)\b.{0,20}\bnotice\b.{0,38}"
                 r"\b(?:not|never|can't|cannot|nothing about)\b.{0,39}"
                 r"\b(?:version|release|up to date|latest|current)\b")
    assert _update_claims_are_scoped(_prose(lesson))
    assert not _update_claims_are_scoped(["No update notice confirms you have the latest release."])
    assert _update_claims_are_scoped([
        "No notice does not mean your installed release is current.",
        "A supported build may show an update notice if enabled and it can reach GitHub.",
    ])


def test_m69_teaches_backup_first_and_separate_computer_installer():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_key(lesson, "keep-copy", 2)
    _assert_cues(lesson.stages["predict"], r"\bfirst\b|\bbefore\b", r"\b(?:recordings|files)\b",
                 r"\bupdat\w*\b|\brelease\b")
    attempt = lesson.stages["try"]
    _assert_cues(attempt, r"\b(?:save|back up|download|copy)\b.{0,48}\b(?:recordings|files)\b"
                 r".{0,120}\b(?:official|EFF)\b",
                 r"\bseparate computer\b",
                 r"\binstaller\b.{0,65}\bguide\b|\bguide\b.{0,45}\binstaller\b",
                 r"\b(?:verify|confirm|check)\b.{0,30}\bversion\b")
    _assert_cues(lesson.stages["explain"], r"\b(?:backup|backing up|copy|save)\b",
                 r"\bofficial\b", r"\bseparate computer\b", r"\bSystem Information\b")


def test_m69_never_claims_auto_update_over_cellular_or_recon_usb():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    assert _update_claims_are_scoped(_prose(lesson))
    _assert_cues(lesson.stages["explain"], r"\b(?:own|its)\s+battery\b|"
                 r"\bseparate (?:USB-C |wall )?charger\b", r"\bseparate computer\b")
    assert not _update_claims_are_scoped(["Rayhunter auto-updates over cellular."])
    assert not _update_claims_are_scoped(["Run the installer from this Recon's USB port."])
    assert _update_claims_are_scoped([
        "Rayhunter does not auto-update over mobile data.",
        "Use a separate computer, not the Recon, for the installer. Power it from its own battery.",
    ])
