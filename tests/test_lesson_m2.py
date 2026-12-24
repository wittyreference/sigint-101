# ABOUTME: Tests M2 "Turn It Up": no usual place on the knob for the best gain, more gain refused a
# ABOUTME: bigger gap (in M7, a fix) only past the widest one, and the gain still set by the gap.

import re
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lesson_file

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "02-gain-and-snr.yaml"

# The explain's rule to carry out the door said "set gain where the gap is widest, usually
# mid-scale". Where the gap is widest is a reading, not a place on the knob. RTL-SDR Blog's SDR#
# guide (rtl-sdr.com, "SDR# Users Guide", "Setting the RF Gain") sets the gain for the best
# signal-to-noise ratio: raise it until the noise floor starts rising faster than the signal, then
# stop. It names no usual setting. The noaa-apt guide's receiver settings for a NOAA pass start the
# LNA gain at maximum and leave it to be adjusted for the best signal-to-noise ratio. So no line
# the learner reads may give the best gain a usual place on the knob.
#
# MIDDLE is the middle of the knob's travel in the words a rewrite reaches for: mid-scale,
# mid-range, midway, midpoint, mid gain, mid, the middle, halfway, the centre of the range. The
# middle of the screen, the waterfall, the band or the meter is another thing. USUAL is a habit or
# a likelihood: usually, almost always, always, typically, generally, normally, mostly, most often,
# more often than not, often, commonly, as a rule, a rule of thumb, in most cases, tends to,
# likely, probably. BEST is the optimum: the best, optimal, ideal or winning setting, the sweet
# spot, the widest, biggest, largest or greatest gap.
MIDDLE = (r"(?:\bmid[- ]?(?:scale|range|way|point|dial|gain|setting|travel)\b|\bmid\b(?![-'’])"
          r"|\bmiddle\b(?!\s+of\s+(?:the\s+|your\s+)?(?:screen|waterfall|band|span|meter|display"
          r"|panel)\b)|\bhalf[- ]?(?:way|scale|gain|travel)\b"
          r"|\bcent(?:re|er)\s+of\s+the\s+(?:range|scale|dial|knob|travel)\b)")
USUAL = (r"(?:\busual(?:ly)?\b|\b(?:almost|nearly)\s+always\b|\balways\b|\btypical(?:ly)?\b"
         r"|\bgeneral(?:ly)?\b|\bnormal(?:ly)?\b|\bmostly\b|\bmost\s+(?:often|of\s+the\s+time)\b"
         r"|\bmore\s+often\s+than\s+not\b|\boften\b|\bcommon(?:ly)?\b|\bas\s+a\s+rule\b"
         r"|\brule\s+of\s+thumb\b|\bin\s+most\s+cases\b|\btends?\s+to\b|\blikely\b|\bprobably\b)")
BEST = (r"(?:\bbest\b|\boptim(?:al|um)\b|\bideal\b|\bsweet\s+spot\b|\bwins?\b"
        r"|\b(?:widest|biggest|largest|greatest)\b)")

# A negation within three words before a word, with no comma between, or right after it ("the
# middle is not", "the middle isn't"), takes the claim back: "not always mid-scale", "instead of
# the usual middle". "No rule, though it's usually mid-scale" keeps it.
NEG = (r"(?:\b(?:not|never|no|rarely|seldom|hardly|unlike)\b|n['’]t\b|\binstead\s+of\b"
       r"|\brather\s+than\b)")
NEG_BEFORE = re.compile(rf"{NEG}(?:\s+[\w'’-]+){{0,3}}\s*$", re.I)
NEG_AFTER = re.compile(r"^(?:\s+(?!(?:and|or|but)\b)[\w'’-]+)?\s+(?:(?:is|are|was|were|does|do"
                       r"|did|may|might|can|could|will|would|should)\s+)?(?:not|never|rarely"
                       r"|seldom)\b|^(?:\s+(?!(?:and|or|but)\b)[\w'’-]+)?\s+[a-z]+n['’]t\b", re.I)

