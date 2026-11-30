# ABOUTME: Tests M5's 12-card law sort, additive progress storage, /api/sort, /law, and D16.
# ABOUTME: Verifies 12 cards (>=3 depends), every card cited, non-lockout completion, and /law.

from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.events import read_events
from sigint101.hardware import RadioProbe
from sigint101.law import LAW_CAUTION, LAW_SECTIONS
from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.progress import Progress

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK_M5 = REPO_ROOT / "lesson_packs" / "05-the-rules.yaml"


def _absent():
    return RadioProbe(False, "lsusb", "no RTL2832U on USB bus")


def _client(tmp_path):
    return TestClient(create_app(pack_dir=PACK_M5.parent, data_dir=tmp_path, probe=_absent))


# --- M5 12-card sort pack contract -------------------------------------------------------------


def test_m5_has_twelve_sort_cards_with_at_least_three_depends_and_every_card_cited():
    lesson = load_lesson_file(PACK_M5)
    assert lesson.stage_order == (*REQUIRED_STAGES["intro"], "check")
    assert lesson.sort is not None
    assert len(lesson.sort) == 12

    answers = [card["answer"] for card in lesson.sort]
    assert answers.count("depends") >= 3
    assert answers.count("legal") >= 3
    assert answers.count("illegal") >= 3

    keys = [card["key"] for card in lesson.sort]
    assert len(set(keys)) == 12
    for card in lesson.sort:
        assert card["text"].strip()
        assert card["why"].strip() and "\n" not in card["why"]
        assert card["cite"].strip() and "\n" not in card["cite"]
        # Every citation must name a real statutory, regulatory, or case authority.
        assert re.search(r"\b(?:USC|CFR|F\.3d)\b", card["cite"]), card


def test_m5_sort_carries_over_m15_pager_line_and_joffe_wifi_payload_line():
    lesson = load_lesson_file(PACK_M5)
    cards = lesson.sort

    pager = [c for c in cards if "pager" in c["text"].lower() or "pocsag" in c["text"].lower()]
    assert pager, "expected a card carrying over M15's pager words rule"
    assert pager[0]["answer"] == "illegal"
    assert "2510" in pager[0]["cite"] and "2511" in pager[0]["cite"]

    # F1 & F2: Joffe is no authority for legal listening. The aircraft card cites it for its
    # Depends branch, with a separate statute for Legal. The payload card names the court.
    joffe_cards = [c for c in cards if "joffe" in c["cite"].lower()]
    assert joffe_cards, "expected card carrying over Joffe v. Google Wi-Fi payload line"
    assert all("legal" not in ([c["answer"]] if isinstance(c["answer"], str) else c["answer"])
               for c in joffe_cards if c["key"] != "aircraft-am"), joffe_cards
    payload_card = next(c for c in joffe_cards if c["key"] == "open-wifi-payload")
    assert payload_card["answer"] == "illegal"
    assert "2510(16)" in payload_card["cite"]
    assert "2511(1)(a)" in payload_card["cite"]
    assert "746 F.3d 920" in payload_card["cite"]
    assert "9th Cir" in payload_card["cite"]
    assert "ninth circuit" in payload_card["why"].lower()
    assert "radio communication" in payload_card["why"].lower()

    # F1: wifi-beacons must not cite Joffe as authority making beacon surveys legal.
    beacon = next(c for c in cards if c["key"] == "wifi-beacons")
    assert "joffe" not in beacon["cite"].lower()

    # F9 & R3: 1 W needs certified/compliant gear (not the preset alone) under 15.247(b)(3).
    mesh = next(c for c in cards if c["key"] == "meshtastic-tx")
    assert "15.247(b)(3)" in mesh["why"] or "(b)(3)" in mesh["cite"]
    assert "(b)(3)" in mesh["cite"]
    assert re.search(r"\b(?:certified|compliant)\b", mesh["why"], re.I), mesh["why"]

    # R3: ham-tx-unlicensed must not over-generalize to "ham bands" (902-928 MHz is shared).
    ham = next(c for c in cards if c["key"] == "ham-tx-unlicensed")
    assert "ham bands" not in ham["why"].lower(), ham["why"]
    assert "amateur frequencies" not in ham["why"].lower(), ham["why"]
    assert re.search(r"\b(?:repeater|amateur station)\b", ham["why"], re.I), ham["why"]

    # Routine marine/aeronautical traffic sits under 18 USC 2511(2)(g)(ii)(IV), not (I) (distress).
    air_marine = [c for c in cards if c["key"] in ("aircraft-am", "adsb-ais")]
    assert len(air_marine) == 2
    assert all("2511(2)(g)(ii)(IV)" in c["cite"] for c in air_marine)


_EXCEPTION = r"\b(?:exempt\w*|exception|carve-out)\b"


def _check_aircraft_sort_claim(cite, why):
    branches = re.fullmatch(r"\s*Legal\s*[:—–-]\s*(.+?)\s*Depends\s*[:—–-]\s*(.+)\s*", why, re.I)
    assert branches, why
    legal, depends = branches.groups()
    assert re.search(r"\baeronautical\b", legal, re.I), why
    assert re.search(_EXCEPTION, legal, re.I), why
    if re.search(r"\bvoice\b", legal, re.I):
        assert re.search(r"\b(?:including|such as|ACARS)\b", legal, re.I), why
    assert not re.search(r"\b(?:only|solely)\b.*\bvoice\b|\bvoice\s+only\b", legal, re.I), why
    assert re.search(r"\bACARS\s+text\b", depends, re.I), why
    assert re.search(r"\bradio communications?\b", depends, re.I), why
    assert "?" in depends or re.search(r"\b(?:open|unsettled|unresolved)\b", depends, re.I), why
    assert "2511(2)(g)(ii)(IV)" in cite and "Joffe" in cite and "746 F.3d 920" in cite


