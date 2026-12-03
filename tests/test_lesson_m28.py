# ABOUTME: Tests the M28 "A Message That Hops" pack loads as a valid six-stage intro — id 28, the
# ABOUTME: mesh layer read off the reused LoRa panel, and the relayed-onward answer at predict.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file

PACK = (Path(__file__).resolve().parent.parent / "lesson_packs" / "28-meshtastic.yaml")


def test_m28_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 28
    assert lesson.slug == "meshtastic"


def test_m28_has_all_six_intro_stages_non_empty():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m28_reads_the_mesh_off_the_reused_lora_panel():
    lesson = load_lesson_file(PACK)
    # M28 is the mesh/app layer above the M11 LoRa PHY; it reuses the LoRa panel and radio, so it
    # names no SDR tune band — it reads meshtasticd, never the dongle.
    assert lesson.uses_lora is True
    assert lesson.panels == ["lora"]
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is True
    assert lesson.tune is None


def test_m28_offers_the_relayed_answer_as_a_predict_choice():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M28 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        assert isinstance(choice.get("key"), str) and choice["key"]
        assert isinstance(choice.get("label"), str) and choice["label"]
    # A mesh relays a packet node to node, so a message reaches a node beyond direct range.
    assert any(c["key"] == "relayed" for c in lesson.choices)


def test_m28_explains_the_hop_limit_and_relay_in_the_reveal():
    lesson = load_lesson_file(PACK)
    assert "explain" in lesson.sealed_stages
    reveal = lesson.stages["explain"].lower()
    assert "hop limit" in reveal
    assert "relay" in reveal


def test_m28_keeps_the_honest_encrypted_note_in_the_copy():
    """The lesson teaches the encrypted-channel case the LoRa panel already shows honestly."""
    lesson = load_lesson_file(PACK)
    assert "encrypted" in lesson.stages["demo"].lower()


def test_m28_try_keeps_the_second_nodes_antenna_on():
    # The try invites the learner to add a second node. A LoRa radio powered with no antenna on
    # its jack can be damaged, so the try keeps the antenna on. Any of three wordings will do:
    # "antenna always on", "antenna ... before ... power", or Meshtastic's own "never power ...
    # without ... antenna".
    lesson = load_lesson_file(PACK)
    ask = lesson.stages["try"].lower()
    assert re.search(r"\bantenna always on\b"
                     r"|\bantenna\b[^.?!]*\bbefore\b[^.?!]*\bpower"
                     r"|\bnever power\b[^.?!]*\bwithout\b[^.?!]*\bantenna\b", ask), (
        "the try must keep the second node's antenna on: 'antenna always on', "
        "'antenna ... before ... power' or 'never power ... without ... antenna'")


def test_m28_try_names_the_region_and_preset_the_second_node_shares_with_the_box():
    # A Meshtastic node sends nothing until its region is set, and nodes need the same region and
    # modem preset to communicate. Provisioning sets the kit to US / LONG_TURBO, so the second node
    # must match Long Turbo — never LongFast.
    lesson = load_lesson_file(PACK)
    ask = lesson.stages["try"].lower()
    assert "region" in ask, "the try must name the region"
    assert re.search(r"\bsecond\b[^.?!]*\bnode\b[^.?!]*\blong\s*turbo\b", ask), (
        "the sentence about the second node must name Long Turbo: 'second ... node ... Long Turbo'")
    assert not re.search(r"\blong[\s_-]?fast\b", ask), (
        "M28 try must not tell the learner to use LongFast")
    assert not re.search(r"\blong[\s_-]?fast\b", lesson.stages["explain"], re.I), (
        "M28 explain must name Long Turbo's default channel, not LongFast's")
    assert re.search(r"\blong\s*turbo\b", lesson.stages["explain"], re.I)


def test_no_lesson_tells_a_second_node_to_use_longfast():
    # Guard every shipped pack so no try stage sends a second node to LongFast while provisioning
    # puts the kit on US / LONG_TURBO.
    pack_dir = PACK.parent
    for path in sorted(pack_dir.glob("*.yaml")):
        lesson = load_lesson_file(path)
        ask = lesson.stages.get("try", "")
        assert not re.search(r"\blong[\s_-]?fast\b", ask, re.I), (
            f"{path.name} try still points a second node to LongFast: {ask!r}"
        )


