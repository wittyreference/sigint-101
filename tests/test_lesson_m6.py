# ABOUTME: Tests M6 "Antennas Are Tuning Forks" says an antenna off its length hears worse, never
# ABOUTME: deaf, and pins the FM teaching text and shipped kit; M7 and M13 never say deaf.

import re
from pathlib import Path

import pytest

from sigint101.lessons import load_lesson_file

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "06-resonance.yaml"

# The pack called an antenna of the wrong length deaf, five times: the concept ("the wrong length
# is deaf"), the frame ("loud at one length, deaf everywhere else"), the demo (the stock whip
# "nearly deaf" at 1090 MHz), the try ("a deaf spot") and the explain ("The FM whip is deaf at
# 1090"). An antenna off its length hears worse; it is not deaf. RTL-SDR Blog, which makes a
# telescopic dipole kit, says almost any element length works for most strong signals and fine
# tuning is for weak ones: in most cases, whatever the length, the SWR should be below 5 at most
# frequencies, a loss of 2.5 dB or less (rtl-sdr.com, "Using our new dipole antenna kit",
# "Choosing the Antenna Element Length").
#
# The claim is refused in the words a rewrite reaches for: deaf or blind in any form; a dead,
# silent or mute spot or zone; hearing, catching, picking up or receiving nothing (or almost,
# nearly or next to nothing), none or no signal, while "no better" and the other comparatives
# pass; any of those verbs negated with no degree or comparative after it ("can't hear 1090"
# fails; "can't hear it as well" and "doesn't hear any better" pass); and dead, silent, mute or
# useless in one clause with the antenna, the whip, the dipole, a leg, an element, the length or
# "it". "When a band sounds dead" passes: it names the band, not the antenna. The dipole's legs are
# now called rods, so a rod counts as the antenna too.
HEAR = r"(?:hear\w*|catch\w*|caught|pick\w*\s+up|receiv\w*)"
NONE_HEARD = (r"(?:(?:almost|next\s+to|nearly)\s+)?"
              r"(?:nothing|none|no(?!\s+(?:better|more|worse|less|louder|clearer)\b))")
DEAF = re.compile(r"\bdeaf\w*|\bblind\w*|\b(?:dead|silent|mute)\s+(?:spot|zone)s?\b"
                  rf"|\b{HEAR}\s+{NONE_HEARD}\b", re.I)
NEGATED_HEAR = re.compile(r"(?:\b(?:cannot|never|not|no\s+longer|unable\s+to)|n['’]t)"
                          rf"\s+(?:\w+\s+)?{HEAR}(?P<rest>.*)", re.I)
DEGREE = re.compile(r"\b(?:as|so|well|much|clearly|nearly|quite|very|weak\w*|faint\w*"
                    r"|better|more|worse|less|louder|clearer)\b", re.I)
ANTENNA = re.compile(r"\b(?:antennas?|whips?|dipoles?|legs?|rods?|elements?|lengths?|it)\b", re.I)
NOTHING = re.compile(r"\b(?:dead|silent|mute|useless)\b|\bnothing\s+at\s+all\b", re.I)

# The pack once said "too long is every bit as deaf as too short". That is false both ways: a
# short antenna matches poorly, while a long one still receives, with a changed pattern. A
# sentence that sets too long beside too short must not call them equal: every bit as, just as,
# equally, as bad (or any one word) as, no better or no worse than, the same as.
LONG = re.compile(r"\b(?:too\s+long|longer|long)\b", re.I)
SHORT = re.compile(r"\b(?:too\s+short|shorter|short)\b", re.I)
EQUAL = re.compile(r"\bevery\s+bit\s+as\b|\bjust\s+as\b|\bequally\b|\bas\s+\w+\s+as\b"
                   r"|\bno\s+(?:better|worse)\s+than\b|\bthe\s+same\s+as\b", re.I)

