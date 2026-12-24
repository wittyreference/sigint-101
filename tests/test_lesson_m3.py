# ABOUTME: Tests the M3 reference reading and baseline comparison on a known station.
# ABOUTME: A lower reading alone cannot identify a fault or prove the receiver deaf.

import re
from pathlib import Path

from sigint101.lessons import load_lesson_file

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "03-baseline.yaml"
# The explain said "Your reference settles it" and then, if the known station holds its baseline
# level, "the radio is healthy and the band is quiet". A steady FM station shows only that the
# radio still hears at that station's frequency, at that station's strength. A receiver's
# sensitivity, its ability to receive weak signals, depends on the frequency, which is why it is
# assessed over the receiver's whole range (ITU-R SM.1840-0 (12/2007): considering c) and d),
# Annex 1 §1 and §2). The course's own box showed FM stations well above its sweep floor while it
# decoded no frame at 1090 MHz and no packet on 2 m (.claude/learnings.md). So a reference at its
# baseline makes a quiet band likelier real; it proves neither the band empty nor the radio
# healthy.

# A sentence speaks of the reference when it names it, the known station or the baseline, and so
# does the sentence after one ("Reference steady? Then ...").
ANCHOR = re.compile(r"\b(?:reference|station|baseline)s?\b", re.I)

# The claim, as the pack had it and in the words a trim reaches for. A quiet band: the band, the
# air, the sky or the spectrum is (really, truly, genuinely) quiet, empty, clear, silent or dead;
# a reference that means, proves, shows or confirms a quiet or empty band; the quiet, the silence
# or the emptiness is real, genuine or true. A healthy radio: the radio, receiver or instrument is
# healthy, fine, OK, good or working; a reference that means or proves a healthy or working radio;
# a radio that works, hears or receives, with no frequency to limit it. A settled question: the
# reference settles, resolves, decides, answers, proves or confirms it, or is the proof.
QUIET = r"(?:quiet|empty|clear|silent|dead|blank)"
BAND = r"(?:band|air|sky|spectrum|waterfall)"
QUIET_BAND = re.compile(
    rf"\b{BAND}\b.*\b(?:is|are|was|['’]s|be|really|truly|genuinely)\b.*\b{QUIET}\b"
    rf"|\b(?:means?|proves?|shows?|confirms?|guarantees?)\b.*\b{QUIET}\s+{BAND}\b"
    r"|\b(?:quiet|silence|emptiness|empty)\b.*\b(?:is|are|['’]s)\b.*\b(?:real|genuine|true)\b",
    re.I,
)
RADIO = r"(?:radio|receiver|instrument)"
HEALTHY_RADIO = re.compile(
    rf"\b{RADIO}\b.*\b(?:is|are|['’]s|stays?|remains?)\b.*\b(?:healthy|fine|ok|okay|good|sound"
    r"|well|alive|working)\b"
    rf"|\b(?:means?|proves?|shows?|confirms?|guarantees?)\b.*\b(?:healthy|working|sound)\s+{RADIO}\b"
    rf"|\b{RADIO}\b.*\b(?:works?|hears?|receives?)\b",
    re.I,
)
SETTLED = re.compile(
    r"\b(?:settle[sd]?|resolve[sd]?|decide[sd]?|answer(?:s|ed)?|prove[sd]?"
    r"|confirm(?:s|ed)?)\s+(?:it|the\s+(?:question|matter|doubt))\b"
    r"|\bis\s+(?:the\s+)?proof\b",
    re.I,
)

# What keeps a clause from stating the claim: a hedge on the quiet band (more likely, likelier,
# probably, not proven); a frequency the radio's hearing is limited to (at or on that, its or this
# frequency or channel, the reference's or the station's, the reference frequency, "that one
# frequency", "there" but not "there is", or the station or reference it hears); a negation; or a
# clause that only supposes (if, unless, whether, when, while).
HEDGE = re.compile(
    r"\b(?:more likely|likelier|likely|probabl[ey]|maybe|perhaps|may|might"
    r"|unproven|not proven|not proof)\b",
    re.I,
)
AT_FREQUENCY = (
    r"\b(?:at|on)\s+(?:that|its|this|the\s+(?:reference|station)(?:['’]s)?"
    r"|the\s+same)\s+(?:(?:one|same|single)\s+)?(?:frequency|channel)\b"
)
THERE = r"\bthere\b(?!\s+(?:is|are|was|were)\b|['’]s\b)"
HEARS_THE_STATION = (
    r"\b(?:hears?|receives?)\s+(?:that|the|your|its)\s+(?:\w+\s+)?"
    r"(?:station|reference)\b"
)
AT_THAT_FREQUENCY = re.compile(f"{AT_FREQUENCY}|{THERE}|{HEARS_THE_STATION}", re.I)
NEGATION = re.compile(r"\b(?:not|never|no|nor|neither|nothing|cannot)\b|n['’]t\b", re.I)
SUPPOSES = re.compile(r"^(?:if|unless|whether|when|while)\b", re.I)

