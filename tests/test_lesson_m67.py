# ABOUTME: Guards Reading the Result's text-only practice, warning scope and 4G blind spots.
# ABOUTME: Pins the documented Incomplete SIB analyzer candidate without consulting a receiver.

import re

from sigint101.lessons import load_lesson_file
from sigint101.units import teaching_position
from tests.test_lesson_m19 import _sentences
from tests.test_lesson_m65 import (
    ORBIC_PACKS,
    _assert_cues,
    _assert_key,
    _assert_pack_contract,
    _plain,
    _prose,
)

PACK = ORBIC_PACKS[67]
INCOMPLETE_SIB_ANALYZER_VERSION = 2
_CATCHER_NUMBER = re.compile(rf"\b(?:Lesson\s+|L)(?:19|{teaching_position(19)})\b", re.I)


def _findings_stay_in_scope(fields):
    for text in fields:
        for sentence in _sentences(_plain(text)):
            if _CATCHER_NUMBER.search(sentence) or re.search(
                r"\b(?:never means no|all[- ]clear|false[- ]positiv\w*)\b", sentence, re.I
            ):
                return False
            if re.search(
                r"\b(?:quiet|no (?:alerts?|warnings?)|green line)\b.{0,35}"
                r"\b(?:means?|proves?|confirms?|shows?)\b.{0,40}"
                r"\b(?:no (?:catcher|fake tower)|safe|nothing (?:nearby|there))\b"
                r"|\b(?:warning|alert)\b.{0,25}\b(?:proves?|confirms?|is proof)\b.{0,30}"
                r"\b(?:catcher|fake tower)", sentence, re.I
            ) and not re.search(r"\b(?:not|never|doesn't|isn't)\b.{0,16}"
                                r"\b(?:mean|prove|confirm|proof|show)\w*\b", sentence, re.I):
                return False
            if re.search(r"\b(?:4G|Orbic|modem|Rayhunter)\b[^.?!]{0,38}\b"
                         r"(?:reads?|hears?|detects?|covers?|reports?|observes?)\b[^.?!]{0,18}"
                         r"\b5G(?:[- ]standalone|[- ]only)\b", sentence, re.I) and not re.search(
                r"\b(?:cannot|can't|doesn't|not|never|no)\b", sentence, re.I
            ):
                return False
    return True


def test_m67_pack_is_a_valid_intro_lesson_with_no_hardware_required():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=67, slug="reading-the-result", live=False)


def test_m67_separates_alert_rules_from_v2_informational_incomplete_sib():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    teaching = f'{lesson.stages["demo"]} {lesson.stages["explain"]}'
    _assert_cues(teaching, r"IMSI Requested", r"\bsuspicious\b", r"\bordinary\b",
                 r"\b(?:request|sequence)\w*\b", r"\b2G Downgrade\b", r"\bNull Cipher\b",
                 r"\bIncomplete SIB\b", r"\bSIB1\b", r"\bschedul\w*\b")
    # The documented bench analyzer differs from v1, which classified this row as Medium.
    expected = {1: "medium", 2: "informational"}[INCOMPLETE_SIB_ANALYZER_VERSION]
    _assert_cues(teaching, rf"\bIncomplete SIB\b.{{0,105}}\b{expected}\b|"
                 rf"\b{expected}\b.{{0,35}}\bIncomplete SIB\b")
    if INCOMPLETE_SIB_ANALYZER_VERSION == 2:
        _assert_cues(teaching, r"(?:status line|line).{0,20}(?:unchanged|stays)|"
                     r"(?:no|not|doesn't).{0,18}(?:change|alter).{0,23}\bline\b")
        assert not re.search(
            r"Incomplete SIB.{0,22}(?:is|triggers?|raises?) "
            r"(?:a )?(?:medium|high|low) (?:warning|alert)", _plain(teaching), re.I)


def test_m67_provides_labelled_offline_practice_example_and_accurate_false_alarms():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    attempt = lesson.stages["try"]
    _assert_cues(attempt, r"\b(?:practice|offline|hypothetical)\s+example\b",
                 r"\b(?:without|no|otherwise|if not)\b")
    teaching = f'{attempt} {lesson.stages["explain"]}'
    _assert_cues(teaching, r"\bland\w*", r"\breconnect\w*", r"\broaming\b",
                 r"\bmisconfigur\w*", r"\b(?:benign|ordinary|normal)\b.{0,30}\bdowngrade\b|"
                 r"\bdowngrade\b.{0,30}\b(?:benign|ordinary|normal)\b",
                 r"\b(?:can|may|might|possible)\b",
                 r"\bnot a reception\b|\bno (?:reception|badge|stamp)\b")
    assert not re.search(r"\bcarrier maintenance\b|\bfalse[- ]positiv\w*\b", teaching, re.I)


def test_m67_teaches_4g_blind_spot_with_non_colour_key():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_key(lesson, "nothing-either", 0)
    assert not re.search(r"\b(?:green|blue|white|yellow|orange|red)\b", lesson.choices[0]["label"],
                         re.I)
    _assert_cues(lesson.stages["predict"], r"\b5G standalone\b")
    assert "A 5G standalone tower uses 5G with no 4G." in lesson.stages["frame"]
    _assert_cues(lesson.stages["observe"], r"\bbroadcasts?\b", r"\bbefore (?:join|attach)\w*",
                 r"\b(?:enabled|known|selected) rules\b")
    _assert_cues(lesson.stages["explain"], r"4G(?: LTE)? modem", r"\b5G(?:-only| standalone)\b",
                 r"\b(?:cannot|won't|can't|no warning|nothing reported)\b")
    assert _findings_stay_in_scope(_prose(lesson))
    assert not _findings_stay_in_scope(["The Orbic reads 5G standalone messages."])
    assert _findings_stay_in_scope(["The 4G modem cannot read 5G standalone traffic."])


def test_m67_keeps_epistemic_honesty_without_never_means_no():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_cues(" ".join(_prose(lesson)), r"\bCatch the Catcher\b")
    guidance = f'{lesson.stages["frame"]} {lesson.stages["explain"]}'
    _assert_cues(guidance, r"\blook closer\b|\b(?:warning|alert)\b.{0,25}\bclue\b")
    _assert_cues(lesson.stages["explain"], r"\b(?:quiet|no (?:warnings|alerts)|silence)\b"
                 r".{0,45}(?:doesn't|does not|never|cannot|can't).{0,27}"
                 r"\b(?:prove|confirm|show|rule out|tell)\w*\b.{0,35}"
                 r"\b(?:catcher|fake tower|simulator|one is absent)\b")
    assert _findings_stay_in_scope(_prose(lesson))
    for contrary in ("A quiet line proves there is no catcher.", "A warning confirms a fake tower.",
                     "All clear.", "It never means no.", "Back in Lesson 19."):
        assert not _findings_stay_in_scope([contrary])
    assert _findings_stay_in_scope([
        "No warnings does not prove a catcher is absent.",
        "A warning is a clue, not proof of a fake tower. Look closer.",
    ])
