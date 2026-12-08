# ABOUTME: Guards the Rayhunter web page lesson's offline path, recording controls and exports.
# ABOUTME: Exercises the shared read-only lesson panel against an in-process, unreachable Orbic.

import re

from sigint101.lessons import load_lesson_file
from tests.test_lesson_m65 import (
    ORBIC_PACKS,
    _assert_copy_boundaries,
    _assert_cues,
    _assert_key,
    _assert_live_stage,
    _assert_pack_contract,
    _lesson_client,
    _plain,
    _prose,
)
from tests.test_templates import _grid_tiles

PACK = ORBIC_PACKS[66]


def _pcap_claim_is_scoped(fields):
    claimed_user_traffic = (
        r"\b(?:nearby (?:phone )?calls?|(?:Wi-?Fi|web) (?:traffic|browsing)|"
        r"(?:call|voice) audio|user browsing)\b"
    )
    for text in fields:
        for sentence in re.split(r"(?<=[.?!])\s+", _plain(text)):
            if not re.search(r"\bPCAP(?:-NG)?\b", sentence, re.I):
                continue
            for match in re.finditer(claimed_user_traffic, sentence, re.I):
                before = sentence[max(0, match.start() - 55):match.start()]
                after = sentence[match.end():match.end() + 45]
                excluded_before = re.search(
                    r"\b(?:not|never|exclud\w*|rather than|no)\b|n't\b", before, re.I)
                excluded_after = re.match(
                    r".{0,15}\b(?:is|are)\s+(?:not|never|excluded)\b", after, re.I)
                if not (excluded_before or excluded_after):
                    return False
    return True


def test_m66_pack_is_a_valid_intro_lesson():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=66, slug="rayhunter-web-page", live=True)


def test_m66_separates_wifi_join_from_browser_and_gives_bench_handoff():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    frame = _plain(lesson.stages["frame"])
    _assert_cues(frame, r"Wi-?Fi settings.*\bbrowser\b", r"\bport\s+8080\b",
                 r"\bgateway\b", r"\bnetwork (?:details|info\w*|settings)\b",
                 r"\bHome\b.*Exit SIGINT 101.*(?:Tap again|confirm).*reopen.*(?:tile|resume)",
                 r"\boptional\b", r"\bNot Secure\b",
                 r"(?:without scrambling|not encrypt\w*|unencrypt\w*|plain HTTP|HTTP, not HTTPS)")
    _assert_cues(lesson.stages["try"], r"\banalysis log\b", r"\bQMDL\b", r"\bPCAP(?:-NG)?\b",
                 r"\bZIP\b", r"\b(?:finished|completed)\b.{0,32}\bdelete\b|"
                 r"\bdelete\b.{0,32}\b(?:finished|completed)\b",
                 r"(?:No (?:Orbic|hotspot)|without (?:an? |the )?Orbic).{0,35}Next step")
    _assert_copy_boundaries(lesson)


def test_m66_predict_and_observe_align_on_stopped_state():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_key(lesson, "paused-now", 2)
    _assert_cues(lesson.stages["predict"], r"\bstop\w*\b.{0,95}\bstart\w*\b")
    observe = _plain(lesson.stages["observe"])
    _assert_cues(observe, r"\bstop\b.{0,40}\bNot recording\b.{0,35}\bstart\b",
                 r"(?:if|already|when) stopped.{0,24}\bstart\b",
                 r"(?:may|might|can|could).{0,42}\bwaiting for analysis\b")
    assert not re.search(r"\b(?:always|must|will)\b.{0,32}\bwaiting for analysis\b|"
                         r"\b(?:within|exactly|after)\s+\d+\s*(?:s\b|seconds?)", observe, re.I)


def test_m66_explains_pcap_scope_and_data_contents():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_cues(lesson.stages["explain"], r"\bPCAP(?:-NG)?\b", r"\bselected\b", r"\bmodem\b",
                 r"\bsignall?ing\b", r"\bdiagnostic\w*\b",
                 r"\b(?:SIM|subscri\w*|tower|identify\w*|identif\w*)\b", r"\blocation\b",
                 r"\b(?:may|can|might)\b.{0,25}\b(?:contain|include|hold)\b",
                 r"\b(?:nearby (?:phone )?calls?|(?:call|voice) audio)\b",
                 r"\b(?:(?:Wi-?Fi|web) (?:traffic|browsing)|user browsing)\b",
                 r"\b(?:not|never|exclud\w*|rather than)\b.{0,55}\b(?:calls?|browsing)\b")
    assert _pcap_claim_is_scoped(_prose(lesson))
    assert not _pcap_claim_is_scoped(["Open the PCAP to read nearby phone calls."])
    assert not _pcap_claim_is_scoped(["PCAP saves your Wi-Fi browsing."])
    assert _pcap_claim_is_scoped([
        "A PCAP file exports selected modem diagnostics, not Wi-Fi traffic or nearby calls.",
        "PCAP holds some cellular signalling. Nearby calls are not in that export.",
    ])


def test_m66_uses_rayhunter_panel_read_only(tmp_path):
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=66, slug="rayhunter-web-page", live=True)
    _assert_cues(lesson.stages["demo"], r"\bpanel\b", r"\b(?:read|show|check)\w*",
                 r"\b(?:cannot|can't|doesn't|never)\b.{0,22}\bstart\b.{0,15}\bstop\b")
    with _lesson_client(tmp_path) as client:
        page = client.get("/lesson/66")
        assert page.status_code == 200
        for stage in ("demo", "try", "observe"):
            _assert_live_stage(page.text, stage)
        unit = client.get("/unit/15")
        assert unit.status_code == 200
        tile = next((inner for tag, inner in _grid_tiles(unit.text) if 'href="/lesson/66"' in tag),
                    None)
        assert tile is not None and '<span class="tile__need">Orbic</span>' in tile


def test_m66_renders_honest_503_when_orbic_unreachable(tmp_path):
    with _lesson_client(tmp_path) as client:
        page = client.get("/lesson/66")
        assert page.status_code == 200
        assert 'href="/unit/15"' in page.text
        demo = _assert_live_stage(page.text, "demo")
        assert "data-rayhunter-empty" in demo
        assert "data-rayhunter-badge" in demo
        poll = client.get("/api/rayhunter?limit=20")
        assert poll.status_code == 503
        body = poll.json()
        assert body.get("available") is False and body.get("cause") == "unavailable"
        assert body.get("reason") and body.get("warnings") == []
        assert body.get("next_step") == "Check the Orbic's power and Wi-Fi."
        assert "not recording" not in demo.lower()
        assert "no warnings in this report" not in demo.lower()