# What the explain says instead, as the A29 ruling put it: the radio hears at that frequency (the
# same limits as above), and a quiet band is only more likely real.
HEARS_AT_THAT_FREQUENCY = re.compile(
    rf"\b(?:hears?|receives?|works?)\b[^,;:.]*?{AT_FREQUENCY}|\bhears?\s+{THERE}"
    rf"|{HEARS_THE_STATION}",
    re.I,
)
QUIET_WORD = re.compile(r"\b(?:quiet|empty|silence|silent|emptiness|blank)\b", re.I)

# The ruling's other half: a station at its level shows the chain works "at that frequency and at
# that strong level", not that weak signals there still come through. On this console that limit
# bites: the panel counts the reference as holding until it falls more than 6 dB under its
# baseline median (sigint101/provenance.py, compare_to_baseline), and a loss in the antenna or the
# cable lowers every signal at that frequency alike. So the sentence that has the radio hearing at
# that frequency, or the one after it, must keep the hearing to strong signals (strong signals, a
# strong station, that strong level) or leave weak or faint signals unproven (named with a
# negation or a hedge).
STRONG = re.compile(r"\bstrong\s+(?:signals?|stations?|level)\b", re.I)
WEAK = re.compile(r"\b(?:weak|weaker|faint|fainter)\s+(?:signals?|stations?|ones)\b", re.I)


def _sentences(text):
    """A text's sentences: split after a full stop, question mark or bang and a space."""
    return [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]


def _clauses(sentence):
    """A sentence's clauses: split at a comma, semicolon, colon, dash or bracket, and at "so",
    "but", "though" or "and"."""
    return [
        c.strip() for c in re.split(r"[,;:—–()]|\s(?:so|but|though|and)\s", sentence) if c.strip()
    ]


def _learner_texts(lesson):
    """Every text the learner reads in M3: concept, stages, verdict, chips, check and its whys."""
    texts = [
        lesson.concept,
        *lesson.stages.values(),
        lesson.verdict,
        *(choice["label"] for choice in lesson.choices),
    ]
    if lesson.check:
        texts.append(lesson.check["prompt"])
        for choice in lesson.check["choices"]:
            texts.extend((choice["label"], choice["why"]))
    return texts


def _about_the_reference(text):
    """A text's sentences that speak of the reference, and each sentence after one of them."""
    sentences = _sentences(text)
    return [
        s
        for i, s in enumerate(sentences)
        if ANCHOR.search(s) or (i > 0 and ANCHOR.search(sentences[i - 1]))
    ]


def _states_the_claim(clause):
    """Whether a clause says, unhedged, that the band is quiet, the radio healthy or it settled."""
    if SUPPOSES.search(clause) or NEGATION.search(clause):
        return False
    if QUIET_BAND.search(clause) and not HEDGE.search(clause):
        return True
    if HEALTHY_RADIO.search(clause) and not AT_THAT_FREQUENCY.search(clause):
        return True
    return bool(SETTLED.search(clause))


def test_m3_never_says_a_steady_reference_proves_the_band_quiet_or_the_radio_healthy():
    lesson = load_lesson_file(PACK)
    claims = [
        clause
        for text in _learner_texts(lesson)
        for sentence in _about_the_reference(text)
        for clause in _clauses(sentence)
        if _states_the_claim(clause)
    ]
    assert not claims, (
        "M3 says a reference at its baseline proves the band quiet, the radio "
        f"healthy or the question settled: {claims}"
    )


def test_m3_explain_limits_evidence_to_reference_frequency():
    lesson = load_lesson_file(PACK)
    assert "less power at the reference frequency" in lesson.stages["explain"]
    assert "It can’t identify a faulty part" in lesson.concept


