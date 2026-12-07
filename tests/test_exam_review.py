# ABOUTME: Tests for exam review wording, per-question study notes, and the diagram dialog.
# ABOUTME: Covers ED32 (feedback, study_note, commit-before-reveal) and D34 (dialog markup/CSS).

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser

import pytest

from sigint101 import exam
from tests.test_app import _client
from tests.test_templates import _css_decl, _exam_ctx, _render

T0A01_NOTE = (
    "A battery's terminals are its two connection points. Shorting them means joining "
    "them through a path with almost no resistance, so a very large current flows. "
    "Protection circuitry is built-in electronics that helps prevent that."
)
T2A10_NOTE = (
    "A band plan is a guide to which part of a band to use for each mode or activity, "
    "such as Morse code, voice or data. A net is an organized on-air meeting, usually "
    "at a set time and frequency."
)
T0A01_QUESTION = (
    "Which of the following is a safety hazard of a 12-volt storage battery that "
    "lacks internal protection circuitry?"
)
T2A10_QUESTION = "What is a band plan, beyond the privileges established by the FCC?"

_FORM = {"content-type": "application/x-www-form-urlencoded"}


def _normalise_space(text: str) -> str:
    return " ".join(text.split())


def _exam_result_text(html: str) -> str:
    match = re.search(r'<p class="exam-result">(.*?)</p>', html, re.S)
    assert match, 'expected <p class="exam-result"> on exam review page'
    without_refs = re.sub(
        r'<span class="exam-refs">.*?</span>', "", match.group(1), flags=re.S
    )
    return _normalise_space(unescape(without_refs))


