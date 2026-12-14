# ABOUTME: Pins the eighteen verified 800x480 gallery QA copy fixes and Q34 across lesson packs.
# ABOUTME: Checks the Weather radio band-map allocation, /bands heading, and term registry anchors.

import json
import re
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101.bandmap import ALLOCATIONS
from sigint101.lessons import load_lessons
from tests.test_bandmap import ECFR_CITE_RE, NTIA_ROW_CITE_RE
from tests.test_bandmap_routes import _make_app
from tests.test_instrument_fit import BAND_MAX_LINES, BAND_WIDTH, wrapped_lines
from tests.test_lesson_m12 import HELD_STEADY, ONE_FLIP_PER_BIT, PHASE, _sentences

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = REPO_ROOT / "lesson_packs"
REGISTRY_PATH = REPO_ROOT / "docs" / "curriculum" / "term_registry.json"

_STARTER_LIST_RE = re.compile(
    r"slot,\s*name,\s*(?:frequency\s+in\s+)?MHz\)?:\s*(.+?)\.(?:\s|$)",
    re.I,
)
_STARTER_ROW_RE = re.compile(r"^(\d+)\s+([A-Z0-9]+)\s+(\d+\.\d{3})$")


def _plain(text: str) -> str:
    return " ".join(text.replace("\u00a0", " ").replace("\u2060", "").split())


def _starter_rows(text: str) -> list[tuple[int, str, str]]:
    match = _STARTER_LIST_RE.search(_plain(text))
    if not match:
        return []
    rows = []
    for item in match.group(1).split(";"):
        piece = item.strip()
        if not piece:
            continue
        parsed = _STARTER_ROW_RE.match(piece)
        if not parsed:
            return []
        rows.append((int(parsed.group(1)), parsed.group(2), parsed.group(3)))
    return rows


def _choice_pairs(lesson) -> list[tuple[str, str]]:
    return [(choice["key"], choice["label"]) for choice in lesson.choices]


@pytest.fixture(scope="module")
def lessons():
    return load_lessons(PACK_DIR)


def test_missing_recordings_have_a_words_fallback_new02(lessons):
    failures = []
    substring_checks = (
        (
            18,
            "try",
            "check that both clues belong to the same device. "
            "No recording? Prefix-only sits beside a full match.",
            None,
        ),
        (
            18,
            "observe",
            "Look back at the recorded strong hit. "
            "No recording? Its two clues agree on one probe.",
            "Both clues agree there.",
        ),
        (
            19,
            "observe",
            "Look at the recorded tags again (no recording? they read low, medium or high).",
            "Look at the recorded tags again.",
        ),
        (
            29,
            "observe",
            "They show different jobs. No recording? One reads a contact; one lists probes.",
            None,
        ),
    )
    for pack_id, stage, expected, forbidden in substring_checks:
        raw = lessons[pack_id].stages[stage]
        plain = _plain(raw)
        if expected not in plain:
            failures.append(f"pack {pack_id} {stage}: missing {expected!r} in {plain!r}")
        if forbidden and forbidden in plain:
            failures.append(f"pack {pack_id} {stage}: old phrase {forbidden!r} still present")

    pack29_try_raw = lessons[29].stages["try"]
    pack29_try_expected = (
        "Find the two tools in the recording. Which shows signals at arm's length, and which the "
        "board listening for probes? No recording? The demo names both."
    )
    if _plain(pack29_try_raw) != pack29_try_expected:
        failures.append(
            f"pack 29 try: got {_plain(pack29_try_raw)!r}, expected {pack29_try_expected!r}"
        )

    for pack_id, stage in ((18, "try"), (18, "observe"), (19, "observe"), (29, "try"),
                           (29, "observe")):
        lines = wrapped_lines(lessons[pack_id].stages[stage], BAND_WIDTH)
        if len(lines) > BAND_MAX_LINES:
            failures.append(
                f"pack {pack_id} {stage}: wraps to {len(lines)}/{BAND_MAX_LINES} lines: {lines!r}"
            )
    assert failures == [], "\n".join(failures)


