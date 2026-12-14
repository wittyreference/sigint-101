# ABOUTME: Contract and claim tests for Lesson 62 ("Channels and Firmware").
# ABOUTME: Guards consolidation shape, read-only ID vs flash mode, channel/firmware split, sources.

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import yaml

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_answers import VERDICT_MAX_CHARS
from tests.test_lesson_reading_load import (
    EXPLAIN_MAX_WORDS,
    NARRATION_MAX_WORDS,
    _check_unsealed_copy,
)
from tests.test_voice import _learner_texts

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "62-baofeng-firmware.yaml"

# Documented bench/reference constants (not a kit measurement).
UV5RM_ID_BOOT_KEY = "8"
UV5RM_VERSION_LABEL = "VER"
UV5RM_ID_EXAMPLE = "5RHNRFB-YP07"
UV5R_HINT_BOOT_KEY = "3"
UV5R_HINT_EXAMPLE = "BFB297"
# Reference constants only: the pack names the Firmware Message pair and prints only
# UV5R_HINT_EXAMPLE, so no assertion is made about these field names or 'BFB301' in pack prose.
UV5R_CHIRP_FIELDS = ("Firmware Message 1", "Firmware Message 2")
UV5R_EXAMPLE_PAIR = ("BFB301", "BFB297")
FLASH_SCREEN = "blank"

_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)

# --- claim helper (read-only version vs flash mode, channels != firmware) ------------------

_READ_ONLY_VERSION_RE = re.compile(
    r"\bwithout\s+a\s+cable\b[^.?!]*\b(?:write|changing)\b"
    r"|\bread[- ]only\b[^.?!]*\b(?:ID|identification|version)\b",
    re.I,
)
_UV5RM_HOLD_8_RE = re.compile(
    r"\b5RM\b[^.?!]*\bhold\s+" + re.escape(UV5RM_ID_BOOT_KEY) + r"\b[^.?!]*\bpower[- ]?on\b"
    r"|\bhold\s+" + re.escape(UV5RM_ID_BOOT_KEY) + r"\b[^.?!]*\bpower[- ]?on\b[^.?!]*\b5RM\b",
    re.I,
)
_UV5RM_VER_LINE_RE = re.compile(
    r"\b" + re.escape(UV5RM_VERSION_LABEL) + r"\b[^.?!]*\bversion\b"
    r"|\bversion\b[^.?!]*\b" + re.escape(UV5RM_VERSION_LABEL) + r"\b",
    re.I,
)
_UV5R_CONDITIONAL_3_RE = re.compile(
    r"\bsome\s+(?:classic\s+)?UV-" "\u2060" r"?5R\w*\b[^.?!]*\bhold\s+"
    + re.escape(UV5R_HINT_BOOT_KEY)
    + r"\b[^.?!]*\bhint\b"
    r"|\bhold\s+" + re.escape(UV5R_HINT_BOOT_KEY) + r"\b[^.?!]*\bhint\b[^.?!]*\bsome\b",
    re.I,
)
_CHIRP_FW_PAIR_RE = re.compile(r"\bfirmware\s+message\s+pair\b", re.I)
_FW_UNCHANGED_BY_EDITS_RE = re.compile(
    r"\bonly\s+the\s+channel\s+list\s+changes\b"
    r"|\bediting\s+(?:a\s+)?channels?\s+leaves?\s+(?:the\s+)?(?:built-in\s+)?firmware\s+"
    r"(?:alone|unchanged)\b",
    re.I,
)
_NO_CLASSIC_CABLE_UPDATE_RE = re.compile(
    r"\bclassic\s+UV-5R\b[^.?!]*\bno\s+(?:documented|supported)\s+cable\s+(?:firmware\s+)?update\b",
    re.I,
)
_UNVERIFIED_RECOVERY_RE = re.compile(
    r"\bstock\s+recovery\s+is\s+unverified\b"
    r"|\brecovery\b[^.?!]*\bunverified\b",
    re.I,
)
_INTERNAL_REV_CAVEAT_RE = re.compile(
    r"\b(?:wrong\s+internal\s+revision|exact\s+internal\s+(?:revision|parts))\b",
    re.I,
)
_BLANK_FLASH_NOT_VERSION_RE = re.compile(
    r"\b" + re.escape(FLASH_SCREEN) + r"\s+flash[- ]mode\s+screen\b[^.?!]*"
    r"\b(?:no\s+version|not\s+a\s+version)\b",
    re.I,
)
_NO_HANDHELD_FALLBACK_RE = re.compile(
    r"\b(?:no\s+handheld|missing\s+a\s+radio|without\s+a\s+handheld)\b[^.!]*"
    r"\b(?:Next\s+step|compare|examples?)\b",
    re.I,
)

