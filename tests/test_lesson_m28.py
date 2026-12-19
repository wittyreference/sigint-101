# ABOUTME: Tests the M28 "A Message That Hops" pack loads as a valid six-stage intro — id 28, the
# ABOUTME: mesh layer read off the reused LoRa panel, and the relayed-onward answer at predict.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_m13 import assert_pack_remainder, assert_stage_copy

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
    # Zero hops still allows direct reception, but nothing relays the packet onward.
    assert any(c["key"] == "b-only" for c in lesson.choices)


def test_m28_explains_the_hop_limit_and_relay_in_the_reveal():
    lesson = load_lesson_file(PACK)
    assert "explain" in lesson.sealed_stages
    reveal = lesson.stages["explain"].lower()
    assert "hop limit" in reveal
    assert "relay" in reveal


def test_m28_keeps_the_honest_encrypted_note_in_the_copy():
    """The lesson teaches the encrypted-channel case the LoRa panel already shows honestly."""
    lesson = load_lesson_file(PACK)
    assert "encrypted" in lesson.stages["explain"].lower()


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
_BAND_915_RE = re.compile(r"\b(?:915\s*MHz|902\s*[-–—]\s*928\s*MHz)\b", re.I)
_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)


def _check_m28_tx_enable_guidance(text: str) -> list[str]:
    issues: list[str] = []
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
    if not _BAND_915_RE.search(text):
        issues.append("missing 915 MHz (902-928 MHz) band in stock setup")
    if _LOCKOUT_RE.search(text):
        issues.append("uses refusal/lockout phrasing instead of warning and disclaiming")
    return issues


def test_m28_tx_enable_guidance_probe_rejects_defects_and_accepts_rewordings():
    good_a = (
        "The box ships with transmit off, and the course never turns it on for you. "
        "At the bench, provisioning keeps power at or below 8 dBm on the 915 MHz band. "
        f"Fit the antenna first and run {TX_ENABLE_CMD}"
    )
    good_b = (
        "Transmit starts disabled out of the box, and this course does not enable transmit for "
        f"you. Attach the antenna before running {TX_ENABLE_CMD} in Terminal. "
        "Bench setup holds an 8 dBm ceiling on 902-928 MHz."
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

    missing_off = good_a.replace("The box ships with transmit off", "The radio is ready")
    assert any("ships with transmit off" in i for i in _check_m28_tx_enable_guidance(missing_off))

    lockout = good_a + "\nYou cannot transmit from this lesson."
    assert any("lockout" in i for i in _check_m28_tx_enable_guidance(lockout))


def test_m28_frame_or_try_explains_how_to_enable_transmit_with_bench_defaults():
    lesson = load_lesson_file(PACK)
    text = "\n".join((lesson.stages["frame"], lesson.stages["try"]))
    issues = _check_m28_tx_enable_guidance(text)
    assert issues == [], f"28-meshtastic.yaml frame/try guidance issues: {issues}"


M28_CHOICES = (
    ("b-only", "Only B receives it"),
    ("b-and-c", "B and C both receive it"),
    ("nobody", "Neither node receives it"),
)
M28_FRAME = (
    'After the APT and SSTV pictures, we return to the LoRa chirp from '
    '"Below the Noise Floor", comrade. On the Meshtastic mesh, nodes '
    "join channels and relay short encrypted messages beyond direct range. The box ships with "
    "transmit off; the course never turns it on for you; you switch it on yourself, here. Bench "
    "provisioning keeps the Recon on US Long Turbo, 500 kHz in the 902–928 MHz band, with an "
    "8 dBm ceiling. To reach Terminal, exit SIGINT 101 from Home and open Terminal from the "
    "desktop menu; reopen SIGINT 101 from the desktop when done. Fit the LoRa antenna "
    f"first, then run this in Terminal — {TX_ENABLE_CMD}"
)
M28_TRY = (
    "Tap Send. Read the report. A repeat's a bonus. On a second node match region and "
    "Long Turbo, antenna always on."
)


def test_m28_loaded_copy_teaches_zero_hops_without_changing_the_send_instructions():
    lesson = load_lesson_file(PACK)
    assert lesson.id == 28 and lesson.hardware == ["lora"]
    assert lesson.requires_tx and lesson.panels == ["lora"]
    assert "never turns it on. Bench" not in lesson.stages["frame"]
    assert_stage_copy(lesson, {
        "frame": M28_FRAME,
        "try": f"{M28_TRY} Next works without a peer.",
        "demo": (
            "Watch — hands off. A hop limit counts repeats left; each relay uses one. In the "
            "worked mesh the last hop is spent, so its receiver hears but cannot repeat."
        ),
        "predict": (
            "Three nodes share the same channel. B alone can hear you directly. C can hear B "
            "only. With a hop limit of zero and a clear signal, who hears your packet? Lock it in."
        ),
        "observe": (
            "A mesh is many nodes repeating what they hear. Why did zero repeats left stop "
            "your packet at B?"
        ),
        "explain": (
            "Only B. Direct reception needs no relay, so B hears your packet even at hop "
            "limit zero, but no repeat is left, so C hears nothing. A higher hop limit (three "
            "by default) lets each relay knock it down by one until zero bounds the flood. A "
            "modem preset such as Long Turbo sets the radio waveform; a channel key decides "
            'who can read the text. A row reading "(encrypted — not on our channel)" means a '
            'node heard a packet it cannot read; back in "Below the Noise Floor," routing '
            "needed no key. Takeaway: hearing, relaying and reading are three separate things."
        ),
    })
    concept = (
        'In "Below the Noise Floor" you met LoRa; Meshtastic is the '
        "network built on top of that radio. Nodes announce themselves, join named channels, "
        "and pass short encrypted text to each other — and a message hops node to node, each "
        "relay knocking down its hop limit, to reach a node far beyond your own range. "
        "meshtasticd already runs on the Recon's LoRa radio; the lora panel lists what it "
        "received — each node the Recon heard, the SNR it arrived at, and its text or an "
        "honest encrypted note — without ever touching the SDR."
    )
    matches_concept = lesson.concept == concept
    assert matches_concept, "pack 28 concept must name the Recon"
    comment = PACK.read_text(encoding="utf-8").splitlines()[1]
    names_recon = comment.startswith("# ABOUTME:") and "Recon's meshtasticd" in comment
    assert names_recon, "pack 28 ABOUTME must name the Recon's meshtasticd"
    assert tuple((chip["key"], chip["label"]) for chip in lesson.choices) == M28_CHOICES
    assert lesson.answer == ("b-only",)
    assert lesson.verdict == (
        "Only B: B hears the direct send, and with zero repeats left nothing carries it on to C."
    )
    assert_pack_remainder(
        PACK, "5cff21e2b250b45572f9aa779da9dd086a96ad5f7a7a8fc98141c15eee45c7a6",
        stages={"demo", "try", "predict", "observe", "explain"},
        fields={"concept", "choices", "answer", "verdict"},
    )