def test_band_map_names_the_weather_radio_group_new13():
    matches = [alloc for alloc in ALLOCATIONS if alloc.heading == "162.400-162.550 MHz"]
    assert len(matches) == 1, f"expected one 162.400-162.550 MHz allocation, got {matches!r}"
    alloc = matches[0]
    assert alloc.plain_name == "Weather radio"
    assert (alloc.low_hz, alloc.high_hz) == (162_400_000, 162_550_000)
    assert alloc.contains_hz(162_475_000)
    assert alloc.service.strip(), "Weather radio allocation needs a non-empty service"
    parts = [part.strip() for part in alloc.cite.split(";") if part.strip()]
    assert parts, "Weather radio allocation needs primary-source citations"
    bad = [part for part in parts
           if not (NTIA_ROW_CITE_RE.match(part) or ECFR_CITE_RE.match(part))]
    assert bad == [], f"non-conforming Weather radio citation parts: {bad!r}"


def test_bands_page_shows_weather_radio_for_lesson_58_new13(tmp_path):
    with TestClient(_make_app(tmp_path, [])) as client:
        response = client.get("/bands")
    assert response.status_code == 200
    groups = re.findall(
        r'<section class="bandmap__group">\s*<h2 class="bandmap__heading">([^<]+)</h2>'
        r"(.*?)</section>",
        response.text,
        re.S,
    )
    headings = [unescape(heading) for heading, body in groups if 'href="/lesson/58"' in body]
    assert len(headings) == 1, f"expected one group for /lesson/58, got {headings!r}"
    assert _plain(headings[0]).startswith("162.400-162.550 MHz · Weather radio"), headings[0]


def test_copy_points_at_what_the_screen_shows_new17(lessons):
    checks = (
        (
            7,
            "try",
            "No antenna, stripe or change? Use the Demo's match rule.",
            "No antenna, stripe or change? Use the Demo picture.",
            True,
        ),
        (
            8,
            "observe",
            "No live line? Compare the key-held rows and the release row in Frame.",
            "Compare the two rows in Frame.",
            True,
        ),
        (
            67,
            "demo",
            "a request followed by a disconnect without authentication; "
            "ordinary requests are diagnostic),",
            "a request followed by disconnect without authentication. "
            "Ordinary requests are diagnostic),",
            False,
        ),
    )
    failures = []
    for pack_id, stage, expected, forbidden, check_wrap in checks:
        raw = lessons[pack_id].stages[stage]
        plain = _plain(raw)
        if expected not in plain:
            failures.append(f"pack {pack_id} {stage}: missing {expected!r} in {plain!r}")
        if forbidden in plain:
            failures.append(f"pack {pack_id} {stage}: old phrase {forbidden!r} still present")
        if check_wrap:
            lines = wrapped_lines(raw, BAND_WIDTH)
            if len(lines) > BAND_MAX_LINES:
                failures.append(
                    f"pack {pack_id} {stage}: wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}"
                )
    assert failures == [], "\n".join(failures)


def test_l8_width_rule_names_airband_am_and_broadcast_fm_new22(lessons):
    lesson = lessons[8]
    concept = _plain(lesson.concept)
    trial_raw = lesson.stages["try"]
    trial = _plain(trial_raw)
    failures = []
    if "and airband AM and broadcast FM draw different shapes on the waterfall" not in concept:
        failures.append(f"pack 8 concept missing scoped shapes wording: {concept!r}")
    if "the two draw different shapes on the waterfall" in concept:
        failures.append(f"pack 8 concept keeps old wording: {concept!r}")
    worked_anchor = (
        "Compare a keyed AM line with the worked picture, rows 1-3 lit, row 4 dark at release;"
    )
    if worked_anchor not in trial:
        failures.append(f"pack 8 try lost worked-picture anchor: {trial!r}")
    if "then hold it against FM: here thin is airband AM, wide is broadcast FM." not in trial:
        failures.append(f"pack 8 try missing scoped width rule: {trial!r}")
    for old in ("thin is AM, wide is FM", "No live line? Use the picture."):
        if old in trial:
            failures.append(f"pack 8 try keeps old phrase {old!r}: {trial!r}")
    lines = wrapped_lines(trial_raw, BAND_WIDTH)
    if len(lines) > BAND_MAX_LINES:
        failures.append(f"pack 8 try wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}")
    assert failures == [], "\n".join(failures)


