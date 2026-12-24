# ABOUTME: Integration tests for retired answer keys across managed updates and public starts.
# ABOUTME: Exercise real v1 progress stores with lesson packs copied in both key sets.

from __future__ import annotations

import json
import shutil
import sqlite3
import time
from contextlib import closing
from operator import itemgetter
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101 import storage
from sigint101.app import PACK_DIR, create_app
from sigint101.events import log_event, read_events
from sigint101.exam import POOL_PATH, ExamStore
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons
from sigint101.migrations import migrate_store_copy, reviewed_signatures
from sigint101.progress import (
    PREDICTION,
    PREDICTION_AFTER_REVEAL,
    RETIRED_ANSWER_KEYS,
    Progress,
    is_retired_answer,
)
from sigint101.snapshot import GENERATION_MARKER_FILENAME
from sigint101.storage import schema_signature
from sigint101.trial import TRIAL_READY_PATH, create_trial_app
from sigint101.validation import SHIPPED_REQUIRED_LESSONS
from tests.test_lesson_m9 import _lesson_page, _unit46_client, _view
from tests.test_lesson_m25 import M25_CHOICES
from tests.test_lesson_m27 import M27_CHOICES
from tests.test_lesson_m28 import M28_CHOICES
from tests.test_templates import _section

REPO_ROOT = Path(__file__).resolve().parent.parent

C2_ANSWERS = (
    (1, "prediction", "wider", False),
    (1, "check", "power", False),
    (1, "check_retry", "hd", True),
)
C3_ANSWERS = ((4, "check", "dial", False),)
RETIRED_ANSWERS = C2_ANSWERS + C3_ANSWERS
L7_STORES = (("yes", "notch"), ("no", "legs"), ("little", "gain"))
_answer_id = itemgetter("lesson_id", "kind")


def _absent():
    return RadioProbe(present=False, known=True, method="stub", detail="no radio attached")


def _remap_choices(section, mapping):
    for choice in section["choices"]:
        key = choice["key"]
        choice["key"] = mapping.get(key, key)
    answer = section["answer"]
    if isinstance(answer, list):
        section["answer"] = [mapping.get(key, key) for key in answer]
    else:
        section["answer"] = mapping.get(answer, answer)


def _copy_packs(tmp_path, *, old_keys=False):
    pack_dir = tmp_path / "packs"
    shutil.copytree(PACK_DIR, pack_dir)
    for name, changes in (
        ("01-see-the-invisible.yaml", {
            "predict": {"wider": "earlier", "narrower": "appeared"},
            "check": {"power": "gap", "hd": "moved", "two": "weaker"},
        }),
        ("04-ppm-error.yaml", {"check": {"dial": "five", "clock": "twenty", "station": "one"}}),
        ("07-build-and-aim.yaml", {
            "predict": {"yes": "shorten", "no": "extend", "little": "hold-length"},
            "check": {"notch": "upright", "legs": "flat", "gain": "angled"},
        }),
    ):
        path = pack_dir / name
        pack = yaml.safe_load(path.read_text(encoding="utf-8"))
        for section, mapping in changes.items():
            if old_keys:
                mapping = {new: old for old, new in mapping.items()}
            _remap_choices(pack if section == "predict" else pack[section], mapping)
        path.write_text(yaml.safe_dump(pack, sort_keys=False), encoding="utf-8")
    return pack_dir


@pytest.fixture
def generation(tmp_path):
    gen = tmp_path / "gen1"
    gen.mkdir()
    for store in ("progress", "exam"):
        migrate_store_copy(
            tmp_path / f"missing_{store}.db",
            gen / f"{store}.db",
            store=store,
            allow_missing_source=True,
            scratch_dir=tmp_path / f"scratch_{store}",
        )
    (gen / GENERATION_MARKER_FILENAME).write_text(
        json.dumps({"generation_id": gen.name}) + "\n", encoding="utf-8"
    )
    return gen


@pytest.fixture
def pack_dir(tmp_path):
    return _copy_packs(tmp_path)


def _seed_answers(progress, answers):
    for lesson_id, kind, key, correct in answers:
        if kind == "prediction":
            progress.record_prediction(lesson_id, key, correct=correct, clock=time.time)
        else:
            progress.record_check(lesson_id, key, correct=correct, clock=time.time)


def _rows(db, table):
    with closing(sqlite3.connect(db)) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2")]


def _readiness(pack_dir, generation, *, required_lesson_ids=None):
    trial = create_trial_app(
        pack_dir=pack_dir,
        data_dir=generation,
        pool_path=POOL_PATH,
        release_root=REPO_ROOT,
        require_release_manifest=False,
        required_lesson_ids=required_lesson_ids,
        probe=_absent,
    )
    with TestClient(trial) as client:
        return client.get(TRIAL_READY_PATH)


def _public_app(pack_dir, generation):
    return create_app(
        pack_dir=pack_dir, data_dir=generation, probe=_absent, list_devices=lambda: [], managed=True
    )


@pytest.mark.parametrize(("lesson_id", "old_keys", "choices", "complete"), [
    (12, ("shows", "hidden", "faint"), ("widens", "same", "brightens"), True),
    (22, ("half", "full", "double"), ("half-2m", "full-2m", "double-2m"), False),
], ids=["rds", "iq"])
@pytest.mark.parametrize("slot", [0, 1, 2])
def test_unit46_old_predictions_are_archived_without_regrading(
    tmp_path, monkeypatch, generation, lesson_id, old_keys, choices, complete, slot,
):
    saved_at = time.time()
    saved = [
        {"lesson_id": lesson_id, "kind": kind, "body": old_keys[slot],
         "updated": saved_at + index, "correct": int(index == 1)}
        for index, kind in enumerate((PREDICTION, PREDICTION_AFTER_REVEAL))
    ]
    db = generation / "progress.db"
    with closing(sqlite3.connect(db)) as conn:
        with conn:
            conn.executemany(
                "INSERT INTO responses(lesson_id,kind,body,updated,correct) "
                "VALUES(:lesson_id,:kind,:body,:updated,:correct)", saved)
            conn.execute("INSERT INTO progress(lesson_id,opened,completed) VALUES(?,1,?)",
                         (lesson_id, int(complete)))
    with _unit46_client(tmp_path, monkeypatch, data_dir=generation, managed=True) as client:
        progress = client.app.state.progress
        lesson = client.app.state.lessons[lesson_id]
        assert bool(progress.get(lesson_id)["completed"]) == complete
        for row in saved:
            assert (lesson_id, row["kind"], row["body"]) in RETIRED_ANSWER_KEYS
            assert is_retired_answer(lesson, row["kind"], row["body"])
        archived = sorted(progress.retired_answers(), key=_answer_id)
        assert [{k: row[k] for k in saved[0]} for row in archived] == saved
        assert progress.get_latest_prediction(lesson_id, lesson=lesson) is None
        html = _lesson_page(client, lesson_id, "predict")
        rendered = _view(html, "predict")
        values = [el.attrs.get("value") for el in rendered.descendants()
                  if el.tag == "input" and el.attrs.get("name") == "prediction"]
        assert values == list(choices)
        assert not set(values) & set(old_keys)
        chosen = choices[slot]
        response = client.post(f"/api/predict?lesson_id={lesson_id}", json={"prediction": chosen},
                               follow_redirects=False)
        assert response.status_code in (200, 303)
        assert progress.get_latest_prediction(lesson_id, lesson=lesson)["choice"] == chosen
        assert bool(progress.get(lesson_id)["completed"]) == complete


LANE472_OLD_KEYS = {
    3: ("glance", "dimming", "alike"),
    15: ("encryption", "console", "signal"),
    26: ("timing", "onemsg"),
    73: ("wall-charger", "power-bank"),
}
LANE472_CHOICES = {
    3: (("lower-left", "lower-right", "undecided"), "lower-right"),
    15: (("shorter", "longer", "both"), "longer"),
    26: (("tug", "mmsi", "neither"), "mmsi"),
    73: (("recon-on", "built-in-battery", "cable"), "built-in-battery"),
}


