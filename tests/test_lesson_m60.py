# ABOUTME: Contract and claim tests for Lesson 60 ("One Shared Channel Plan").
# ABOUTME: Guards text-consolidation shape, exact 10-row national starter plan, tone rules, sources.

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

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "60-baofeng-channel-plan.yaml"
TEACHING_PACK = PACK.with_name("59-baofeng-chirp.yaml")

# Tuple fields: (slot, name, frequency_mhz, duplex, csv_step_khz).
EXPECTED_PUBLIC_ROWS = (
    (1, "CALL2M", "146.520", "", "5.00"),
    (2, "S2M550", "146.550", "", "5.00"),
    (3, "CALL70", "446.000", "", "25.00"),
    (4, "WX400", "162.400", "off", "25.00"),
    (5, "WX425", "162.425", "off", "25.00"),
    (6, "WX450", "162.450", "off", "25.00"),
    (7, "WX475", "162.475", "off", "25.00"),
    (8, "WX500", "162.500", "off", "25.00"),
    (9, "WX525", "162.525", "off", "25.00"),
    (10, "WX550", "162.550", "off", "25.00"),
)
MAX_NAME_LEN = 6

_LOCKOUT_RE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b"
    r"|\brefuses?\s+to\s+let\b|\bblocks?\s+you\b",
    re.I,
)

# --- starter-plan extraction and validation --------------------------------------------------

_LIST_HEADING_RE = re.compile(r"slot,\s*name,\s*frequency[^:]*:\s*(.+)$", re.I | re.S)
_ROW_ITEM_RE = re.compile(r"^(\d+)\s+(\S+)\s+(\d+\.\d{3})$")
_ALL_ROW_DEFAULTS_RE = re.compile(
    r"\ball\s+rows\b[^.?!]*\bFM\s*\(Wide\)[^.?!]*\bLow\s+power\b[^.?!]*\bblank\s+Tone\b",
    re.I,
)
_DUPLEX_RULE_RE = re.compile(
    r"\bDuplex\b[^.?!]*\bblank\b[^.?!]*\b(?:three|3)\s+simplex\b[^.?!]*\boff\b[^.?!]*"
    r"\ball\s+(?:seven|7)\s+weather\b",
    re.I,
)
_OPERATE_LOW_CHECK_RE = re.compile(
    r"\b(?:confirm|verify|check)\b[^.?!]*\bdestination\b[^.?!]*\bLow\b",
    re.I,
)
_OBSERVE_READBACK_LOW_RE = re.compile(
    r"\b(?:download\s+again|read-back)\b[^.?!]*\bLow\b",
    re.I,
)


def _validate_m60_public_plan(*, concept: str, operate: str, observe: str) -> list[str]:
    issues: list[str] = []
    if not _ALL_ROW_DEFAULTS_RE.search(concept):
        issues.append("concept must specify all-row Mode FM (Wide), Low power, and blank Tone")
    if not _DUPLEX_RULE_RE.search(concept):
        issues.append(
            "concept must specify blank Duplex for the three simplex rows and off for all seven "
            "weather rows"
        )
    if not _OPERATE_LOW_CHECK_RE.search(operate):
        issues.append("operate must verify Low on the destination before uploading")
    if not _OBSERVE_READBACK_LOW_RE.search(observe):
        issues.append("observe must verify Low on read-back")

    heading = _LIST_HEADING_RE.search(concept.strip())
    if not heading:
        issues.append("concept missing labelled 'Slot, name, frequency ...:' starter list")
        return issues

    raw_items = [item.strip() for item in heading.group(1).rstrip(".").split(";") if item.strip()]
    parsed: list[tuple[int, str, str]] = []
    for item in raw_items:
        match = _ROW_ITEM_RE.match(item)
        if not match:
            issues.append(f"unparseable starter row: {item!r}")
            continue
        slot = int(match.group(1))
        name = match.group(2)
        freq = match.group(3)
        if len(name) > MAX_NAME_LEN:
            issues.append(f"channel name {name!r} exceeds {MAX_NAME_LEN}-char cap")
        parsed.append((slot, name, freq))

    slots = [r[0] for r in parsed]
    names = [r[1] for r in parsed]
    freqs = [r[2] for r in parsed]
    if len(slots) != len(set(slots)):
        issues.append("starter list contains duplicate slot numbers")
    if len(names) != len(set(names)):
        issues.append("starter list contains duplicate channel names")
    if len(freqs) != len(set(freqs)):
        issues.append("starter list contains duplicate frequencies")

    expected_triples = [(r[0], r[1], r[2]) for r in EXPECTED_PUBLIC_ROWS]
    if len(parsed) != len(expected_triples):
        issues.append(
            f"starter list has {len(parsed)} rows; expected exactly {len(expected_triples)}"
        )
    elif parsed != expected_triples:
        issues.append(f"starter rows {parsed!r} differ from allowlist {expected_triples!r}")
    return issues