def test_l10_fsk_carrier_is_lit_during_a_burst_new23(lessons):
    lesson = lessons[10]
    concept = _plain(lesson.concept)
    frame = _plain(lesson.stages["frame"])
    observe_raw = lesson.stages["observe"]
    observe = _plain(observe_raw)
    explain = _plain(lesson.stages["explain"])
    failures = []
    if "keeps the carrier lit through each burst" not in concept:
        failures.append(f"pack 10 concept missing burst qualifier: {concept!r}")
    if "keeps the carrier lit the whole time" in concept:
        failures.append(f"pack 10 concept keeps old wording: {concept!r}")
    if "this one never switches off during a burst." not in frame:
        failures.append(f"pack 10 frame missing burst qualifier: {frame!r}")
    if "this one never switches off." in frame:
        failures.append(f"pack 10 frame keeps old wording: {frame!r}")
    if "Nothing switches off during a burst, so FSK beats OOK in noise" not in explain:
        failures.append(f"pack 10 explain missing burst qualifier: {explain!r}")
    if "Nothing switches off, so FSK beats OOK in noise" in explain:
        failures.append(f"pack 10 explain keeps old wording: {explain!r}")
    expected_tail = (
        "If the bins were 125 kHz wide, could the two tones show as two columns? "
        "No FSK row? See Frame."
    )
    if expected_tail not in observe:
        failures.append(f"pack 10 observe missing fallback after question: {observe!r}")
    lines = wrapped_lines(observe_raw, BAND_WIDTH)
    if len(lines) > BAND_MAX_LINES:
        failures.append(f"pack 10 observe wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}")
    assert failures == [], "\n".join(failures)


def test_l12_rds_bit_is_a_phase_change_new25(lessons):
    explain_raw = lessons[12].stages["explain"]
    explain = _plain(explain_raw)
    failures = []
    expected = (
        "Two clock hands half a turn apart hold equal energy. "
        "Each RDS bit is whether the phase flipped from the last symbol."
    )
    if expected not in explain:
        failures.append(f"pack 12 explain missing differential phase sentence: {explain!r}")
    if "carry opposite bits" in explain:
        failures.append(f"pack 12 explain still says 'carry opposite bits': {explain!r}")
    words = len(explain_raw.split())
    if words > 120:
        failures.append(f"pack 12 explain exceeds 120 words: {words}")
    if ONE_FLIP_PER_BIT.search(explain.lower()):
        failures.append(f"pack 12 explain tripped ONE_FLIP_PER_BIT: {explain!r}")
    steady_hits = [
        sentence for sentence in _sentences(explain)
        if PHASE.search(sentence) and HELD_STEADY.search(sentence)
    ]
    if steady_hits:
        failures.append(f"pack 12 explain tripped PHASE/HELD_STEADY: {steady_hits!r}")
    assert failures == [], "\n".join(failures)