@pytest.mark.parametrize("lesson_id,old_key", [
    pytest.param(lesson_id, key, id=f"{lesson_id}-{key}")
    for lesson_id, keys in LANE472_OLD_KEYS.items() for key in keys
])
def test_lane472_old_predictions_are_archived_without_regrading(
    tmp_path, monkeypatch, generation, lesson_id, old_key,
):
    lesson = load_lessons(PACK_DIR)[lesson_id]
    old_keys = LANE472_OLD_KEYS[lesson_id]
    keys, answer = LANE472_CHOICES[lesson_id]
    complete = old_key == old_keys[1]
    stage = lesson.stage_order[-1] if complete else "predict"
    db = generation / "progress.db"
    saved_at = time.time() - 86400
    saved = [
        dict(lesson_id=lesson_id, kind=kind, body=old_key, updated=saved_at + offset,
             correct=int(offset == int(complete)))
        for offset, kind in enumerate((PREDICTION, PREDICTION_AFTER_REVEAL))
    ]
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_opened(lesson_id, clock=lambda: saved_at - 3)
        progress.record_stage(lesson_id, stage, lesson.stage_order.index(stage),
                              clock=lambda: saved_at - 2)
        if complete:
            progress.mark_completed(lesson_id, clock=lambda: saved_at + 2)
    for row in saved:
        _write(db, "INSERT INTO responses VALUES (?, ?, ?, ?, ?)", *row.values())
    before = {table: _rows(db, table) for table in ("progress", "stages")}

    def check_current_predict(html):
        view = _view(html, "predict")
        values = [el.attrs.get("value") for el in view.descendants()
                  if el.tag == "input" and el.attrs.get("name") == "prediction"]
        assert values == list(keys)
        assert not set(values) & set(old_keys)

    def score(client, kind):
        response = client.post(f"/api/predict?lesson_id={lesson_id}", data={"prediction": answer},
                               follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"] == f"/lesson/{lesson_id}"
        progress = client.app.state.progress
        assert progress.get_latest_prediction(lesson_id, lesson=lesson)["choice"] == answer
        rows = _rows(progress.db_path, "responses")
        assert [(row["kind"], row["body"], row["correct"]) for row in rows] == [(kind, answer, 1)]

    with _unit46_client(tmp_path, monkeypatch, data_dir=generation, managed=True) as client:
        progress = client.app.state.progress
        for row in saved:
            assert (lesson_id, row["kind"], old_key) in RETIRED_ANSWER_KEYS
            assert is_retired_answer(lesson, row["kind"], old_key)
        archived = sorted(progress.retired_answers(), key=_answer_id)
        assert [{k: row[k] for k in saved[0]} for row in archived] == saved
        assert _rows(db, "responses") == []
        assert progress.get_latest_prediction(lesson_id, lesson=lesson) is None
        assert progress.get_correct(lesson_id) is None
        page = client.get(f"/lesson/{lesson_id}")
        assert page.status_code == 200
        assert {table: _rows(db, table) for table in before} == before
        html = _lesson_page(client, lesson_id, "predict") if complete else page.text
        check_current_predict(html)
        score(client, PREDICTION_AFTER_REVEAL if complete else PREDICTION)
        assert progress.retired_answers() == archived
        assert bool(progress.get(lesson_id)["completed"]) == complete

    if complete:
        # Completed lessons must stay late. A clean store proves the same current answer fresh.
        with _unit46_client(tmp_path, monkeypatch) as client:
            check_current_predict(_lesson_page(client, lesson_id, "predict"))
            score(client, PREDICTION)
            assert client.app.state.progress.get(lesson_id)["completed"] == 0


@pytest.mark.parametrize("answers", [C2_ANSWERS, C3_ANSWERS], ids=["c2-lesson-1", "c3-lesson-4"])
def test_readiness_reports_retired_answers_without_writing(pack_dir, generation, answers):
    db = generation / "progress.db"
    with closing(Progress(db, managed=True)) as progress:
        _seed_answers(progress, answers)
    before = _rows(db, "responses")

    response = _readiness(pack_dir, generation)

    body = response.json()
    assert response.status_code == 200, body.get("errors", body)
    assert body["ready"] is True
    expected = [{"lesson_id": lid, "kind": kind, "key": key} for lid, kind, key, _ in answers]
    assert sorted(body["retired"], key=_answer_id) == sorted(expected, key=_answer_id)
    assert _rows(db, "responses") == before


def test_public_start_archives_only_retired_answers_in_v1_store(pack_dir, generation):
    db = generation / "progress.db"
    lessons = load_lessons(pack_dir)
    order = lessons[1].stage_order
    with closing(Progress(db, managed=True)) as progress:
        _seed_answers(progress, RETIRED_ANSWERS)
        progress.record_stage(1, "observe", order.index("observe"), clock=time.time)
        progress.record_prediction(
            1, "shifted", correct=False, predict_position=order.index("predict"), clock=time.time
        )
        progress.record_prediction(2, lessons[2].answer[0], correct=True, clock=time.time)

    retired_keys = {key for _, _, key, _ in RETIRED_ANSWERS}
    before = _rows(db, "responses")
    retired = [row for row in before if row["body"] in retired_keys]
    kept = [row for row in before if row["body"] not in retired_keys]
    kept_ids = {_answer_id(row) for row in kept}
    tables = {table: _rows(db, table) for table in ("stages", "progress", "sort_answers")}

    app = _public_app(pack_dir, generation)
    started = time.time()
    with TestClient(app):
        ready_at = time.time()
        after = _rows(db, "responses")
        assert not [row for row in after if row["body"] in retired_keys]
        progress = app.state.progress
        assert progress.get_prediction(1) is None
        assert progress.get_correct(1) is None
        assert progress.get_check(1) is None
        assert progress.get_latest_check(1) is None
        assert progress.get_check(4) is None
        assert [row for row in after if _answer_id(row) in kept_ids] == kept
        assert {table: _rows(db, table) for table in tables} == tables

        archived = sorted(progress.retired_answers(), key=_answer_id)
        fields = ("lesson_id", "kind", "body", "updated", "correct")
        assert [{field: row[field] for field in fields} for row in archived] == retired
        assert all(started <= row["archived"] <= ready_at for row in archived)

    with closing(Progress(db, managed=True)), closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert schema_signature(conn) == reviewed_signatures("progress")["v1"]


def test_public_start_renders_retired_checks_unanswered_when_archive_fails(
    pack_dir, generation, monkeypatch
):
    db = generation / "progress.db"
    with closing(Progress(db, managed=True)) as progress:
        _seed_answers(progress, ((1, "check", "power", False), (4, "check", "dial", False)))
    before = _rows(db, "responses")

    archive_attempted = False

    def disk_full(self, lessons, *, now=None):
        nonlocal archive_attempted
        archive_attempted = True
        # A failed move rolls back, leaving both retired checks in responses.
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(Progress, "archive_retired_answers", disk_full)
    with TestClient(_public_app(pack_dir, generation), raise_server_exceptions=False) as client:
        pages = {lesson_id: client.get(f"/lesson/{lesson_id}") for lesson_id in (1, 4)}

    assert archive_attempted
    assert _rows(db, "responses") == before
    assert {lesson_id: page.status_code for lesson_id, page in pages.items()} == {1: 200, 4: 200}
    for lesson_id, page in pages.items():
        check = page.text.partition('<section class="stage-panel" data-stage="check"')[2]
        check = check.partition("</section>")[0]
        assert f'action="/api/check?lesson_id={lesson_id}"' in check
        assert 'name="choice"' in check
        assert "Commit answer" in check
        assert "checked" not in check
        assert "data-committed-choice" not in check
        assert "check__result" not in check


def test_archive_survives_restart_and_later_readiness(pack_dir, generation):
    db = generation / "progress.db"
    with closing(Progress(db, managed=True)) as progress:
        _seed_answers(progress, RETIRED_ANSWERS)

    app = _public_app(pack_dir, generation)
    with TestClient(app):
        archived = sorted(app.state.progress.retired_answers(), key=_answer_id)
        assert len(archived) == len(RETIRED_ANSWERS)

    app = _public_app(pack_dir, generation)
    with TestClient(app):
        assert sorted(app.state.progress.retired_answers(), key=_answer_id) == archived

    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 200, body
    assert body["ready"] is True
    assert body["retired"] == []
    with closing(Progress(db, managed=True)) as progress:
        assert sorted(progress.retired_answers(), key=_answer_id) == archived


def test_m2_retired_contrast_check_answers_archive_cleanly(pack_dir, generation):
    db = generation / "progress.db"
    at = time.time() - 86400
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(2, "contrast", correct=False, clock=lambda: at)
        progress.record_check(2, "contrast", correct=False, clock=lambda: at + 1)
        progress.record_check(1, "gap", correct=True, clock=lambda: at + 2)
    before = _rows(db, "responses")
    assert before == [
        {"lesson_id": 1, "kind": "check", "body": "gap", "correct": 1, "updated": at + 2},
        {"lesson_id": 2, "kind": "check", "body": "contrast", "correct": 0, "updated": at},
        {"lesson_id": 2, "kind": "check_retry", "body": "contrast", "correct": 0,
         "updated": at + 1},
    ]
    control, *retired = before

    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 200, body
    assert body["ready"] is True
    assert sorted(body["retired"], key=_answer_id) == [
        {"lesson_id": 2, "kind": "check", "key": "contrast"},
        {"lesson_id": 2, "kind": "check_retry", "key": "contrast"},
    ]
    assert _rows(db, "responses") == before

    app = _public_app(pack_dir, generation)
    with TestClient(app) as client:
        assert _rows(db, "responses") == [control]
        progress = app.state.progress
        archived = sorted(progress.retired_answers(), key=_answer_id)
        fields = ("lesson_id", "kind", "body", "correct", "updated")
        assert [{field: row[field] for field in fields} for row in archived] == retired
        assert progress.get_check(2) is None
        assert progress.get_latest_check(2) is None

        page = client.get("/lesson/2")
        assert page.status_code == 200
        check = page.text.partition('<section class="stage-panel" data-stage="check"')[2]
        check = check.partition("</section>")[0]
        assert 'action="/api/check?lesson_id=2"' in check
        assert 'name="choice"' in check
        assert "Commit answer" in check
        assert "checked" not in check
        assert "data-committed-choice" not in check
        assert "check__result" not in check

    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 200, body
    assert body["ready"] is True
    assert body["retired"] == []


def test_m2_mixed_retired_check_and_valid_retry_shows_next_answer_as_retry(pack_dir, generation):
    db = generation / "progress.db"
    at = time.time() - 86400
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(2, "contrast", correct=False, clock=lambda: at)
        progress.record_check(2, "back-down", correct=True, clock=lambda: at + 1)
    before = _rows(db, "responses")
    archived_first, surviving_retry = before
    assert archived_first == {
        "lesson_id": 2, "kind": "check", "body": "contrast", "correct": 0, "updated": at,
    }
    assert surviving_retry == {
        "lesson_id": 2, "kind": "check_retry", "body": "back-down", "correct": 1, "updated": at + 1,
    }

    with TestClient(_public_app(pack_dir, generation), headers=KIOSK) as client:
        progress = client.app.state.progress
        assert _rows(db, "responses") == [surviving_retry]
        fields = ("lesson_id", "kind", "body", "correct", "updated")
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]
        assert progress.get_check(2) is None
        assert progress.get_latest_check(2) == {
            "choice": "back-down", "correct": True, "retry": True,
        }

        initial = client.get("/lesson/2")
        assert initial.status_code == 200
        initial_check = initial.text.partition(
            '<section class="stage-panel" data-stage="check"'
        )[2].partition("</section>")[0]
        assert 'data-committed-choice="back-down"' in initial_check
        assert "Try another" in initial_check

        posted = client.post(
            "/api/check?lesson_id=2", data={"choice": "further-up"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/2"

        after = client.get("/lesson/2")
        assert after.status_code == 200
        after_check = after.text.partition(
            '<section class="stage-panel" data-stage="check"'
        )[2].partition("</section>")[0]
        assert 'data-committed-choice="further-up"' in after_check
        assert 'data-committed-choice="back-down"' not in after_check
        assert '<span class="verdict__tag">Missed</span>' in after_check
        assert "<b>Raise GAIN again:</b>" in after_check
        assert "Try another" in after_check

        assert progress.get_check(2) is None
        assert progress.get_latest_check(2) == {
            "choice": "further-up", "correct": False, "retry": True,
        }
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [
            ("check_retry", "further-up", 0),
        ]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]
        check_event, = (e for e in read_events(generation / "events.jsonl") if e["kind"] == "check")
        assert check_event["payload"]["lesson"] == 2
        assert check_event["payload"]["correct"] is False
        assert check_event["payload"]["retry"] is True


def test_m2_check_preserves_both_retired_rows_after_startup_disk_full(
    pack_dir, generation, monkeypatch, caplog
):
    db = generation / "progress.db"
    at = time.time() - 86400
    with closing(Progress(db, managed=True)) as progress:
        progress.ensure_store_id()
        progress.record_place("__stage_layout__:39", "intro", clock=lambda: at - 3)
        progress.record_check(2, "contrast", correct=False, clock=lambda: at)
        progress.record_check(2, "contrast", correct=False, clock=lambda: at + 1)
    before = _rows(db, "responses")
    assert before == [
        {"lesson_id": 2, "kind": "check", "body": "contrast", "correct": 0, "updated": at},
        {"lesson_id": 2, "kind": "check_retry", "body": "contrast", "correct": 0,
         "updated": at + 1},
    ]
    places = _rows(db, "places")
    faults, restore_space = _disk_fault(
        generation, monkeypatch, table="responses", when="OLD.lesson_id = 2"
    )
    fields = ("lesson_id", "kind", "body", "correct", "updated")

    with TestClient(_public_app(pack_dir, generation), headers=KIOSK) as client:
        assert len(faults) == 1 and faults[0] > len(places)
        assert any("database or disk is full" in message for message in caplog.messages)
        assert _rows(db, "responses") == before
        assert _rows(db, "places") == places

        page = client.get("/lesson/2")
        assert page.status_code == 200
        check_html = page.text.partition(
            '<section class="stage-panel" data-stage="check"'
        )[2].partition("</section>")[0]
        assert "Commit answer" in check_html
        assert "data-committed-choice" not in check_html
        assert "check__result" not in check_html

        restore_space()
        conn = client.app.state.progress._conn
        archive_at_save = []
        conn.create_function("d456_see_archive", 1, archive_at_save.append)
        for action in ("INSERT", "UPDATE"):
            conn.execute(f"""
                CREATE TEMP TRIGGER d456_inspect_{action} BEFORE {action} ON main.responses
                WHEN NEW.lesson_id = 2 AND NEW.body = 'wait' BEGIN
                    SELECT d456_see_archive(value) FROM places
                    WHERE name GLOB '__retired_answer__:2:*';
                END
            """)

        posted = client.post(
            "/api/check?lesson_id=2", data={"choice": "wait"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/2"

        archived_before_write = sorted(
            (json.loads(value) for value in archive_at_save), key=_answer_id
        )
        assert [{f: r[f] for f in fields} for r in archived_before_write] == before, (
            "first /api/check write overwrote retired rows before archiving both original "
            "contrast rows with their body, correctness, and timestamp"
        )
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [("check", "wait", 0)]
        progress = client.app.state.progress
        assert progress.get_check(2) == {"choice": "wait", "correct": False}
        assert progress.get_latest_check(2) == {
            "choice": "wait", "correct": False, "retry": False,
        }
        check_event, = (e for e in read_events(generation / "events.jsonl") if e["kind"] == "check")
        assert check_event["payload"]["lesson"] == 2
        assert check_event["payload"]["correct"] is False
        assert check_event["payload"]["retry"] is False

        after = client.get("/lesson/2")
        assert after.status_code == 200
        after_check = after.text.partition(
            '<section class="stage-panel" data-stage="check"'
        )[2].partition("</section>")[0]
        assert 'data-committed-choice="wait"' in after_check
        assert "<b>Leave it and wait:</b>" in after_check

    with TestClient(_public_app(pack_dir, generation), headers=KIOSK) as restarted:
        archived = sorted(restarted.app.state.progress.retired_answers(), key=_answer_id)
        assert [{f: r[f] for f in fields} for r in archived] == before
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [("check", "wait", 0)]


def test_unit1_check_pages_offer_the_refined_chips(generation):
    with TestClient(_public_app(PACK_DIR, generation)) as client:
        pages = {lesson_id: client.get(f"/lesson/{lesson_id}") for lesson_id in (1, 2)}
    missing = []
    obsolete = []
    for lesson_id, label, old_label in (
        (1, "No signal stood out", "Nothing arrived for a while"),
        (2, "Leave it and wait", "More screen contrast"),
    ):
        page = pages[lesson_id]
        assert page.status_code == 200
        check = page.text.partition('<section class="stage-panel" data-stage="check"')[2]
        check = check.partition("</section>")[0]
        assert f'action="/api/check?lesson_id={lesson_id}"' in check
        if label not in check:
            missing.append((lesson_id, label))
        if old_label in check:
            obsolete.append((lesson_id, old_label))
    assert not (missing or obsolete), f"missing chips: {missing}; obsolete chips: {obsolete}"


def test_guard_unknown_key_still_blocks_readiness_and_stays_current(pack_dir, generation):
    db = generation / "progress.db"
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(1, "bogus-chip", correct=False, clock=time.time)
    before = _rows(db, "responses")

    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 503, body
    assert body["ready"] is False
    assert any("unknown choice 'bogus-chip'" in error for error in body["errors"])

    with TestClient(_public_app(pack_dir, generation)):
        assert _rows(db, "responses") == before


M5_TABLES = ("progress", "stages", "responses", "sort_answers", "retrieval")
OLD_CALLS = ((13, "13-adsb.yaml", "licence"), (15, "15-pocsag.yaml", "law"))
KIOSK = {"Accept": "text/html"}


def _store_snapshot(generation):
    return {p.relative_to(generation): p.read_bytes() if p.is_file() else None
            for p in generation.rglob("*")}


def _write(db, sql, *args):
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(sql, args)


def _seed_l7_store(generation, answers, *, completed):
    """Keep each original answer body, grade and time independent of the loaded pack."""
    db = generation / "progress.db"
    at = time.time() - 86400
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_opened(7, clock=lambda: at)
        progress.record_stage(7, "check", 6, clock=lambda: at + 1)
        if completed:
            progress.mark_completed(7, clock=lambda: at + 2)
    for offset, (kind, key, correct) in enumerate(answers, start=3):
        _write(db, "INSERT INTO responses VALUES (7, ?, ?, ?, ?)", kind, key, at + offset, correct)
    return _rows(db, "responses")


def _l7_store_contents(generation):
    """Snapshot every table of each v1 store, and detect any files written in the generation."""
    dbs = {}
    for name in ("progress.db", "exam.db"):
        with closing(sqlite3.connect(f"{(generation / name).as_uri()}?mode=ro", uri=True)) as conn:
            dbs[name] = tuple(conn.iterdump())
    files = {p.relative_to(generation): p.stat().st_mtime_ns for p in generation.rglob("*")}
    return dbs, files


@pytest.fixture(params=L7_STORES, ids=["s0", "s1", "s2"])
def l7_history(request, generation):
    prediction, check = request.param
    return _seed_l7_store(generation, (
        ("prediction", prediction, 0),
        ("prediction_after_reveal", prediction, 1),
        ("check", check, 1),
        ("check_retry", check, 0),
    ), completed=request.param != L7_STORES[1])


def test_l7_readiness_reports_every_retired_row_read_only(pack_dir, generation, l7_history):
    before = _l7_store_contents(generation)
    response = _readiness(pack_dir, generation)  # The private trial route, not a public start.
    body = response.json()
    assert _l7_store_contents(generation) == before
    assert body.get("attestation", {}).get("generation", {}).get("generation_id") == generation.name
    assert response.status_code == 200, body["errors"]
    assert body["ready"] is True
    expected = [{"lesson_id": row["lesson_id"], "kind": row["kind"], "key": row["body"]}
                for row in l7_history]
    assert sorted(body["retired"], key=_answer_id) == sorted(expected, key=_answer_id)


def _l7_archive(db):
    return [row for row in _rows(db, "places") if row["name"].startswith("__retired_answer__:7:")]


def _assert_l7_archive(db, original):
    archived = _l7_archive(db)
    names = {f"__retired_answer__:7:{row['kind']}:{row['body']}" for row in original}
    assert {row["name"] for row in archived} == names, (
        "the original L7 answers did not reach places", _rows(db, "responses"), archived,
    )
    payloads = sorted((json.loads(row["value"]) for row in archived), key=_answer_id)
    assert [{key: row[key] for key in old} for old, row in zip(original, payloads, strict=True)
            ] == original
    return archived


def test_l7_public_start_archives_the_old_answers(pack_dir, generation, l7_history):
    db = generation / "progress.db"
    original = {table: _rows(db, table) for table in ("progress", "stages")}
    with TestClient(_public_app(pack_dir, generation)) as client:
        first_archive = _assert_l7_archive(db, l7_history)
        assert _rows(db, "responses") == []
        assert client.app.state.progress.get_prediction(7) is None
        assert client.app.state.progress.get_check(7) is None
        assert {table: _rows(db, table) for table in original} == original

    with TestClient(_public_app(pack_dir, generation)):
        assert _l7_archive(db) == first_archive
        assert _rows(db, "responses") == []
        assert {table: _rows(db, table) for table in original} == original


@pytest.fixture
def l7_archive_fault(generation, monkeypatch):
    first, retry = (L7_STORES[i][1] for i in (0, 1))
    saved = _seed_l7_store(generation, (
        ("check", first, 1), ("check_retry", retry, 0),
    ), completed=True)
    archive_retired = Progress.archive_retired_answers
    failures = []

    def disk_full_once(self, lessons, *, now=None):
        if not failures:
            failures.append("database or disk is full")
            raise sqlite3.OperationalError(failures[0])
        return archive_retired(self, lessons, now=now)

    monkeypatch.setattr(Progress, "archive_retired_answers", disk_full_once)
    return saved, failures


def test_l7_bare_disk_full_get_still_renders(pack_dir, generation, l7_archive_fault):
    db = generation / "progress.db"
    saved, failures = l7_archive_fault
    with TestClient(_public_app(pack_dir, generation)) as client:
        page = client.get("/lesson/7")
        assert page.status_code == 200
        assert failures == ["database or disk is full"]
        assert _rows(db, "responses") == saved
        assert _l7_archive(db) == []


def test_l7_check_after_one_failed_startup_archive_keeps_both_old_checks(
    pack_dir, generation, l7_archive_fault
):
    db = generation / "progress.db"
    saved, failures = l7_archive_fault
    completion = _rows(db, "progress")
    with TestClient(_public_app(pack_dir, generation)) as client:
        page = client.get("/lesson/7")
        assert page.status_code == 200
        assert failures == ["database or disk is full"]
        check = _section(page.text, "check")
        assert 'action="/api/check?lesson_id=7"' in check
        assert "data-committed-choice" not in check
        assert _rows(db, "responses") == saved
        assert _l7_archive(db) == []

        posted = client.post("/api/check?lesson_id=7", data={"choice": "upright"},
                             follow_redirects=False)
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/7"
        archive = _assert_l7_archive(db, saved)
        active = _rows(db, "responses")
        assert [(row["kind"], row["body"], row["correct"]) for row in active] == [
            ("check", "upright", 1),
        ]
        assert client.app.state.progress.get_check(7) == {"choice": "upright", "correct": True}
        assert _rows(db, "progress") == completion

    with TestClient(_public_app(pack_dir, generation)):
        assert _l7_archive(db) == archive
        assert _rows(db, "responses") == active
        assert _rows(db, "progress") == completion


@pytest.fixture
def l7_archive_fault_with_predict_and_recall(generation, monkeypatch):
    predict = L7_STORES[0][0]
    first, retry = (L7_STORES[i][1] for i in (0, 1))
    saved = _seed_l7_store(generation, (
        ("prediction", predict, 0),
        ("check", first, 1),
        ("check_retry", retry, 0),
    ), completed=True)
    db = generation / "progress.db"
    _write(db, "INSERT INTO retrieval VALUES (7, 1, ?, 2, 1, ?)", time.time() - 86400 * 3, first)
    archive_retired = Progress.archive_retired_answers
    failures = []

    def disk_full_once(self, lessons, *, now=None):
        if not failures:
            failures.append("database or disk is full")
            raise sqlite3.OperationalError(failures[0])
        return archive_retired(self, lessons, now=now)

    monkeypatch.setattr(Progress, "archive_retired_answers", disk_full_once)
    return saved, failures


def test_l7_failed_startup_archive_offers_no_recall_card_on_next_lesson(
    pack_dir, generation, l7_archive_fault_with_predict_and_recall
):
    db = generation / "progress.db"
    saved, failures = l7_archive_fault_with_predict_and_recall
    before_retrieval = _rows(db, "retrieval")
    with TestClient(_public_app(pack_dir, generation)) as client:
        page = client.get("/lesson/8")
        assert page.status_code == 200
        assert failures == ["database or disk is full"]
        assert 'data-stage="recall"' not in page.text
        assert 'action="/api/recall?' not in page.text
        assert _rows(db, "retrieval") == before_retrieval
        assert _rows(db, "responses") == saved


def test_l7_failed_startup_archive_rejects_premature_recall_post(
    pack_dir, generation, l7_archive_fault_with_predict_and_recall
):
    db = generation / "progress.db"
    saved, failures = l7_archive_fault_with_predict_and_recall
    before_retrieval = _rows(db, "retrieval")
    with TestClient(_public_app(pack_dir, generation)) as client:
        posted = client.post(
            "/api/recall?lesson_id=8&source=7&card=1",
            data={"choice": "upright"},
            follow_redirects=False,
        )
        assert failures == ["database or disk is full"]
        assert posted.status_code == 400
        assert posted.json()["recorded"] is False
        assert _rows(db, "retrieval") == before_retrieval
        assert [e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"] == []
        assert _rows(db, "responses") == saved


def test_l7_failed_startup_archive_skips_startup_recall_backfill_for_retired_check(
    pack_dir, generation, l7_archive_fault
):
    _, failures = l7_archive_fault
    now = [time.time() - 86400 * 3]
    app = create_app(
        pack_dir=pack_dir,
        data_dir=generation,
        probe=_absent,
        list_devices=lambda: [],
        managed=True,
        clock=lambda: now[0],
    )
    with TestClient(app) as client:
        assert failures == ["database or disk is full"]
        now[0] += 86400 * 3
        posted = client.post(
            "/api/check?lesson_id=7", data={"choice": "upright"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/7"
        page = client.get("/lesson/8")
        assert page.status_code == 200
        assert 'data-stage="recall"' not in page.text


def test_l7_failed_startup_archive_check_events_ignore_retired_predict(
    pack_dir, generation, l7_archive_fault_with_predict_and_recall
):
    db = generation / "progress.db"
    saved, failures = l7_archive_fault_with_predict_and_recall
    completion = _rows(db, "progress")
    old_checks = [row for row in saved if row["kind"] in ("check", "check_retry")]
    with TestClient(_public_app(pack_dir, generation)) as client:
        page = client.get("/lesson/7")
        assert page.status_code == 200
        assert failures == ["database or disk is full"]
        assert "data-committed-choice" not in _section(page.text, "predict")
        check = _section(page.text, "check")
        assert 'action="/api/check?lesson_id=7"' in check
        assert "data-committed-choice" not in check

        first = client.post(
            "/api/check?lesson_id=7", data={"choice": "flat"}, follow_redirects=False
        )
        assert first.status_code == 303 and first.headers["location"] == "/lesson/7"
        _assert_l7_archive(db, old_checks)
        assert client.app.state.progress.get_check(7) == {"choice": "flat", "correct": False}

        retry = client.post(
            "/api/check?lesson_id=7", data={"choice": "upright"}, follow_redirects=False
        )
        assert retry.status_code == 303 and retry.headers["location"] == "/lesson/7"
        _assert_l7_archive(db, old_checks)
        assert client.app.state.progress.get_check(7) == {"choice": "flat", "correct": False}
        assert client.app.state.progress.get_latest_check(7) == {
            "choice": "upright", "correct": True, "retry": True,
        }
        assert _rows(db, "progress") == completion

        events = [
            event["payload"]
            for event in read_events(generation / "events.jsonl")
            if event["kind"] == "check"
        ]
        assert events == [
            {"lesson": 7, "correct": False, "predicted_first": False, "retry": False},
            {"lesson": 7, "correct": True, "predicted_first": False, "retry": True},
        ]

    with TestClient(_public_app(pack_dir, generation)):
        _assert_l7_archive(db, saved)
        assert _rows(db, "progress") == completion


def test_l7_failed_startup_archive_complete_ignores_retired_answers_and_defers_recall(
    pack_dir, tmp_path, monkeypatch
):
    predict = L7_STORES[0][0]
    first, retry = (L7_STORES[i][1] for i in (0, 1))
    base_time = time.time() - 86400 * 6

    def run_sequence(label, *, early_complete):
        gen = tmp_path / label
        gen.mkdir()
        for store in ("progress", "exam"):
            migrate_store_copy(
                tmp_path / f"missing_{label}_{store}.db",
                gen / f"{store}.db",
                store=store,
                allow_missing_source=True,
                scratch_dir=tmp_path / f"scratch_{label}_{store}",
            )
        (gen / GENERATION_MARKER_FILENAME).write_text(
            json.dumps({"generation_id": gen.name}) + "\n", encoding="utf-8"
        )
        db = gen / "progress.db"
        _seed_l7_store(
            gen,
            (
                ("prediction", predict, 0),
                ("check", first, 1),
                ("check_retry", retry, 0),
            ),
            completed=True,
        )
        assert _rows(db, "retrieval") == []

        now = [base_time]
        archive_retired = Progress.archive_retired_answers
        failures = []

        def disk_full_once(self, lessons, *, now=None):
            if not failures:
                failures.append("database or disk is full")
                raise sqlite3.OperationalError(failures[0])
            return archive_retired(self, lessons, now=now)

        with monkeypatch.context() as mp:
            mp.setattr(Progress, "archive_retired_answers", disk_full_once)
            app = create_app(
                pack_dir=pack_dir,
                data_dir=gen,
                probe=_absent,
                list_devices=lambda: [],
                managed=True,
                clock=lambda: now[0],
            )
            with TestClient(app) as client:
                assert failures == ["database or disk is full"]
                page = client.get("/lesson/7")
                assert page.status_code == 200
                check = _section(page.text, "check")
                assert "data-committed-choice" not in check
                assert "data-complete" in check
                assert _rows(db, "retrieval") == []

                completed_events = []
                retrieval_after_complete = []
                if early_complete:
                    completed = client.post("/api/complete?lesson_id=7")
                    assert completed.status_code == 200
                    assert completed.json() == {"completed": True, "lesson": 7}
                    completed_events = [
                        event["payload"]
                        for event in read_events(gen / "events.jsonl")
                        if event["kind"] == "completed"
                    ]
                    retrieval_after_complete = _rows(db, "retrieval")

                now[0] += 86400 * 3
                posted = client.post(
                    "/api/check?lesson_id=7", data={"choice": "upright"}, follow_redirects=False
                )
                assert posted.status_code == 303 and posted.headers["location"] == "/lesson/7"

                immediate_l8 = client.get("/lesson/8")
                assert immediate_l8.status_code == 200
                immediate_has_recall = 'data-stage="recall"' in immediate_l8.text

                now[0] += 86400 * 3
                later_l8 = client.get("/lesson/8")
                assert later_l8.status_code == 200
                later_has_l7_recall = (
                    'data-stage="recall"' in later_l8.text and "FROM LESSON 6" in later_l8.text
                )
                return {
                    "completed_events": completed_events,
                    "retrieval_after_complete": retrieval_after_complete,
                    "immediate_has_recall": immediate_has_recall,
                    "later_has_l7_recall": later_has_l7_recall,
                    "retrieval": _rows(db, "retrieval"),
                }

    without_complete = run_sequence("without-complete", early_complete=False)
    with_complete = run_sequence("with-complete", early_complete=True)

    assert with_complete["completed_events"] == [{"lesson": 7, "predicted": False}]
    assert with_complete["retrieval_after_complete"] == []
    assert with_complete["immediate_has_recall"] is False
    assert without_complete["immediate_has_recall"] is False
    assert with_complete["later_has_l7_recall"] is True
    assert without_complete["later_has_l7_recall"] is True
    assert with_complete["retrieval"] == without_complete["retrieval"]


def test_l7_historical_depends_predict_is_not_committed_and_preserves_record(pack_dir, tmp_path):
    data_dir = tmp_path / "legacy-l7"
    data_dir.mkdir()
    db = data_dir / "progress.db"
    at = time.time() - 86400 * 7
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE progress (
                lesson_id INTEGER PRIMARY KEY,
                opened    INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                updated   REAL
            );
            CREATE TABLE responses (
                lesson_id INTEGER NOT NULL,
                kind      TEXT NOT NULL,
                body      TEXT NOT NULL,
                updated   REAL,
                PRIMARY KEY (lesson_id, kind)
            );
            """
        )
        conn.execute("INSERT INTO progress VALUES (7, 1, 0, ?)", (at,))
        conn.execute("INSERT INTO responses VALUES (7, 'prediction', 'depends', ?)", (at,))

    expected_record = {
        "lesson_id": 7,
        "kind": "prediction",
        "body": "depends",
        "updated": at,
        "correct": None,
    }

    def preserved_records():
        rows = _rows(db, "responses") + [json.loads(row["value"]) for row in _l7_archive(db)]
        return [
            {key: row[key] for key in expected_record}
            for row in rows
            if row.get("lesson_id") == 7 and row.get("kind") == "prediction"
        ]

    app = create_app(
        pack_dir=pack_dir, data_dir=data_dir, probe=_absent, list_devices=lambda: [], managed=False
    )
    with TestClient(app) as client:
        page = client.get("/lesson/7")
        assert page.status_code == 200
        predict = _section(page.text, "predict")
        assert "data-committed-choice" not in predict
        assert 'value="depends"' not in page.text

        posted = client.post(
            "/api/check?lesson_id=7", data={"choice": "upright"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/7"
        events = [
            event["payload"]
            for event in read_events(data_dir / "events.jsonl")
            if event["kind"] == "check"
        ]
        assert events == [
            {"lesson": 7, "correct": True, "predicted_first": False, "retry": False},
        ]
        assert preserved_records() == [expected_record]

    restarted = create_app(
        pack_dir=pack_dir, data_dir=data_dir, probe=_absent, list_devices=lambda: [], managed=False
    )
    with TestClient(restarted) as client:
        page = client.get("/lesson/7")
        assert page.status_code == 200
        assert "data-committed-choice" not in _section(page.text, "predict")
        assert preserved_records() == [expected_record]


def test_l7_unlisted_key_still_fails_private_trial_readiness(pack_dir, generation):
    _seed_l7_store(generation, (("check", "bogus-chip", 0),), completed=False)
    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 503
    assert body["ready"] is False
    assert body["retired"] == []
    assert body["errors"] == ["responses check for lesson 7 has unknown choice 'bogus-chip'"]


def _b_packs(pack_dir, *, keep_offered=None):
    """The real shipped pack shape with only B's deletion and technical prediction changes."""
    (pack_dir / "05-the-rules.yaml").unlink(missing_ok=True)
    for lid, filename, old_key in OLD_CALLS:
        path = pack_dir / filename
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if lid == 13:
            data["stages"]["predict"] = "Why can the receiver decode this burst?"
            data["verdict"] = "The messages follow a published format."
            data["choices"] = [
                {"key": "signal", "label": "Published format"},
                {"key": "key", "label": "Decryption key"},
                {"key": "strength", "label": "Signal strength alone"},
            ]
            data["answer"] = ["signal"]
        current, = data["answer"]
        choices = {c["key"] for c in data["choices"]}
        assert current in choices and old_key not in choices
        if keep_offered == lid:
            alternate = next(c for c in data["choices"] if c["key"] != current)
            alternate.update(key=old_key, label="Previously offered chip")
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return pack_dir


@pytest.fixture
def m5_store(generation):
    """The sole M5 sort seed, representing an existing completed or partial v1 store."""
    db = generation / "progress.db"
    epoch = time.time() - 60 * 86400

    def original_time(offset):
        return lambda: epoch + offset

    with closing(Progress(db, managed=True)) as progress:
        progress.ensure_store_id()
        progress.mark_opened(1, clock=original_time(92.5))
        progress.record_place("__stage_layout__:39", "intro", clock=original_time(93.5))
        progress.record_stage(39, "observe", 4, clock=original_time(94.5))
        progress.record_prediction(1, "wider", correct=True, clock=original_time(95.5))
        progress.archive_retired_answers(load_lessons(PACK_DIR), now=epoch + 96.5)
    with closing(ExamStore(generation / "exam.db", managed=True)) as exam:
        exam.record("T1A01", True, clock=original_time(97.5))
        exam.start_sim(["T1A01", "T1B01"], clock=original_time(98.5))
        assert exam.record_sim_answer("T1A01", "A")
        exam.skip_sim_question("T1B01")

    def seed(*, partial=False):
        with closing(Progress(db, managed=True)) as progress:
            progress.mark_opened(5, clock=original_time(100.25))
            progress.record_stage(5, "try", 2, clock=original_time(101.25))
            if not partial:
                progress.record_prediction(5, "illegal", correct=True, clock=original_time(105.25))
                progress.record_stage(5, "check", 6, clock=original_time(106.25))
                progress.record_prediction(5, "legal", correct=False, predict_position=3,
                                           clock=original_time(107.25))
                progress.record_check(5, "tell", correct=False, clock=original_time(108.25))
                progress.record_check(5, "keep", correct=True, clock=original_time(109.25))
                progress.mark_completed(5, clock=original_time(110.25))
        historical_sort = [("aircraft-am", "depends", 1, epoch + 102.25)]
        if not partial:
            historical_sort.extend((("adsb-ais", "legal", 1, epoch + 103.25),
                                    ("ham-tx-unlicensed", "legal", 0, epoch + 104.25)))
            _write(db, "INSERT INTO retrieval VALUES (5, 2, ?, 3, 2, 'keep')", epoch + 111.25)
        for row in historical_sort:
            _write(db, "INSERT INTO sort_answers VALUES (5, ?, ?, ?, ?)", *row)
        return {table: [r for r in _rows(db, table) if r["lesson_id"] == 5]
                for table in M5_TABLES}

    log_event(generation / "events.jsonl", "lesson_opened", {"lesson": 1},
              clock=original_time(112.25))
    return seed


@pytest.mark.parametrize("partial", [False, True], ids=["complete", "partial"])
def test_b_trial_reports_every_retired_m5_row_read_only(pack_dir, generation, m5_store, partial):
    historical = m5_store(partial=partial)
    packs = _b_packs(pack_dir)
    before = _store_snapshot(generation)

    # First isolate saved-state compatibility from the live required-pack inventory. The default
    # policy is then checked against the very same populated pair.
    response = _readiness(packs, generation,
                          required_lesson_ids=SHIPPED_REQUIRED_LESSONS - {5})

    assert _store_snapshot(generation) == before, "trial mutated the v1 pair or journal"
    body = response.json()
    assert response.status_code == 200 and body["ready"], body["errors"]
    expected = {
        "progress": len(historical["progress"]), "stages": len(historical["stages"]),
        "sort_answers": len(historical["sort_answers"]), "retrieval": len(historical["retrieval"]),
        **{row["kind"]: 1 for row in historical["responses"]},
    }
    assert all(row["lesson_id"] == 5 for row in body["retired"])
    counts = {kind: sum(row["kind"] == kind for row in body["retired"]) for kind in expected}
    assert counts == expected and len(body["retired"]) == sum(expected.values()), body["retired"]
    default = _readiness(packs, generation)
    assert default.status_code == 200 and default.json()["retired"] == body["retired"]
    assert _store_snapshot(generation) == before


def test_b_historical_m5_check_does_not_enter_the_live_recall_queue(generation, m5_store):
    m5_store()
    db = generation / "progress.db"
    seen = time.time() - 86400 * 3
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_completed(1, clock=lambda: seen - 2)
        progress.record_check(1, "moved", correct=True, clock=lambda: seen - 1)
    _write(db, "INSERT INTO retrieval VALUES (1, 1, ?, 0, 0, NULL)", seen)

    with TestClient(_public_app(PACK_DIR, generation), headers=KIOSK) as client:
        page = client.get("/lesson/6")
        assert page.status_code == 200 and 'data-stage="recall"' in page.text
        assert "FROM LESSON 1" in page.text
        assert "CARD 1 OF 1" in page.text, "retired M5 is still queued beside the live recall card"


def _m5_rows_in_archive(db):
    # v1 archives live in places. Compare complete source rows, independent of archive names,
    # timestamps of the move, or whether the payload groups rows together.
    def records(node):
        if isinstance(node, list):
            for child in node:
                yield from records(child)
        elif isinstance(node, dict):
            yield node
            for child in node.values():
                yield from records(child)

    for place in _rows(db, "places"):
        try:
            value = json.loads(place["value"])
        except (ValueError, TypeError):
            continue
        yield from records(value)


def _assert_m5_archived(db, historical):
    active = {table: [r for r in _rows(db, table) if r["lesson_id"] == 5]
              for table in M5_TABLES}
    assert not any(active.values()), f"public startup left active M5 rows: {active}"
    archive = list(_m5_rows_in_archive(db))
    for table, rows in historical.items():
        for row in rows:
            assert sum(all(item.get(key) == value for key, value in row.items())
                       for item in archive) == 1, (table, row, archive)
    with closing(sqlite3.connect(db)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert schema_signature(conn) == reviewed_signatures("progress")["v1"]


def _disk_fault(generation, monkeypatch, *, table, when, blocked_save=None):
    """Trigger a real SQLITE_FULL on the writable connection, after a row mutation."""
    db = generation / "progress.db"
    open_store = storage.open_managed_sqlite
    faults, connections = [], []

    def open_full(path, **kwargs):
        conn = open_store(path, **kwargs)
        if Path(path) != db or kwargs.get("read_only"):
            return conn
        limit = conn.execute("PRAGMA max_page_count").fetchone()[0]
        used = conn.execute("PRAGMA page_count").fetchone()[0]
        page = conn.execute("PRAGMA page_size").fetchone()[0]
        conn.execute(f"PRAGMA max_page_count={used}")
        conn.create_function("d425_full", 1, faults.append)
        fault = f"""INSERT INTO places(name, value)
                    VALUES ('test-d425-disk-full', zeroblob({(used + 1) * page}));"""
        conn.execute(f"""
            CREATE TEMP TRIGGER d425_archive_full AFTER DELETE ON main.{table}
            WHEN {when} BEGIN
                SELECT d425_full((SELECT count(*) FROM places));
                {fault}
            END
        """)
        if blocked_save is not None:
            lid, key = blocked_save
            for action in ("INSERT", "UPDATE"):
                conn.execute(f"""
                    CREATE TEMP TRIGGER d425_save_full_{action} AFTER {action} ON main.responses
                    WHEN NEW.lesson_id = {lid} AND NEW.body = '{key}' BEGIN
                        SELECT d425_full(-1);
                        {fault}
                    END
                """)
        connections.append((conn, limit))
        return conn

    monkeypatch.setattr(storage, "open_managed_sqlite", open_full)

    def restore_space():
        [(conn, limit)] = connections
        assert not conn.in_transaction, "archive left a live transaction after SQLITE_FULL"
        conn.execute("DROP TRIGGER d425_archive_full")
        conn.execute(f"PRAGMA max_page_count={limit}")
        monkeypatch.setattr(storage, "open_managed_sqlite", open_store)

    return faults, restore_space


@pytest.mark.parametrize("mode", ["complete", "partial", "full-disk"])
def test_b_public_start_archives_m5_once(pack_dir, generation, m5_store, mode, monkeypatch):
    historical = m5_store(partial=mode == "partial")
    packs = _b_packs(pack_dir)
    db = generation / "progress.db"
    original = {table: _rows(db, table) for table in M5_TABLES}
    kept = {table: [row for row in rows if row["lesson_id"] != 5]
            for table, rows in original.items()}
    places = _rows(db, "places")
    side = {name: (generation / name).read_bytes() for name in ("exam.db", "events.jsonl")}
    if mode == "full-disk":
        faults, _ = _disk_fault(generation, monkeypatch, table="responses",
                                when="OLD.lesson_id = 5")
        with TestClient(_public_app(packs, generation), headers=KIOSK) as client:
            assert client.get("/lesson/1").status_code == 200
            assert original == {table: _rows(db, table) for table in M5_TABLES}
            assert _rows(db, "places") == places, "partial archive survived SQLITE_FULL"
            assert len(faults) == 1 and faults[0] > len(places), (
                "startup must hit one SQLITE_FULL while archiving the populated M5 store",
                faults,
            )
        monkeypatch.undo()  # Restore space before opening a new public console.

    with TestClient(_public_app(packs, generation)):
        _assert_m5_archived(db, historical)
        assert {table: _rows(db, table) for table in M5_TABLES} == kept
        first = _rows(db, "places")
        assert all(row in first for row in places), "prior archive or A07 marker was overwritten"
    with TestClient(_public_app(packs, generation)):
        assert _rows(db, "places") == first
        _assert_m5_archived(db, historical)
        assert {table: _rows(db, table) for table in M5_TABLES} == kept
    assert {name: (generation / name).read_bytes() for name in side} == side
    assert not any(generation.glob("*-journal"))


def _seed_prediction(db, lesson, key, kind, *, at):
    if kind == "prediction_after_reveal":
        _write(db, "INSERT INTO stages VALUES (?, 'explain', ?, ?)", lesson.id,
               lesson.stage_order.index("explain"), at - 1)
    _write(db, "INSERT INTO responses VALUES (?, ?, ?, ?, 0)", lesson.id, kind, key, at)


DECODE_RETIREMENTS = (
    (25, "25-sstv.yaml", M25_CHOICES, ("photo", "noise", "numbers")),
    (27, "27-digital-voice.yaml", M27_CHOICES, ("always-voice", "ids-voice-sometimes", "nothing")),
    (28, "28-meshtastic.yaml", M28_CHOICES, ("relayed", "dies", "direct-only")),
)


@pytest.mark.parametrize("kind", (PREDICTION, PREDICTION_AFTER_REVEAL))
@pytest.mark.parametrize(
    ("lid", "filename", "choices", "old_key"),
    [(lid, filename, choices, key) for lid, filename, choices, keys in DECODE_RETIREMENTS
     for key in keys],
    ids=[f"m{lid}-{key}" for lid, _, _, keys in DECODE_RETIREMENTS for key in keys],
)
def test_decode_retirement_is_read_only_until_public_start(
    pack_dir, generation, kind, lid, filename, choices, old_key
):
    fixture_pack = pack_dir / filename
    raw = yaml.safe_load(fixture_pack.read_text(encoding="utf-8"))
    raw["choices"] = [{"key": key, "label": label} for key, label in choices]
    answer = choices[0][0]
    raw["answer"] = [answer]
    fixture_pack.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    lessons = load_lessons(pack_dir)
    assert old_key not in {chip["key"] for chip in lessons[lid].choices}

    db = generation / "progress.db"
    at = time.time() - 86400
    # Use a separately seeded store for each key/kind, even when the prior answer was incorrect.
    saved_correct = int(old_key in ("photo", "ids-voice-sometimes", "relayed"))
    _write(db, "INSERT INTO responses VALUES (?, ?, ?, ?, ?)",
           lid, kind, old_key, at, saved_correct)
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_completed(lid, clock=lambda: at)
        reveal = lessons[lid].stage_order.index("explain")
        progress.record_stage(lid, "explain", reveal, clock=lambda: at)
        progress.record_prediction(2, lessons[2].answer[0], correct=True, clock=lambda: at)
    obsolete, = [row for row in _rows(db, "responses") if row["lesson_id"] == lid]
    kept, = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
    tables = {table: _rows(db, table) for table in ("stages", "progress", "sort_answers")}
    before = _store_snapshot(generation)

    trial = _readiness(pack_dir, generation)
    assert _store_snapshot(generation) == before, "readiness modified the learner's store"
    ready = trial.json()
    assert (trial.status_code, ready.get("ready"), ready.get("retired")) == (
        200, True, [{"lesson_id": lid, "kind": kind, "key": old_key}],
    ), (f"readiness must report m{lid} {kind} {old_key} as a named retirement "
        f"without errors, got {ready.get('errors')}")

    with TestClient(_public_app(pack_dir, generation)) as client:
        assert _rows(db, "responses") == [kept]
        archived, = client.app.state.progress.retired_answers()
        assert {field: archived[field] for field in obsolete} == obsolete
        assert {table: _rows(db, table) for table in tables} == tables

        saved = client.post(f"/api/predict?lesson_id={lid}", data={"prediction": answer},
                            follow_redirects=False)
        assert saved.status_code == 303 and saved.headers["location"] == f"/lesson/{lid}"
        practice, = [row for row in _rows(db, "responses") if row["lesson_id"] == lid]
        assert (practice["kind"], practice["body"], practice["correct"]) == (
            PREDICTION_AFTER_REVEAL, answer, 1,
        )
        assert [row for row in _rows(db, "responses") if row["lesson_id"] != lid] == [kept]
        after_practice = _rows(db, "progress")
        completed = itemgetter("lesson_id", "completed")
        assert list(map(completed, after_practice)) == list(map(completed, tables["progress"]))
        assert [row for row in after_practice if row["lesson_id"] != lid] == [
            row for row in tables["progress"] if row["lesson_id"] != lid
        ]
        assert client.app.state.progress.retired_answers() == [archived]


@pytest.mark.parametrize("kind", ["prediction", "prediction_after_reveal"], ids=["fresh", "late"])
@pytest.mark.parametrize("lid,filename,key", OLD_CALLS, ids=["m13", "m15"])
def test_b_retires_named_calls_only_when_no_longer_offered(
    pack_dir, generation, kind, lid, filename, key
):
    keep_lid, _, keep_key = next(case for case in OLD_CALLS if case[0] != lid)
    packs = _b_packs(pack_dir, keep_offered=keep_lid)
    lessons = load_lessons(packs)
    current, = lessons[lid].answer
    db = generation / "progress.db"
    at = time.time() - 86400
    _seed_prediction(db, lessons[lid], key, kind, at=at)
    _seed_prediction(db, lessons[keep_lid], keep_key, kind, at=at + 1)
    obsolete, = (r for r in _rows(db, "responses") if r["lesson_id"] == lid)
    kept, = (r for r in _rows(db, "responses") if r["lesson_id"] == keep_lid)
    stages = _rows(db, "stages")
    before = _store_snapshot(generation)

    trial = _readiness(packs, generation)
    assert _store_snapshot(generation) == before
    # Check the public write separately from the trial's required-pack inventory.
    with TestClient(_public_app(packs, generation)) as client:
        assert _rows(db, "responses") == [kept], "startup kept an obsolete prediction active"
        [archived] = client.app.state.progress.retired_answers()
        assert {key: archived[key] for key in obsolete} == obsolete
        assert _rows(db, "stages") == stages
        saved = client.post(f"/api/predict?lesson_id={lid}", data={"prediction": current},
                            follow_redirects=False)
        assert saved.status_code == 303 and saved.headers["location"] == f"/lesson/{lid}"
        [call] = [row for row in _rows(db, "responses") if row["lesson_id"] == lid]
        assert (call["kind"], call["body"], call["correct"]) == (kind, current, 1)
        assert client.app.state.progress.retired_answers() == [archived]
    assert trial.status_code == 200, trial.json()["errors"]
    assert trial.json()["retired"] == [{"lesson_id": lid, "kind": kind, "key": key}]


@pytest.mark.parametrize("lid,filename,key", OLD_CALLS, ids=["m13", "m15"])
@pytest.mark.parametrize("space", ["restored", "still-full"])
def test_b_late_prediction_preserves_old_row_after_startup_disk_full(
    pack_dir, generation, monkeypatch, caplog, lid, filename, key, space
):
    packs = _b_packs(pack_dir)
    lesson = load_lessons(packs)[lid]
    current, = lesson.answer
    assert key not in {choice["key"] for choice in lesson.choices}
    assert lesson.is_correct(current)
    db = generation / "progress.db"
    at = time.time() - 86400
    _seed_prediction(db, lesson, key, "prediction_after_reveal", at=at)
    # Base A already archives this unrelated row. It reaches the same real disk fault on red
    # without teaching the app that the M13/M15 key is retired through a monkeypatch.
    with closing(Progress(db, managed=True)) as progress:
        progress.ensure_store_id()
        progress.record_place("__stage_layout__:39", "intro", clock=lambda: at - 3)
        progress.record_prediction(1, "wider", correct=False, clock=lambda: at - 2)
    before = _rows(db, "responses")
    places = _rows(db, "places")
    stages = _rows(db, "stages")
    original, = (row for row in before if row["lesson_id"] == lid)
    faults, restore_space = _disk_fault(
        generation, monkeypatch, table="responses",
        when=f"OLD.lesson_id IN (1, {lid})",
        blocked_save=(lid, current) if space == "still-full" else None,
    )
    with TestClient(_public_app(packs, generation), headers=KIOSK) as client:
        assert len(faults) == 1 and faults[0] > len(places)
        assert any("database or disk is full" in message for message in caplog.messages)
        assert _rows(db, "responses") == before
        assert _rows(db, "places") == places and _rows(db, "stages") == stages
        page = client.get(f"/lesson/{lid}")
        assert page.status_code == 200
        assert _rows(db, "responses") == before and _rows(db, "places") == places
        predict = page.text.split(f'action="/api/predict?lesson_id={lid}"', 1)
        assert len(predict) == 2, "the technical predict form must still open"

        if space == "restored":
            restore_space()
            # At the upsert itself the old row must already be in the v1 retired archive.
            # Read the same transaction so an archive written afterwards cannot satisfy the test.
            conn = client.app.state.progress._conn
            archive_at_save = []
            conn.create_function("d425_see_archive", 1, archive_at_save.append)
            for action in ("INSERT", "UPDATE"):
                conn.execute(f"""
                    CREATE TEMP TRIGGER d425_inspect_{action} BEFORE {action} ON main.responses
                    WHEN NEW.lesson_id={lid} AND NEW.body='{current}' BEGIN
                        SELECT d425_see_archive(value) FROM places
                        WHERE name GLOB '__retired_answer__:{lid}:*';
                    END
                """)
        result = client.post(f"/api/predict?lesson_id={lid}", data={"prediction": current},
                             follow_redirects=False)
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == lid]
        if space == "restored":
            assert result.status_code == 303 and result.headers["location"] == f"/lesson/{lid}"
            archived = [json.loads(value) for value in archive_at_save]
            found = [{k: row[k] for k in original} for row in archived]
            assert found and all(row == original for row in found), (
                "first /api/predict upsert replaced the old late row before archiving its "
                "original key, timestamp and correctness", original, rows,
            )
            assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [
                ("prediction_after_reveal", current, 1)
            ]
            event, = (e for e in read_events(generation / "events.jsonl")
                      if e["kind"] == "prediction")
            assert event["payload"]["after_reveal"] is True
            assert event["payload"]["revised"] is False
        else:
            assert result.status_code == 503 and "reading in unscored mode" in result.text
            assert rows == [original], "full-disk fallback overwrote the saved late row"
            assert _rows(db, "places") == places
            assert 'data-nav="next"' in result.text, "full-disk fallback must still let us resume"
            retired_in_fallback = f'data-committed-choice="{key}"' in result.text
            assert not retired_in_fallback, "full-disk fallback echoed the obsolete call"

        assert f'data-committed-choice="{key}"' not in page.text, (
            "GET after the failed archive still treats the obsolete key as a committed call"
        )
        assert "data-committed-choice" not in predict[1].split("</form>", 1)[0]
        assert f'value="{key}"' not in page.text


def test_guard_packs_still_offering_old_keys_move_nothing(tmp_path, generation):
    pack_dir = _copy_packs(tmp_path, old_keys=True)
    db = generation / "progress.db"
    with closing(Progress(db, managed=True)) as progress:
        _seed_answers(progress, RETIRED_ANSWERS)
    before = _rows(db, "responses")

    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 200, body
    assert body["ready"] is True
    # The baseline trial does not include this field yet; the red tests require it explicitly.
    assert body.get("retired", []) == []

    with TestClient(_public_app(pack_dir, generation)):
        assert _rows(db, "responses") == before


LANE464_RETIRED = (
    (18, "weak-hint", 1), (18, "strong-hit", 0), (18, "certain", 0),
    (19, "near-proof", 0),
    (29, "a-bench", 1), (29, "more-range", 0), (29, "faster-radios", 0),
    (40, "shares-radio", 0), (40, "radio-busy", 1), (40, "server-stops", 0),
)
LANE464_CURRENT = {
    18: "neither-row", 19: "look-closer", 29: "handheld-alone", 40: "receiver-stopped",
}


@pytest.mark.parametrize("kind", (PREDICTION, PREDICTION_AFTER_REVEAL))
@pytest.mark.parametrize("lesson_id, old_key, stored_correct", LANE464_RETIRED,
                         ids=[f"m{lid}-{key}" for lid, key, _ in LANE464_RETIRED])
def test_lane464_predict_history_survives_pack_update(
    tmp_path, generation, kind, lesson_id, old_key, stored_correct,
):
    packs = load_lessons(PACK_DIR)
    lesson = packs[lesson_id]
    db = generation / "progress.db"
    at = time.time() - 86400
    stage = "explain" if kind == PREDICTION_AFTER_REVEAL else "predict"
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_opened(lesson_id, clock=lambda: at - 3)
        position = lesson.stage_order.index(stage)
        progress.record_stage(lesson_id, stage, position, clock=lambda: at - 1)
        progress.mark_completed(lesson_id, clock=lambda: at + 1)
        progress.record_prediction(2, packs[2].answer[0], correct=True, clock=lambda: at - 5)
    old = dict(lesson_id=lesson_id, kind=kind, body=old_key, updated=at, correct=stored_correct)
    _write(db, "INSERT INTO responses VALUES (?, ?, ?, ?, ?)", *old.values())
    _write(db, "INSERT INTO responses VALUES (19, ?, 'look-closer', ?, 1)",
           PREDICTION if lesson_id != 19 or kind == PREDICTION_AFTER_REVEAL
           else PREDICTION_AFTER_REVEAL, at - 2)
    kept = [row for row in _rows(db, "responses") if row != old]
    saved = {table: _rows(db, table) for table in ("progress", "stages")}
    app = _public_app(PACK_DIR, generation)
    with TestClient(app) as client:
        page = client.get(f"/lesson/{lesson_id}")
        assert page.status_code == 200
        archived = app.state.progress.retired_answers()
        assert [{key: row[key] for key in old} for row in archived] == [old]
        assert _rows(db, "responses") == kept
        assert {table: _rows(db, table) for table in saved} == saved
        predict = _section(page.text, "predict")
        assert f'value="{old_key}"' not in predict
        assert f'data-committed-choice="{old_key}"' not in predict

    with TestClient(_public_app(PACK_DIR, generation)) as client:
        assert client.app.state.progress.retired_answers() == archived
        assert _rows(db, "responses") == kept
        assert {table: _rows(db, table) for table in saved} == saved

    # An untouched cohort gets the current choice and grade, not an archived reply or its score.
    fresh = create_app(pack_dir=PACK_DIR, data_dir=tmp_path / "fresh", probe=_absent,
                       list_devices=lambda: [], recordings_dir=tmp_path / "empty")
    endpoint = f"/api/predict?lesson_id={lesson_id}"
    with TestClient(fresh) as client:
        page = client.get(f"/lesson/{lesson_id}")
        assert page.status_code == 200
        assert 'data-committed-choice=' not in _section(page.text, "predict")
        current = LANE464_CURRENT[lesson_id]
        assert f'value="{current}"' in _section(page.text, "predict")
        assert f'value="{old_key}"' not in _section(page.text, "predict")
        assert _rows(tmp_path / "fresh" / "progress.db", "responses") == []
        graded = client.post(endpoint, data={"prediction": current}, follow_redirects=False)
        assert graded.status_code == 303 and graded.headers["location"] == f"/lesson/{lesson_id}"
        rows = _rows(tmp_path / "fresh" / "progress.db", "responses")
        assert [(row["kind"], row["body"], row["correct"]) for row in rows] == [
            (PREDICTION, current, 1),
        ]
        assert fresh.state.progress.retired_answers() == []
        completed = client.post(f"/api/complete?lesson_id={lesson_id}")
        assert completed.status_code == 200 and completed.json()["completed"] is True


# Predict choices removed since 4bf6c0fc8aeb1a856d08cba3e075a13f90221328, with their saved grades.
LANE474_RETIRED = (
    (49, "console", 0), (49, "hackrf", 1), (49, "nearby", 0),
    (50, "place", 0), (50, "strength", 0), (50, "sound", 1),
    (54, "host", 1), (54, "handheld", 0), (54, "update", 0),
    (59, "blank-sheet", 0), (59, "download-save", 1),
    (60, "plays-static", 0), (60, "stays-silent", 1), (60, "changes-band", 0),
    (61, "overload", 1), (61, "clean-line", 0), (61, "no-effect", 0),
    (65, "needs-plan", 0), (65, "inactive-sim", 1), (65, "phone-call", 0),
    (67, "nothing-reported", 1), (67, "low-finding", 0), (67, "high-finding", 0),
)


@pytest.mark.parametrize("kind", (PREDICTION, PREDICTION_AFTER_REVEAL),
                         ids=("fresh-to-history", "after-reveal-to-history"))
@pytest.mark.parametrize("lesson_id, old_key, stored_correct", LANE474_RETIRED,
                         ids=[f"m{lid}-{key}" for lid, key, _ in LANE474_RETIRED])
def test_lane474_managed_upgrade_preserves_retired_predict_history(
    generation, lesson_id, old_key, stored_correct, kind,
):
    lesson = load_lessons(PACK_DIR)[lesson_id]
    db = generation / "progress.db"
    at = time.time() - 86400
    position = lesson.stage_order.index("explain")
    complete = kind == PREDICTION_AFTER_REVEAL
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_opened(lesson_id, clock=lambda: at - 2)
        progress.record_stage(lesson_id, "explain", position, clock=lambda: at - 1)
        if complete:
            progress.mark_completed(lesson_id, clock=lambda: at + 1)
    old = dict(lesson_id=lesson_id, kind=kind, body=old_key, updated=at, correct=stored_correct)
    _write(db, "INSERT INTO responses VALUES (?, ?, ?, ?, ?)", *old.values())
    # Keep an offered base-era key alongside the obsolete row when the v1 slots allow it.
    if lesson_id != 59 or complete:
        live_kind = PREDICTION if lesson_id == 59 else kind
        _write(db, "INSERT INTO responses VALUES (59, ?, 'reset-all', ?, 0)", live_kind, at - 2)
    before = _rows(db, "responses")
    kept = [row for row in before if row != old]
    saved = {table: _rows(db, table) for table in ("progress", "stages")}

    response = _readiness(PACK_DIR, generation)
    body = response.json()
    assert response.status_code == 200, body.get("errors", body)
    assert body["ready"] is True
    assert body["retired"] == [{"lesson_id": lesson_id, "kind": kind, "key": old_key}]
    assert _rows(db, "responses") == before

    with TestClient(_public_app(PACK_DIR, generation)) as client:
        progress = client.app.state.progress
        assert _rows(db, "responses") == kept
        archived, = progress.retired_answers()
        assert {field: archived[field] for field in old} == old
        assert {table: _rows(db, table) for table in saved} == saved

        page = client.get(f"/lesson/{lesson_id}")
        assert page.status_code == 200
        assert 'data-stage="explain" aria-current="step"' in page.text
        current = lesson.answer[0]
        posted = client.post(f"/api/predict?lesson_id={lesson_id}",
                             data={"prediction": current}, follow_redirects=False)
        assert posted.status_code == 303 and posted.headers["location"] == f"/lesson/{lesson_id}"
        after = _rows(db, "responses")
        assert all(row in after for row in kept)
        practice, = [row for row in after if row not in kept]
        assert (practice["lesson_id"], practice["kind"], practice["body"], practice["correct"]) == (
            lesson_id, PREDICTION_AFTER_REVEAL, current, 1,
        )
        assert progress.retired_answers() == [archived]
        assert bool(progress.get(lesson_id)["completed"]) is complete


def test_m2_mixed_retired_check_and_valid_retry_complete_enrols_and_serves_recall(
    pack_dir, generation
):
    db = generation / "progress.db"
    at = 1_700_000_000.0
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(2, "contrast", correct=False, clock=lambda: at)
        progress.record_check(2, "back-down", correct=True, clock=lambda: at + 1)
    archived_first, surviving_retry = _rows(db, "responses")
    fields = ("lesson_id", "kind", "body", "correct", "updated")
    now = [at + 3600.0]

    app = create_app(
        pack_dir=pack_dir,
        data_dir=generation,
        probe=_absent,
        list_devices=lambda: [],
        managed=True,
        clock=lambda: now[0],
    )
    with TestClient(app, headers=KIOSK) as client:
        progress = client.app.state.progress
        assert _rows(db, "responses") == [surviving_retry]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]
        assert progress.get_check(2) is None

        initial = client.get("/lesson/2")
        assert initial.status_code == 200
        initial_check = initial.text.partition(
            '<section class="stage-panel" data-stage="check"'
        )[2].partition("</section>")[0]
        assert 'data-committed-choice="back-down"' in initial_check
        assert "Try another" in initial_check

        posted = client.post(
            "/api/check?lesson_id=2", data={"choice": "further-up"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/2"

        completed = client.post("/api/complete?lesson_id=2")
        assert completed.status_code == 200 and completed.json() == {"completed": True, "lesson": 2}
        assert 2 in progress.get_retrieval([2]), (
            "completing upgraded Lesson 2 with a valid surviving retry did not enrol recall"
        )

        now[0] += 86400.0
        due = client.get("/lesson/3")
        assert due.status_code == 200
        assert 'data-stage="recall"' in due.text
        assert "RECALL &middot; CARD 1 OF 1 &middot; FROM LESSON 2" in due.text
        assert 'action="/api/recall?lesson_id=3&amp;source=2&amp;card=1"' in due.text

        answered = client.post(
            "/api/recall?lesson_id=3&source=2&card=1",
            data={"choice": "back-down"},
            follow_redirects=False,
        )
        assert answered.status_code == 303
        assert answered.headers["location"] == "/lesson/3?recall=answered&source=2&card=1"

        feedback = client.get(answered.headers["location"])
        assert feedback.status_code == 200
        assert 'data-stage="recall"' in feedback.text
        assert "verdict--hit" in feedback.text
        assert '<span class="verdict__tag">Right</span>' in feedback.text
        assert 'href="/lesson/3?recall=done"' in feedback.text

        ret = progress.get_retrieval([2])[2]
        assert (ret["box"], ret["seen"], ret["correct"], ret["last_choice"]) == (
            2, 1, 1, "back-down")
        recall_event, = (
            e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"
        )
        assert recall_event["payload"] == {"lesson": 3, "source": 2, "correct": True, "box": 2}
        assert progress.get_check(2) is None
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [
            ("check_retry", "further-up", 0)]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]


def test_m2_already_completed_mixed_upgrade_keeps_due_recall_card_and_submission(
    pack_dir, generation
):
    db = generation / "progress.db"
    at = 1_700_000_000.0
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(2, "contrast", correct=False, clock=lambda: at)
        progress.record_check(2, "back-down", correct=True, clock=lambda: at + 1)
        progress.mark_completed(2, clock=lambda: at + 2)
        progress.enroll_recall([2], now=at + 2)
    archived_first, surviving_retry = _rows(db, "responses")
    fields = ("lesson_id", "kind", "body", "correct", "updated")
    now = [at + 86400.0 + 10.0]

    app = create_app(
        pack_dir=pack_dir,
        data_dir=generation,
        probe=_absent,
        list_devices=lambda: [],
        managed=True,
        clock=lambda: now[0],
    )
    with TestClient(app, headers=KIOSK) as client:
        progress = client.app.state.progress
        assert _rows(db, "responses") == [surviving_retry]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]
        assert progress.get_check(2) is None
        assert 2 in progress.get_retrieval([2])

        due = client.get("/lesson/3")
        assert due.status_code == 200
        assert 'data-stage="recall"' in due.text, (
            "already-completed mixed upgrade kept a due retrieval row but hid its recall card"
        )
        assert "RECALL &middot; CARD 1 OF 1 &middot; FROM LESSON 2" in due.text
        assert 'action="/api/recall?lesson_id=3&amp;source=2&amp;card=1"' in due.text

        answered = client.post(
            "/api/recall?lesson_id=3&source=2&card=1",
            data={"choice": "back-down"},
            follow_redirects=False,
        )
        assert answered.status_code == 303
        assert answered.headers["location"] == "/lesson/3?recall=answered&source=2&card=1"

        feedback = client.get(answered.headers["location"])
        assert feedback.status_code == 200
        assert 'data-stage="recall"' in feedback.text
        assert "verdict--hit" in feedback.text
        assert '<span class="verdict__tag">Right</span>' in feedback.text

        ret = progress.get_retrieval([2])[2]
        assert (ret["box"], ret["seen"], ret["correct"], ret["last_choice"]) == (
            2, 1, 1, "back-down")
        recall_event, = (
            e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"
        )
        assert recall_event["payload"] == {"lesson": 3, "source": 2, "correct": True, "box": 2}
        assert progress.get_check(2) is None
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [
            ("check_retry", "back-down", 1),
        ]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]


def test_m2_already_completed_mixed_upgrade_backfills_recall_and_serves_after_retry(
    pack_dir, generation
):
    db = generation / "progress.db"
    at = 1_700_000_000.0
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(2, "contrast", correct=False, clock=lambda: at)
        progress.record_check(2, "back-down", correct=True, clock=lambda: at + 1)
        progress.mark_completed(2, clock=lambda: at + 2)
    archived_first, surviving_retry = _rows(db, "responses")
    fields = ("lesson_id", "kind", "body", "correct", "updated")
    now = [at + 3600.0]

    app = create_app(
        pack_dir=pack_dir,
        data_dir=generation,
        probe=_absent,
        list_devices=lambda: [],
        managed=True,
        clock=lambda: now[0],
    )
    with TestClient(app, headers=KIOSK) as client:
        progress = client.app.state.progress
        assert _rows(db, "responses") == [surviving_retry]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]
        assert progress.get_check(2) is None
        assert 2 in progress.get_retrieval([2]), (
            "startup backfill did not enrol already-completed Lesson 2 with a valid surviving retry"
        )

        posted = client.post(
            "/api/check?lesson_id=2", data={"choice": "further-up"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/2"

        now[0] += 86400.0
        due = client.get("/lesson/3")
        assert due.status_code == 200
        assert 'data-stage="recall"' in due.text
        assert "RECALL &middot; CARD 1 OF 1 &middot; FROM LESSON 2" in due.text
        assert 'action="/api/recall?lesson_id=3&amp;source=2&amp;card=1"' in due.text

        answered = client.post(
            "/api/recall?lesson_id=3&source=2&card=1",
            data={"choice": "back-down"},
            follow_redirects=False,
        )
        assert answered.status_code == 303
        assert answered.headers["location"] == "/lesson/3?recall=answered&source=2&card=1"

        feedback = client.get(answered.headers["location"])
        assert feedback.status_code == 200
        assert 'data-stage="recall"' in feedback.text
        assert "verdict--hit" in feedback.text
        assert '<span class="verdict__tag">Right</span>' in feedback.text

        ret = progress.get_retrieval([2])[2]
        assert (ret["box"], ret["seen"], ret["correct"], ret["last_choice"]) == (
            2, 1, 1, "back-down")
        assert progress.get_check(2) is None
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 2]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [
            ("check_retry", "further-up", 0)]
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == [archived_first]


@pytest.mark.parametrize(
    "key,correct,retry_key,retry_correct",
    [
        ("fiftytwo", True, "sixteen", False),
        ("sixteen", False, "fiftytwo", True),
    ],
    ids=["fiftytwo", "sixteen"],
)
def test_m4_historical_check_answers_archive_with_body_grade_and_time_intact(
    pack_dir, generation, key, correct, retry_key, retry_correct
):
    db = generation / "progress.db"
    at = 1_700_000_000.0
    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(4, key, correct=correct, clock=lambda: at)
        progress.record_check(4, retry_key, correct=retry_correct, clock=lambda: at + 1)
        progress.record_check(1, "gap", correct=True, clock=lambda: at + 2)
    before = _rows(db, "responses")
    assert before == [
        {"lesson_id": 1, "kind": "check", "body": "gap", "correct": 1, "updated": at + 2},
        {"lesson_id": 4, "kind": "check", "body": key, "correct": int(correct), "updated": at},
        {
            "lesson_id": 4,
            "kind": "check_retry",
            "body": retry_key,
            "correct": int(retry_correct),
            "updated": at + 1,
        },
    ]
    control, *retired = before

    response = _readiness(pack_dir, generation)
    body = response.json()
    assert response.status_code == 200, body
    assert body["ready"] is True
    assert sorted(body["retired"], key=_answer_id) == [
        {"lesson_id": 4, "kind": "check", "key": key},
        {"lesson_id": 4, "kind": "check_retry", "key": retry_key},
    ]
    assert _rows(db, "responses") == before

    fields = ("lesson_id", "kind", "body", "correct", "updated")
    with TestClient(_public_app(pack_dir, generation)) as client:
        assert _rows(db, "responses") == [control]
        progress = client.app.state.progress
        archived = sorted(progress.retired_answers(), key=_answer_id)
        assert [{field: row[field] for field in fields} for row in archived] == retired
        assert progress.get_check(4) is None
        assert progress.get_latest_check(4) is None

        page = client.get("/lesson/4")
        assert page.status_code == 200
        check = _section(page.text, "check")
        assert 'action="/api/check?lesson_id=4"' in check
        assert 'name="choice"' in check
        assert "Commit answer" in check
        assert "checked" not in check
        assert "data-committed-choice" not in check
        assert "check__result" not in check

    with TestClient(_public_app(pack_dir, generation)) as restarted:
        assert sorted(restarted.app.state.progress.retired_answers(), key=_answer_id) == archived

    after_readiness = _readiness(pack_dir, generation)
    after_body = after_readiness.json()
    assert after_readiness.status_code == 200, after_body
    assert after_body["ready"] is True
    assert after_body["retired"] == []


@pytest.mark.parametrize(
    "key,correct",
    [("fiftytwo", True), ("sixteen", False)],
    ids=["fiftytwo", "sixteen"],
)
def test_m4_historical_check_failed_startup_archive_blocks_recall_until_current_check(
    pack_dir, generation, monkeypatch, key, correct
):
    db = generation / "progress.db"
    lesson4 = load_lessons(pack_dir)[4]
    at = 1_700_000_000.0
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_opened(4, clock=lambda: at - 2)
        progress.record_stage(4, "check", lesson4.stage_order.index("check"), clock=lambda: at - 1)
        progress.record_check(4, key, correct=correct, clock=lambda: at)
        progress.mark_completed(4, clock=lambda: at + 1)
    before_responses = _rows(db, "responses")
    assert before_responses == [
        {"lesson_id": 4, "kind": "check", "body": key, "correct": int(correct), "updated": at},
    ]

    archive_retired = Progress.archive_retired_answers
    failures = []

    def disk_full_once(self, lessons, *, now=None):
        if not failures:
            failures.append("database or disk is full")
            raise sqlite3.OperationalError(failures[0])
        return archive_retired(self, lessons, now=now)

    monkeypatch.setattr(Progress, "archive_retired_answers", disk_full_once)
    now = [at + 3600.0]
    app = create_app(
        pack_dir=pack_dir,
        data_dir=generation,
        probe=_absent,
        list_devices=lambda: [],
        managed=True,
        clock=lambda: now[0],
    )
    fields = ("lesson_id", "kind", "body", "correct", "updated")
    with TestClient(app, headers=KIOSK) as client:
        progress = client.app.state.progress
        assert failures == ["database or disk is full"]
        assert _rows(db, "responses") == before_responses
        assert progress.retired_answers() == []
        assert progress.get_check(4, lesson=lesson4) is None
        assert progress.get_latest_check(4, lesson=lesson4) is None
        assert progress.get_check(4) == {"choice": key, "correct": correct}
        assert _rows(db, "retrieval") == [], (
            f"startup backfill enrolled recall on historical lesson 4 check {key!r}"
        )

        completed = client.post("/api/complete?lesson_id=4")
        assert completed.status_code == 200
        assert completed.json() == {"completed": True, "lesson": 4}
        assert _rows(db, "retrieval") == [], (
            f"POST /api/complete?lesson_id=4 enrolled recall on historical check {key!r}"
        )

        now[0] += 86400.0 * 3
        page = client.get("/lesson/6")
        assert page.status_code == 200
        assert 'data-stage="recall"' not in page.text
        assert 'action="/api/recall?' not in page.text

        refused = client.post(
            "/api/recall?lesson_id=6&source=4&card=1",
            data={"choice": "twenty"},
            follow_redirects=False,
        )
        assert refused.status_code == 400
        assert refused.json()["recorded"] is False
        assert _rows(db, "retrieval") == []
        assert [e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"] == []

        posted = client.post(
            "/api/check?lesson_id=4", data={"choice": "twenty"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/4"
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == before_responses
        rows = [row for row in _rows(db, "responses") if row["lesson_id"] == 4]
        assert [(r["kind"], r["body"], r["correct"]) for r in rows] == [("check", "twenty", 1)]
        assert progress.get_check(4) == {"choice": "twenty", "correct": True}
        assert 4 in progress.get_retrieval([4])

        immediate = client.get("/lesson/6")
        assert immediate.status_code == 200
        assert 'data-stage="recall"' not in immediate.text

        now[0] += 86400.0 * 2
        due = client.get("/lesson/6")
        assert due.status_code == 200
        assert 'data-stage="recall"' in due.text
        assert "RECALL &middot; CARD 1 OF 1 &middot; FROM LESSON 4" in due.text
        assert 'action="/api/recall?lesson_id=6&amp;source=4&amp;card=1"' in due.text

        answered = client.post(
            "/api/recall?lesson_id=6&source=4&card=1",
            data={"choice": "twenty"},
            follow_redirects=False,
        )
        assert answered.status_code == 303
        assert answered.headers["location"] == "/lesson/6?recall=answered&source=4&card=1"

        feedback = client.get(answered.headers["location"])
        assert feedback.status_code == 200
        assert 'data-stage="recall"' in feedback.text
        assert "verdict--hit" in feedback.text
        assert '<span class="verdict__tag">Right</span>' in feedback.text

        ret = progress.get_retrieval([4])[4]
        assert (ret["box"], ret["seen"], ret["correct"], ret["last_choice"]) == (2, 1, 1, "twenty")
        recall_event, = (
            e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"
        )
        assert recall_event["payload"] == {"lesson": 6, "source": 4, "correct": True, "box": 2}


@pytest.mark.parametrize(
    "key,correct",
    [("fiftytwo", True), ("sixteen", False)],
    ids=["fiftytwo", "sixteen"],
)
def test_m4_historical_check_failed_startup_archive_hides_existing_due_recall_until_current_check(
    pack_dir, generation, monkeypatch, key, correct
):
    db = generation / "progress.db"
    lesson4 = load_lessons(pack_dir)[4]
    at = 1_700_000_000.0
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_opened(4, clock=lambda: at - 2)
        progress.record_stage(4, "check", lesson4.stage_order.index("check"), clock=lambda: at - 1)
        progress.record_check(4, key, correct=correct, clock=lambda: at)
        progress.mark_completed(4, clock=lambda: at + 1)
    _write(db, "INSERT INTO retrieval VALUES (4, 1, ?, 2, 1, ?)", at + 1, key)
    before_responses = _rows(db, "responses")
    before_retrieval = _rows(db, "retrieval")

    archive_retired = Progress.archive_retired_answers
    failures = []

    def disk_full_once(self, lessons, *, now=None):
        if not failures:
            failures.append("database or disk is full")
            raise sqlite3.OperationalError(failures[0])
        return archive_retired(self, lessons, now=now)

    monkeypatch.setattr(Progress, "archive_retired_answers", disk_full_once)
    now = [at + 86400.0 * 3]
    app = create_app(
        pack_dir=pack_dir,
        data_dir=generation,
        probe=_absent,
        list_devices=lambda: [],
        managed=True,
        clock=lambda: now[0],
    )
    fields = ("lesson_id", "kind", "body", "correct", "updated")
    with TestClient(app, headers=KIOSK) as client:
        progress = client.app.state.progress
        assert failures == ["database or disk is full"]
        assert _rows(db, "responses") == before_responses
        assert progress.retired_answers() == []

        page = client.get("/lesson/6")
        assert page.status_code == 200
        assert 'data-stage="recall"' not in page.text
        assert 'action="/api/recall?' not in page.text
        assert _rows(db, "retrieval") == before_retrieval

        refused = client.post(
            "/api/recall?lesson_id=6&source=4&card=1",
            data={"choice": "twenty"},
            follow_redirects=False,
        )
        assert refused.status_code == 400
        assert refused.json()["recorded"] is False
        assert _rows(db, "retrieval") == before_retrieval
        assert [e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"] == []

        posted = client.post(
            "/api/check?lesson_id=4", data={"choice": "twenty"}, follow_redirects=False
        )
        assert posted.status_code == 303 and posted.headers["location"] == "/lesson/4"
        assert [{f: r[f] for f in fields} for r in progress.retired_answers()] == before_responses
        assert progress.get_check(4) == {"choice": "twenty", "correct": True}
        assert progress.get_latest_check(4, lesson=lesson4) == {
            "choice": "twenty",
            "correct": True,
            "retry": False,
        }

        due = client.get("/lesson/6")
        assert due.status_code == 200
        assert 'data-stage="recall"' in due.text
        assert "RECALL &middot; CARD 1 OF 1 &middot; FROM LESSON 4" in due.text
        assert 'action="/api/recall?lesson_id=6&amp;source=4&amp;card=1"' in due.text

        answered = client.post(
            "/api/recall?lesson_id=6&source=4&card=1",
            data={"choice": "twenty"},
            follow_redirects=False,
        )
        assert answered.status_code == 303
        assert answered.headers["location"] == "/lesson/6?recall=answered&source=4&card=1"

        feedback = client.get(answered.headers["location"])
        assert feedback.status_code == 200
        assert 'data-stage="recall"' in feedback.text
        assert "verdict--hit" in feedback.text
        assert '<span class="verdict__tag">Right</span>' in feedback.text

        ret = progress.get_retrieval([4])[4]
        assert (ret["box"], ret["seen"], ret["correct"], ret["last_choice"]) == (2, 3, 2, "twenty")
        recall_event, = (
            e for e in read_events(generation / "events.jsonl") if e["kind"] == "recall"
        )
        assert recall_event["payload"] == {"lesson": 6, "source": 4, "correct": True, "box": 2}


@pytest.mark.parametrize("lesson_id,old_key", [
    (lid, key) for lid, keys in (
        (1, ("higher", "lower", "same")),
        (2, ("gain", "theme", "antenna")),
        (3, ("left", "right", "unknown")),
        (57, ("louder-audio", "more-power")),
        (57, ("vfo-mr", "ab", "ptt")),
        (58, ("raise-sql", "lower-sql", "press-ptt")),
    ) for key in keys
])
def test_completed_pilot_archives_both_attempts(tmp_path, monkeypatch, generation,
                                                lesson_id, old_key):
    lesson = load_lessons(PACK_DIR)[lesson_id]
    db = generation / "progress.db"
    checking = lesson_id in (2, 58) or old_key in ("vfo-mr", "ab", "ptt")
    kinds = ("check", "check_retry") if checking else (PREDICTION, PREDICTION_AFTER_REVEAL)
    with closing(Progress(db, managed=True)) as progress:
        progress.mark_completed(lesson_id)
    for kind in kinds:
        _write(db, "INSERT INTO responses VALUES (?, ?, ?, ?, ?)",
               lesson_id, kind, old_key, 12.0, 1)
    with _unit46_client(tmp_path, monkeypatch, data_dir=generation, managed=True) as client:
        progress = client.app.state.progress
        archived = progress.retired_answers()
        assert sorted((r["kind"], r["body"], r["correct"]) for r in archived) == [
            (kind, old_key, 1) for kind in kinds
        ]
        assert not _rows(db, "responses")
        assert progress.get(lesson_id)["completed"]
        if checking:
            assert progress.get_check(lesson_id) is None
            answer = lesson.check["answer"]
            response = client.post(f"/api/check?lesson_id={lesson_id}", data={"choice": answer},
                                   follow_redirects=False)
            assert progress.get_check(lesson_id) == {"choice": answer, "correct": True}
        else:
            response = client.post(f"/api/predict?lesson_id={lesson_id}",
                                   data={"prediction": lesson.answer[0]}, follow_redirects=False)
            assert progress.get_correct(lesson_id) is None
            assert _rows(db, "responses")[0]["kind"] == PREDICTION_AFTER_REVEAL
        assert response.status_code == 303
        assert progress.get(lesson_id)["completed"]
        assert progress.retired_answers() == archived


@pytest.mark.parametrize("lid", (1, 2, 3, 4, 13, 57, 58))
def test_pilot_keeps_current_answer_keys_active(lid):
    lesson = load_lessons(PACK_DIR)[lid]
    for kind in (PREDICTION, PREDICTION_AFTER_REVEAL):
        for choice in lesson.choices:
            assert (lid, kind, choice["key"]) not in RETIRED_ANSWER_KEYS
    if lid == 13:
        assert lesson.check is None
        return
    for kind in ("check", "check_retry"):
        for choice in lesson.check["choices"]:
            assert (lid, kind, choice["key"]) not in RETIRED_ANSWER_KEYS