# What the pack says instead: an antenna off its length hears worse. At least one line the
# learner reads must say so: a hearing word (hears, catches, picks up, receives, rings) with a
# lesser one after it, before the next full stop or semicolon (worse, poorly, poor, less, weaker,
# fainter, quieter, badly); poor or weaker hearing or reception; or the length costing or losing
# signal.
HEARS_WORSE = re.compile(
    r"\b(?:hear\w*|catch\w*|picks?\s+up|receiv\w*|rings?|ringing)\b[^.;?!]*?"
    r"\b(?:worse|poor\w*|less|weaker|fainter|quieter|badly)\b"
    r"|\b(?:poor\w*|worse|weaker|fainter)\s+(?:hearing|reception)\b"
    r"|\b(?:costs?|los(?:e|es|ing))\s+(?:you\s+)?(?:some\s+)?signal\b", re.I)


def _sentences(text):
    """A text's sentences: split after a full stop, question mark or bang and a space."""
    return [s for s in re.split(r"(?<=[.?!])\s+", text) if s]


def _learner_text(lesson):
    """Every sentence a lesson shows: title, concept, stages, verdict, chips and any check."""
    texts = [lesson.title, lesson.concept, *lesson.stages.values(), lesson.verdict,
             *(choice["label"] for choice in lesson.choices)]
    if lesson.check:
        texts.append(lesson.check["prompt"])
        texts.extend(choice["why"] for choice in lesson.check["choices"])
    return [s for text in texts for s in _sentences(text)]


def _clauses(sentence):
    """A sentence's clauses: split at a comma, semicolon, colon, dash, bracket, "but", "though"."""
    return [c.strip() for c in re.split(r"[,;:—–()]|\s(?:but|though)\s", sentence) if c.strip()]


def _deaf_claims(lesson):
    """Each sentence, or clause, of M6 that calls an antenna deaf in one of the wordings above."""
    claims = []
    for sentence in _learner_text(lesson):
        if DEAF.search(sentence):
            claims.append(sentence)
            continue
        for clause in _clauses(sentence):
            negated = NEGATED_HEAR.search(clause)
            if negated and not DEGREE.search(negated.group("rest")):
                claims.append(clause)
            elif ANTENNA.search(clause) and NOTHING.search(clause):
                claims.append(clause)
    return claims


def test_m6_never_calls_an_antenna_off_its_length_deaf():
    claims = _deaf_claims(load_lesson_file(PACK))
    assert not claims, f"M6 still calls an antenna off its length deaf: {claims}"


def test_m6_never_calls_too_long_as_bad_as_too_short():
    claims = [s for s in _learner_text(load_lesson_file(PACK))
              if LONG.search(s) and SHORT.search(s) and EQUAL.search(s)]
    assert not claims, f"M6 calls too long as bad as too short: {claims}"


def test_m6_says_an_antenna_off_its_length_hears_worse():
    lines = [s for s in _learner_text(load_lesson_file(PACK)) if HEARS_WORSE.search(s)]
    assert lines, "M6 must say an antenna off its length hears worse, not that it hears nothing"


# M7 and M13 said it too: "If this antenna stays deaf at 1090" (M7's try) and "If the sky is quiet
# or the antenna deaf to 1090 MHz" (M13's try). An antenna that hears 1090 poorly still hears it.
# Those packs use the same words in other senses: M7's strong FM "blinding the radio" swamps the
# front end, its "dead-looking band" is a band, and "deaf" said of a radio's front end, as in M3,
# is another claim. So there a clause counts only when it names the antenna (the antenna, the
# whip, the dipole, a leg or rod, an element or the length) and calls it deaf, blind, dead, silent,
# mute or useless, or has it hearing, catching, picking up or receiving nothing (or next to
# nothing), or negated with no degree or comparative after it.
OTHER_PACKS = ("07-build-and-aim.yaml", "13-adsb.yaml")
NAMED_ANTENNA = re.compile(r"\b(?:antennas?|whips?|dipoles?|legs?|rods?|elements?|lengths?)\b",
                           re.I)