def test_aircraft_sort_feedback_scopes_the_two_answers():
    lesson = load_lesson_file(PACK_M5)
    aircraft = next(card for card in lesson.sort if card["key"] == "aircraft-am")
    _check_aircraft_sort_claim(aircraft["cite"], aircraft["why"])


def _check_aircraft_explain_claim(explain):
    voice_claim = re.search(r"[^.!?]*\btower\s+voice\b[^.!?]*\.", explain, re.I)
    assert voice_claim and re.search(_EXCEPTION, voice_claim[0], re.I), explain
    text_claim = re.search(r"[^.!?]*\bACARS\s+text\b[^.!?]*[.!?]", explain, re.I)
    assert text_claim, explain
    assert text_claim[0].endswith("?") or re.search(
        r"\b(?:depends|may|might|could|open|uncertain|unsettled|unresolved)\b", text_claim[0], re.I
    ), explain


def test_m5_explain_distinguishes_tower_voice_from_open_status_of_acars_text():
    _check_aircraft_explain_claim(load_lesson_file(PACK_M5).stages["explain"])


_SCENARIO_STOPWORDS = frozenset(
    "a an the to of on in it is you your with no and or all now that until do for at by from "
    "without while this its any".split()
)


def _scenario_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))
            if w not in _SCENARIO_STOPWORDS}


def test_m5_no_sort_card_restates_the_scored_predict():
    # F7: the try comes before the predict and every tap shows its verdict at once, so a card that
    # is the predict's own scenario hands the learner the scored answer one screen early.
    lesson = load_lesson_file(PACK_M5)
    predict = lesson.stages["predict"]
    assert "repeater" in predict.lower(), "the predict's setting moved; update this guard"
    predict_words = _scenario_words(predict)
    for card in lesson.sort:
        words = _scenario_words(card["text"])
        assert not words & {"repeater", "repeaters"}, (card["key"], card["text"])
        shared = predict_words & words
        assert len(shared) <= 3, (card["key"], sorted(shared))

    # The unlicensed amateur transmit case stays in the deck, on its primary authorities.
    ham = next(c for c in lesson.sort if c["key"] == "ham-tx-unlicensed")
    assert ham["answer"] == "illegal"
    assert "47 USC 301" in ham["cite"] and "97.5(a)" in ham["cite"]
    raw = yaml.safe_load(PACK_M5.read_text(encoding="utf-8"))
    by_title = {s["title"].split(" — ")[0]: s["url"] for s in raw["sources"]}
    assert by_title["47 U.S.C. 301"].startswith("https://www.govinfo.gov/content/pkg/USCODE-")
    assert by_title["47 U.S.C. 301"].endswith("sec301.htm")
    assert by_title["47 CFR 97.5"].startswith("https://www.ecfr.gov/current/title-47/")
    assert by_title["47 CFR 97.5"].endswith("section-97.5")


def test_m5_stages_agree_with_twelve_card_sort():
    # F3: observe and explain must not refer to "the four" as if the learner only saw four.
    lesson = load_lesson_file(PACK_M5)
    assert "the four" not in lesson.stages["observe"].lower()
    assert "the four" not in lesson.stages["explain"].lower()


def test_m5_pack_cites_primary_sources_for_sort_authorities():
    raw = yaml.safe_load(PACK_M5.read_text(encoding="utf-8"))
    sources = [s for s in (raw.get("sources") or []) if isinstance(s, dict)]
    titles = [str(s.get("title", "")) for s in sources]
    urls = [str(s.get("url", "")) for s in sources]
    # F9: pin the citation text in sources, with official government URLs (never LII or dead
    # uscode.house.gov prelim paths), rather than hard-coding brittle URL paths.
    assert not any("law.cornell.edu" in u for u in urls), urls
    assert not any("uscode.house.gov" in u for u in urls), urls
    assert all(u.startswith("https://") for u in urls), urls
    for cite_text in (
        "18 U.S.C. 2510",
        "18 U.S.C. 2511",
        "47 U.S.C. 301",
        "47 U.S.C. 605",
        "47 CFR 15.121",
        "47 CFR 15.247",
        "47 CFR 15.249",
        "47 CFR 97.5",
        "47 CFR 95.305",
        "47 CFR 95.1705",
        "746 F.3d 920",
    ):
        assert any(cite_text in t for t in titles), (
            f"missing primary source entry citing {cite_text}: {titles}"
        )


def test_law_sections_joffe_and_part15_are_exact_to_primary_sources():
    # F1: Joffe section keeps only the amended 2510(16) radio-communication holding, affirms the
    # denial of Google's motion to dismiss ("it did not decide liability"), puts 2014 cert denial
    # before settlement, limits reach to the Ninth Circuit, and notes silence on beacons.
    joffe = next(s for s in LAW_SECTIONS if s.id == "joffe-wifi")
    low = joffe.summary.lower()
    assert "nor 'readily accessible" not in low
    assert not re.search(r"\bheld\b[^.?!]*readily accessible", low)
    assert "finding no liability" not in low
    assert "decided no liability" not in low
    assert "affirmed the denial" in low and "motion to dismiss" in low
    assert "it did not decide liability" in low
    assert "2014" in low and "settled" in low and low.index("2014") < low.index("settled")
    assert "radio communication" in low and "2510(16)" in joffe.summary
    assert "ninth circuit" in low
    assert "beacon" in low and ("never decided" in low or "nothing about" in low)
    assert "746 F.3d 920" in joffe.cite

    # F9: Part 15 section cites 15.247(b)(3) for the 1 W limit and uses official gov domains.
    part15 = next(s for s in LAW_SECTIONS if s.id == "part15-ism")
    assert "(b)(3)" in part15.cite and "15.247(b)(3)" in part15.summary
    assert not any("law.cornell.edu" in s.url for s in LAW_SECTIONS)
    assert not any("uscode.house.gov" in s.url for s in LAW_SECTIONS)
    assert all(
        any(host in s.url for host in ("govinfo.gov", "ecfr.gov", "uscourts.gov"))
        for s in LAW_SECTIONS
    )