# The explain went on: if the known station "has dropped or vanished while nothing else changed,
# the radio has gone deaf". The panel calls the reference dropped once it is more than 6 dB under
# its baseline median (sigint101/provenance.py, compare_to_baseline). A level 6 dB down is a
# quarter of the power and half the amplitude: a power level is 10 lg(P/P0) dB and a field level
# 20 lg(F/F0) dB (NIST Special Publication 811, §8.7), and 10 lg 0.25 = 20 lg 0.5 = -6.02. A
# radio that still hears the station at a quarter of its power hears worse there; it has not
# gone deaf, and a drop alone does not say how far its hearing fell.
#
# So a sentence of the explain that speaks of the reference dropping (it dropped, fell, sank,
# slipped, dipped, sagged, faded, vanished or lost; it is lower, weaker, fainter or down; it sits
# under or below its baseline), and the sentence after one, must not call the radio deaf: deaf or
# blind in any form; hearing, catching, picking up or receiving nothing (or next to nothing);
# losing its hearing; a radio, receiver, front end, antenna, cable or chain that is dead, silent,
# mute or useless; or a hearing verb negated with no degree after it ("can't hear there" fails,
# "can't hear it as well" passes). A clause with a negation before or within those words ("a drop
# is not deafness", "the radio is not dead") passes, and so does one that only supposes deafness
# ahead of any drop it names ("if the radio goes deaf, ...").
DROP = re.compile(
    r"\b(?:drop(?:s|ped|ping)?|fall(?:s|en|ing)?|fell|sinks?|sank|sunk"
    r"|slip(?:s|ped|ping)?|dip(?:s|ped|ping)?|sag(?:s|ged|ging)?"
    r"|fad(?:e|es|ed|ing)|vanish(?:es|ed|ing)?|disappear(?:s|ed|ing)?"
    r"|los(?:t|es?|ing)|lower|weaker|fainter|down)\b"
    r"|\b(?:under|below)\s+(?:its|the|your)\s+baseline\b",
    re.I,
)
HEAR = r"(?:hear\w*|catch\w*|caught|pick\w*\s+up|receiv\w*)"
NONE_HEARD = (
    r"(?:(?:almost|next\s+to|nearly)\s+)?"
    r"(?:nothing|none|no(?!\s+(?:better|more|worse|less|louder|clearer)\b))"
)
CHAIN = r"(?:radio|receiver|front\s+end|instrument|antenna|cable|chain|tuner|dongle)"
NO_USE = r"(?:dead|silent|mute|useless)"
DEAF = re.compile(
    rf"\bdeaf\w*|\bblind\w*|\b{HEAR}\s+{NONE_HEARD}\b"
    r"|\blos(?:t|es?|ing)\s+(?:all\s+)?(?:its\s+|your\s+|the\s+)?hearing\b"
    rf"|\b{CHAIN}\b.*\b{NO_USE}\b|\b{NO_USE}\s+{CHAIN}\b",
    re.I,
)
NEGATED_HEAR = re.compile(
    r"(?:\b(?:cannot|never|not|no\s+longer|unable\s+to)|n['’]t)"
    rf"\s+(?:\w+\s+)?{HEAR}(?P<rest>.*)",
    re.I,
)
DEGREE = re.compile(
    r"\b(?:as|so|well|much|clearly|nearly|quite|very|weak\w*|faint\w*"
    r"|strong\w*|full\w*|better|more|worse|less|louder|clearer)\b",
    re.I,
)
NOT = re.compile(r"\b(?:not|never|nor|neither|cannot)\b|n['’]t\b", re.I)


def _about_a_drop(text):
    """A text's sentences that speak of the reference dropping, and each sentence after one."""
    sentences = _sentences(text)
    return [
        s
        for i, s in enumerate(sentences)
        if DROP.search(s) or (i > 0 and DROP.search(sentences[i - 1]))
    ]


def _calls_the_radio_deaf(clause):
    """Whether a clause calls the radio deaf in a wording above, with no negation before or within
    the words, unless it only supposes deafness ahead of any drop it names."""
    negated = NEGATED_HEAR.search(clause)
    if negated and not DEGREE.search(negated.group("rest")):
        at = negated.start()
    else:
        deaf = DEAF.search(clause)
        if not deaf or NOT.search(clause, 0, deaf.end()):
            return False
        at = deaf.start()
    if SUPPOSES.search(clause):
        drop = DROP.search(clause)
        return bool(drop) and drop.start() < at
    return True


def test_m3_explain_never_calls_a_dropped_reference_a_deaf_radio():
    explain = load_lesson_file(PACK).stages["explain"]
    assert "20\xa0dB below" in explain
    claims = [
        clause
        for sentence in _sentences(explain)
        for clause in _clauses(sentence)
        if _calls_the_radio_deaf(clause)
    ]
    assert not claims, f"M3's explain calls a dropped reference a deaf radio: {claims}"


