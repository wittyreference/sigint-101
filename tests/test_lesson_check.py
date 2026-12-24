# ABOUTME: The post-lesson check: an optional scored stage after explain posing one new situation on
# ABOUTME: the lesson's concept — its loader rules, the stored answer, the route, and the screen.

import re
import sqlite3
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.events import read_events
from sigint101.hardware import RadioProbe
from sigint101.lessons import LessonError, load_lessons, parse_lesson
from sigint101.progress import Progress
from tests.test_templates import APP_CSS, THEMES, _contrast, _theme_tokens

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"

CHECK = {
    "prompt": "One stripe is twice as wide as its neighbours. Likeliest reason?",
    "choices": [
        {"key": "power", "label": "Twice the power", "why": "WHY_POWER more power is brightness."},
        {"key": "hd", "label": "HD sidebands", "why": "WHY_HD digital sidebands flank it."},
        {"key": "two", "label": "Two stations", "why": "WHY_TWO two would show two cores."},
    ],
    "answer": "hd",
}


def _pack(**overrides) -> dict:
    """A six-stage intro pack in Unit 1, with a check unless overridden."""
    data = {
        "id": 3,
        "slug": "check-fixture",
        "title": "Check Fixture",
        "type": "intro",
        "concept": "CONCEPT_marker width names the kind of signal",
        "hardware": [],
        "stages": {
            "frame": "FRAME_marker", "demo": "DEMO_marker", "try": "TRY_marker",
            "predict": "PREDICT_marker which way?", "observe": "OBSERVE_marker",
            "explain": "EXPLAIN_marker",
        },
        "choices": [{"key": "a", "label": "Wider"}, {"key": "b", "label": "Narrower"},
                    {"key": "c", "label": "Same"}],
        "answer": ["c"],
        "verdict": "VERDICT_marker same slice.",
        "check": CHECK,
    }
    data.update(overrides)
    return data


def _check(**overrides) -> dict:
    return {**CHECK, **overrides}


# --- the loader ---------------------------------------------------------------------------------

def test_a_pack_without_a_check_walks_exactly_as_before():
    lesson = parse_lesson(_pack(check=None))
    assert lesson.check is None
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    assert lesson.sealed_stages == ("observe", "explain")


def test_a_check_is_the_last_stage_and_sits_behind_the_predict_gate():
    lesson = parse_lesson(_pack())
    assert lesson.stage_order[-2:] == ("explain", "check")
    assert lesson.sealed_stages == ("observe", "explain", "check")


def test_a_consolidation_pack_takes_a_check_too():
    data = _pack(type="consolidation")
    data["stages"] = {"predict": "p", "operate": "o", "observe": "b", "explain": "e"}
    assert parse_lesson(data).stage_order[-1] == "check"


def test_the_check_parses_onto_the_lesson():
    check = parse_lesson(_pack()).check
    assert check["prompt"] == CHECK["prompt"]
    assert check["answer"] == "hd"
    assert check["choices"][1] == {"key": "hd", "label": "HD sidebands",
                                   "why": "WHY_HD digital sidebands flank it."}


def test_the_check_rides_the_reveal_before_and_after_prediction():
    lesson = parse_lesson(_pack())
    unpredicted = lesson.reveal(prediction_committed=False)
    assert unpredicted["predicted"] is False
    assert unpredicted["check"]["answer"] == "hd"
    assert unpredicted["stages"] == {"observe": "OBSERVE_marker", "explain": "EXPLAIN_marker"}
    revealed = lesson.reveal(prediction_committed=True)
    assert revealed["predicted"] is True
    assert revealed["check"]["answer"] == "hd"


@pytest.mark.parametrize("check, complaint", [
    ("not a mapping", "mapping"),
    (_check(prompt=""), "prompt"),
    (_check(choices=CHECK["choices"][:1]), "two"),
    (_check(choices=[*CHECK["choices"][:2], {"key": "two", "label": "Two stations"}]), "why"),
    (_check(choices=[*CHECK["choices"][:2], {"key": "two", "label": "", "why": "w"}]), "label"),
    (_check(choices=[*CHECK["choices"][:2],
                     {"key": "two", "label": "Two", "why": "one\ntwo"}]), "one line"),
    (_check(answer="wide"), "not one of its choice keys"),
    (_check(answer=["hd"]), "single key"),
    (_check(answer=""), "answer"),
    (_check(choices=[*CHECK["choices"][:2], {"key": False, "label": "No", "why": "w"}]), "quote"),
])
def test_a_half_authored_check_is_refused(check, complaint):
    with pytest.raises(LessonError, match=complaint):
        parse_lesson(_pack(check=check))