# --- Additive sort_answers storage in progress.py ----------------------------------------------


def test_progress_sort_answers_table_stores_and_updates_without_breaking_existing_db(tmp_path):
    db = tmp_path / "progress.db"
    prog = Progress(db)
    assert prog.get_sort_answers(5) == {}
    prog.record_sort_answer(5, "aircraft-am", "illegal", correct=False)
    assert prog.get_sort_answers(5) == {"aircraft-am": {"choice": "illegal", "correct": False}}
    # Re-sorting updates in place (learning practice, never a lockout).
    prog.record_sort_answer(5, "aircraft-am", "legal", correct=True)
    prog.record_sort_answer(5, "pocsag-words", "illegal", correct=True)
    prog.close()

    reopened = Progress(db)
    assert reopened.get_sort_answers(5) == {
        "aircraft-am": {"choice": "legal", "correct": True},
        "pocsag-words": {"choice": "illegal", "correct": True},
    }
    with pytest.raises(ValueError, match="blank"):
        reopened.record_sort_answer(5, "", "legal", correct=True)
    with pytest.raises(ValueError, match="blank"):
        reopened.record_sort_answer(5, "aircraft-am", " ", correct=True)
    reopened.close()


# --- /api/sort route & D16 non-lockout completion ----------------------------------------------