def test_burst_lengths_hedged_and_tone_only_pages_named_new27(lessons):
    checks = (
        (
            14,
            "concept",
            "a 2m APRS burst is often about a half-second blip",
            "a 2m APRS burst is a half-second blip",
        ),
        (
            14,
            "predict",
            "A 2m APRS burst is often about a half-second blip on the waterfall.",
            "A 2m APRS burst is a half-second blip on the waterfall.",
        ),
        (
            14,
            "explain",
            "so a burst that fails its checksum is dropped rather than shown garbled.",
            "so a corrupted burst is dropped, never shown wrong.",
        ),
        (
            15,
            "concept",
            "a cap code, then text or digits, or nothing (a tone-only page).",
            "a cap code, then text or digits.",
        ),
        (
            15,
            "frame",
            "then a short line of text or digits, or nothing (a tone-only page). "
            "On the waterfall it is often about a half-second buzz.",
            "On the waterfall it is a half-second buzz.",
        ),
        (
            16,
            "frame",
            "On the waterfall it is often about a quarter-second buzz.",
            "On the waterfall it is a quarter-second buzz.",
        ),
        (
            16,
            "predict",
            "An ACARS burst is often about a quarter-second buzz on the waterfall.",
            "An ACARS burst is a quarter-second buzz on the waterfall.",
        ),
    )
    failures = []
    for pack_id, field, expected, forbidden in checks:
        lesson = lessons[pack_id]
        raw = lesson.concept if field == "concept" else lesson.stages[field]
        plain = _plain(raw)
        if expected not in plain:
            failures.append(f"pack {pack_id} {field}: missing {expected!r} in {plain!r}")
        if forbidden in plain:
            failures.append(f"pack {pack_id} {field}: old phrase {forbidden!r} still present")
    if "then a short line of text or digits" not in _plain(lessons[15].stages["frame"]):
        failures.append(
            "pack 15 frame lost pager-framing anchor 'then a short line of text or digits'"
        )
    assert failures == [], "\n".join(failures)


def test_l26_ais_rates_channels_and_aivdm_new28(lessons):
    lesson = lessons[26]
    concept = _plain(lesson.concept)
    frame = _plain(lesson.stages["frame"])
    explain_raw = lesson.stages["explain"]
    explain = _plain(explain_raw)
    failures = []
    new_concept = (
        "AIS alternates its 9600-bps GMSK bursts between two channels, 161.975 and 162.025 MHz, "
        "and the receiver watches both."
    )
    if new_concept not in concept:
        failures.append(f"pack 26 concept missing channel-alternation wording: {concept!r}")
    if "rides two channels at once" in concept:
        failures.append(f"pack 26 concept keeps old wording: {concept!r}")

    new_frame = (
        "a vessel announces where it sits and which way it is steaming every few seconds "
        "under way, and who it is about every six minutes, in the clear,"
    )
    if new_frame not in frame:
        failures.append(f"pack 26 frame missing position/static rate split: {frame!r}")
    if "several times a minute" in frame:
        failures.append(f"pack 26 frame keeps 'several times a minute': {frame!r}")

    new_explain = "written by the decoder as two AIVDM sentences the console rejoins."
    if new_explain not in explain:
        failures.append(f"pack 26 explain missing decoder sentence wording: {explain!r}")
    if "long enough to arrive as two AIVDM sentences" in explain:
        failures.append(f"pack 26 explain keeps old AIVDM wording: {explain!r}")
    if len(explain_raw.split()) > 120:
        failures.append(f"pack 26 explain exceeds 120 words: {len(explain_raw.split())}")
    assert failures == [], "\n".join(failures)


def test_l27_observe_cites_the_predict_case_new29(lessons):
    lesson = lessons[27]
    frame = _plain(lesson.stages["frame"])
    observe_raw = lesson.stages["observe"]
    observe = _plain(observe_raw)
    failures = []
    expected_observe = (
        "In the predict's case, one group, two radios: both IDs stayed readable while the voice "
        "did not. What does a readable header leave unsaid?"
    )
    if observe != expected_observe:
        failures.append(f"pack 27 observe: got {observe!r}, expected {expected_observe!r}")
    if "A talkgroup ID names the set of radios a call goes to." not in frame:
        failures.append(f"pack 27 frame missing updated talkgroup definition: {frame!r}")
    if "names a conversation" in frame:
        failures.append(f"pack 27 frame keeps old talkgroup wording: {frame!r}")
    lines = wrapped_lines(observe_raw, BAND_WIDTH)
    if len(lines) > BAND_MAX_LINES:
        failures.append(f"pack 27 observe wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}")
    assert failures == [], "\n".join(failures)