TX_ENABLE_CMD = "~/sigint-101/.venv/bin/meshtastic --host 127.0.0.1 --set lora.tx_enabled true"
_TX_ENABLE_CMD_RE = re.compile(
    r"(?:^|\s)" + re.escape(TX_ENABLE_CMD) + r"(?:\s|$)"
)
_SHIPS_TX_OFF_RE = re.compile(
    r"\b(?:ships?|starts?|arrives?|comes?)\b[^.?!]*\b(?:transmit|tx)\b[^.?!]*\b(?:off|disabled)\b"
    r"|\b(?:transmit|tx)\b[^.?!]*\b(?:off|disabled)\b[^.?!]*"
    r"\b(?:ships?|out of the box|by default)\b",
    re.I,
)
_COURSE_NEVER_ENABLES_RE = re.compile(
    r"\bcourse\b[^.?!]*\b(?:never|does\s+not|doesn't|won't|will\s+not)\b[^.?!]*"
    r"\b(?:turns?|switch(?:es)?|enables?)\b[^.?!]*\b(?:on|transmit|tx|it)\b",
    re.I,
)
_ANTENNA_FIRST_RE = re.compile(
    r"\bantenna\b[^.?!]*\b(?:first|before|always\s+on)\b"
    r"|\b(?:fit|attach|connect)\b[^.?!]*\bantenna\b[^.?!]*\b(?:first|before)\b",
    re.I,
)
_EIGHT_DBM_CEILING_RE = re.compile(
    r"\b(?:at\s+or\s+below|caps?[^.?!]*\bat|ceiling\s+of|up\s+to|no\s+more\s+than)\s+8\s*dBm\b"
    r"|\b8\s*dBm\b[^.?!]*\b(?:ceiling|cap|limit|max(?:imum)?)\b",
    re.I,
)
_LICENCE_FREE_RE = re.compile(
    r"\blicen[cs]e[- ]free\b|\bwithout\s+(?:a|an\s+individual)\s+licen[cs]e\b",
    re.I,
)
_PART15_RE = re.compile(r"\bpart\s+15\b", re.I)
_CFR_15_247_RE = re.compile(r"(?:§\s*)?\b15\.247\b")
_BAND_915_RE = re.compile(r"\b(?:915\s*MHz|902\s*[-–—]\s*928\s*MHz)\b", re.I)
_AMATEUR_BEYOND_RE = re.compile(
    r"\bbeyond\b.*\b(?:amateur|ham)\s+licen[cs]e\b"
    r"|\b(?:amateur|ham)\s+licen[cs]e\b.*\bbeyond\b",
    re.I,
)
_PART97_RE = re.compile(r"\bpart\s+97\b", re.I)
_CALL_SIGN_ID_RE = re.compile(
    r"\bcall[- ]?sign\s+(?:id|identif\w+)\b"
    r"|\bidentif\w+.*\bcall[- ]?sign\b",
    re.I,
)
_MESSAGES_IN_CLEAR_RE = re.compile(
    r"\b(?:messages?|traffic|transmissions?)\b.*\bin\s+the\s+clear\b"
    r"|\bin\s+the\s+clear\b.*\b(?:messages?|traffic|transmissions?)\b"
    r"|\bunencrypted\s+(?:messages?|traffic|transmissions?)\b",
    re.I,
)
_RESPONSIBLE_TX_RE = re.compile(r"\byou\s+are\s+responsible\b[^.?!]*\btransmit", re.I)
_NO_LIABILITY_RE = re.compile(
    r"\bauthors?\b[^.?!]*\b(?:accept|assume|take)\s+no\s+liability\b"
    r"|\bno\s+liability\b[^.?!]*\bauthors?\b",
    re.I,
)
_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!])\s+|\n+", text) if s.strip()]


def _check_m28_tx_enable_guidance(text: str) -> list[str]:
    issues: list[str] = []
    sentences = _sentences(text)
    if not _SHIPS_TX_OFF_RE.search(text):
        issues.append("missing statement that the box ships with transmit off")
    if not _COURSE_NEVER_ENABLES_RE.search(text):
        issues.append("missing statement that the course never turns transmit on for you")
    if not _ANTENNA_FIRST_RE.search(text):
        issues.append("missing antenna-first warning before enabling transmit")
    if not _TX_ENABLE_CMD_RE.search(text):
        issues.append(
            f"missing exact transmit-enable command without attached punctuation: {TX_ENABLE_CMD}"
        )
    if not _EIGHT_DBM_CEILING_RE.search(text):
        issues.append("missing 8 dBm transmit power ceiling")
    part15_sentences = [
        s for s in sentences if _LICENCE_FREE_RE.search(s) and _PART15_RE.search(s)
    ]
    if not part15_sentences:
        issues.append("missing licence-free under FCC Part 15 statement")
    elif not any(_CFR_15_247_RE.search(s) for s in part15_sentences):
        issues.append("Part 15 statement must name § 15.247 (or 15.247)")
    if not _BAND_915_RE.search(text):
        issues.append("missing 915 MHz (902-928 MHz) band in stock setup")
    amateur_sentences = [s for s in sentences if _AMATEUR_BEYOND_RE.search(s)]
    if not amateur_sentences:
        issues.append("missing amateur licence requirement beyond stock setup")
    else:
        qualifying = [
            s for s in amateur_sentences
            if (_PART97_RE.search(s)
                and _CALL_SIGN_ID_RE.search(s)
                and _MESSAGES_IN_CLEAR_RE.search(s))
        ]
        if not qualifying:
            has_part97 = any(_PART97_RE.search(s) for s in amateur_sentences)
            has_call_sign = any(_CALL_SIGN_ID_RE.search(s) for s in amateur_sentences)
            has_in_clear = any(_MESSAGES_IN_CLEAR_RE.search(s) for s in amateur_sentences)
            if not has_part97:
                issues.append("amateur statement must name Part 97")
            if not has_call_sign:
                issues.append("amateur statement must require call-sign identification")
            if not has_in_clear:
                issues.append("amateur statement must require messages in the clear")
            if has_part97 and has_call_sign and has_in_clear:
                issues.append(
                    "amateur statement must name Part 97, call-sign identification, "
                    "and messages in the clear together"
                )
    if not _RESPONSIBLE_TX_RE.search(text):
        issues.append("missing learner responsibility line for transmissions")
    if not _NO_LIABILITY_RE.search(text):
        issues.append("missing authors accept no liability line")
    if _LOCKOUT_RE.search(text):
        issues.append("uses refusal/lockout phrasing instead of warning and disclaiming")
    return issues