NO_HEARING = re.compile(r"\bdeaf\w*|\bblind\w*|\b(?:dead|silent|mute|useless)\b"
                        rf"|\bnothing\s+at\s+all\b|\b{HEAR}\s+{NONE_HEARD}\b", re.I)


def _named_antenna_deaf_claims(lesson):
    """Each clause of a lesson that names the antenna and calls it deaf, in a wording above."""
    claims = []
    for sentence in _learner_text(lesson):
        for clause in _clauses(sentence):
            if not NAMED_ANTENNA.search(clause):
                continue
            negated = NEGATED_HEAR.search(clause)
            if NO_HEARING.search(clause) or (negated and not DEGREE.search(negated.group("rest"))):
                claims.append(clause)
    return claims


@pytest.mark.parametrize("pack", OTHER_PACKS)
def test_m7_and_m13_never_call_the_antenna_deaf(pack):
    claims = _named_antenna_deaf_claims(load_lesson_file(PACK.parent / pack))
    assert not claims, f"{pack} still calls the antenna deaf: {claims}"


# The reference Recon's ANT500 is the adjustable example; its fitted LoRa whip is the fixed one.
# Pin the worked picture, the rule with units and the answer-first explanation even off the air.
#
# "÷" or "/": the green keeps "/" if the narration font does not draw "÷", so every comparison
# below reads "÷" as "/" on both sides.
M7_PACK = PACK.parent / "07-build-and-aim.yaml"

M6_CONCEPT = "Wavelength in meters = 300 ÷ MHz. A quarter wave is one fourth of that distance."
M6_FRAME = (
    "You set the gain and checked the clock; now the part that comes before both: the antenna. "
    "Tonight, comrade, meet wavelength, the distance a radio wave travels in one cycle. The "
    "Recon's ANT500 telescopes from 20 to 88 cm and is rated 75 MHz to 1 GHz. Beside it, the "
    "fitted 915 MHz LoRa whip is about 17 cm and stays on its jack. It serves one higher band. "
    "The Demo picture works even if the sweep is blank."
)
M6_EDITORIAL_STAGES = {
    "demo": "At 88 MHz one wave is 3.4 m: [====/----/----/----]. The filled quarter wave is "
            "about 85 cm. Wavelength in meters = 300 ÷ MHz.",
    "try": "Follow one strong local FM stripe. Slide the ANT500 between its 20 and 88 cm stops. "
           "No stripe or antenna? Use the Demo picture.",
    "predict": "Imagine a quarter-wave setting on the ANT500 for a national weather channel at "
               "162.55 MHz. Now you want a quarter wave at 100 MHz in the FM band. Should the "
               "ANT500 be LONGER, SHORTER, or the SAME length? Lock it in.",
    "observe": "Compare the same FM stripe at both ANT500 stops. Brighter, dimmer or unchanged "
               "are all readings. No stripe? Compare 300 ÷ 162.55 and 300 ÷ 100.",
}
M6_EXPLAIN = (
    "Longer. At 162.55 MHz, wavelength is about 1.85 m and a quarter is about 46 cm. At 100 MHz "
    "it is 3 m and a quarter is 75 cm. Both fit the ANT500. Resonance is the strong response "
    "near a matching length. The antenna can hear worse off that length. The 88 cm limit is an "
    "end stop, not exact resonance or a guarantee of a stronger FM stripe. The fitted 915 MHz "
    "LoRa whip stays on its jack as the fixed example for one higher band. Takeaway: a quarter "
    "wave grows as frequency drops."
)
M6_CHECK_TEXTS = {
    "check prompt": "A quarter wave at 100 MHz is 75 cm and fits the ANT500. At 200 MHz, how long "
                    "is the quarter wave?",
    "check double label": "Twice as long",
    "check double why": "A higher frequency has a shorter wavelength, so a higher band takes a "
                        "shorter antenna.",
    "check same label": "Same length",
    "check same why": "The old length matches the old frequency. Match the antenna to the "
                      "new wave.",
    "check half label": "Half as long",
    "check half why": "Twice the frequency gives half the wavelength, so a quarter wave is half "
                      "as long.",
}