# The old check scored "Your radio went deaf" for a reference 15 dB under its baseline. The explain
# already says the radio "hears worse there": a drop of that size (a thirtieth of the power,
# 10 lg 0.0316 = -15.0, NIST SP 811 §8.7) shows the radio hears that station worse, not that it
# hears nothing. So nothing the check shows (its prompt, chips and whys) calls the drop deafness,
# and the scored chip says the radio hears worse. The explain's own test above reads the same
# wordings (DEAF); here every clause of the check is read, since all of it speaks of the drop.
HEARS_WORSE = re.compile(r"\bReception is weaker\b", re.I)


def _check_texts(lesson):
    texts = [lesson.check["prompt"]]
    for choice in lesson.check["choices"]:
        texts.extend((choice["label"], choice["why"]))
    return texts


def test_m3_check_never_calls_a_15_db_drop_deafness():
    lesson = load_lesson_file(PACK)
    claims = [
        clause
        for text in _check_texts(lesson)
        for sentence in _sentences(text)
        for clause in _clauses(sentence)
        if _calls_the_radio_deaf(clause)
    ]
    assert not claims, f"M3's check calls a dropped reference a deaf radio: {claims}"


def test_m3_check_scores_the_chip_that_says_the_radio_hears_worse():
    lesson = load_lesson_file(PACK)
    scored = [c for c in lesson.check["choices"] if c["key"] in lesson.check["answer"]]
    assert len(scored) == 1
    assert HEARS_WORSE.search(scored[0]["label"]), (
        f"the scored chip must say the radio hears worse: {scored[0]['label']!r}"
    )


def test_m3_screens_and_answers():
    lesson = load_lesson_file(PACK)
    assert [(s.step, s.kind, s.heading) for s in lesson.screens] == [
        ("frame", "text", "One station to check"),
        ("frame", "text", "Which frequency counts"),
        ("frame", "text", "A reading to keep"),
        ("demo", "text", "Why colors can fool you"),
        ("demo", "instrument", "Watch it happen"),
        ("try", "text", "Save the starting level"),
        ("try", "text", "Worked example · no reading"),
        ("try", "instrument", "Your turn"),
        ("predict", "question", "Question"),
        ("observe", "text", "Shorten the antenna"),
        ("observe", "text", "Worked example · antenna shortened"),
        ("observe", "instrument", "Observe"),
        ("explain", "result", "Read the difference"),
        ("explain", "text", "What to check next"),
        ("explain", "takeaway", "Takeaway"),
        ("check", "check", "Check"),
    ]
    assert lesson.choices == [
        {"key": "lower-left", "label": "The left one"},
        {"key": "lower-right", "label": "The right one"},
        {"key": "undecided", "label": "Can't tell"},
    ]
    assert lesson.answer == ("lower-right",)
    assert lesson.check == {
        "prompt": "With the same receiver settings and an unchanged FM station, REF is 15\xa0"
        "dB below base. What does that comparison show?",
        "choices": [
            {
                "key": "deaf",
                "label": "Reception is weaker",
                "why": "The unchanged signal reads 15\xa0dB lower. That shows weaker "
                "reception, not which part is at fault.",
            },
            {
                "key": "quiet",
                "label": "The band is just quiet",
                "why": "A quiet FM stretch alone would not explain an unchanged "
                "reference station reading lower.",
            },
            {
                "key": "unknown",
                "label": "Can't tell from this",
                "why": "The waterfall alone can't tell, but your FM reference "
                "against base shows weaker reception.",
            },
        ],
        "answer": "deaf",
    }
    assert lesson.cues == {
        "demo": {"picture": "Look: every row fills the scale."},
        "try": {"controls": "Tap Capture baseline. No REF? Use −43\xa0dB from the example."},
        "observe": {"controls": "Shorten the ANT500. Compare REF. No REF? Use the example."},
    }
    assert lesson.verdict == (
        "The right one gets less power from the station. Its reading fell 20\xa0dB below base."
    )
    assert lesson.concept == (
        "Compare a known station with its baseline before you trust an empty picture. A "
        "lower REF shows less power there. It can’t identify a faulty part."
    )


def test_m3_frame_copy():
    assert load_lesson_file(PACK).stages["frame"] == (
        "## One station to check\n"
        "A reference is a station you normally hear well and use for comparison. Your Recon "
        "already has one set up. On PROVENANCE, the panel that records your setup, REF shows "
        "the power in the bin nearest that station’s frequency.\n"
        "\n"
        "## Which frequency counts\n"
        "The panel shows the frequency REF uses. It’s 106.5\xa0MHz unless your Recon is set "
        "up for another station. Tapping another stripe changes the dial. REF keeps checking "
        "its own frequency as long as it’s in view.\n"
        "\n"
        "## A reading to keep\n"
        "A baseline is a reading saved when you know the setup works. The panel calls it "
        "base. Use the same receiver, reference, gain, bin width and span to compare a new "
        "reading with it."
    )