# --- claim helper (RF matching, CSV sharing, tone silence, prior teaching) -----------------

_TONE_RULE_RE = re.compile(
    r"\btone\s+filter\b[^.?!]*(?:\bopens?\b[^.?!]*\bspeaker\b[^.?!]*\bonly\b[^.?!]*"
    r"\bmatching\s+tone\b|\bkeeps\s+the\s+speaker\s+quiet\s+until\s+a\s+signal\s+"
    r"carries\s+that\s+tone\b)",
    re.I,
)
_PREDICT_QUESTION_RE = re.compile(
    r"\b(?:what\s+does\s+Radio\s+A(?:'s)?\s+speaker\s+do|"
    r"whose\s+signal\s+opens\s+A's\s+speaker)\?",
    re.I,
)
_SAME_FREQ_ANY_SLOT_RE = re.compile(
    r"\bsame\s+(?:RF\s+|radio\s+)?frequency\b[^.?!]*\b(?:regardless\s+of|independent\s+of)\s+"
    r"(?:memory\s+)?slot\b",
    re.I,
)
_WIDE_FM_RE = re.compile(r"\bWide\s+FM\b|\bFM\s*\(Wide\)", re.I)
_BLANK_STARTER_TONES_RE = re.compile(
    r"\bstarter\s+(?:list|plan|rows)\b[^.?!]*\b(?:blank|off)\b[^.?!]*\btones?\b"
    r"|\bstarter\s+(?:list|plan|rows)\b[^.?!]*\btones?\s+(?:blank|off)\b",
    re.I,
)
_CSV_INTO_OWN_IMG_RE = re.compile(
    r"\bCSV\b.{0,120}\b(?:destination|target|each)\s+radio(?:'s)?\s+own\s+(?:\.img|image)\b",
    re.I | re.S,
)
_WORKED_100HZ_MUTED_RE = re.compile(
    r"\b100(?:\.0)?\s*Hz\b[^.?!]*\b(?:mutes?|silent|stays\s+silent)\b"
    r"|\b100(?:\.0)?\s*Hz\b.*?\bmutes?\s+(?:(?:its\s+)?speaker|for\s+both)\b",
    re.I | re.S,
)
_ONE_HANDHELD_FALLBACK_RE = re.compile(
    r"\bone\s+handheld\b[^.?!]*\bsecond\s+is\s+optional\b"
    r"|\bsecond\s+(?:handheld\s+)?is\s+optional\b",
    re.I,
)
_EXPLAIN_FALLBACK_POINTER_RE = re.compile(
    r"\b(?:worked\s+example|starter\s+list)\b[^.?!]*\bExplain\b",
    re.I,
)
_SLOT_NECESSARY_DEFECT_RE = re.compile(
    r"\b(?:must|need\s+to)\s+(?:use|share|match|be\s+in)\s+the\s+same\s+(?:memory\s+)?slot"
    r"(?:\s+number)?\b"
    r"|\bidentical\s+slot\s+numbers?\s+(?:are|is)\s+(?:required|necessary)\b",
    re.I,
)
_TONES_SUFFICIENT_DEFECT_RE = re.compile(
    r"\b(?:matching\s+)?(?:CTCSS|DCS|tone)\s+(?:tones?|options?|settings?)\s+(?:alone\s+)?"
    r"(?:is|are)\s+(?:enough|sufficient)\b"
    r"|\btones?\s+alone\s+(?:copies|copy|shares?)\s+(?:the\s+)?channels?\b",
    re.I,
)
_COPY_IMG_ACROSS_MODELS_DEFECT_RE = re.compile(
    r"(?<!not\s)(?<!never\s)\b(?:copy|upload|flash|write)\s+(?:a\s+|the\s+)?(?:whole\s+)?"
    r"(?:UV-5R\s+)?\.img\s+(?:file\s+)?(?:across|onto\s+another|to\s+another)\s+model",
    re.I,
)