def test_feedback_on_the_key_is_right_with_its_own_why():
    feedback = parse_lesson(_pack()).check_feedback("hd")
    assert feedback == {
        "correct": True,
        "chosen": {"label": "HD sidebands", "why": "WHY_HD digital sidebands flank it."},
        "key": {"label": "HD sidebands", "why": "WHY_HD digital sidebands flank it."},
    }


def test_feedback_on_a_distractor_is_not_yet_with_both_whys():
    feedback = parse_lesson(_pack()).check_feedback("power")
    assert feedback["correct"] is False
    assert feedback["chosen"]["why"].startswith("WHY_POWER")
    assert feedback["key"]["why"].startswith("WHY_HD")


# --- the stored answer --------------------------------------------------------------------------

def test_a_check_answer_is_stored_with_whether_it_was_right(tmp_path):
    prog = Progress(tmp_path / "progress.db")
    assert prog.get_check(3) is None
    prog.record_check(3, " hd ", correct=True)
    assert prog.get_check(3) == {"choice": "hd", "correct": True}
    prog.close()


def test_a_check_retry_is_recorded_separately_and_first_answer_stands(tmp_path):
    prog = Progress(tmp_path / "progress.db")
    assert prog.record_check(3, "power", correct=False) == {"retry": False}
    assert prog.record_check(3, "hd", correct=True) == {"retry": True}
    assert prog.get_check(3) == {"choice": "power", "correct": False}
    assert prog.get_latest_check(3) == {"choice": "hd", "correct": True, "retry": True}
    assert prog.record_check(3, "two", correct=False) == {"retry": True}
    assert prog.get_check(3) == {"choice": "power", "correct": False}
    assert prog.get_latest_check(3) == {"choice": "two", "correct": False, "retry": True}
    prog.close()


def test_a_blank_check_answer_is_refused(tmp_path):
    prog = Progress(tmp_path / "progress.db")
    with pytest.raises(ValueError, match="blank"):
        prog.record_check(3, "  ", correct=False)
    prog.close()


def test_a_check_answer_leaves_the_prediction_alone(tmp_path):
    prog = Progress(tmp_path / "progress.db")
    prog.record_prediction(3, "c", correct=True)
    prog.record_check(3, "power", correct=False)
    assert prog.get_prediction(3) == "c"
    assert prog.get_correct(3) is True
    assert prog.get(3)["prediction"] == "c"
    prog.close()


# --- the route and the screen -------------------------------------------------------------------

def _client(tmp_path, *packs):
    pack_dir = tmp_path / "packs"
    pack_dir.mkdir(parents=True)
    for data in packs:
        (pack_dir / f"{data['id']:02d}-pack.yaml").write_text(yaml.safe_dump(data),
                                                               encoding="utf-8")
    probe = RadioProbe(False, "lsusb", "no RTL2832U on USB bus")
    return TestClient(create_app(pack_dir=pack_dir, data_dir=tmp_path, probe=lambda: probe))


def _predict(client, lesson_id=3, key="a"):
    client.post(f"/api/predict?lesson_id={lesson_id}", data={"prediction": key},
                follow_redirects=False)


def _answer(client, choice, lesson_id=3):
    return client.post(f"/api/check?lesson_id={lesson_id}", data={"choice": choice},
                       follow_redirects=False)


def _panel(html, stage):
    start = html.index(f'<section class="stage-panel" data-stage="{stage}"')
    return html[start:html.index("</section>", start)]


def test_the_check_succeeds_before_a_prediction_and_marks_exposure(tmp_path):
    with _client(tmp_path, _pack()) as client:
        resp = _answer(client, "hd")
        assert resp.status_code == 303
        assert resp.headers["location"] == "/lesson/3"
        prog = client.app.state.progress
        assert prog.get_check(3) == {"choice": "hd", "correct": True}
        assert prog.get_stage(3) == {"stage": "check", "furthest": 6}
        events = [e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "check"]
        assert events[-1]["payload"] == {
            "lesson": 3, "correct": True, "predicted_first": False, "retry": False,
        }
        # Predicting after answering the check records late, never fresh.
        pred = client.post("/api/predict?lesson_id=3", data={"prediction": "c"},
                           follow_redirects=False)
        assert pred.status_code == 303
        assert prog.get_prediction(3) is None
        assert prog.get_latest_prediction(3)["choice"] == "c"
        assert prog.get_latest_prediction(3)["after_reveal"] is True


