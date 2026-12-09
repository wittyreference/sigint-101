# ABOUTME: Guards Side by Side With the Recon's separate SDR view and optional network handoff.
# ABOUTME: Walks Unit 15's real stage and completion routes with and without a prediction.

import re

import pytest

from sigint101.events import read_events
from sigint101.lessons import load_lesson_file
from sigint101.rayhunter import MANIFEST_PATH
from tests.test_lesson_m19 import _orbic_talks, _sentences
from tests.test_lesson_m65 import (
    CONSOLIDATION_STAGES,
    INTRO_STAGES,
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
from tests.test_templates import _grid_tiles, _section

PACK = ORBIC_PACKS[68]


def _separate_reads_and_radios(fields):
    for text in fields:
        for sentence in _sentences(_plain(text)):
            if re.search(r"\b(?:cannot|can't|does not|doesn't|never|not|no)\b", sentence, re.I):
                continue
            if re.search(r"\b(?:Rayhunter|panel|Tower clues|answering)\b.{0,38}"
                         r"\b(?:retunes?|claims?|pauses?|releases?|ties up|locks?)\b.{0,30}"
                         r"\b(?:SDR|radio|receiver)\b", sentence, re.I):
                return False
            if re.search(r"\b(?:SDR|radio|receiver)\b.{0,30}"
                         r"\b(?:stops?|pauses?|retunes?|switches to 4G)\b.{0,25}"
                         r"\b(?:Rayhunter|panel|Tower clues|connect\w*)\b", sentence, re.I):
                # Prediction chips can name a wrong outcome, but not assert it as a fact.
                return False
            if re.search(r"\b(?:new|fresh|latest|just logged)\b.{0,24}\b(?:log|warning|entry)\w*\b"
                         r".{0,36}\b(?:means?|proves?|shows?|confirms?)\b.{0,38}"
                         r"\b(?:new|fresh|current|just happened|live RF)\b", sentence, re.I):
                return False
    return True


def test_m68_pack_is_a_valid_consolidation_lesson():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=68, slug="orbic-with-recon", live=True,
                          order=CONSOLIDATION_STAGES)
    assert lesson.title == "Side by Side With the Recon"


def test_m68_teaches_sdr_independence_and_observe_checks_band_sweep():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_key(lesson, "sdr-free", 1)
    _assert_cues(lesson.stages["observe"], r"Operator mode", r"Band sweep",
                 r"\bwhile\b.{0,22}\bOrbic\b.{0,16}\brecord\w*")
    explain = lesson.stages["explain"]
    _assert_cues(explain, r"^It keeps running, and the Recon still receives other signals\.",
                 r"Band sweep", r"Tower clues", r"\b(?:separate|one view at a time)\b",
                 r"(?:SDR|receiver).{0,35}\b(?:free|available|independent)\b|"
                 r"\b(?:free|available|independent)\b.{0,30}\b(?:SDR|receiver)\b")
    assert any(_orbic_talks(s) and re.search(r"\bonly\b", s, re.I)
               for s in _sentences(_plain(explain)))
    assert _separate_reads_and_radios(_prose(lesson))
    assert not _separate_reads_and_radios(["The answering Rayhunter panel pauses the SDR."])
    assert not _separate_reads_and_radios(["The SDR retunes when the panel connects."])
    assert _separate_reads_and_radios([
        "An answering panel leaves the SDR available to sweep another band.",
        "Rayhunter never retunes the built-in receiver.",
    ])


def test_m68_states_exact_exit_path_switch_back_and_rack_log_honesty():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    operate = lesson.stages["operate"]
    _assert_cues(operate, r"(?:Not paired|No (?:Orbic|hotspot|connection)).{0,30}Next step",
                 r"Next step.*Unit 15.*\bHome\b.*Exit SIGINT 101.*Tap again"
                 r".*Wi-?Fi.*reopen.*(?:lesson|tile)")
    explain = lesson.stages["explain"]
    _assert_cues(explain, r"\bthis Recon\b", r"(?:own|its) battery|separate (?:wall )?charger",
                 r"\b(?:no|without|offline|loses?)\b.{0,19}\binternet\b|\binternet\b.{0,17}"
                 r"\b(?:unavailable|offline)\b", r"(?:switch|return|rejoin).{0,38}usual Wi-?Fi",
                 r"\bLOG\b", r"\bfirst\b.{0,20}\b(?:read|seen|sees|reads)\b|"
                 r"\b(?:read|seen|sees|reads)\b.{0,16}\bfirst\b",
                 r"\b(?:earlier|old|last|previous|prior)\s+recording\b",
                 r"\b(?:local(?:ly)?|here)\b.{0,24}\b(?:time|log\w*|read)\b|"
                 r"\b(?:time|log\w*|read)\b.{0,24}\b(?:local(?:ly)?|here)\b",
                 r"\bno Logbook badge\b|\b(?:does not|doesn't|never)\b.{0,18}\bLogbook badge\b")
    assert _separate_reads_and_radios(_prose(lesson))
    assert not _separate_reads_and_radios(["A new LOG entry proves there was fresh RF."])
    assert _separate_reads_and_radios([
        "A new LOG entry does not prove a new radio event.",
        "The LOG time is when this Recon first read the warning, even on an older recording.",
    ])