def _check_m60_claims(
    *, teaching: str, predict: str, operate: str, observe: str, explain: str, prose: str
) -> list[str]:
    issues: list[str] = []
    if not _TONE_RULE_RE.search(teaching):
        issues.append("pack 59 frame must state the receive-tone rule")
    if not _PREDICT_QUESTION_RE.search(predict):
        issues.append("predict must ask what Radio A's speaker does")
    if _TONE_RULE_RE.search(predict):
        issues.append("teach the receive-tone rule in pack 59 before asking about Radio A")

    if not _SAME_FREQ_ANY_SLOT_RE.search(explain):
        issues.append("explain must state simplex uses the same frequency regardless of slot")
    if not _WIDE_FM_RE.search(explain):
        issues.append("explain must teach matching Wide FM")
    if not _BLANK_STARTER_TONES_RE.search(explain):
        issues.append("explain must state starter rows leave tones blank/off")
    if not (_CSV_INTO_OWN_IMG_RE.search(operate) and _CSV_INTO_OWN_IMG_RE.search(explain)):
        issues.append("operate and explain must teach importing CSV into the target's own .img")
    if not _WORKED_100HZ_MUTED_RE.search(explain):
        issues.append("explain must carry the worked 100 Hz audio-tone mismatch muting the speaker")
    if not _ONE_HANDHELD_FALLBACK_RE.search(observe):
        issues.append("observe must confirm one handheld is enough and a second is optional")
    if not _EXPLAIN_FALLBACK_POINTER_RE.search(observe):
        issues.append("observe must point to the worked example / starter list in Explain")

    if _SLOT_NECESSARY_DEFECT_RE.search(prose):
        issues.append("prose must not treat identical slot numbers as necessary")
    if _TONES_SUFFICIENT_DEFECT_RE.search(prose):
        issues.append("prose must not treat tone options alone as sufficient to share channels")
    if _COPY_IMG_ACROSS_MODELS_DEFECT_RE.search(prose):
        issues.append("prose must not tell learners to copy a whole .img across models")
    return issues


def _load_pack():
    assert PACK.is_file(), (
        f"missing Lesson 60 pack ({PACK.name}): must teach One Shared Channel Plan"
    )
    return load_lesson_file(PACK)


def _load_raw() -> dict:
    assert PACK.is_file(), (
        f"missing Lesson 60 pack ({PACK.name}): must cite ARRL, NOAA, and CHIRP sources"
    )
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def test_m60_pack_is_a_valid_text_consolidation_lesson():
    lesson = _load_pack()
    assert lesson.id == 60
    assert lesson.slug == "baofeng-channel-plan"
    assert lesson.title == "One Shared Channel Plan"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == (*REQUIRED_STAGES["consolidation"], "check")
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.tune is None
    assert lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"

    assert len(lesson.stages["explain"].split()) <= EXPLAIN_MAX_WORDS
    assert len(lesson.stages["observe"].split()) <= NARRATION_MAX_WORDS, "observe"
    operate = " ".join(lesson.stages["operate"].split())
    assert len(operate.split()) <= 120, "operate"
    assert "1 CALL2M 146.520" in operate and "10 WX550 162.550" in operate

    keys = [c["key"] for c in lesson.choices]
    assert keys == ["all-three", "only-b", "none"]
    assert lesson.answer == ("only-b",)
    assert keys.index(lesson.answer[0]) == 1  # position B
    assert (
        lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= VERDICT_MAX_CHARS
    )

    assert lesson.check is not None
    check_keys = [c["key"] for c in lesson.check["choices"]]
    assert check_keys == ["csv-import", "copy-img", "ctcss-copy"]
    assert lesson.check["answer"] == "csv-import"
    assert check_keys.index(lesson.check["answer"]) == 0  # position A
    for choice in lesson.check["choices"]:
        assert choice["why"].strip() and "\n" not in choice["why"]

    for field, text in _learner_texts(lesson):
        assert _check_unsealed_copy(text) == [], f"unsealed copy violation in {field}"
        assert not _LOCKOUT_RE.search(text), f"lockout phrasing in {field}: {text!r}"