def test_the_check_prompt_is_reachable_before_a_prediction(tmp_path):
    with _client(tmp_path, _pack()) as client:
        html = client.get("/lesson/3").text
    assert CHECK["prompt"] in html
    assert "WHY_HD" not in html


@pytest.mark.parametrize(("with_check", "steps"), [(False, 6), (True, 7)])
def test_six_and_seven_stage_lessons_share_the_same_progress_rail(tmp_path, with_check, steps):
    with _client(tmp_path, _pack(check=CHECK if with_check else None)) as client:
        html = client.get("/lesson/3").text
    rail = html.split('<div class="rail">', 1)[1].split("</div>", 1)[0]
    assert rail.count('<li class="rail-pip ') == steps
    assert '<span class="rail__gate">Predict first &mdash; it sticks</span>' in rail


def test_answering_the_check_scores_it_and_reopens_on_the_feedback(tmp_path):
    with _client(tmp_path, _pack()) as client:
        _predict(client)
        resp = _answer(client, "power")
        assert resp.status_code == 303
        assert resp.headers["location"] == "/lesson/3"
        assert client.app.state.progress.get_check(3) == {"choice": "power", "correct": False}
        assert client.app.state.progress.get_stage(3)["stage"] == "check"
        events = [e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "check"]
        assert events[-1]["payload"] == {
            "lesson": 3, "correct": False, "predicted_first": True, "retry": False,
        }


@pytest.mark.parametrize("choice", ["", "wide"])
def test_a_check_answer_must_be_one_of_its_chips(tmp_path, choice):
    with _client(tmp_path, _pack()) as client:
        _predict(client)
        assert _answer(client, choice).status_code == 400
        assert client.app.state.progress.get_check(3) is None


def test_a_second_check_answer_shows_new_feedback_while_preserving_first_answer(tmp_path):
    with _client(tmp_path, _pack()) as client:
        _predict(client)
        first = _answer(client, "power")
        assert first.status_code == 303
        second = _answer(client, "hd")
        assert second.status_code == 303
        assert second.headers["location"] == "/lesson/3"
        prog = client.app.state.progress
        assert prog.get_check(3) == {"choice": "power", "correct": False}
        assert prog.get_latest_check(3) == {"choice": "hd", "correct": True, "retry": True}

        html = client.get("/lesson/3").text
        check = _panel(html, "check")
        assert "Right" in check and "WHY_HD" in check
        assert "WHY_POWER" not in check
        assert "First answer stays on record." in check
        assert "Try another" in check
        assert "data-complete" in check
        assert 'data-committed-choice="hd"' in check
        assert " disabled" not in check

        # A third answer lets the learner read the other distractor's why too.
        third = _answer(client, "two")
        assert third.status_code == 303
        assert prog.get_check(3) == {"choice": "power", "correct": False}
        assert prog.get_latest_check(3) == {"choice": "two", "correct": False, "retry": True}
        html3 = client.get("/lesson/3").text
        check3 = _panel(html3, "check")
        assert "Missed" in check3 and "WHY_TWO" in check3 and "WHY_HD" in check3
        assert "First answer stays on record." in check3
        assert "Try another" in check3

        events = [e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "check"]
        assert [e["payload"] for e in events] == [
            {"lesson": 3, "correct": False, "predicted_first": True, "retry": False},
            {"lesson": 3, "correct": True, "predicted_first": True, "retry": True},
            {"lesson": 3, "correct": False, "predicted_first": True, "retry": True},
        ]