def test_m28_tx_enable_guidance_probe_rejects_defects_and_accepts_rewordings():
    good_a = (
        "The box ships with transmit off, and the course never turns it on for you. "
        "At the bench, provisioning keeps power at or below 8 dBm under the module's FCC grant. "
        "At the stock bench setup on the 915 MHz band, Meshtastic is licence-free under FCC "
        "Part 15 when the installation meets § 15.247 and the grant. "
        "For amateur operation beyond Part 15, Part 97 requires an amateur licence, call-sign "
        "identification and messages sent in the clear. "
        "You are responsible for what you transmit, and the course's authors accept no liability. "
        f"Fit the antenna first and run {TX_ENABLE_CMD}"
    )
    good_b = (
        "Transmit starts disabled out of the box, and this course does not enable transmit for "
        f"you. Attach the antenna before running {TX_ENABLE_CMD} in Terminal. "
        "Bench setup holds an 8 dBm ceiling on 902-928 MHz, which is license-free under Part 15 "
        "when meeting 47 CFR 15.247; going beyond Part 15 under Part 97 takes a ham license, "
        "identifying with your call sign, and unencrypted messages. "
        "You are responsible for everything you transmit; the authors assume no liability."
    )
    assert _check_m28_tx_enable_guidance(good_a) == []
    assert _check_m28_tx_enable_guidance(good_b) == []

    trailing_period = good_a + "."
    assert any("exact transmit-enable command" in i
               for i in _check_m28_tx_enable_guidance(trailing_period))

    trailing_comma = good_a + ","
    assert any("exact transmit-enable command" in i
               for i in _check_m28_tx_enable_guidance(trailing_comma))

    wrong_cmd = good_a.replace("--host 127.0.0.1 ", "")
    assert any("exact transmit-enable command" in i
               for i in _check_m28_tx_enable_guidance(wrong_cmd))

    missing_15_247 = good_a.replace(" when the installation meets § 15.247 and the grant", "")
    assert any("15.247" in i for i in _check_m28_tx_enable_guidance(missing_15_247))

    missing_part97 = good_a.replace("Part 97 requires", "the rules require")
    assert any("Part 97" in i for i in _check_m28_tx_enable_guidance(missing_part97))

    missing_call_sign = good_a.replace(", call-sign identification", "")
    assert any("call-sign" in i for i in _check_m28_tx_enable_guidance(missing_call_sign))

    missing_in_clear = good_a.replace(" and messages sent in the clear", "")
    assert any("in the clear" in i for i in _check_m28_tx_enable_guidance(missing_in_clear))

    missing_off = good_a.replace("The box ships with transmit off", "The radio is ready")
    assert any("ships with transmit off" in i for i in _check_m28_tx_enable_guidance(missing_off))

    missing_liability = good_a.replace("accept no liability", "wish you well")
    assert any("no liability" in i for i in _check_m28_tx_enable_guidance(missing_liability))

    lockout = good_a + "\nYou cannot transmit beyond Part 15."
    assert any("lockout" in i for i in _check_m28_tx_enable_guidance(lockout))


def test_m28_frame_or_try_explains_how_to_enable_transmit_and_states_rules():
    lesson = load_lesson_file(PACK)
    text = "\n".join((lesson.stages["frame"], lesson.stages["try"]))
    issues = _check_m28_tx_enable_guidance(text)
    assert issues == [], f"28-meshtastic.yaml frame/try guidance issues: {issues}"
