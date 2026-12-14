# ABOUTME: Tests for display normalization of the Technician question pool and exam review cards.
# ABOUTME: Pins the issued wording, answer keys, question IDs, and figures across glyph changes.

import hashlib
import json
import re
from html import unescape

from sigint101 import exam
from tests.test_app import _client
from tests.test_exam_review import _exam_body_html

SQUARED_CHOICES = {
    ("T5C08", "C"): "P = I\u00b2 x E",
    ("T5D01", "C"): "I = E\u00b2 x R",
    ("T5D01", "D"): "I = E\u00b2 / R",
    ("T5D02", "C"): "E = I\u00b2 x R",
    ("T5D02", "D"): "E = I\u00b2 / R",
}
CURLY_QUOTES = "\u2018\u2019\u201c\u201d"
UNIT_CHOICES = {
    ("T1A06", "D"): "On ten meters, between 28.200\u00a0MHz and 28.300\u00a0MHz",
    ("T1B01", "B"): "28.100\u00a0MHz to 28.300\u00a0MHz",
    ("T1B01", "C"): "28.300\u00a0MHz to 28.500\u00a0MHz",
    ("T1D12", "B"): "Conduct tests only between 10\u00a0p.m. and 6\u00a0a.m. local time",
    ("T3C10", "C"): "70\u00a0centimeters and 1.25\u00a0meters",
}


def _exam_text_fields(pool):
    for question in pool.questions:
        yield question.id, "question", question.question
        for letter, text in question.options.items():
            yield question.id, f"options.{letter}", text


def test_power_and_ohms_law_choices_show_superscript_two_q57():
    pool = exam.load_pool()
    actual = {(qid, letter): pool.get(qid).options[letter] for qid, letter in SQUARED_CHOICES}
    assert actual == SQUARED_CHOICES, "T5C08 C, T5D01 C/D, and T5D02 C/D must use superscript two"

    offenders = [
        (qid, field)
        for qid, field, text in _exam_text_fields(pool)
        if re.search(r"\b[IE]2\b", text)
    ]
    assert offenders == [], f"Baseline squared terms remain in these exam fields: {offenders}"


def test_citation_paragraph_letter_sits_in_parentheses_q63():
    data = json.loads(exam.POOL_PATH.read_text(encoding="utf-8"))
    refs = {question["id"]: question["fcc_refs"] for question in data["questions"]}
    assert refs["T1C10"] == ["97.5(a)"], "T1C10 must cite 97.5(a)"

    offenders = [
        (qid, ref)
        for qid, question_refs in refs.items()
        for ref in question_refs
        if re.search(r"^\d+\.\d+[a-z]", ref)
    ]
    assert offenders == [], f"Bare paragraph letters remain in these citations: {offenders}"


def test_exam_text_uses_straight_quotes_only_q64():
    data = json.loads(exam.POOL_PATH.read_text(encoding="utf-8"))
    translations = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x00B2: "2", 0x00A0: " "}
    rows = [
        [
            q["id"],
            q["question"].translate(translations),
            [[k, v.translate(translations)] for k, v in sorted(q["options"].items())],
            q["answer"],
            q["figure"],
        ]
        for q in data["questions"]
    ]
    encoded = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    fingerprint = hashlib.sha256(encoded).hexdigest()
    assert fingerprint == "d50ae80f795d9e2ec9b4a75b2cda196e49292f0d10246799bda404483dd92fcb"

    pool = exam.load_pool()
    offenders = [
        (qid, field)
        for qid, field, text in _exam_text_fields(pool)
        if any(quote in text for quote in CURLY_QUOTES)
    ]
    assert offenders == [], f"Curly quotes remain in {len(offenders)} exam fields"

    assert pool.get("T2A04").options["A"] == (
        'Say "break, break," then the other station\'s call sign, followed by your call sign'
    )
    assert pool.get("T2A09").options["A"] == '"CQ CQ" followed by the repeater\'s call sign'
    assert pool.get("T2B07").question == 'How can you join a digital repeater\'s "talkgroup"?'


def test_flagged_exam_unit_strings_do_not_break_new19():
    pool = exam.load_pool()
    actual = {(qid, letter): pool.get(qid).options[letter] for qid, letter in UNIT_CHOICES}
    assert actual == UNIT_CHOICES, "T1A06 D, T1B01 B/C, T1D12 B, and T3C10 C need no-break spaces"

    offenders = [
        (qid, letter)
        for (qid, letter), text in actual.items()
        if re.search(r"\d (?:MHz\b|p\.m\.|a\.m\.|centimeters\b|meters\b)", text)
    ]
    assert offenders == [], f"Breakable number-unit pairs remain in these options: {offenders}"


def test_exam_review_cards_show_the_normalised_text(tmp_path):
    review_choices = {
        "T5C08": "B",
        "T5D01": "A",
        "T5D02": "B",
        "T1C10": "A",
        "T2A04": "A",
        "T2A07": "B",
        "T2A09": "A",
        "T6B06": "A",
        "T8D04": "A",
        "T8D06": "A",
        "T1A06": "A",
        "T1D12": "B",
    }
    formula_cards = {qid for qid, _ in SQUARED_CHOICES}
    quote_cards = {"T2A04", "T2A07", "T2A09", "T6B06", "T8D04", "T8D06"}
    expected_choices = SQUARED_CHOICES | UNIT_CHOICES
    problems = []
    with _client(tmp_path) as client:
        for qid, choice in review_choices.items():
            response = client.get(f"/exam/review/{qid}?choice={choice}", follow_redirects=False)
            assert response.status_code == 200, f"Review for {qid}/{choice} must return HTTP 200"
            body = unescape(_exam_body_html(response.text))

            for (expected_id, _), expected in expected_choices.items():
                if expected_id == qid and expected not in body:
                    problems.append((qid, f"missing {expected!r}"))
            if qid in formula_cards:
                for fragment in ("I2 x", "E2 x", "I2 /", "E2 /"):
                    if fragment in body:
                        problems.append((qid, f"contains {fragment!r}"))
            if qid in quote_cards:
                for quote in CURLY_QUOTES:
                    if quote in body:
                        problems.append((qid, f"contains curly quote {quote!r}"))
            if qid == "T1C10":
                result = re.search(r'<p class="exam-result">(.*?)</p>', response.text, re.S)
                if result is None or "[97.5(a)]" not in unescape(result.group(1)):
                    problems.append((qid, "missing [97.5(a)] in the exam result"))

    assert problems == [], f"{len(problems)} review card text differences\n" + "\n".join(
        f"{qid}: {problem}" for qid, problem in problems
    )