def test_l39_counts_access_points_new30(lessons):
    lesson = lessons[39]
    checks = (
        (
            "concept",
            "A Wi-Fi survey counts access points from",
            "A Wi-Fi survey counts networks from",
        ),
        (
            "frame",
            "An access point counts as open when it announces no security at all.",
            "A network is open when it needs no password to join.",
        ),
        (
            "observe",
            "Count the access points by band and channel:",
            "Count the networks by band and channel:",
        ),
        (
            "explain",
            "Running open means an access point announces no security, not that",
            "Running open means a network has no password",
        ),
    )
    failures = []
    for field, expected, forbidden in checks:
        raw = lesson.concept if field == "concept" else lesson.stages[field]
        plain = _plain(raw)
        if expected not in plain:
            failures.append(f"pack 39 {field}: missing {expected!r} in {plain!r}")
        if forbidden in plain:
            failures.append(f"pack 39 {field}: old phrase {forbidden!r} still present")
    lines = wrapped_lines(lesson.stages["observe"], BAND_WIDTH)
    if len(lines) > BAND_MAX_LINES:
        failures.append(f"pack 39 observe wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}")
    assert failures == [], "\n".join(failures)


def test_front_end_and_mixer_wording_new31(lessons):
    p20_explain = _plain(lessons[20].stages["explain"])
    p21_frame = _plain(lessons[21].stages["frame"])
    p21_demo = _plain(lessons[21].stages["demo"])
    failures = []

    expected_p20 = (
        "a noisy amp there poisons the well. "
        "Its gain lifts whisper and hiss together, so the next stage's hiss is small beside them."
    )
    if expected_p20 not in p20_explain:
        failures.append(f"pack 20 explain missing first-stage gain explanation: {p20_explain!r}")

    expected_p21_frame = (
        "Last lesson the front end lifted the faint RF above the hiss of the later stages; "
        "the noise that came in with it came along too."
    )
    if expected_p21_frame not in p21_frame:
        failures.append(f"pack 21 frame missing updated front-end sentence: {p21_frame!r}")
    if "clear of the noise" in p21_frame:
        failures.append(f"pack 21 frame keeps 'clear of the noise': {p21_frame!r}")

    expected_p21_demo = (
        "the sampler can read; it makes a sum too, which a filter drops "
        "(see the worked diagram above)."
    )
    if expected_p21_demo not in p21_demo:
        failures.append(f"pack 21 demo missing sum-and-filter wording: {p21_demo!r}")
    for anchor in (
        "to produce the lower difference frequency",
        "see the worked diagram above",
        "a tone from the radio's own local oscillator (LO)",
        "multiplies the signal by a tone",
    ):
        if anchor not in p21_demo:
            failures.append(f"pack 21 demo lost registry anchor {anchor!r}: {p21_demo!r}")
    assert failures == [], "\n".join(failures)


def test_l17_cell_site_simulator_disclosure_is_hedged_new33(lessons):
    lesson = lessons[17]
    frame = _plain(lesson.stages["frame"])
    demo = _plain(lesson.stages["demo"])
    failures = []
    expected_frame = (
        "The other pretends to be a phone tower and can make your phone say its name, "
        "especially on older networks."
    )
    if expected_frame not in frame:
        failures.append(f"pack 17 frame missing hedged wording: {frame!r}")
    if "so your phone will step up and say its name." in frame:
        failures.append(f"pack 17 frame keeps old wording: {frame!r}")

    expected_demo = (
        "it can make many phones hand over their permanent ID, especially on older networks, "
        "and can push a phone down to flimsy old 2G where it is easy to track. "
        "You never agreed to any of it."
    )
    if expected_demo not in demo:
        failures.append(f"pack 17 demo missing hedged disclosure wording: {demo!r}")
    for old in (
        "your phone trusts it, hands over its permanent ID",
        "You never agreed; it just happened.",
    ):
        if old in demo:
            failures.append(f"pack 17 demo keeps old phrase {old!r}: {demo!r}")
    assert failures == [], "\n".join(failures)