def _exam_body_html(html: str) -> str:
    """Return the inner HTML of the card's .exam__body container."""
    start = re.search(r'<div class="exam__body"[^>]*>', html)
    assert start, "expected .exam__body container"
    depth = 1
    for tag in re.finditer(r"<(/?)div\b[^>]*>", html[start.end():]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return html[start.end():start.end() + tag.start()]
    raise AssertionError(".exam__body div is never closed")


def _assert_note_in_body_after_choices(html: str, expected: str) -> None:
    body = _exam_body_html(html)
    note_match = re.search(r'<p class="exam-note">(.*?)</p>', body, re.S)
    assert note_match, 'expected <p class="exam-note"> inside .exam__body'
    assert _normalise_space(unescape(note_match.group(1))) == expected
    choices = body.find("exam-chips--reviewed")
    assert choices != -1 and choices < note_match.start(), (
        "<p class=\"exam-note\"> must sit after the reviewed choices inside .exam__body"
    )
    foot_start = html.find('class="exam__foot')
    assert foot_start != -1
    assert "exam-note" not in html[foot_start:]


class _FigureDialogParser(HTMLParser):
    """Collect the diagram dialog's opener, overlay, images, Close keys and scripts."""

    def __init__(self):
        super().__init__()
        self.openers = []
        self.overlays = []
        self.images_in_overlay = []
        self.close_links = []
        self.scripts = []
        self._overlay_depth = 0
        self._a_depth = 0
        self._in_close = False
        self._close_text = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        classes = set(attr_map.get("class", "").split())
        if tag == "script" and attr_map.get("src"):
            self.scripts.append(attr_map["src"])
        if tag == "a" and "exam-figure__open" in classes:
            self.openers.append({"classes": classes, "href": attr_map.get("href")})
        if tag == "div" and "exam-figure" in classes and self._overlay_depth == 0:
            self.overlays.append(
                {
                    "id": attr_map.get("id"),
                    "role": attr_map.get("role"),
                    "aria-label": attr_map.get("aria-label"),
                }
            )
            self._overlay_depth = 1
            return
        if self._overlay_depth > 0:
            if tag == "div":
                self._overlay_depth += 1
            if tag == "a":
                self._a_depth += 1
                if "exam-figure__close" in classes:
                    self._in_close = True
                    self._close_text = []
                    self.close_links.append(
                        {
                            "classes": classes,
                            "href": attr_map.get("href"),
                            "text": "",
                        }
                    )
            if tag == "img":
                self.images_in_overlay.append(
                    {
                        "classes": classes,
                        "src": attr_map.get("src"),
                        "inside_link": self._a_depth > 0,
                    }
                )

    def handle_data(self, data):
        if self._in_close:
            self._close_text.append(data)

    def handle_endtag(self, tag):
        if self._overlay_depth > 0:
            if tag == "a" and self._a_depth > 0:
                if self._in_close:
                    self.close_links[-1]["text"] = _normalise_space(
                        "".join(self._close_text)
                    )
                    self._in_close = False
                self._a_depth -= 1
            elif tag == "div":
                self._overlay_depth -= 1


def test_study_note_returns_shipped_notes_and_leaves_pool_unchanged():
    assert exam.study_note("T0A01") == T0A01_NOTE
    assert exam.study_note("T2A10") == T2A10_NOTE
    assert exam.study_note("T1A01") is None

    pool = exam.load_pool()
    assert pool.verify() is True
    assert pool.get("T0A01").question == T0A01_QUESTION
    assert pool.get("T2A10").question == T2A10_QUESTION
    pool_raw = exam.POOL_PATH.read_text(encoding="utf-8")
    assert T0A01_NOTE not in pool_raw
    assert T2A10_NOTE not in pool_raw


def test_study_card_wrong_answer_reviews_with_new_wording_and_note_in_body(tmp_path):
    with _client(tmp_path) as client:
        unanswered = client.get("/exam")
        assert unanswered.status_code == 200
        assert "exam-note" not in unanswered.text

        posted = client.post(
            "/api/exam/answer?question_id=T0A01",
            data={"choice": "A"},
            headers=_FORM,
            follow_redirects=False,
        )
        assert posted.status_code == 303
        review = client.get(posted.headers["location"])
        assert review.status_code == 200
        assert _exam_result_text(review.text) == "Not quite. The answer is B."
        _assert_note_in_body_after_choices(review.text, T0A01_NOTE)

        # Practice-exam review route passes study_note too.
        client.app.state.exam_store.start_sim(["T0A01", "T2A10"])
        sim_unanswered = client.get("/exam/sim")
        assert sim_unanswered.status_code == 200
        assert "exam-note" not in sim_unanswered.text

        sim_posted = client.post(
            "/api/exam/sim/answer?question_id=T0A01",
            data={"choice": "A"},
            headers=_FORM,
            follow_redirects=False,
        )
        assert sim_posted.status_code == 303
        sim_review = client.get(sim_posted.headers["location"])
        assert sim_review.status_code == 200
        assert _exam_result_text(sim_review.text) == "Not quite. The answer is B."
        _assert_note_in_body_after_choices(sim_review.text, T0A01_NOTE)


def test_exam_templates_show_note_only_when_reviewed_and_use_new_wrong_wording():
    q = exam.load_pool().get("T0A01")

    unanswered_study = _render(
        "exam.html",
        **_exam_ctx(
            title="Exam Trainer",
            back_href="/",
            back_label="Home",
            question=q,
            reviewed=False,
            note=T0A01_NOTE,
        ),
    )
    assert "exam-note" not in unanswered_study
    assert T0A01_NOTE not in unescape(unanswered_study)

    unanswered_sim = _render(
        "exam_sim.html",
        **_exam_ctx(
            title="Practice Exam",
            back_href="/exam",
            back_label="Exam",
            question=q,
            reviewed=False,
            position=1,
            total=35,
            score=0,
            answered=0,
            pass_mark=26,
            note=T0A01_NOTE,
        ),
    )
    assert "exam-note" not in unanswered_sim
    assert T0A01_NOTE not in unescape(unanswered_sim)

    reviewed_sim = _render(
        "exam_sim.html",
        **_exam_ctx(
            title="Practice Exam",
            back_href="/exam",
            back_label="Exam",
            question=q,
            reviewed=True,
            chosen="A",
            correct=False,
            position=1,
            total=35,
            score=0,
            answered=1,
            pass_mark=26,
            next_href="/exam/sim",
            last=False,
            note=T0A01_NOTE,
        ),
    )
    assert _exam_result_text(reviewed_sim) == "Not quite. The answer is B."
    _assert_note_in_body_after_choices(reviewed_sim, T0A01_NOTE)

    reviewed_no_note = _render(
        "exam_sim.html",
        **_exam_ctx(
            title="Practice Exam",
            back_href="/exam",
            back_label="Exam",
            question=q,
            reviewed=True,
            chosen="A",
            correct=False,
            position=1,
            total=35,
            score=0,
            answered=1,
            pass_mark=26,
            next_href="/exam/sim",
            last=False,
            note=None,
        ),
    )
    assert "exam-note" not in reviewed_no_note


@pytest.mark.parametrize("template", ["exam.html", "exam_sim.html"])
def test_figure_dialog_separates_image_from_close_key_and_loads_script(template):
    q = exam.load_pool().get("T6C02")
    html = _render(
        template,
        **_exam_ctx(
            title="Exam",
            back_href="/",
            back_label="Home",
            question=q,
            reviewed=False,
            position=1,
            total=35,
            score=0,
            answered=0,
            pass_mark=26,
        ),
    )
    parser = _FigureDialogParser()
    parser.feed(html)

    assert len(parser.openers) == 1
    assert parser.openers[0]["href"] == "#figure-T-1"
    assert "btn" in parser.openers[0]["classes"]

    assert parser.overlays == [
        {"id": "figure-T-1", "role": "dialog", "aria-label": "Figure T-1"}
    ]
    assert len(parser.images_in_overlay) == 1
    assert parser.images_in_overlay[0]["src"] == "/static/exam/T-1.jpg"
    assert parser.images_in_overlay[0]["inside_link"] is False

    assert len(parser.close_links) == 1
    close = parser.close_links[0]
    assert close["href"] == "#"
    assert close["text"] == "Close diagram"
    assert "btn" in close["classes"]

    assert "exam-figure__bar" not in html
    assert "/static/exam-figure.js" in parser.scripts


def test_exam_figure_and_note_css_rules():
    assert _css_decl(".exam-figure", "z-index") == "50"
    assert _css_decl(".exam-figure__close", "height") == "72px"
    assert _css_decl(".exam-figure__close", "min-height") == "72px"
    assert _css_decl(".exam-note", "font-size") == "18px"