# The claim, read in three ways.
# 1. In any line, a habit word next to the middle, with only words of place between them ("usually
#    mid-scale", "almost always somewhere in the middle", "often sits around the middle"), or the
#    middle with a habit word that closes the clause ("mid-scale, more often than not").
FILLER = (r"(?:is|are|was|be|it['’]s|that['’]s|sits?|lies|falls?|lands?|ends|up|found|at|in|on"
          r"|around|about|near|close|somewhere|roughly|right|just|to|the|a)")
SEP = r"[\s,—–]+"
HABIT_AT_MIDDLE = re.compile(rf"{USUAL}{SEP}(?:\b{FILLER}\b{SEP}){{0,5}}{MIDDLE}"
                             rf"|{MIDDLE}{SEP}(?:\b{FILLER}\b{SEP})?{USUAL}\s*(?:[.;:!?)]|$)", re.I)
# 2. In any line, one clause with a habit word, the optimum and the middle ("the gap is usually
#    widest mid-scale"). A clause that opens with "where", "which", a habit word or a bare place
#    ("mid-scale", "that's the middle") is read with the clause before it.
# 3. Outside the try, the predict and the observe, which send the learner to the middle setting to
#    read the meter there: one clause that puts the optimum at the middle ("the best gain is
#    mid-scale", "the sweet spot sits in the middle"), or an order to set, keep or leave the gain
#    there ("set gain mid-scale"), unless the clause makes it a condition or a possibility ("on a
#    busy band", "if", "may", "can").
INSTRUCTION_STAGES = ("try", "predict", "observe")
OPENS_ONTO_THE_LAST = re.compile(rf"^(?:where|which|wherever|whichever)\b|^{USUAL}"
                                 rf"|^(?:\b{FILLER}\b\s+|{USUAL}\s+)*{MIDDLE}[\s.;:!?]*$", re.I)
CONDITION = re.compile(r"\b(?:if|when|whenever|unless|may|might|can|could)\b"
                       r"|\b(?:on|in)\s+(?:a|the)\s+(?:busy|crowded|loud|noisy|quiet|strong)\b"
                       r"|\b(?:near|with|beside)\s+(?:a\s+)?strong\b", re.I)
ORDER = re.compile(r"^(?:(?:so|then|just|and|now|always)\s+)?(?:set|leave|keep|park|put|run|hold"
                   r"|choose|pick|aim)\s+(?:the\s+|your\s+)?(?:gain|it|knob|dial)\b"
                   r"(?:\s+(?:at|in|to|on|around|about|near|somewhere|roughly|close|right|the|a"
                   rf"|for)\b)*\s+{MIDDLE}", re.I)

# The rule itself stays: the explain must still tell the learner to set the gain by the gap. One
# of its sentences names the gain (or a setting, or the knob), the gap (or the SNR, the floor or
# the peak) and how to find the place: the widest, biggest, largest, greatest or best gap, a gap
# that stops growing, or a floor that rises faster than the peak.
GAIN = re.compile(r"\b(?:gain|setting|knob)\b", re.I)
GAP = re.compile(r"\b(?:gap|snr|floor|peak)\b", re.I)
GUIDE = re.compile(r"\b(?:widest|biggest|largest|greatest|best)\b"
                   r"|\bstops?\s+(?:growing|widening|opening)\b|\bfaster\s+than\b", re.I)


def _sentences(text):
    """A text's sentences: split after a full stop, question mark or bang and a space."""
    return [s for s in re.split(r"(?<=[.?!])\s+", text) if s]


def _learner_lines(lesson):
    """Every text a lesson shows: title, concept, stages, cues, verdict, chips, and check."""
    lines = [("title", lesson.title), ("concept", lesson.concept), *lesson.stages.items(),
             ("verdict", lesson.verdict)]
    for stage, modes in (getattr(lesson, "cues", None) or {}).items():
        if isinstance(modes, dict):
            lines += [(stage, text) for text in modes.values()]
        else:
            lines.append((stage, modes))
    lines += [("chip", choice["label"]) for choice in lesson.choices]
    if lesson.check:
        lines.append(("check", lesson.check["prompt"]))
        lines += [("check", choice[field]) for choice in lesson.check["choices"]
                  for field in ("label", "why")]
    return lines