def test_m60_public_plan_uses_national_frequencies_6char_names_low_power_and_duplex_off():
    # Controls (extra row, repeated row, wrong-model setting, overlong name, missing Duplex off)
    # run before the pack-presence red.
    good_concept = (
        "Starter channel list. All rows use FM (Wide), Low power and blank Tone. Duplex is blank "
        "for the three simplex rows and off for all seven weather rows. Slot, name, frequency in "
        "MHz: 1 CALL2M 146.520; 2 S2M550 146.550; 3 CALL70 446.000; 4 WX400 162.400; "
        "5 WX425 162.425; 6 WX450 162.450; 7 WX475 162.475; 8 WX500 162.500; "
        "9 WX525 162.525; 10 WX550 162.550."
    )
    good_operate = "Import the CSV and confirm the destination shows Low before uploading."
    good_observe = "Download again and check names, frequencies, Low power, duplex and tones."
    assert _validate_m60_public_plan(
        concept=good_concept, operate=good_operate, observe=good_observe
    ) == []

    # 1. Extra-row control
    extra_row = good_concept[:-1] + "; 11 EXTRA1 146.580."
    assert any("11 rows" in i for i in _validate_m60_public_plan(
        concept=extra_row, operate=good_operate, observe=good_observe
    ))

    # 2. Repeated-row control
    repeated_row = good_concept.replace("2 S2M550 146.550", "2 CALL2M 146.520")
    assert any("duplicate" in i for i in _validate_m60_public_plan(
        concept=repeated_row, operate=good_operate, observe=good_observe
    ))

    # 3. Wrong-model setting control (High power / NFM instead of FM (Wide) + Low)
    wrong_setting = good_concept.replace("FM (Wide), Low power", "NFM, High power")
    assert any("FM (Wide), Low power" in i for i in _validate_m60_public_plan(
        concept=wrong_setting, operate=good_operate, observe=good_observe
    ))

    # 4. Overlong-name control (7 characters violates the 6-character cap)
    overlong_name = good_concept.replace("1 CALL2M 146.520", "1 CALL2MR 146.520")
    assert any("6-char cap" in i for i in _validate_m60_public_plan(
        concept=overlong_name, operate=good_operate, observe=good_observe
    ))

    # 5. Missing Duplex off control
    missing_off = good_concept.replace(
        "Duplex is blank for the three simplex rows and off for all seven weather rows.",
        "Duplex is blank for all rows.",
    )
    assert any("off for all seven weather" in i for i in _validate_m60_public_plan(
        concept=missing_off, operate=good_operate, observe=good_observe
    ))

    lesson = _load_pack()
    issues = _validate_m60_public_plan(
        concept=lesson.concept,
        operate=lesson.stages["operate"],
        observe=lesson.stages["observe"],
    )
    assert issues == [], f"Lesson 60 public starter-plan issues: {issues}"