# Defects to reject across all learner-visible prose.
_TWO_SIDE_KEYS_VERSION_DEFECT_RE = re.compile(
    r"\b(?:both\s+(?:small\s+)?side\s+(?:keys|buttons)|SK1\s+and\s+SK2)\b[^.?!]*"
    r"\b(?:version|ID\s+screen)\b",
    re.I,
)
_BOOT_HINT_DEFINITIVE_DEFECT_RE = re.compile(
    r"\b(?:hold(?:ing)?\s+3|boot\s+hint|startup\s+hint)\b[^.?!]*"
    r"\b(?:definitive|guarantees?\s+the\s+exact\s+version|always\s+reliable)\b",
    re.I,
)
_IMG_IS_FIRMWARE_DEFECT_RE = re.compile(
    r"\b(?:channel\s+(?:image|\.img|list)|CSV)\s+(?:is|contains|updates|backs\s+up)\s+"
    r"(?:the\s+)?firmware\b",
    re.I,
)
_UNIVERSAL_EEPROM_DEFECT_RE = re.compile(
    r"\b(?:every|all)\s+(?:handhelds?|models?|Baofengs?)\s+(?:store|use)\b[^.?!]*\bEEPROM\b"
    r"|\bEEPROM\s+across\s+all\s+models\b",
    re.I,
)


def _check_m62_claims(
    *, operate: str, observe: str, explain: str, full: str
) -> list[str]:
    issues: list[str] = []
    if not _READ_ONLY_VERSION_RE.search(operate):
        issues.append(
            "operate must teach read-only version identification without a cable or write"
        )
    if not _UV5RM_HOLD_8_RE.search(operate):
        issues.append(f"operate must teach holding {UV5RM_ID_BOOT_KEY} at power-on for 5RM ID")
    if not _UV5RM_VER_LINE_RE.search(explain):
        issues.append(
            f"explain must distinguish the {UV5RM_VERSION_LABEL} line on the 5RM ID screen"
        )
    if not _UV5R_CONDITIONAL_3_RE.search(operate):
        issues.append(
            f"operate must keep classic hold-{UV5R_HINT_BOOT_KEY} conditional as a hint "
            "on some sets"
        )
    if not (_CHIRP_FW_PAIR_RE.search(operate) and _CHIRP_FW_PAIR_RE.search(explain)):
        issues.append("operate and explain must name CHIRP's Firmware Message pair")
    if UV5R_HINT_EXAMPLE not in observe or UV5RM_ID_EXAMPLE not in observe:
        issues.append(
            f"observe must include labelled examples {UV5R_HINT_EXAMPLE} and {UV5RM_ID_EXAMPLE}"
        )
    if not _NO_HANDHELD_FALLBACK_RE.search(operate):
        issues.append("operate must let learners continue without a handheld")
    if not _FW_UNCHANGED_BY_EDITS_RE.search(explain):
        issues.append("explain must state editing channels leaves firmware unchanged")
    if not _NO_CLASSIC_CABLE_UPDATE_RE.search(explain):
        issues.append("explain must note classic UV-5R has no documented cable update")
    if not _UNVERIFIED_RECOVERY_RE.search(explain):
        issues.append("explain must state stock recovery is unverified")
    if not _INTERNAL_REV_CAVEAT_RE.search(explain):
        issues.append("explain must warn about matching the exact internal revision")
    if not _BLANK_FLASH_NOT_VERSION_RE.search(explain):
        issues.append(f"explain must state a {FLASH_SCREEN} flash-mode screen gives no version")

    if _TWO_SIDE_KEYS_VERSION_DEFECT_RE.search(full):
        issues.append("copy must not teach the two side keys as a version shortcut")
    if _BOOT_HINT_DEFINITIVE_DEFECT_RE.search(full):
        issues.append("copy must not claim the classic boot hint is definitive")
    if _IMG_IS_FIRMWARE_DEFECT_RE.search(full):
        issues.append("copy must not treat a channel image or CSV as firmware")
    if _UNIVERSAL_EEPROM_DEFECT_RE.search(full):
        issues.append("copy must not claim universal EEPROM storage across models")
    return issues


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 62 pack ({PACK.name}): must teach Channels and Firmware"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), (
        f"missing Lesson 62 pack ({PACK.name}): must cite Baofeng, CHIRP, and community sources"
    )
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def test_m62_pack_is_a_valid_text_consolidation_lesson():
    lesson = _load_pack()
    assert lesson.id == 62
    assert lesson.slug == "baofeng-firmware"
    assert lesson.title == "Channels and Firmware"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == (*REQUIRED_STAGES["consolidation"], "check")
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.tune is None
    assert lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"

    assert len(lesson.stages["explain"].split()) <= EXPLAIN_MAX_WORDS
    for stage in ("operate", "observe"):
        assert len(lesson.stages[stage].split()) <= NARRATION_MAX_WORDS, stage

    keys = [c["key"] for c in lesson.choices]
    assert keys == ["version-only", "both-change", "channels-only"]
    assert lesson.answer == ("channels-only",)
    assert keys.index(lesson.answer[0]) == 2  # position C
    assert (
        lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= VERDICT_MAX_CHARS
    )

    assert lesson.check is not None
    check_keys = [c["key"] for c in lesson.check["choices"]]
    assert check_keys == ["csv-list", "just-model", "hw-rev"]
    assert lesson.check["answer"] == "hw-rev"
    assert check_keys.index(lesson.check["answer"]) == 2  # position C
    for choice in lesson.check["choices"]:
        assert choice["why"].strip() and "\n" not in choice["why"]

    for field, text in _learner_texts(lesson):
        assert _check_unsealed_copy(text) == [], f"unsealed copy violation in {field}"
        assert not _LOCKOUT_RE.search(text), f"lockout phrasing in {field}: {text!r}"