def _clauses(sentence):
    """A sentence's clauses: split at a comma, semicolon, colon, dash, bracket, "but", "though",
    with a clause that opens onto the one before it read together with that one."""
    clauses = []
    for part in re.split(r"[,;:—–()]|\s(?:but|though)\s", sentence):
        part = part.strip()
        if not part:
            continue
        if clauses and OPENS_ONTO_THE_LAST.search(part):
            clauses[-1] = f"{clauses[-1]} {part}"
        else:
            clauses.append(part)
    return clauses


def _affirmed(pattern, text):
    """Whether the pattern occurs in the text once with no negation just before or after it."""
    return any(not NEG_BEFORE.search(text[:m.start()]) and not NEG_AFTER.search(text[m.end():])
               for m in re.finditer(pattern, text, re.I))


def _places_the_best_gain(where, clause):
    """Whether one clause gives the best gain a usual place, or (outside an instruction stage)
    a place at all, at the middle of the knob."""
    if re.search(BEST, clause, re.I) and _affirmed(USUAL, clause) and _affirmed(MIDDLE, clause):
        return True
    if where in INSTRUCTION_STAGES or CONDITION.search(clause):
        return False
    return bool((re.search(BEST, clause, re.I) and _affirmed(MIDDLE, clause))
                or ORDER.search(clause))


def _usual_place_claims(lesson):
    """Each sentence, or clause, of M2 that gives the best gain a usual place on the knob."""
    claims = []
    for where, text in _learner_lines(lesson):
        for sentence in _sentences(text):
            if any(not NEG_BEFORE.search(sentence[:m.start()])
                   for m in HABIT_AT_MIDDLE.finditer(sentence)):
                claims.append(f"{where}: {sentence}")
                continue
            claims += [f"{where}: {clause}" for clause in _clauses(sentence)
                       if _places_the_best_gain(where, clause)]
    return claims


def test_m2_gives_the_best_gain_no_usual_place_on_the_knob():
    claims = _usual_place_claims(load_lesson_file(PACK))
    assert not claims, f"M2 gives the best gain a usual place on the knob: {claims}"


def test_m2_explain_still_sets_the_gain_by_the_gap():
    explain = load_lesson_file(PACK).stages["explain"]
    rules = [s for s in _sentences(explain) if GAIN.search(s) and GAP.search(s) and GUIDE.search(s)]
    assert rules, "M2's explain must still tell the learner to set the gain by the gap they read"


# The rule to carry out the door ended "a bigger gap comes from a better or better-placed antenna,
# or getting closer, never more gain." Read alone, that says more gain never widens the gap, and it
# does while the gain sits below its best point. RTL-SDR Blog's quick start guide (rtl-sdr.com,
# "RTL-SDR Quick Start Guide") says the RF gain starts at zero, where the dongle hears little but
# strong broadcast FM, and to raise it until other signals appear. Its SDR# guide ("SDR# Users
# Guide", "Setting the RF Gain") says that as the gain rises a point comes where the noise floor
# climbs faster than the signal, and to stop raising the gain there. So more gain stops widening
# the gap only past the widest gap, and a line that refuses gain a bigger gap must tie it there.
#
# GAINS is gain in the words a rewrite reaches for: gain, more, extra, higher, added, excess or too
# much gain, the gain knob, turning, cranking or raising the gain (up). A refusal takes one of four
# shapes:
# 1. gain set aside as the source: "never more gain", "not from more gain", "rather than the gain
#    knob", "never by turning the gain up", "no more gain", "no amount of gain";
# 2. gain as the subject of a negated widening or fix, up to five words after it: "more gain never
#    widens the gap", "gain alone can't improve your SNR", "turning up the gain won't help", "the
#    gain knob can't buy you a bigger gap", "more gain won't fix either", or a bare "gain can't";
# 3. a gap that does not grow with gain: "the gap never grows with more gain", "neither is fixed by
#    more gain";
# 4. gain that widens, fixes, helps, buys or does neither, nothing or none: "more gain fixes
#    neither", "more gain does nothing for the gap".
GAINS = (r"\b(?:(?:the|any|more|extra|higher|added|additional|further|excess|surplus|too\s+much)"
         r"\s+)*gain\b(?:\s+knob\b)?"
         r"|\b(?:turning|cranking|raising|pushing|winding)\s+(?:up\s+)?(?:the\s+|your\s+)?gain\b"
         r"(?:\s+(?:up|higher)\b)?")