def test_l25_sstv_duration_depends_on_mode_new34(lessons):
    lesson = lessons[25]
    concept = _plain(lesson.concept)
    frame = _plain(lesson.stages["frame"])
    trial = _plain(lesson.stages["try"])
    failures = []
    new_concept = (
        "as warbling audio, from about half a minute (Robot36) to two minutes or more, by mode:"
    )
    if new_concept not in concept:
        failures.append(f"pack 25 concept missing mode-dependent duration: {concept!r}")
    if "as a minute or two of warbling audio:" in concept:
        failures.append(f"pack 25 concept keeps old duration wording: {concept!r}")

    new_frame = (
        "For about half a minute (Robot36) to two minutes or more, by mode, the radio warbles,"
    )
    if new_frame not in frame:
        failures.append(f"pack 25 frame missing mode-dependent duration: {frame!r}")
    if "For a minute or two the radio warbles," in frame:
        failures.append(f"pack 25 frame keeps old duration wording: {frame!r}")
    if "Give it a minute or two" not in trial:
        failures.append(f"pack 25 try lost 'Give it a minute or two': {trial!r}")
    assert failures == [], "\n".join(failures)


def test_steps_point_only_at_examples_that_exist_new35(lessons):
    p40_explain = _plain(lessons[40].stages["explain"])
    p44 = lessons[44]
    p44_demo_raw = p44.stages["demo"]
    p44_try_raw = p44.stages["try"]
    p44_obs_raw = p44.stages["observe"]
    p44_explain = _plain(p44.stages["explain"])
    p52_operate = _plain(lessons[52].stages["operate"])
    failures = []

    if not p40_explain.endswith("Tap Complete lesson whether or not you ran the command."):
        failures.append(f"pack 40 explain ending mismatch: {p40_explain!r}")
    if "worked through the example" in p40_explain:
        failures.append(f"pack 40 explain still points to nonexistent example: {p40_explain!r}")

    expected_p44_demo = (
        "A frequency slot is a place in the band. Read region, preset and slot below the LoRa "
        "list. Worked: the Recon's Slot N and LoRa Info (N) mean one slot."
    )
    if _plain(p44_demo_raw) != expected_p44_demo:
        failures.append(
            f"pack 44 demo: got {_plain(p44_demo_raw)!r}, expected {expected_p44_demo!r}"
        )
    if "Predict example" in _plain(p44_demo_raw):
        failures.append("pack 44 demo still points to Predict example")

    p44_try = _plain(p44_try_raw)
    if not p44_try.endswith("Auto shows no number; note it and go on."):
        failures.append(f"pack 44 try ending mismatch: {p44_try!r}")
    if "Auto? See Explain for the chosen slot." in p44_try:
        failures.append("pack 44 try still points to Explain for the chosen slot")

    p44_obs = _plain(p44_obs_raw)
    if "If ready, send a phrase not in the list." not in p44_obs:
        failures.append(f"pack 44 observe missing fresh-phrase wording: {p44_obs!r}")
    if "If ready, send your phrase." in p44_obs:
        failures.append("pack 44 observe keeps 'If ready, send your phrase.'")

    expected_p44_explain = "Missing a normal readback or the app? Use the Demo's worked readback."
    if expected_p44_explain not in p44_explain:
        failures.append(f"pack 44 explain missing Demo worked readback pointer: {p44_explain!r}")
    if "Use the Predict example" in p44_explain:
        failures.append("pack 44 explain still points to Predict example")

    if not p52_operate.endswith("No kit or app? Watch the Recon. Its scope may stay empty."):
        failures.append(f"pack 52 operate ending mismatch: {p52_operate!r}")

    for stage, raw in (("demo", p44_demo_raw), ("try", p44_try_raw), ("observe", p44_obs_raw)):
        lines = wrapped_lines(raw, BAND_WIDTH)
        if len(lines) > BAND_MAX_LINES:
            failures.append(f"pack 44 {stage} wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}")
    assert failures == [], "\n".join(failures)