def test_check_retry_leaves_recall_scoring_and_retrieval_unchanged(tmp_path):
    pack_dir = tmp_path / "packs"
    pack_dir.mkdir(parents=True)
    for data in (
        _pack(id=1, slug="lesson-one", title="Lesson One"),
        _pack(id=6, slug="lesson-six", title="Lesson Six", check=None),
    ):
        (pack_dir / f"{data['id']:02d}-pack.yaml").write_text(
            yaml.safe_dump(data), encoding="utf-8"
        )
    now = [1_700_000_000.0]
    probe = RadioProbe(False, "lsusb", "no RTL2832U on USB bus")
    app = create_app(
        pack_dir=pack_dir, data_dir=tmp_path, probe=lambda: probe, clock=lambda: now[0]
    )
    with TestClient(app) as client:
        _predict(client, lesson_id=1)
        assert _answer(client, "power", lesson_id=1).status_code == 303
        assert client.post("/api/complete?lesson_id=1").status_code == 200
        prog = client.app.state.progress
        assert prog.get_retrieval([1])[1]["box"] == 1
        assert prog.get_retrieval([1])[1]["seen"] == 0

        # One day later, answer lesson 1's recall card on lesson 6 -> advances to box 2.
        now[0] += 86400
        recall_resp = client.post(
            "/api/recall?lesson_id=6&source=1&card=1",
            data={"choice": "hd"},
            follow_redirects=False,
        )
        assert recall_resp.status_code == 303
        before_retrieval = dict(prog.get_retrieval([1])[1])
        assert before_retrieval["box"] == 2
        assert before_retrieval["seen"] == 1
        assert before_retrieval["correct"] == 1

        # Retrying lesson 1's own check leaves its first check and recall row untouched.
        assert _answer(client, "hd", lesson_id=1).status_code == 303
        assert _answer(client, "two", lesson_id=1).status_code == 303
        assert prog.get_check(1) == {"choice": "power", "correct": False}
        assert prog.get_latest_check(1) == {"choice": "two", "correct": False, "retry": True}
        assert prog.get_retrieval([1])[1] == before_retrieval

        events = read_events(tmp_path / "events.jsonl")
        recall_events = [e for e in events if e["kind"] == "recall"]
        check_events = [e for e in events if e["kind"] == "check"]
        assert len(recall_events) == 1
        assert [e["payload"]["retry"] for e in check_events] == [False, True, True]


def test_a_lesson_without_a_check_has_no_check_to_answer(tmp_path):
    with _client(tmp_path, _pack(check=None)) as client:
        _predict(client)
        assert _answer(client, "hd").status_code == 404
        stage = client.post("/api/stage?lesson_id=3", data={"stage": "check"})
        assert stage.status_code == 400


def test_before_the_answer_the_check_offers_chips_commit_and_complete(tmp_path):
    with _client(tmp_path, _pack()) as client:
        html = client.get("/lesson/3").text
    check = _panel(html, "check")
    assert CHECK["prompt"] in check
    assert 'action="/api/check?lesson_id=3"' in check
    assert check.count('name="choice"') == 3
    assert "Commit answer" in check
    assert "data-complete" in check
    assert "Complete lesson" in check
    # The whys are the feedback: none reaches the page before the answer.
    assert "WHY_" not in html
    # The explain is no longer the last stage, so it steps on to the check.
    explain = _panel(html, "explain")
    assert 'data-nav="next"' in explain


def test_walk_skipping_both_predict_and_check_completes_cleanly(tmp_path):
    with _client(tmp_path, _pack()) as client:
        assert client.get("/lesson/3").status_code == 200
        for stage in ("demo", "try", "predict", "observe", "explain", "check"):
            resp = client.post("/api/stage?lesson_id=3", data={"stage": stage})
            assert resp.status_code == 200
            assert resp.json()["recorded"] is True
        done = client.post("/api/complete?lesson_id=3")
        assert done.status_code == 200
        assert done.json() == {"completed": True, "lesson": 3}
        prog = client.app.state.progress
        assert prog.get(3)["completed"] == 1
        assert prog.get_prediction(3) is None
        assert prog.get_check(3) is None
        assert prog.get_retrieval([3]) == {}


def test_a_wrong_answer_shows_missed_marks_the_right_chip_both_whys_and_complete(tmp_path):
    with _client(tmp_path, _pack()) as client:
        _predict(client)
        _answer(client, "power")
        html = client.get("/lesson/3").text
    check = _panel(html, "check")
    assert "Missed" in check
    assert "Not yet" not in check
    assert "WHY_POWER" in check and "WHY_HD" in check
    assert "WHY_TWO" not in check
    assert "verdict--miss" in check
    assert "data-complete" in check
    assert "Commit answer" not in check
    assert "Try another" in check
    assert "First answer stays on record." in check
    assert 'data-committed-choice="power"' in check
    assert " disabled" not in check
    assert 'data-stage="check" hidden' not in html      # it reopens on the check
    # On a miss, the right chip carries its own mark and outline; the chosen wrong chip does not.
    chips = re.findall(r'<label class="predict-chip[^"]*">.*?</label>', check, re.S)
    assert len(chips) == 3
    answer_chips = [c for c in chips if "predict-chip--answer" in c]
    assert len(answer_chips) == 1
    assert "HD sidebands" in answer_chips[0]
    assert "predict-chip__mark" in answer_chips[0] and "Answer" in answer_chips[0]
    assert "Twice the power" not in answer_chips[0]