WIDEN = (r"(?:widen|grow|open|improve|raise|increase|lift|boost|help|stretch|enlarge|expand|fix"
         r"|cure|solve|mend)\w*")
GIVE = r"(?:make|give|buy|bring|add|win|get|earn)\w*"
GAP_WORD = r"(?:gap|snr|signal[- ]to[- ]noise|margin|wider|bigger|larger|it|that|this)"
WONT = (r"(?:(?:can|will|does|would|could)\s+)?never|can['’]?t|cannot|can\s+not|won['’]t"
        r"|will\s+not|doesn['’]t|does\s+not|didn['’]t|did\s+not|wouldn['’]t|couldn['’]t"
        r"|(?:is\s+not|isn['’]t)\s+going\s+to")
UP_TO_FIVE_WORDS = r"(?:,?\s+[\w'’-]+){0,5}?,?"
REFUSALS = (
    re.compile(rf"(?:\b(?:never|not|nor)\b|\brather\s+than\b|\binstead\s+of\b)"
               rf"(?:\s+(?:comes?|coming))?(?:\s+(?:from|by|through|with|via))?\s+(?:{GAINS})"
               r"|\bno\s+(?:(?:more|extra|added|additional|further|amount\s+of)\s+)+gain\b", re.I),
    re.compile(rf"(?:{GAINS}){UP_TO_FIVE_WORDS}\s+(?:{WONT})(?:\s+(?:ever|really|actually|truly))?"
               rf"(?:\s+{WIDEN}|\s+{GIVE}(?:\s+[\w'’-]+){{0,3}}?\s+{GAP_WORD}\b"
               r"|(?=\s*(?:[.;:!?)—–]|$)))", re.I),
    re.compile(r"(?:\b(?:never|not|cannot|neither|nothing|none)\b|n['’]t\b)[^.;:,—–]*?"
               rf"\b(?:with|from|by|through|via)\s+(?:{GAINS})", re.I),
    re.compile(rf"(?:{GAINS}){UP_TO_FIVE_WORDS}\s+(?:{WIDEN}|{GIVE}|do|does|did)(?:\s+you)?"
               r"\s+(?:neither|nothing|none)\b", re.I),
)

# A refusal holds when it is tied to the widest gap. Its sentence says where: past, beyond or after
# that point (or that setting, it, there, the widest, the best, the peak, the top), once, already,
# any further, further, from there, at that point (or the widest, the best, the very top), a bigger
# gap than that (or than the widest), or excess or too much gain, which is gain past the widest gap
# ("excess gain fixes neither"). Or it refuses gain only for a gap the sentence has just named as
# the widest, by "it", "that" or "this" ("set gain wherever your meter shows the widest gap; ... no
# more gain will widen it"). A check's chips and whys answer its prompt, so a prompt that already
# puts the gain at the widest gap ties them too ("your gain is already where the gap was widest").
SCOPE = re.compile(r"\b(?:past|beyond|after)\s+(?:(?:that|this|the|its|a|some|your)\s+)?"
                   r"(?:point|setting|spot|it|there|here|that|this|widest|best|peak|top|optimum"
                   r"|maximum)\b|\bonce\b|\balready\b|\bany\s+(?:further|more|wider)\b(?!\s+gain)"
                   r"|\bfurther\b(?!\s+gain)|\bfrom\s+(?:there|here|th(?:at|is)\s+point|then\s+on)\b"
                   r"|\bat\s+(?:that|this|the|its|your)\s+(?:very\s+)?(?:point|widest|best|top|peak"
                   r"|optimum|maximum)\b|\b(?:wider|bigger|larger|greater)\s+(?:gap\s+)?than\s+"
                   r"(?:that|this|it|the\s+widest)\b"
                   r"|\b(?:excess|surplus|too\s+much)\s+gain\b", re.I)