def test_api_sort_records_answers_returns_feedback_and_validates_inputs(tmp_path):
    with _client(tmp_path) as client:
        ok = client.post(
            "/api/sort?lesson_id=5",
            json={"card": "pocsag-words", "choice": "illegal"},
            headers={"Accept": "application/json"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["recorded"] is True
        assert body["card"] == "pocsag-words"
        assert body["choice"] == "illegal"
        assert body["answer"] == "illegal"
        assert body["correct"] is True
        assert body["why"] and body["cite"]
        assert body["answered"] == 1 and body["score"] == 1 and body["total"] == 12

        bad_card = client.post("/api/sort?lesson_id=5", json={"card": "nope", "choice": "legal"})
        assert bad_card.status_code == 400
        bad_choice = client.post(
            "/api/sort?lesson_id=5", json={"card": "pocsag-words", "choice": "maybe"}
        )
        assert bad_choice.status_code == 400
        no_sort = client.post("/api/sort?lesson_id=1", json={"card": "x", "choice": "legal"})
        assert no_sort.status_code == 404

    events = [e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "sort_answer"]
    assert events and events[-1]["payload"]["card"] == "pocsag-words"


@pytest.mark.parametrize(("choice", "correct"), [
    ("depends", True), ("legal", True), ("illegal", False),
])
def test_api_sort_scores_the_aircraft_card_with_both_accepted_answers(tmp_path, choice, correct):
    with _client(tmp_path) as client:
        body = client.post(
            "/api/sort?lesson_id=5", json={"card": "aircraft-am", "choice": choice}
        ).json()
        assert body["recorded"] is True
        assert body["correct"] is correct
        assert (body["score"], body["answered"], body["total"]) == (int(correct), 1, 12)
        assert body["answer"] == ["legal", "depends"]


def test_old_aircraft_depends_choice_reaches_the_page_and_counts_in_the_server_tally(tmp_path):
    progress = Progress(tmp_path / "progress.db")
    progress.record_sort_answer(5, "aircraft-am", "depends", correct=False)
    progress.close()

    with _client(tmp_path) as client:
        html = client.get("/lesson/5").text
        saved = json.loads(re.search(r"data-sort-saved>(.*?)</script>", html).group(1))
        assert saved["aircraft-am"] == {"choice": "depends", "correct": False}

        body = client.post(
            "/api/sort?lesson_id=5", json={"card": "pocsag-words", "choice": "illegal"}
        ).json()
        assert body["correct"] is True
        assert (body["score"], body["answered"], body["total"]) == (2, 2, 12)

        refused = client.post(
            "/api/sort?lesson_id=5", json={"card": "unknown-card", "choice": "depends"}
        )
        assert refused.status_code == 400


@pytest.mark.parametrize("mode", ["none", "all_wrong", "all_right"])
def test_complete_works_with_any_sort_score_d16(tmp_path, mode):
    """D16: law is knowledge, never a lockout — Complete succeeds regardless of sort score."""
    lesson = load_lesson_file(PACK_M5)
    with _client(tmp_path) as client:
        if mode != "none":
            for card in lesson.sort:
                answer = card["answer"]
                accepted = [answer] if isinstance(answer, str) else answer
                wrong = next(key for key in ("legal", "illegal", "depends") if key not in accepted)
                choice = accepted[0] if mode == "all_right" else wrong
                resp = client.post(
                    "/api/sort?lesson_id=5",
                    json={"card": card["key"], "choice": choice},
                    headers={"Accept": "application/json"},
                )
                assert resp.status_code == 200
                assert resp.json()["correct"] is (mode == "all_right")
        pred = client.post(
            "/api/predict?lesson_id=5",
            data={"prediction": "illegal"},
            follow_redirects=False,
        )
        assert pred.status_code == 303
        assert lesson.check is not None
        wrong_check = next(c["key"] for c in lesson.check["choices"]
                           if c["key"] != lesson.check["answer"])
        check = client.post("/api/check?lesson_id=5", data={"choice": wrong_check},
                            follow_redirects=False)
        assert check.status_code == 303
        done = client.post("/api/complete?lesson_id=5")
        assert done.status_code == 200
        assert done.json() == {"completed": True, "lesson": 5}


# --- Lesson 5 try stage UI & /law reading view -------------------------------------------------


def test_lesson_5_try_stage_renders_card_sort_and_law_link_keyboard_free(tmp_path):
    lesson = load_lesson_file(PACK_M5)
    with _client(tmp_path) as client:
        html = client.get("/lesson/5").text
    assert 'data-sort-panel' in html
    assert lesson.stages["try"] in html_lib.unescape(html)
    assert 'data-sort-choice="legal"' in html
    assert 'data-sort-choice="illegal"' in html
    assert 'data-sort-choice="depends"' in html
    assert 'href="/law?back=/lesson/5"' in html
    assert "Show me the law" in html
    assert '/static/card-sort.js' in html
    # Keyboard-free: no text inputs anywhere on the lesson screen.
    assert 'type="text"' not in html
    assert "<textarea" not in html


def test_lesson_5_sort_head_carries_a_hidden_not_saved_mark(tmp_path):
    # F8.1: card-sort.js shows this mark when a save is refused or lost; it starts hidden.
    with _client(tmp_path) as client:
        html = client.get("/lesson/5").text
    mark = re.search(r"<[^>]*\bdata-sort-unsaved\b[^>]*>([^<]*)<", html)
    assert mark, "expected a [data-sort-unsaved] mark in the sort head"
    assert re.search(r"\bhidden\b", mark.group(0)), mark.group(0)
    assert "not saved" in mark.group(1).lower()


def test_lesson_5_law_link_is_the_hook_that_keeps_the_card_place(tmp_path):
    # card-sort.js keeps the current card only when the learner leaves through this link.
    with _client(tmp_path) as client:
        html = client.get("/lesson/5").text
    assert re.search(r'<a\b[^>]*href="/law\?back=/lesson/5"[^>]*\bdata-sort-law\b', html)


def _foot_controls(footer_html: str) -> list[tuple[str, str, str]]:
    """(opening tag, class attribute, visible label) for each button or link in a footer."""
    controls = []
    for m in re.finditer(r"<(button|a)\b([^>]*)>(.*?)</\1>", footer_html, re.S):
        attrs, label = m.group(2), html_lib.unescape(re.sub(r"<[^>]+>", "", m.group(3))).strip()
        cls = re.search(r'class="([^"]*)"', attrs)
        controls.append((m.group(0).split(">", 1)[0], cls.group(1) if cls else "", label))
    return controls


def _label_words(label: str) -> set[str]:
    return set(re.findall(r"[a-z]+", label.lower()))


def test_lesson_5_card_stepping_is_distinguishable_from_the_stage_buttons(tmp_path):
    # F10: the sort footer holds both the lesson's stage steps (Prev, Next step) and the deck's card
    # steps. They must differ by class and by label, so a mis-tap does not leave the sort.
    with _client(tmp_path) as client:
        html = client.get("/lesson/5").text
    foot = re.search(r'<footer class="[^"]*\bsort-foot\b[^"]*">(.*?)</footer>', html, re.S)
    assert foot, "expected the sort footer"
    controls = _foot_controls(foot.group(1))
    card = [c for c in controls if "data-sort-prev" in c[0] or "data-sort-next" in c[0]]
    stage = [c for c in controls if "data-nav=" in c[0] or "data-complete" in c[0]]
    assert len(card) == 2 and stage, controls

    card_classes = [set(c[1].split()) for c in card]
    stage_classes = [set(c[1].split()) for c in stage]
    assert all("sort-step__btn" in cls for cls in card_classes), card
    assert not any("sort-step__btn" in cls for cls in stage_classes), stage
    for cc in card_classes:
        for sc in stage_classes:
            assert not (cc & sc) - {"btn"}, (cc, sc)   # only the base .btn is shared

    for _, _, card_label in card:
        assert "card" in _label_words(card_label), card_label
        for _, _, stage_label in stage:
            shared = _label_words(card_label) & _label_words(stage_label)
            assert not shared, (card_label, stage_label)

    # The two card steps sit together in their own group, away from the stage buttons.
    group = re.search(r"<[^>]*\bdata-sort-step\b[^>]*>(.*?)</(?:div|span)>", foot.group(1), re.S)
    assert group and "data-sort-prev" in group.group(1) and "data-sort-next" in group.group(1)


def test_law_page_renders_every_authority_citation_caution_and_safe_back_link(tmp_path):
    with _client(tmp_path) as client:
        default_page = client.get("/law")
        assert default_page.status_code == 200
        html = default_page.text
        plain = html_lib.unescape(html)
        assert "the shape of the law, not legal advice; check your state" in plain.lower()
        assert "Specifics vary by country" in plain
        assert LAW_CAUTION in plain
        assert 'class="btn-back"' in html
        assert 'href="/"' in html
        for section in LAW_SECTIONS:
            assert section.title in plain
            assert section.cite in plain
            assert section.summary in plain

        from_m5 = client.get("/law?back=/lesson/5").text
        assert 'href="/lesson/5"' in from_m5

        # Never allow an external redirect in the Back link.
        unsafe = client.get("/law?back=https://evil.example/phish").text
        assert "evil.example" not in unsafe
        assert 'href="/"' in unsafe


def test_law_sections_include_unit4_subcarrier_and_part15_eavesdrop_and_render(tmp_path):
    """Slice 1b: /law includes wiretap-subcarrier (2510(16)(C)) and part15-eavesdrop (15.9)."""
    by_id = {sec.id: sec for sec in LAW_SECTIONS}
    assert "wiretap-subcarrier" in by_id
    assert "part15-eavesdrop" in by_id

    sub = by_id["wiretap-subcarrier"]
    assert "18 USC 2510(16)(C)" in sub.cite
    assert "govinfo.gov" in sub.url
    assert "subcarrier" in sub.summary.lower()
    assert "2511(2)(g)(ii)(I)" in sub.summary

    eaves = by_id["part15-eavesdrop"]
    assert "47 CFR 15.9" in eaves.cite
    assert "ecfr.gov" in eaves.url
    assert "private conversations" in eaves.summary.lower()
    assert "law enforcement" in eaves.summary.lower() or "law-enforcement" in eaves.summary.lower()

    with _client(tmp_path) as client:
        resp = client.get("/law")
        assert resp.status_code == 200
        plain = html_lib.unescape(resp.text)
        assert 'data-law-section="wiretap-subcarrier"' in resp.text
        assert 'data-law-section="part15-eavesdrop"' in resp.text
        assert sub.title in plain and sub.cite in plain and sub.summary in plain
        assert eaves.title in plain and eaves.cite in plain and eaves.summary in plain


def _check_wiretap_subcarrier_claim(cite: str, summary: str) -> None:
    """Guard the legal claims on the wiretap-subcarrier /law card."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", summary.strip()) if s.strip()]
    assert len(sentences) >= 2, "subcarrier card must separate 2510(16)(C) from 2511(2)(g)(ii)(I)"
    first, rest = sentences[0], " ".join(sentences[1:])

    # 18 USC 2510(16)(C) applies only with respect to a radio communication, and is definitional.
    assert re.search(r"\bradio\s+communications?\b", first, re.I), (
        "first sentence must limit 18 USC 2510(16)(C) to radio communications"
    )
    assert re.search(r"\bdefin\w*\b", first, re.I), (
        "first sentence must describe 18 USC 2510(16)(C) as a definition"
    )
    assert not re.search(
        r"\b(protect\w*|bar\w*|forbid\w*|prohibit\w*|outlaw\w*|illegal|unlawful)\b",
        first,
        re.I,
    ), "first sentence must not attribute substantive protection or prohibition to 2510(16)(C)"

    # Public-broadcast exception belongs in a separate sentence tied to 18 USC 2511(2)(g)(ii)(I).
    assert "2511(2)(g)(ii)(I)" in rest, (
        "public-broadcast exception must stay tied to 18 USC 2511(2)(g)(ii)(I) in its own sentence"
    )
    assert re.search(r"\bgeneral\s+public\b", rest, re.I)
    assert "2510(16)(C)" in cite and "2511(2)(g)(ii)(I)" in cite


def test_wiretap_subcarrier_card_limits_2510_16_c_to_radio_communications():
    """Round 2 Blocker 2: 2510(16)(C) card stays definitional; 2511(2)(g)(ii)(I) stays separate."""
    sub = next(sec for sec in LAW_SECTIONS if sec.id == "wiretap-subcarrier")
    _check_wiretap_subcarrier_claim(sub.cite, sub.summary)


def _check_service_aviation_marine_claim(cite: str, summary: str) -> None:
    """Guard every legal claim on the service-aviation-marine /law card."""
    sentences = [
        s.strip()
        for s in re.split(
            r"(?<=[.!?])(?<!\bv\.)(?<!\bInc\.)(?<!\bCir\.)\s+",
            summary.strip(),
        )
        if s.strip()
    ]
    assert len(sentences) >= 4, (
        "service-aviation-marine card must separate 2511(2)(g)(ii)(IV), the Joffe/2510(16) open "
        "question, 605(a), and Parts 87/80"
    )
    first, open_q, third, fourth = sentences[0], sentences[1], sentences[2], " ".join(sentences[3:])

    # Sentence 1: 18 USC 2511(2)(g)(ii)(IV) scope (Title 18 chapters 119/121 interception).
    assert "2511(2)(g)(ii)(IV)" in first
    assert re.search(r"\bchapter\s+119\b|\bwiretap\s+act\b", first, re.I)
    assert re.search(r"\bradio\s+communications?\b", first, re.I)
    assert re.search(r"\bmarine\b", first, re.I) and re.search(r"\baeronautical\b", first, re.I)
    assert not re.search(
        r"\b(divulg\w*|publish\w*|licens\w*|authoriz\w*\s+transmi\w*)\b", first, re.I
    ), "2511(2)(g)(ii)(IV) sentence must stay on interception, not divulgence or licensing"

    # Sentence 2: open question on non-auditory digital text citing amended Joffe and 2510(16).
    assert "2510(16)" in open_q and re.search(r"\bJoffe\b", open_q)
    assert re.search(r"\bpredominantly\s+auditory\b", open_q, re.I)
    assert re.search(r"\bunsettled\b|\bopen\b|\bundecided\b", open_q, re.I)
    assert re.search(r"\bno\s+court\b|\bnot\s+decided\b", open_q, re.I)
    assert not re.search(
        r"\bJoffe\s+(held|ruled|decided)\s+(that\s+)?ACARS\b", open_q, re.I
    ), "must not claim Joffe adjudicated ACARS"

    # Sentence 3: 47 USC 605(a) divulgence/publication/beneficial use + distress carve-out limit.
    assert "605(a)" in third
    assert re.search(r"\bunauthorized\b", third, re.I)
    assert re.search(r"\bdivulg\w*\b", third, re.I) and re.search(r"\bpublish\w*\b", third, re.I)
    assert re.search(r"\bfor\s+(his|one's|their|your)\s+own\s+benefit\b", third, re.I)
    assert re.search(r"\bbenefit\s+of\s+another\s+not\s+entitled\s+thereto\b", third, re.I)
    assert re.search(r"\bdistress\b", third, re.I)

    # Sentence 4: 47 CFR 87.18 and 80.13 govern station licensing, not passive reception.
    assert "87.18" in fourth and "80.13" in fourth
    assert re.search(r"\bstation\s+licens\w*\b", fourth, re.I)
    assert re.search(r"\bby\s+rule\b", fourth, re.I)
    assert re.search(r"\bnot\s+passive\s+reception\b|\bpassive\s+reception\b", fourth, re.I)

    assert "18 USC 2511(2)(g)(ii)(IV)" in cite
    assert "2510(16)" in cite and "Joffe" in cite
    assert "47 USC 605(a)" in cite
    assert "47 CFR 87.18" in cite and "80.13" in cite


def test_law_sections_include_unit5_service_aviation_marine_and_render(tmp_path):
    """Slice 2 (Unit 5): /law adds service-aviation-marine for ACARS and renders it."""
    by_id = {sec.id: sec for sec in LAW_SECTIONS}
    assert "service-aviation-marine" in by_id
    # Unused Unit 5 section remains absent.
    assert "service-lmr-paging" not in by_id

    sec = by_id["service-aviation-marine"]
    assert "govinfo.gov" in sec.url
    assert "sec2511" in sec.url
    _check_service_aviation_marine_claim(sec.cite, sec.summary)

    with _client(tmp_path) as client:
        resp = client.get("/law")
        assert resp.status_code == 200
        plain = html_lib.unescape(resp.text)
        assert 'data-law-section="service-aviation-marine"' in resp.text
        assert sec.title in plain and sec.cite in plain and sec.summary in plain


_PRECEDENT_CLAIM_RE = re.compile(
    r"\b("
    r"no\s+court\b|"
    r"never\s+(been\s+)?(decided|ruled|tested|adjudicated)\b|"
    r"not\s+(been\s+)?(decided|adjudicated)\s+by\s+(any\s+)?court\b|"
    r"untested\b|"
    r"no\s+(reported\s+)?(case|ruling|decision|opinion|precedent)\b|"
    r"without\s+precedent\b"
    r")",
    re.I,
)


def _check_mesh_encryption_claim(cite: str, summary: str) -> None:
    """Guard every legal claim on the mesh-encryption /law card against its cited sources."""
    assert not _PRECEDENT_CLAIM_RE.search(summary), (
        "mesh-encryption card must not assert unsupported claims about precedent "
        f"(e.g. 'no court has decided', 'untested'): {summary!r}"
    )

    sentences = [
        s.strip()
        for s in re.split(
            r"(?<=[.!?])(?<!\bv\.)(?<!\bInc\.)(?<!\bCir\.)\s+",
            summary.strip(),
        )
        if s.strip()
    ]
    assert len(sentences) >= 5, (
        "mesh-encryption card must separate 2511(1)(a)/(2)(g)(i), 2510(16)(A) definition, "
        "the Joffe/published-key inference and open question, 47 CFR 15.9, and 47 USC 605(a)"
    )
    s_wiretap, s_def, s_open, s_159, s_605 = (
        sentences[0],
        sentences[1],
        sentences[2],
        sentences[3],
        " ".join(sentences[4:]),
    )

    # Sentence 1: 18 USC 2511(1)(a) interception rule and 2511(2)(g)(i) configured-public exception.
    assert "2511(1)(a)" in s_wiretap and "2511(2)(g)(i)" in s_wiretap
    assert re.search(r"\belectronic\s+communications?\b", s_wiretap, re.I)
    assert re.search(r"\bconfigured\b", s_wiretap, re.I)
    assert re.search(r"\breadily\s+accessible\s+to\s+the\s+general\s+public\b", s_wiretap, re.I)
    assert not re.search(r"\b(divulg\w*|publish\w*|15\.9|605)\b", s_wiretap, re.I), (
        "2511 sentence must stay on Wiretap Act interception and public configuration"
    )

    # Sentence 2: 18 USC 2510(16)(A) is definitional and limited to radio communications.
    assert "2510(16)(A)" in s_def
    assert re.search(r"\bradio\s+communications?\b", s_def, re.I)
    assert re.search(r"\bscrambled\s+or\s+encrypted\b", s_def, re.I)
    assert re.search(r"\bdefin\w*\b", s_def, re.I)
    assert not re.search(
        r"\b(bar\w*|forbid\w*|prohibit\w*|outlaw\w*|illegal|unlawful)\b", s_def, re.I
    ), "2510(16)(A) sentence must stay definitional rather than attributing a standalone ban"

    # Sentence 3: what amended Joffe decided (Wi-Fi payloads under 2510(16)), applying it to mesh
    # text is an inference, and the separate 2510(16)(A) question for software-published-key AES.
    assert "2510(16)" in s_open and "2510(16)(A)" in s_open and re.search(r"\bJoffe\b", s_open)
    assert re.search(r"\bWi-Fi\s+payloads?\b", s_open, re.I)
    assert re.search(r"\bpredominantly\s+auditory\b", s_open, re.I)
    assert re.search(r"\binference\b|\banalogy\b", s_open, re.I), (
        "must frame applying Joffe's Wi-Fi reasoning to mesh text as an inference"
    )
    assert re.search(r"\bpublished\b", s_open, re.I) and re.search(r"\bAES\b", s_open)
    assert re.search(r"\bscrambled\s+or\s+encrypted\b", s_open, re.I)
    assert re.search(r"\bseparate\b|\bdistinct\b", s_open, re.I)
    assert re.search(r"\bopen\b|\bquestion\b|\bunsettled\b", s_open, re.I)
    assert not re.search(
        r"\bJoffe\s+(held|ruled|decided)\s+(that\s+)?(mesh|Meshtastic|LoRa)\b", s_open, re.I
    ), "must not claim Joffe adjudicated mesh traffic"

    # Sentence 4: 47 CFR 15.9 turns on using a Part 15 device to overhear/record private
    # conversations without all-parties authorization (with the law-enforcement carve-out).
    assert "15.9" in s_159
    assert re.search(r"\bPart\s+15\b", s_159, re.I)
    assert re.search(r"\boverhear\w*\b", s_159, re.I) and re.search(r"\brecord\w*\b", s_159, re.I)
    assert re.search(r"\bprivate\s+conversations?\b", s_159, re.I)
    assert re.search(r"\blaw[- ]enforcement\b", s_159, re.I)
    assert re.search(r"\ball\s+(of\s+the\s+)?parties\b", s_159, re.I)
    assert re.search(r"\bturns\s+on\b|\bdepends\s+on\b", s_159, re.I), (
        "15.9 sentence must state what applying 15.9 to default-channel mesh text turns on"
    )

    # Sentence 5: 47 USC 605(a) divulgence/publication/beneficial-use scope separate from reception.
    assert "605(a)" in s_605
    assert re.search(r"\bunauthorized\b", s_605, re.I)
    assert re.search(r"\bnonpublic\b|\bgeneral\s+public\b", s_605, re.I)
    assert re.search(r"\bdivulg\w*\b", s_605, re.I) and re.search(r"\bpublish\w*\b", s_605, re.I)
    assert re.search(r"\bfor\s+(his|one's|their|your)\s+own\s+benefit\b", s_605, re.I)
    assert re.search(r"\bbenefit\s+of\s+another\s+not\s+entitled\s+thereto\b", s_605, re.I)
    assert re.search(r"\bpassive\b|\bmere\b", s_605, re.I)

    assert "2511(1)(a)" in cite and "2511(2)(g)(i)" in cite and "2510(16)(A)" in cite
    assert "Joffe" in cite
    assert "47 CFR 15.9" in cite
    assert "47 USC 605(a)" in cite


def test_mesh_encryption_card_drops_precedent_claims_and_scopes_joffe_and_15_9():
    """Round 2 Fix: mesh-encryption card makes no precedent claims; scopes Joffe and 47 CFR 15.9."""
    sec = next(sec for sec in LAW_SECTIONS if sec.id == "mesh-encryption")
    _check_mesh_encryption_claim(sec.cite, sec.summary)


def test_law_sections_include_unit9_mesh_encryption_and_render(tmp_path):
    """Slice 2 (Unit 9): /law includes mesh-encryption for Unit 9 and renders it."""
    by_id = {sec.id: sec for sec in LAW_SECTIONS}
    assert "mesh-encryption" in by_id
    # Unused Unit 5 section remains absent.
    assert "service-lmr-paging" not in by_id

    sec = by_id["mesh-encryption"]
    assert "govinfo.gov" in sec.url
    assert "sec2510" in sec.url
    _check_mesh_encryption_claim(sec.cite, sec.summary)

    with _client(tmp_path) as client:
        resp = client.get("/law")
        assert resp.status_code == 200
        plain = html_lib.unescape(resp.text)
        assert 'data-law-section="mesh-encryption"' in resp.text
        assert sec.title in plain and sec.cite in plain and sec.summary in plain


def _check_allocations_2106_claim(cite: str, summary: str) -> None:
    """Guard the allocations-2106 /law card: band/service allocation only, not reception law."""
    assert "47 CFR 2.106" in cite
    assert re.search(r"\bNTIA\b", cite)

    # Must describe band/service allocation under 47 CFR 2.106 (Federal/NTIA and non-Federal/FCC).
    assert "2.106" in summary
    assert re.search(r"\bNTIA\b", summary)
    assert re.search(r"\bFCC\b", summary)
    assert re.search(r"\ballocat\w*\b", summary, re.I)
    assert re.search(r"\b(frequency\s+bands?|bands?)\b", summary, re.I)
    assert re.search(r"\bfederal\b", summary, re.I) and re.search(
        r"\bnon-federal\b", summary, re.I
    )

    sentences = [
        s.strip()
        for s in re.split(r"(?<=[.!?])(?<!\bch\.)\s+", summary.strip())
        if s.strip()
    ]
    # Must state clearly in a sentence that 47 CFR 2.106 / NTIA do not decide reception lawfulness.
    assert any(
        re.search(
            r"\b(neither|does\s+not|do\s+not|not|never)\b.*"
            r"\b(decid\w*|govern\w*|determin\w*|establish\w*|answer\w*|set\w*|make\w*)\b.*"
            r"\b(receiv\w*|reception|listen\w*|decod\w*)\b.*"
            r"\b(law\w*|legal\w*)\b"
            r"|"
            r"\b(not|never)\b.*\breception\s+lawfulness\b",
            sent,
            re.I,
        )
        for sent in sentences
    ), f"allocations-2106 must state it does not decide reception lawfulness: {summary!r}"

    # Reject false claims that the allocation table authorizes, forbids, or governs reception law.
    for sent in sentences:
        if re.search(r"\b(neither|does\s+not|do\s+not|not|never)\b", sent, re.I):
            continue
        assert not re.search(
            r"\b(2\.106|allocation\s+table|NTIA\s+table)\b.*"
            r"\b(authoriz\w*|permit\w*|allow\w*|forbid\w*|prohibit\w*|bar\w*|make\w*|govern\w*)\b.*"
            r"\b(receiv\w*|reception|listen\w*|decod\w*)\b",
            sent,
            re.I,
        ), f"allocations-2106 must not claim the allocation table governs reception law: {sent!r}"


def test_law_sections_include_capstone_allocations_2106_and_render(tmp_path):
    """Slice 3 (Capstone): /law includes allocations-2106 context section and renders it."""
    by_id = {sec.id: sec for sec in LAW_SECTIONS}
    assert "allocations-2106" in by_id

    sec = by_id["allocations-2106"]
    assert sec.url == "https://www.ecfr.gov/current/title-47/section-2.106"
    _check_allocations_2106_claim(sec.cite, sec.summary)

    with _client(tmp_path) as client:
        resp = client.get("/law")
        assert resp.status_code == 200
        plain = html_lib.unescape(resp.text)
        assert 'data-law-section="allocations-2106"' in resp.text
        assert sec.title in plain and sec.cite in plain and sec.summary in plain


def _check_wiretap_amateur_claim(cite: str, summary: str) -> None:
    """Guard every legal claim on the wiretap-amateur /law card against its cited sources."""
    assert not _PRECEDENT_CLAIM_RE.search(summary), (
        "wiretap-amateur card must not assert unsupported claims about precedent: "
        f"{summary!r}"
    )

    sentences = [
        s.strip()
        for s in re.split(
            r"(?<=[.!?])(?<!\bv\.)(?<!\bInc\.)(?<!\bCir\.)\s+",
            summary.strip(),
        )
        if s.strip()
    ]
    assert len(sentences) >= 4, (
        "wiretap-amateur card must separate 2511(2)(g)(ii)(III), the Joffe/2510(16) inference "
        "and 2511(2)(g)(i) open question, 47 USC 605(a), and FCC Part 97 operation rules"
    )
    s_wiretap, s_joffe, s_605, s_part97 = (
        sentences[0],
        sentences[1],
        sentences[2],
        " ".join(sentences[3:]),
    )

    # Sentence 1: 18 USC 2511(2)(g)(ii)(III) scope (Title 18 chapters 119/121 interception).
    assert "2511(2)(g)(ii)(III)" in s_wiretap
    assert re.search(r"\bchapter\s+119\b|\bwiretap\s+act\b", s_wiretap, re.I)
    assert re.search(r"\bradio\s+communications?\b", s_wiretap, re.I)
    assert re.search(r"\bauthorized\s+frequency\b", s_wiretap, re.I)
    assert re.search(r"\bamateur\b", s_wiretap, re.I)
    assert re.search(r"\bcitizens\s+band\b", s_wiretap, re.I)
    assert re.search(r"\bgeneral\s+mobile\s+radio\b", s_wiretap, re.I)
    assert not re.search(
        r"\b(divulg\w*|publish\w*|licens\w*|authoriz\w*\s+transmi\w*)\b", s_wiretap, re.I
    ), "2511(2)(g)(ii)(III) sentence must stay on interception, not divulgence or licensing"

    # Sentence 2: what amended Joffe decided (Wi-Fi payloads under 2510(16)), noting television's
    # visual component and 2511(2)(g)(ii)(III); applying it to amateur SSTV images is an inference.
    assert "2510(16)" in s_joffe and re.search(r"\bJoffe\b", s_joffe)
    assert re.search(r"\bWi-Fi\s+payloads?\b", s_joffe, re.I)
    assert re.search(r"\bpredominantly\s+auditory\b", s_joffe, re.I)
    assert re.search(r"\btelevision\b|\bvisual\b", s_joffe, re.I)
    assert re.search(r"\binference\b|\banalogy\b", s_joffe, re.I)
    assert "2511(2)(g)(i)" in s_joffe
    assert not re.search(
        r"\b(held|ruled|decided)\s+(that\s+)?(an?\s+)?(amateur\s+)?(SSTV|amateur\s+images?)\b",
        s_joffe,
        re.I,
    ), "must not claim Joffe adjudicated SSTV or amateur images"

    # Sentence 3: 47 USC 605(a) unauthorized divulgence/publication/beneficial-use qualifiers and
    # express carve-out for amateur radio station operators and citizens band radio operators.
    assert "605(a)" in s_605
    assert re.search(r"\bunauthorized\b", s_605, re.I)
    assert re.search(r"\bdivulg\w*\b", s_605, re.I) and re.search(r"\bpublish\w*\b", s_605, re.I)
    assert re.search(r"\bfor\s+(his|one's|their|your)\s+own\s+benefit\b", s_605, re.I)
    assert re.search(r"\bbenefit\s+of\s+another\s+not\s+entitled\s+thereto\b", s_605, re.I)
    assert re.search(r"\bamateur\s+radio\s+station\s+operator\b", s_605, re.I)
    assert re.search(r"\bcitizens\s+band\s+radio\s+operator\b", s_605, re.I)

    # Sentence 4: FCC Part 97 governs amateur station licensing and transmission, not reception.
    # 47 CFR 97.5(a) requires physical control by a person named in an amateur [station] license
    # grant or authorized by 97.107 before transmitting; "control operator" belongs to 97.7.
    assert "97.5(a)" in s_part97
    assert "97.107" in s_part97
    if "97.7" not in s_part97:
        assert not re.search(r"\bcontrol[-\s]+operator\b", s_part97, re.I), (
            f"97.5(a) must not be credited with 97.7's control-operator rule: {s_part97!r}"
        )
    assert re.search(r"\bphysical\s+control\b", s_part97, re.I), (
        f"97.5(a) claim must state physical control: {s_part97!r}"
    )
    assert re.search(
        r"\b(?:person|someone)\s+named\s+(?:in|on)\s+an?\s+amateur(?:\s+station)?\s+"
        r"licen[cs]e\s+grant\b",
        s_part97,
        re.I,
    ), f"97.5(a) claim must name a person in an amateur license grant: {s_part97!r}"
    assert re.search(r"\b(authorized|reciprocal)\b", s_part97, re.I)
    assert re.search(r"\btransmit\w*\b", s_part97, re.I)
    assert "97.301" in s_part97 and "97.305" in s_part97
    assert "97.207" in s_part97 and re.search(r"435[\u2013-]438\s*MHz", s_part97)
    assert re.search(r"\bnot\s+passive\s+reception\b", s_part97, re.I)

    assert "18 USC 2511(2)(g)(ii)(III)" in cite
    assert "2511(2)(g)(i)" in cite and "2510(16)" in cite
    assert "Joffe" in cite
    assert "47 USC 605(a)" in cite
    assert "47 CFR 97.5(a)" in cite and "97.207" in cite


def test_law_sections_include_unit8_wiretap_amateur_and_render(tmp_path):
    """Slice 2b (Unit 8): /law adds wiretap-amateur for SSTV and renders it."""
    by_id = {sec.id: sec for sec in LAW_SECTIONS}
    assert "wiretap-amateur" in by_id
    # Unused Unit 5 section remains absent.
    assert "service-lmr-paging" not in by_id

    sec = by_id["wiretap-amateur"]
    assert "govinfo.gov" in sec.url
    assert "sec2511" in sec.url
    _check_wiretap_amateur_claim(sec.cite, sec.summary)

    with _client(tmp_path) as client:
        resp = client.get("/law")
        assert resp.status_code == 200
        plain = html_lib.unescape(resp.text)
        assert 'data-law-section="wiretap-amateur"' in resp.text
        assert sec.title in plain and sec.cite in plain and sec.summary in plain