def test_m68_uses_rayhunter_panel_and_orbic_badge(tmp_path):
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=68, slug="orbic-with-recon", live=True,
                          order=CONSOLIDATION_STAGES)
    with _lesson_client(tmp_path) as client:
        page = client.get("/lesson/68")
        assert page.status_code == 200
        for stage in ("operate", "observe"):
            _assert_live_stage(page.text, stage)
        unit = client.get("/unit/15")
        assert unit.status_code == 200
        tile = next((inner for tag, inner in _grid_tiles(unit.text) if 'href="/lesson/68"' in tag),
                    None)
        assert tile is not None and '<span class="tile__need">Orbic</span>' in tile


def test_m68_avoids_lockout_wording_in_chips_and_copy():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_copy_boundaries(lesson)
    for text in _prose(lesson):
        assert not re.search(r"\b(?:you must|you cannot|forbidden|locked|all[- ]clear)\b", text,
                             re.I), text
    _assert_cues(lesson.stages["operate"], r"(?:not paired|unpaired|no Orbic).{0,36}Next step")


@pytest.mark.parametrize("lid", [65, 66, 67, 68, 69])
def test_orbic_lessons_complete_offline_without_pairing_or_prediction(tmp_path, lid):
    order = CONSOLIDATION_STAGES if lid == 68 else INTRO_STAGES
    live_stages = {65: {"demo", "try", "observe"}, 66: {"demo", "try", "observe"},
                   68: {"operate", "observe"}}.get(lid, set())
    key = {65: "p-and-r", 66: "paused-now", 67: "nothing-either",
           68: "sdr-free", 69: "keep-copy"}[lid]

    for predict in (False, True):
        calls = []

        def fetch(url, timeout):
            calls.append(url)
            raise OSError("synthetic unavailable Orbic")

        learner = tmp_path / ("predicted" if predict else "skipped")
        with _lesson_client(learner, fetch=fetch) as client:
            path = f"/lesson/{lid}"
            stage_url = f"/api/stage?lesson_id={lid}"
            first = client.get(path)
            assert first.status_code == 200

            for n, stage in enumerate(order):
                page = client.get(path)
                assert page.status_code == 200
                assert 'class="btn-back" href="/unit/15"' in page.text
                assert not _section(page.text, "check")
                section = _section(page.text, stage)
                assert section and " hidden" not in section.split(">", 1)[0], stage
                for direction, expected in (("prev", n > 0), ("next", stage != "explain")):
                    control = re.search(rf'<button\b[^>]*\bdata-nav="{direction}"[^>]*>', section)
                    assert (control is not None) == expected, (stage, direction)
                    if control is not None:
                        assert " disabled" not in control[0], (stage, direction)
                assert ("data-rayhunter-panel" in section) == (stage in live_stages)
                assert 'class="waterfall"' not in page.text
                assert not re.search(r'<textarea|<input\b(?![^>]*\btype="(?:hidden|radio)")',
                                     section)
                if stage in live_stages:
                    panel = _assert_live_stage(page.text, stage)
                    assert "data-rayhunter-empty" in panel
                    poll = client.get("/api/rayhunter?limit=20")
                    assert poll.status_code == 503
                    body = poll.json()
                    assert body.get("available") is False and body.get("reason")
                    assert body.get("next_step") == "Check the Orbic's power and Wi-Fi."
                if stage == "predict":
                    assert section.count('type="radio" name="prediction"') == 3
                    assert f'value="{key}"' in section
                    if predict:
                        answer = client.post(f"/api/predict?lesson_id={lid}",
                                             data={"prediction": key}, follow_redirects=False)
                        assert answer.status_code == 303 and answer.headers["location"] == path
                if n + 1 < len(order):
                    nxt = order[n + 1]
                    step = client.post(stage_url, json={"stage": nxt})
                    assert step.status_code == 200 and step.json().get("stage") == nxt

            assert "Complete lesson" in section and "data-complete" in section
            complete_button = re.search(r'<button\b[^>]*\bdata-complete\b[^>]*>', section)
            assert complete_button is not None and " disabled" not in complete_button[0]
            prev = client.post(stage_url, json={"stage": order[-2]})
            assert prev.status_code == 200 and prev.json().get("stage") == order[-2]
            back = client.get(path)
            assert back.status_code == 200
            assert " hidden" not in _section(back.text, order[-2]).split(">", 1)[0]
            assert client.post(stage_url, json={"stage": "explain"}).status_code == 200
            complete = client.post(f"/api/complete?lesson_id={lid}")
            assert complete.status_code == 200 and complete.json().get("completed") is True
            if not live_stages:
                assert "data-rayhunter-panel" not in first.text
            assert len(calls) == len(live_stages)
            assert all(url.endswith(MANIFEST_PATH) for url in calls)

        events = read_events(learner / "events.jsonl")
        assert not any(e["kind"] == "reception" for e in events)
        predictions = [e["payload"] for e in events if e["kind"] == "prediction"]
        assert len(predictions) == int(predict)
        if predict:
            assert predictions[0]["correct"] is True and predictions[0]["after_reveal"] is False
        assert [e["payload"] for e in events if e["kind"] == "completed"] == [
            {"lesson": lid, "predicted": predict}
        ]