def test_l60_operate_carries_the_starter_rows_and_l62_names_the_upload_new36(lessons):
    p60 = lessons[60]
    p60_operate = _plain(p60.stages["operate"])
    concept_rows = _starter_rows(p60.concept)
    operate_rows = _starter_rows(p60_operate)
    failures = []

    if len(concept_rows) != 10:
        failures.append(f"pack 60 concept expected 10 starter rows, parsed {concept_rows!r}")
    if operate_rows != concept_rows:
        failures.append(
            f"pack 60 operate starter rows {operate_rows!r} != concept rows {concept_rows!r}"
        )
    if "use the starter list in Explain." in p60_operate:
        failures.append("pack 60 operate still points to Explain for the starter list")
    defaults = (
        "Every row is FM (Wide), Low power, blank Tone; "
        "Duplex is blank for rows 1-3 and off for rows 4-10."
    )
    if defaults not in p60_operate:
        failures.append(f"pack 60 operate missing row defaults: {p60_operate!r}")
    if "a text table of channels" not in p60_operate:
        failures.append(f"pack 60 operate lost channel-csv anchor: {p60_operate!r}")

    p62 = lessons[62]
    expected_predict = (
        "You edit one saved channel in CHIRP-next and upload it to the radio. "
        "What changes on the radio? Lock it in."
    )
    if _plain(p62.stages["predict"]) != expected_predict:
        failures.append(
            f"pack 62 predict: got {_plain(p62.stages['predict'])!r}, expected {expected_predict!r}"
        )
    expected_choices = [
        ("version-only", "Only the firmware version"),
        ("both-change", "Both version and channels"),
        ("channels-only", "Only the channel list"),
    ]
    if _choice_pairs(p62) != expected_choices:
        failures.append(f"pack 62 choices changed: {_choice_pairs(p62)!r}")
    if p62.answer != ("channels-only",):
        failures.append(f"pack 62 answer changed: {p62.answer!r}")
    assert failures == [], "\n".join(failures)


def test_l7_frame_names_polarization_new38(lessons):
    frame = _plain(lessons[7].stages["frame"])
    expected = (
        "A wave's polarization is the direction its electric field swings: "
        "upright, flat or in between. It is not the direction to the station."
    )
    assert expected in frame, frame
    assert "A wave can be upright, flat or in between." not in frame


def test_hardware_fallbacks_and_l28_concept_new39(lessons):
    p11_obs_raw = lessons[11].stages["observe"]
    p11_obs = _plain(p11_obs_raw)
    p28_concept = _plain(lessons[28].concept)
    p14_obs_raw = lessons[14].stages["observe"]
    p14_obs = _plain(p14_obs_raw)
    failures = []

    expected_p11 = (
        "Check a reception's SNR: above zero or below? Below zero, what does the chirp do a "
        "steady carrier can't? No packets or no radio? A packet at -12 dB SNR still decoded."
    )
    if p11_obs != expected_p11:
        failures.append(f"pack 11 observe: got {p11_obs!r}, expected {expected_p11!r}")

    if 'In "Below the Noise Floor" you met LoRa;' not in p28_concept:
        failures.append(f"pack 28 concept missing 'you met LoRa;': {p28_concept!r}")
    if "you read one LoRa packet off the air;" in p28_concept:
        failures.append("pack 28 concept keeps 'you read one LoRa packet off the air;'")

    if not p14_obs.endswith("Empty? No radio, a failing decoder, or no one in range?"):
        failures.append(f"pack 14 observe ending mismatch: {p14_obs!r}")
    if "Empty roster: failing decoder, or no one in range?" in p14_obs:
        failures.append("pack 14 observe keeps old empty-roster wording")

    for pack_id, raw in ((11, p11_obs_raw), (14, p14_obs_raw)):
        lines = wrapped_lines(raw, BAND_WIDTH)
        if len(lines) > BAND_MAX_LINES:
            failures.append(
                f"pack {pack_id} observe wraps to {len(lines)}/{BAND_MAX_LINES}: {lines!r}"
            )
    assert failures == [], "\n".join(failures)