def test_a_right_answer_shows_right_and_its_why_once(tmp_path):
    with _client(tmp_path, _pack()) as client:
        _predict(client)
        _answer(client, "hd")
        html = client.get("/lesson/3").text
    check = _panel(html, "check")
    assert "Right" in check and "Missed" not in check and "Not yet" not in check
    assert "predict-chip--answer" not in check
    assert "predict-chip__mark" not in check
    assert check.count("WHY_HD") == 1
    assert "verdict--hit" in check
    assert "data-complete" in check
    assert "Try another" in check
    assert "First answer stays on record." in check
    assert 'data-committed-choice="hd"' in check
    assert " disabled" not in check


def test_a_lesson_without_a_check_still_completes_from_the_explain(tmp_path):
    with _client(tmp_path, _pack(check=None)) as client:
        _predict(client)
        html = client.get("/lesson/3").text
    assert 'data-stage="check"' not in html
    assert "data-complete" in _panel(html, "explain")


def test_a_saved_check_answer_the_pack_no_longer_offers_still_renders_the_lesson(tmp_path):
    lesson = load_lessons(PACK_DIR)[1]
    retired_key = "retired-chip"
    assert retired_key not in {choice["key"] for choice in lesson.check["choices"]}

    prog = Progress(tmp_path / "progress.db")
    prog.record_check(1, retired_key, correct=False)
    prog.close()

    probe = RadioProbe(False, "lsusb", "no RTL2832U on USB bus")
    app = create_app(pack_dir=PACK_DIR, data_dir=tmp_path, probe=lambda: probe)
    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/lesson/1")

    assert resp.status_code == 200
    check = _panel(resp.text, "check")
    assert check.count('name="choice"') == len(lesson.check["choices"])
    for choice in lesson.check["choices"]:
        assert f'value="{choice["key"]}"' in check
        assert choice["label"] in check
    assert not re.search(r"<input\b[^>]*\bchecked\b", check)
    assert "predict-chip--answer" not in check
    assert "predict-chip__mark" not in check
    assert "data-committed-choice" not in check
    assert "check__result" not in check
    assert "verdict__why" not in check
    assert retired_key not in check
    assert "Commit answer" in check


# --- the shipped lesson checks ------------------------------------------------------------------

UNIT_1 = (1, 2, 3, 4)


def test_every_unit_1_lesson_carries_a_check():
    lessons = load_lessons(PACK_DIR)
    assert [i for i in UNIT_1 if lessons[i].check is None] == []


def test_the_unit_1_check_keys_are_spread_across_chip_positions():
    lessons = load_lessons(PACK_DIR)
    spots = []
    for i in UNIT_1:
        check = lessons[i].check
        spots.append([c["key"] for c in check["choices"]].index(check["answer"]))
    assert max(spots.count(spot) for spot in set(spots)) <= 2, spots


@pytest.mark.parametrize("lesson_id", range(6, 13))
def test_m5_to_m12_ship_a_three_choice_check(lesson_id):
    # Loading the shipped packs applies the same validation that runs when the console starts.
    check = load_lessons(PACK_DIR)[lesson_id].check
    assert check is not None, f"M{lesson_id} needs a post-lesson check"
    assert check["prompt"]
    assert len(check["choices"]) == 3
    keys = {choice["key"] for choice in check["choices"]}
    assert len(keys) == 3
    assert check["answer"] in keys


# --- the result tag reads in every theme --------------------------------------------------------

def _css_rule(selector):
    match = re.search(r"\n" + re.escape(selector) + r" \{(.*?)\}", APP_CSS.read_text(), re.S)
    return match.group(1) if match else ""


def _token(rule, prop):
    match = re.search(r"(?<![-\w])" + prop + r":\s*var\((--[\w-]+)\)", rule)
    return match.group(1) if match else None