def test_m3_demo_copy():
    assert load_lesson_file(PACK).stages["demo"] == (
        "## Why colors can fool you\n"
        "The waterfall fits its colors to the range of power it measures. A weak sweep "
        "fills the whole scale just as a strong one does. So color alone can’t show how "
        "well the radio hears a station."
    )


def test_m3_try_copy():
    assert load_lesson_file(PACK).stages["try"] == (
        "## Save the starting level\n"
        "Extend the ANT500 fully. Check that a stripe stands out at the frequency the panel "
        "shows for REF. Then tap Capture baseline and read REF and base side by side.\n"
        "\n"
        "## Worked example · no reading\n"
        "If REF shows a dash, or no stripe stands out there, skip the capture. Imagine you "
        "saved −43\xa0dB with the antenna extended. The panel now reads REF −43\xa0dB · base "
        "−43\xa0dB."
    )


def test_m3_predict_copy():
    assert load_lesson_file(PACK).stages["predict"] == (
        "## Question\n"
        "Two setups use the same receiver settings and the same station. Their pictures show "
        "much the same colors. Left: REF −50\xa0dB, base −50\xa0dB. Right: REF −70\xa0dB, "
        "base −50\xa0dB. Which one gets less power from the station?"
    )


def test_m3_observe_copy():
    assert load_lesson_file(PACK).stages["observe"] == (
        "## Shorten the antenna\n"
        "Note REF. Collapse the ANT500 to its shortest and wait for fresh rows. Compare REF "
        "with base. Extend it fully again. Does REF return to its starting level? If gain "
        "reads auto, the radio may turn itself up and hide part of the dip.\n"
        "\n"
        "## Worked example · antenna shortened\n"
        "If REF is missing, use these readings. With base at −43\xa0dB, REF goes from −43 to "
        "−51\xa0dB and back to −43\xa0dB. The dip is 8\xa0dB. How far did base move?"
    )


def test_m3_explain_copy():
    assert load_lesson_file(PACK).stages["explain"] == (
        "## Read the difference\n"
        "On the left the difference is zero. On the right, −70 is 20\xa0dB below −50. The "
        "radio still has a reading. You have evidence of less power at the reference "
        "frequency.\n"
        "\n"
        "## What to check next\n"
        "In the antenna exercise you changed one thing yourself. With an unexpected dip, "
        "check the antenna and receiver. Also check whether the station itself changed."
    )


def _collapse(text):
    return " ".join(text.split())


DARK = re.compile(r"\bdark\w*\b", re.I)


def test_m3_uses_ant500_not_corroded_cable():
    lesson = load_lesson_file(PACK)
    assert "Extend the ANT500 fully" in lesson.stages["try"]
    assert "Collapse the ANT500" in lesson.stages["observe"]
    for field, value in vars(lesson).items():
        assert "corrod" not in str(value).casefold(), f"M3 still mentions corrosion in {field}"


def test_m3_check_compares_reference_with_baseline():
    lesson = load_lesson_file(PACK)
    check = lesson.check
    assert check is not None
    assert _collapse(check["prompt"]) == (
        "With the same receiver settings and an unchanged FM station, REF is 15 dB below base. "
        "What does that comparison show?"
    )
    assert [(choice["key"], _collapse(choice["label"])) for choice in check["choices"]] == [
        ("deaf", "Reception is weaker"),
        ("quiet", "The band is just quiet"),
        ("unknown", "Can't tell from this"),
    ]
    assert check["answer"] == "deaf"
    whys = {choice["key"]: _collapse(choice["why"]) for choice in check["choices"]}
    assert whys == {
        "deaf": "The unchanged signal reads 15 dB lower. That shows weaker reception, "
        "not which part is at fault.",
        "quiet": "A quiet FM stretch alone would not explain an unchanged reference station "
        "reading lower.",
        "unknown": "The waterfall alone can't tell, but your FM reference against base shows "
        "weaker reception.",
    }
    assert not any(
        _calls_the_radio_deaf(clause)
        for sentence in _sentences(whys["deaf"])
        for clause in _clauses(sentence)
    )


def test_m3_observe_never_says_dark():
    observe = _collapse(load_lesson_file(PACK).stages["observe"])
    assert not DARK.search(observe), (
        "M3 observe must not call the waterfall dark (the screen rescales to whatever noise "
        f"reaches it): {observe!r}"
    )