def test_lora_radio_and_bench_power_new40(lessons):
    p41 = lessons[41]
    p43 = lessons[43]
    checks = (
        (p41, "concept", "The cap gives it a LoRa radio.", "The cap gives it the radio."),
        (
            p41,
            "frame",
            "It gives the Cardputer a LoRa radio for mesh text.",
            "It gives the Cardputer a radio for mesh text.",
        ),
        (
            p41,
            "explain",
            "The plug-in module supplies the LoRa radio.",
            "The plug-in module supplies the radio.",
        ),
        (
            p41,
            "verdict",
            "The add-on supplies the LoRa radio link.",
            "The add-on supplies the radio link.",
        ),
        (
            p43,
            "explain",
            "Bench power: up to 8 dBm; 0 means full default power.",
            "At the bench use positive power of 8 dBm or less.",
        ),
    )
    failures = []
    for lesson, field, expected, forbidden in checks:
        if field == "concept":
            raw = lesson.concept
        elif field == "verdict":
            raw = lesson.verdict
        else:
            raw = lesson.stages[field]
        plain = _plain(raw)
        if expected not in plain:
            failures.append(f"pack {lesson.id} {field}: missing {expected!r} in {plain!r}")
        if forbidden in plain:
            failures.append(f"pack {lesson.id} {field}: old phrase {forbidden!r} still present")
    if len(p43.stages["explain"].split()) > 120:
        failures.append(f"pack 43 explain exceeds 120 words: {len(p43.stages['explain'].split())}")
    assert failures == [], "\n".join(failures)


def test_l7_observe_tries_the_predicted_length_q34(lessons):
    observe_raw = lessons[7].stages["observe"]
    observe = _plain(observe_raw)
    expected = (
        "At 108 MHz, slide the ANT500 to 70 cm; indoors the SNR gap may not change. "
        "Hold ANT500 length and tilt fixed. Step gain: AUTO, lowest, higher. "
        "No reading or change? Move on."
    )
    assert observe == expected
    assert "Step gain with + and the minus button" not in observe
    lines = wrapped_lines(observe_raw, BAND_WIDTH)
    assert len(lines) <= BAND_MAX_LINES, lines


def test_term_registry_anchors_follow_the_new_wording():
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    checks = (
        (
            "terms.talkgroup.define.anchor",
            registry["terms"]["talkgroup"]["define"]["anchor"],
            "names the set of radios a call goes to",
        ),
        (
            "terms.wifi-open.introduce.anchor",
            registry["terms"]["wifi-open"]["introduce"]["anchor"],
            "An access point counts as open",
        ),
        (
            "terms.wifi-open.define.anchor",
            registry["terms"]["wifi-open"]["define"]["anchor"],
            "announces no security at all",
        ),
        (
            "terms.cardputer-lora-cap.define.anchor",
            registry["terms"]["cardputer-lora-cap"]["define"]["anchor"],
            "It gives the Cardputer a LoRa radio for mesh text",
        ),
        (
            "items.41.predict.same_case.try.anchor",
            registry["items"]["41.predict"]["same_case"]["try"]["anchor"],
            "It gives the Cardputer a LoRa radio for mesh text",
        ),
    )
    failures = [
        f"{path}: got {actual!r}, expected {expected!r}"
        for path, actual, expected in checks
        if actual != expected
    ]
    assert failures == [], "\n".join(failures)