WIDEST = re.compile(r"\b(?:widest|biggest|largest|greatest|best)\b", re.I)
IT_OBJECT = re.compile(rf"^[^,.;:!?—–]*?\b(?:{WIDEN}|{GIVE})\s+(?:it|that|this)\b", re.I)


def _refusals(sentence):
    """Every place in a sentence that refuses more gain as a way to a bigger gap."""
    return [m for pattern in REFUSALS for m in pattern.finditer(sentence)]


def _tied(sentence, refusal, prompt=""):
    """Whether one refusal is tied to the widest gap: by its sentence, by the gap the sentence has
    just named as the widest, or by the check prompt the sentence answers."""
    if SCOPE.search(sentence) or (SCOPE.search(prompt) and WIDEST.search(prompt)):
        return True
    return bool(WIDEST.search(sentence[:refusal.start()])
                and IT_OBJECT.search(sentence[refusal.start():]))


def _untied_refusals(lesson):
    """Each sentence of a lesson that refuses more gain and does not tie it to the widest gap."""
    prompt = lesson.check["prompt"] if lesson.check else ""
    claims = []
    for where, text in _learner_lines(lesson):
        for sentence in _sentences(text):
            if any(not _tied(sentence, m, prompt if where == "check" else "")
                   for m in _refusals(sentence)):
                claims.append(f"{where}: {sentence}")
    return claims


def test_m2_refuses_more_gain_a_bigger_gap_only_past_the_widest_gap():
    claims = _untied_refusals(load_lesson_file(PACK))
    assert not claims, f"M2 says more gain never widens the gap, not only past the widest: {claims}"


# What the explain says instead: past the widest gap, more gain will not widen it. One explain
# sentence must hold a refusal tied by its own words, or say past that point (or once, further and
# the rest above) that more gain narrows, shrinks, closes, hurts, costs or loses the gap.
NARROWS = re.compile(rf"(?:{GAINS})[^.;:]*?\b(?:narrow\w*|shr[iu]nk\w*|clos(?:e|es|ed|ing)|hurt\w*"
                     r"|costs?|costing|los(?:e|es|ing))\b", re.I)


def test_m2_explain_still_says_more_gain_past_the_widest_gap_wont_widen_it():
    explain = load_lesson_file(PACK).stages["explain"]
    lines = [s for s in _sentences(explain)
             if any(_tied(s, m) for m in _refusals(s)) or (SCOPE.search(s) and NARROWS.search(s))]
    assert lines, "M2's explain must still say that past the widest gap more gain will not widen it"


# M7 "Build, Aim & Clean Up" made the same claim. Its rule to carry out the door ended "length and
# aim are fixed at the antenna, an overloading neighbour with a notch, and more gain fixes neither."
# For the overloading neighbour that holds at any gain: RTL-SDR Blog's SDR# guide ("What Overload
# Looks Like") gives turning the gain down as the first cure for overload. For a weak signal from
# the wrong length or aim it holds only past the widest gap, as above. So every line of M7 is read
# for the same refusals, which must be tied to the widest gap in the same ways, and its explain
# must still say that past that point more gain fixes neither.
M7_PACK = PACK.parent / "07-build-and-aim.yaml"


def test_m7_refuses_more_gain_a_fix_only_past_the_widest_gap():
    claims = _untied_refusals(load_lesson_file(M7_PACK))
    assert not claims, f"M7 says more gain fixes neither, not only past the widest gap: {claims}"


def test_m7_explain_still_says_more_gain_past_the_widest_gap_fixes_neither():
    explain = load_lesson_file(M7_PACK).stages["explain"]
    lines = [s for s in _sentences(explain)
             if any(_tied(s, m) for m in _refusals(s)) or (SCOPE.search(s) and NARROWS.search(s))]
    assert lines, "M7's explain must still say that past the widest gap more gain fixes neither"


M3_PACK = PACK.parent / "03-baseline.yaml"
GRASS = re.compile(r"\bgrass\w*\b", re.I)


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _stage_prose(text: str) -> str:
    """Collapse a stage's body prose, ignoring `## ` screen heading lines."""
    body = [line for line in text.splitlines() if not line.startswith("## ")]
    return _collapse("\n".join(body))