def test_m62_separates_channels_from_firmware_and_forbids_flash_mode_shortcut():
    good_a = {
        "operate": (
            "Read the version without a cable or a write. On a documented UV-5RM, hold 8 at "
            "power-on for the read-only ID screen. On some classic UV-5Rs, hold 3 at power-on "
            "for a hint. CHIRP's Other Settings shows the firmware message pair. No handheld? "
            "Tap Next step."
        ),
        "observe": (
            "Compare examples: Version hint: BFB297. Example 5RM hardware ID: 5RHNRFB-YP07. "
            "Channel row: 1 CALL2M 146.520 FM Low."
        ),
        "explain": (
            "Only the channel list changes. Classic UV-5R firmware has no documented cable "
            "update. A blank flash-mode screen gives no version. The startup hint is less "
            "reliable than the Firmware Message pair. On the 5RM ID screen, read the VER line "
            "for the version. The kit's stock recovery is unverified, and a file for the wrong "
            "internal revision can leave the radio unusable. Takeaway: editing channels leaves "
            "firmware alone."
        ),
    }
    good_a["full"] = " ".join(good_a.values())
    assert _check_m62_claims(**good_a) == []

    good_b = {
        "operate": (
            "Open the read-only identification screen without a cable or write: hold 8 at "
            "power-on on a documented 5RM. On some UV-5R sets, hold 3 at power-on for a quick "
            "hint, or inspect the Firmware Message pair in CHIRP. Missing a radio? Compare the "
            "examples next."
        ),
        "observe": "Examples: BFB297, 5RHNRFB-YP07, and channel 1 CALL2M 146.520 FM Low.",
        "explain": (
            "Editing a channel leaves firmware unchanged. A classic UV-5R has no supported cable "
            "update. A blank flash-mode screen is not a version display. Read the VER line for "
            "the 5RM version and check the Firmware Message pair in CHIRP. Stock recovery is "
            "unverified, so match exact internal parts before any install."
        ),
    }
    good_b["full"] = " ".join(good_b.values())
    assert _check_m62_claims(**good_b) == []

    def _mutate(**changes):
        case = dict(good_a)
        case.update(changes)
        case["full"] = " ".join(case[k] for k in ("operate", "observe", "explain"))
        return _check_m62_claims(**case)

    assert any("two side keys" in i for i in _mutate(
        operate=good_a["operate"] + " Or hold both side keys SK1 and SK2 to view the version."
    ))
    assert any("boot hint is definitive" in i for i in _mutate(
        explain=good_a["explain"] + " The hold 3 boot hint is definitive."
    ))
    assert any("channel image or CSV as firmware" in i for i in _mutate(
        explain=good_a["explain"] + " A channel .img contains the firmware."
    ))
    assert any("universal EEPROM" in i for i in _mutate(
        explain=good_a["explain"] + " All models store channels in EEPROM across all models."
    ))
    assert any("blank flash-mode" in i for i in _mutate(
        explain=good_a["explain"].replace("A blank flash-mode screen gives no version.", "")
    ))

    lesson = _load_pack()
    full_text = "\n".join(text for _, text in _learner_texts(lesson))
    issues = _check_m62_claims(
        operate=lesson.stages["operate"],
        observe=lesson.stages["observe"],
        explain=lesson.stages["explain"],
        full=full_text,
    )
    assert issues == [], f"Lesson 62 claim issues: {issues}"


def test_m62_cites_baofeng_chirp_and_community_sources():
    raw = _load_raw()
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "Lesson 62 must declare a non-empty sources list"
    urls: list[str] = []
    for entry in sources:
        assert isinstance(entry, dict)
        assert isinstance(entry.get("title"), str) and entry["title"].strip()
        url = entry.get("url", "")
        assert isinstance(url, str) and url.startswith("https://"), f"non-HTTPS source: {url!r}"
        read_val = entry.get("read")
        assert isinstance(read_val, str), f"source read date must be a quoted ISO string: {entry!r}"
        date.fromisoformat(read_val)
        urls.append(url)

    assert any("baofengradio.com" in u for u in urls), f"missing Baofeng maker URL: {urls!r}"
    assert any("github.com/kk7ds/chirp" in u for u in urls), f"missing CHIRP driver URL: {urls!r}"
    assert any("UV-5RM-Radio-Mod" in u for u in urls), (
        f"missing community 5RM identification project URL: {urls!r}"
    )