LEG = re.compile(r"\blegs?\b", re.I)
ROD = re.compile(r"\brods?\b", re.I)
SEESAW = re.compile(r"\bsee-?saw", re.I)

OFF_KIT_WORDING = (
    re.compile(r"\bdipoles?\b", re.I),
    ROD,
    LEG,
    re.compile(r"\bcut(?:s|ting)?\b", re.I),
    re.compile(r"\bnotch(?:es)?\b", re.I),
    re.compile(r"1090", re.I),
    re.compile(r"\baircraft\b|\bADS-?B\b", re.I),
    re.compile(r"\brulers?\b", re.I),
    SEESAW,
)


def _as_shown(text):
    """A text with its spaces collapsed and "÷" read as "/", so either sign matches."""
    return " ".join(text.replace("÷", "/").split())


def _shown_fields(lesson):
    """{where: text} for every line a lesson shows: title, concept, stages, verdict, predict chip
    labels, and the check's prompt, chip labels and whys."""
    fields = {"title": lesson.title, "concept": lesson.concept, **lesson.stages,
              "verdict": lesson.verdict}
    fields.update((f"chip {choice['key']}", choice["label"]) for choice in lesson.choices)
    if lesson.check:
        fields["check prompt"] = lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            fields[f"check {choice['key']} label"] = choice["label"]
            fields[f"check {choice['key']} why"] = choice["why"]
    return fields


def test_m6_and_m7_name_no_part_off_the_kit():
    problems = []
    for pack in (PACK, M7_PACK):
        fields = _shown_fields(load_lesson_file(pack))
        problems.extend(f"{pack.name} {where}: {match.group()!r}"
                        for where, text in fields.items() for pattern in OFF_KIT_WORDING
                        for match in pattern.finditer(text))
        if "ANT500" not in fields["try"]:
            problems.append(f"{pack.name} try does not name the ANT500")
    assert not problems, problems


def test_m6_frame_names_the_ant500_and_the_fitted_whip():
    frame = load_lesson_file(PACK).stages["frame"]
    assert "in front of them" not in frame
    assert _as_shown(frame) == _as_shown(M6_FRAME), (
        f"M6's frame must name the ANT500 and the fitted whip: {frame!r}"
    )


def test_m6_demo_try_observe_and_predict_are_the_fm_texts():
    lesson = load_lesson_file(PACK)
    fields = _shown_fields(lesson)
    expected = {**M6_EDITORIAL_STAGES, **M6_CHECK_TEXTS}
    wrong = {part: fields.get(part) for part, text in expected.items()
             if _as_shown(fields.get(part) or "") != _as_shown(text)}
    assert not wrong, f"M6's FM and Check texts differ: {wrong}"
    assert [choice["key"] for choice in lesson.check["choices"]] == ["double", "same", "half"]
    assert lesson.check["answer"] == "half"


def test_m6_explain_opens_longer_and_no_line_says_seesaw():
    lesson = load_lesson_file(PACK)
    problems = [f"{where} says seesaw: {text!r}"
                for where, text in _shown_fields(lesson).items() if SEESAW.search(text)]
    if _as_shown(lesson.stages["explain"]) != _as_shown(M6_EXPLAIN):
        problems.insert(0, f"explain must open on the answer and be the editorial text: "
                           f"{lesson.stages['explain']!r}")
    assert not problems, "; ".join(problems)
    answer_label = next(choice["label"] for choice in lesson.choices
                        if choice["key"] == lesson.answer[0])
    assert lesson.stages["explain"].startswith(f"{answer_label}.")


def test_m6_concept_gives_the_wavelength_rule_with_units():
    concept = load_lesson_file(PACK).concept
    assert _as_shown(concept) == _as_shown(M6_CONCEPT), (
        f"M6's concept must give 300 ÷ MHz as the wavelength in metres and define a quarter "
        f"wave: {concept!r}"
    )