def test_m2_frame_defines_the_noise_floor_at_first_use():
    frame = _stage_prose(load_lesson_file(PACK).stages["frame"])
    assert frame == (
        "The ANT500 is the Recon's telescopic SDR antenna. "
        "The noise floor is faint background hiss, seen as dim speckle on the waterfall. A "
        "station's peak sticks above it. The gap between peak and noise floor is SNR, or "
        "signal-to-noise ratio. It's measured in decibels (dB). +10 dB is ten times the power. "
        "The front end is the first part of the receiver. Overload means a strong signal and too "
        "much gain push it past its limit, making false copies. No live meter? Use this worked "
        "GAIN display: low [FLOOR −70 | PEAK −60 | SNR 10 dB]; "
        "middle [FLOOR −60 | PEAK −50 | SNR 10 dB]."
    )


def test_m2_demo_and_try_read_the_meter_in_plain_words():
    lesson = load_lesson_file(PACK)
    assert _collapse(lesson.stages["demo"]) == (
        "On GAIN, FLOOR is the noise floor. PEAK is the strongest bin. SNR is PEAK minus FLOOR. "
        "Gain is an amplifier that lifts everything, noise too."
    )
    assert _collapse(lesson.stages["try"]) == (
        "Use −/+ for low and middle gain. Read FLOOR, PEAK and SNR. At middle, extend or move "
        "the ANT500, read SNR again, then restore it."
    )


def test_m2_overload_pulled_forward_and_referents_named():
    lesson = load_lesson_file(PACK)
    predict = _collapse(lesson.stages["predict"])
    assert predict == (
        "On the GAIN meter, imagine the next setting above middle, with the same input and no "
        "overload. Watch the noise floor: will it RISE with the peak, STAY PUT or SINK?"
    )
    for phrase in ("GAIN meter", "same input", "no overload", "Watch the noise floor:"):
        assert phrase in predict

    observe = _collapse(lesson.stages["observe"])
    assert observe == (
        "At the same ANT500 position, raise gain. Read noise floor, peak and SNR gap on the "
        "GAIN meter. Does the SNR gap grow, hold or shrink?"
    )
    for phrase in ("noise floor", "GAIN meter", "SNR gap"):
        assert phrase in observe
    assert "overload" not in observe.casefold()

    explain = _stage_prose(lesson.stages["explain"])
    assert explain == (
        "Gain lifted the noise floor and peak in the worked case. A live GAIN meter may show "
        "a different SNR gap. Too much gain on a strong station overloads the receiver's front "
        "end, spraying false copies and shrinking the gap between station and noise floor. "
        "At the same gain, moving the ANT500 can widen the SNR gap: "
        "position 1 [FLOOR −60 | PEAK −50 | SNR 10 dB]; "
        "position 2 [FLOOR −60 | PEAK −44 | SNR 16 dB]. "
        "Takeaway: set gain where the SNR gap between station and noise floor is widest. Once "
        "the SNR gap is widest, more gain won't widen it. Try a different ANT500 position and "
        "compare SNR at the same gain."
    )
    assert ("overloads the receiver's front end, spraying false copies and shrinking the gap "
            "between station and noise floor") in explain
    assert _collapse(lesson.verdict) == (
        "Rises with it in the gain-only case: the amplifier lifts both the station and the noise "
        "entering the receiver."
    )


