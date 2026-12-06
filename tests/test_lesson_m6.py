# ABOUTME: Tests M6 "Antennas Are Tuning Forks" says an antenna off its length hears worse, never
# ABOUTME: deaf, and shows the editorial texts; M7 says rods too, and M7 and M13 never say deaf.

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


# The lesson 6 rewrite (editorial review ED6, curriculum review R4). "Legs", "the kit's dipole" and
# "300 over" were used before anything defined them, the predict leaned on all three, and "300
# over" gave no units; the explain opened "Pull the legs out" instead of the answer. Now the frame
# defines the dipole and its two rods, the concept and the demo give the rule with its units, and
# the explain opens on the answer. Lesson 7 follows with rods for legs.
#
# "÷" or "/": the green keeps "/" if the narration font does not draw "÷", so every comparison
# below reads "÷" as "/" on both sides.
M7_PACK = PACK.parent / "07-build-and-aim.yaml"

M6_CONCEPT = "300 ÷ MHz is the wavelength in metres; a rod is a quarter of it."
M6_FRAME = (
    "Tonight, comrade, you learn why the right antenna is not the biggest one. An antenna works "
    "like a tuning fork: it hears best at one length and worse at other lengths. You use the "
    "dipole from the kit: an antenna with two metal rods that slide in and out. You set the rods "
    "for 1090 MHz, where aircraft report positions in short bursts."
)
M6_EDITORIAL_STAGES = {
    "demo": "Watch, hands off. Wavelength in metres = 300 ÷ MHz: 3 m at 100 MHz, 0.28 m at 1090 "
            "MHz. Each rod should be a quarter: just under 7 cm.",
    "try": "Fit the dipole to the radio's antenna socket. Pull both rods fully out, then set each "
           "to just under 7 cm. Watch 1090 MHz.",
    "predict": "Each rod is now just under 7 cm, a quarter wave at 1090 MHz. Now you want 915 MHz, "
               "a lower frequency that small wireless gadgets use. Must the rods get LONGER, "
               "SHORTER, or stay the SAME? Lock it in.",
    "observe": "Before you touch the rods, work it out: 300 ÷ 915 and 300 ÷ 1090. Which "
               "wavelength is bigger? Do the rods grow or shrink?",
}
M6_EXPLAIN = (
    "Longer. A lower frequency has a longer wavelength. 300 ÷ 915 is about 0.33 m, and 300 ÷ 1090 "
    "is about 0.28 m. So each rod grows from about 6.9 cm to about 8.2 cm. A bigger antenna is not "
    "always better. Like a tuning fork, an antenna hears best at one length and worse when it is "
    "too long or too short. That is why the long FM antenna hears 1090 MHz poorly. If both "
    "settings look flat, no aircraft may be near. Takeaway: wavelength in metres = 300 ÷ MHz, and "
    "each rod is a quarter of it."
)

LEG = re.compile(r"\blegs?\b", re.I)
ROD = re.compile(r"\brods?\b", re.I)
SEESAW = re.compile(r"\bsee-?saw", re.I)

# The lines that said leg or legs, which now say rod or rods: in lesson 6 the demo, try, predict,
# observe, explain, verdict, check prompt and all three whys; in lesson 7 the demo, try, predict,
# explain, verdict, and the check chip "Lengthen the legs" with its why. That chip keeps its key
# legs, so saved answers still score.
SAYS_RODS = {
    PACK: ("demo", "try", "predict", "observe", "explain", "verdict", "check prompt",
           "check double why", "check same why", "check half why"),
    M7_PACK: ("demo", "try", "predict", "explain", "verdict", "check legs label",
              "check legs why"),
}
M7_ROD_CHIP = ("legs", "Lengthen the rods")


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


def test_m6_and_m7_say_rods_never_legs():
    problems = []
    for pack, rod_fields in SAYS_RODS.items():
        fields = _shown_fields(load_lesson_file(pack))
        problems += [f"{pack.name} {where} says leg: {text!r}"
                     for where, text in fields.items() if LEG.search(text)]
        problems += [f"{pack.name} {where} must say rod or rods: {fields.get(where)!r}"
                     for where in rod_fields if not ROD.search(fields.get(where) or "")]
    key, label = M7_ROD_CHIP
    m7_chips = {c["key"]: c["label"] for c in load_lesson_file(M7_PACK).check["choices"]}
    if m7_chips.get(key) != label:
        problems.append(f"{M7_PACK.name} check chip {key} must read {label!r}: "
                        f"{m7_chips.get(key)!r}")
    assert not problems, "Lessons 6 and 7 must say rod or rods, never leg or legs: " + "; ".join(
        problems)


def test_m6_frame_defines_the_dipole():
    frame = load_lesson_file(PACK).stages["frame"]
    assert _as_shown(frame) == _as_shown(M6_FRAME), (
        f"M6's frame must define the dipole and its rods before the predict uses them: {frame!r}"
    )


def test_m6_demo_try_observe_and_predict_are_the_editorial_texts():
    stages = load_lesson_file(PACK).stages
    wrong = {stage: stages.get(stage) for stage, text in M6_EDITORIAL_STAGES.items()
             if _as_shown(stages.get(stage) or "") != _as_shown(text)}
    assert not wrong, f"M6's stages must be the editorial texts; these differ: {wrong}"


def test_m6_explain_opens_longer_and_no_line_says_seesaw():
    lesson = load_lesson_file(PACK)
    problems = [f"{where} says seesaw: {text!r}"
                for where, text in _shown_fields(lesson).items() if SEESAW.search(text)]
    if _as_shown(lesson.stages["explain"]) != _as_shown(M6_EXPLAIN):
        problems.insert(0, f"explain must open on the answer and be the editorial text: "
                           f"{lesson.stages['explain']!r}")
    assert not problems, "; ".join(problems)


def test_m6_concept_gives_the_wavelength_rule_with_units():
    concept = load_lesson_file(PACK).concept
    assert _as_shown(concept) == _as_shown(M6_CONCEPT), (
        f"M6's concept must give 300 ÷ MHz as the wavelength in metres, a rod a quarter of it: "
        f"{concept!r}"
    )