def test_m60_teaches_rf_matching_csv_sharing_and_tone_silence():
    good_a = {
        "teaching": (
            "Each channel also has Tone columns. A receive tone filter, such as a CTCSS tone of "
            "100 Hz, keeps the speaker quiet until a signal carries that tone."
        ),
        "predict": (
            "Radio A expects a 100 Hz receive tone. Radio B sends on A's frequency with a "
            "100 Hz tone, C with a 123 Hz tone, D with none. Whose signal opens A's speaker? "
            "Lock it in."
        ),
        "operate": (
            "Import the CSV into a copy of each radio's own .img and confirm the destination "
            "shows Low."
        ),
        "observe": (
            "Spot-check one handheld; a second is optional. No read-back? Compare the worked "
            "example and starter list in Explain."
        ),
        "explain": (
            "Radio A's speaker stays silent. Worked example: Radio A expects an R-CTCS tone of "
            "100 Hz while Radio B has T-CTCS off, so A mutes its speaker. The starter list leaves "
            "tones blank. Simplex uses the same RF frequency regardless of slot number. Matching "
            "Wide FM gives clean audio. Import the CSV into the destination radio's own image."
        ),
    }
    good_a["prose"] = " ".join(good_a.values())
    assert _check_m60_claims(**good_a) == []

    good_b = {
        "teaching": "The tone filter opens the speaker only when a matching tone arrives.",
        "predict": (
            "Radio A expects a tone and Radio B sends none on the same frequency. "
            "What does Radio A's speaker do?"
        ),
        "operate": "Paste the CSV rows into the target radio's own .img file.",
        "observe": (
            "One handheld is enough; a second handheld is optional. See the starter list in "
            "Explain."
        ),
        "explain": (
            "In the worked 100 Hz mismatch, A's speaker stays silent. Starter rows keep tones off. "
            "Two radios talk on the same frequency independent of memory slot when Wide FM "
            "matches. Load the CSV into the target radio's own .img."
        ),
    }
    good_b["prose"] = " ".join(good_b.values())
    assert _check_m60_claims(**good_b) == []

    def _mutate(**changes):
        case = dict(good_a)
        case.update(changes)
        case["prose"] = " ".join(case[k] for k in ("predict", "operate", "observe", "explain"))
        return _check_m60_claims(**case)

    # Defect 1: The earlier lesson omits the receive-tone rule.
    assert any("receive-tone rule" in i for i in _mutate(
        teaching="Each channel also has Tone columns."
    ))
    # Defect 2: Predict teaches the rule instead of leaving it to the earlier lesson.
    assert any("before asking" in i for i in _mutate(
        predict=good_a["predict"] + " " + good_a["teaching"]
    ))
    # Defect 3: Treating identical slot numbers as necessary.
    assert any("slot numbers" in i for i in _mutate(
        explain=good_a["explain"] + " Both radios must use the same slot number."
    ))
    # Defect 4: Treating tone options alone as sufficient.
    assert any("tone options alone" in i for i in _mutate(
        explain=good_a["explain"] + " Matching CTCSS tones alone is sufficient."
    ))
    # Defect 5: Copying a whole .img across models.
    assert any("copy a whole .img across models" in i for i in _mutate(
        operate=good_a["operate"] + " Or copy a whole .img file across models."
    ))

    lesson = _load_pack()
    # Scope defect checks to teaching prose (concept, stages, verdict, check prompt + keyed why)
    # so distractor chip labels do not trigger false positives.
    answer_key = lesson.check["answer"]
    key_why = next(c["why"] for c in lesson.check["choices"] if c["key"] == answer_key)
    prose = "\n".join((
        lesson.concept,
        *lesson.stages.values(),
        lesson.verdict,
        lesson.check["prompt"],
        key_why,
    ))
    issues = _check_m60_claims(
        teaching=load_lesson_file(TEACHING_PACK).stages["frame"],
        predict=lesson.stages["predict"],
        operate=lesson.stages["operate"],
        observe=lesson.stages["observe"],
        explain=lesson.stages["explain"],
        prose=prose,
    )
    assert issues == [], f"Lesson 60 claim issues: {issues}"


def test_m60_cites_arrl_and_chirp_sources():
    raw = _load_raw()
    sources = raw.get("sources")
    assert isinstance(sources, list) and sources, "Lesson 60 must declare a non-empty sources list"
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

    assert any("arrl.org" in u for u in urls), f"missing ARRL source: {urls!r}"
    assert any("weather.gov" in u for u in urls), f"missing NOAA weather.gov source: {urls!r}"
    assert any("chirpmyradio.com" in u or "github.com/kk7ds/chirp" in u for u in urls), (
        f"missing CHIRP source: {urls!r}"
    )