def _tag_colours(theme, outcome):
    """The (ink, fill) the check's Right/Missed tag paints in a theme, through the CSS cascade.

    Resolved through the theme's own tokens, so a colour outside its palette has no hex to find.
    """
    ink = fill = None
    for selector in (".verdict__tag", f".verdict--{outcome} .verdict__tag",
                     f'.app[data-theme="{theme}"] .verdict--{outcome} .verdict__tag'):
        rule = _css_rule(selector)
        ink = _token(rule, "color") or ink
        fill = _token(rule, "background") or fill
    tokens = _theme_tokens(theme)
    return tokens[ink], tokens[fill]


@pytest.mark.parametrize("outcome", ["hit", "miss"])
@pytest.mark.parametrize("theme", THEMES)
def test_the_check_result_tag_reads_at_4_5_to_1(theme, outcome):
    ink, fill = _tag_colours(theme, outcome)
    ratio = _contrast(ink, fill)
    assert ratio >= 4.5, f"{theme} {outcome} tag {ink} on {fill} is {ratio:.2f}:1"


@pytest.mark.parametrize("theme", THEMES)
def test_the_right_chip_answer_mark_reads_at_4_5_to_1(theme):
    rule = _css_rule(".predict-chip__mark")
    ink, fill = _token(rule, "color"), _token(rule, "background")
    assert ink and fill, f".predict-chip__mark missing token color/background: {rule!r}"
    tokens = _theme_tokens(theme)
    ratio = _contrast(tokens[ink], tokens[fill])
    assert ratio >= 4.5, f"{theme} right-chip mark {tokens[ink]} on {tokens[fill]} is {ratio:.2f}:1"


def _chosen(html, field):
    """The value of the one checked radio of `field`, or None."""
    inputs = re.findall(rf'<input type="radio" name="{field}"[^>]*>', html)
    assert inputs, f"no {field} choices on the page"
    checked = [re.search(r'value="([^"]+)"', tag).group(1) for tag in inputs
               if re.search(r"\bchecked\b", tag)]
    assert len(checked) <= 1
    return checked[0] if checked else None


def _break(monkeypatch, progress, name):
    def full(*_args, **_kwargs):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(progress, name, full)


def test_a_check_answer_that_could_not_be_saved_stays_chosen_and_says_so(tmp_path, monkeypatch):
    app = create_app(pack_dir=PACK_DIR, data_dir=tmp_path, probe=lambda: RadioProbe(False, "none"))
    with TestClient(app) as client, monkeypatch.context() as broken:
        client.post("/api/predict?lesson_id=58", data={"prediction": "wider"})
        _break(broken, app.state.progress, "record_check")
        failed = client.post("/api/check?lesson_id=58", data={"choice": "press-ptt"})
        assert failed.status_code == 503
        assert _chosen(failed.text, "choice") == "press-ptt"
        assert _chosen(failed.text, "prediction") == "wider", "the earlier call stays as it was"
        check = failed.text[failed.text.index('data-screen-kind="check"'):]
        status = re.search(r"<span[^>]*data-choice-status[^>]*>([^<]*)</span>", check)
        assert status.group(1) == "Answer not saved — try again"
        assert 'data-server-notice="1"' in status.group(0)
        commit = re.search(r'<button class="[^"]*btn-commit"[^>]*>', check).group(0)
        assert " disabled" not in commit, "the learner can send it again as it stands"
        broken.undo()

        # The same answer goes through once the store is back; then another try fails.
        client.post("/api/check?lesson_id=58", data={"choice": "press-ptt"})
        assert app.state.progress.get_latest_check(58)["choice"] == "press-ptt"
        _break(broken, app.state.progress, "record_check")
        again = client.post("/api/check?lesson_id=58", data={"choice": "lower-sql"}).text
        assert _chosen(again, "choice") == "lower-sql"
        assert 'data-committed-choice="press-ptt"' in again


def test_a_changed_call_that_could_not_be_saved_stays_chosen(tmp_path, monkeypatch):
    app = create_app(pack_dir=PACK_DIR, data_dir=tmp_path, probe=lambda: RadioProbe(False, "none"))
    with TestClient(app) as client, monkeypatch.context() as broken:
        client.post("/api/predict?lesson_id=58", data={"prediction": "wider"})
        _break(broken, app.state.progress, "record_prediction")
        failed = client.post("/api/predict?lesson_id=58", data={"prediction": "narrower"})
        assert failed.status_code == 503
        assert _chosen(failed.text, "prediction") == "narrower"
        assert 'data-committed-choice="wider"' in failed.text