def test_m2_check_names_gap_and_uses_existing_theme_control():
    check = load_lesson_file(PACK).check
    assert check is not None
    prompt = _collapse(check["prompt"])
    assert prompt == (
        "Gain already gives a weak station its widest gap between station and noise floor: "
        "6 dB. Which change might widen that gap?"
    )
    for phrase in ("noise floor", "gap between station and noise floor", "already", "widest"):
        assert phrase in prompt
    assert [(choice["key"], _collapse(choice["label"])) for choice in check["choices"]] == [
        ("gain", "Turning the gain up"),
        ("theme", "Switching screen theme"),
        ("antenna", "A better antenna spot"),
    ]
    assert check["answer"] == "antenna"
    whys = {
        "gain": "Gain lifts the noise floor with the station; past the widest gap, overload can "
                "shrink it.",
        "theme": "Switching dark, sunlight or red-night changes colors only; meter SNR stays "
                 "the same.",
        "antenna": "Moving or extending the ANT500 can lift the station more than it lifts the "
                   "noise floor.",
    }
    assert not re.search(r"\bcontrast\b", prompt, re.I)
    for choice in check["choices"]:
        assert _collapse(choice["why"]) == whys[choice["key"]]
        assert "\n" not in choice["why"], f"check choice {choice['key']!r} why must be one line"
        for field in ("key", "label", "why"):
            assert not re.search(r"\bcontrast\b", choice[field], re.I)


def test_m2_and_m3_say_noise_floor_never_grass():
    m2 = load_lesson_file(PACK)
    m3 = load_lesson_file(M3_PACK)
    hits = [
        (lesson.id, where, match.group(0))
        for lesson in (m2, m3)
        for where, text in _learner_lines(lesson)
        for match in GRASS.finditer(_collapse(text))
    ]
    assert not hits, f"lessons 2 and 3 must say noise floor, never grass: {hits}"
    assert "Watch the noise floor:" in _collapse(m2.stages["predict"]), (
        f"M2 predict must say 'Watch the noise floor:'; got {m2.stages['predict']!r}"
    )
    assert any(
        re.search(r"\bnoise floor\b", _collapse(text), re.I)
        for _, text in _learner_lines(m3)
    ), "M3 must say 'noise floor' in place of 'grass'"


_WORKED_GAIN_READING = re.compile(
    r"\[FLOOR\s*([−-]\d+)\s*\|\s*PEAK\s*([−-]\d+)\s*\|\s*SNR\s*(\d+)\s*dB\]"
)


def _worked_readings(text: str) -> list[tuple[int, int, int]]:
    readings = []
    for floor_s, peak_s, snr_s in _WORKED_GAIN_READING.findall(text):
        floor_db = int(floor_s.replace("−", "-"))
        peak_db = int(peak_s.replace("−", "-"))
        snr_db = int(snr_s)
        readings.append((floor_db, peak_db, snr_db))
    return readings


def test_m2_shows_worked_same_gain_ant500_comparison_before_check_without_sdr(tmp_path):
    app = create_app(
        pack_dir=PACK.parent,
        data_dir=tmp_path / "data",
        probe=lambda: RadioProbe(present=False, known=True, method="stub", detail="no radio"),
        list_devices=lambda: [],
    )
    with TestClient(app) as client:
        page = client.get("/lesson/2")
    assert page.status_code == 200
    html = page.text
    explain_marker = '<section class="stage-panel" data-stage="explain"'
    check_marker = '<section class="stage-panel" data-stage="check"'
    assert explain_marker in html and check_marker in html
    assert html.index(explain_marker) < html.index(check_marker)

    before_check = html[:html.index(check_marker)]
    explain_sections = re.findall(
        r'<section class="stage-panel" data-stage="explain"[^>]*>.*?</section>',
        before_check,
        re.S,
    )
    assert explain_sections
    explain_text = _collapse(unescape(re.sub(r"<[^>]+>", " ", " ".join(explain_sections))))
    assert re.search(r"\bANT500\b", explain_text)
    assert re.search(r"\bsame gain\b", explain_text, re.I)
    readings = _worked_readings(explain_text)
    assert len(readings) >= 2, (
        f"Lesson 2 explain must show two worked ANT500 readings at the same gain before Check; "
        f"got {readings!r} in {explain_text!r}"
    )
    for floor_db, peak_db, snr_db in readings:
        assert peak_db - floor_db == snr_db, (
            f"worked reading SNR must equal PEAK - FLOOR: {(floor_db, peak_db, snr_db)}"
        )
    snrs = {snr_db for _, _, snr_db in readings}
    assert len(snrs) >= 2, (
        f"worked same-gain ANT500 comparison must show SNR changing between positions; "
        f"got SNRs {snrs!r} from {readings!r}"
    )
