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

from sigint101.app import PACK_DIR, create_app
from sigint101.exam import POOL_PATH
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons
from sigint101.migrations import migrate_store_copy, reviewed_signatures
from sigint101.progress import Progress
from sigint101.snapshot import GENERATION_MARKER_FILENAME
from sigint101.storage import schema_signature
from sigint101.trial import TRIAL_READY_PATH, create_trial_app

REPO_ROOT = Path(__file__).resolve().parent.parent

C2_ANSWERS = (
    (1, "prediction", "wider", False),
    (1, "check", "power", False),
    (1, "check_retry", "hd", True),
)
C3_ANSWERS = ((4, "check", "dial", False),)
RETIRED_ANSWERS = C2_ANSWERS + C3_ANSWERS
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
            "predict": {"wider": "higher", "narrower": "lower"},
            "check": {"power": "gap", "hd": "moved", "two": "weaker"},
        }),
        ("04-ppm-error.yaml", {"check": {"dial": "five", "clock": "twenty", "station": "one"}}),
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


def _readiness(pack_dir, generation):
    trial = create_trial_app(
        pack_dir=pack_dir,
        data_dir=generation,
        pool_path=POOL_PATH,
        release_root=REPO_ROOT,
        require_release_manifest=False,
        probe=_absent,
    )
    with TestClient(trial) as client:
        return client.get(TRIAL_READY_PATH)


def _public_app(pack_dir, generation):
    return create_app(
        pack_dir=pack_dir, data_dir=generation, probe=_absent, list_devices=lambda: [], managed=True
    )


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
            1, "same", correct=False, predict_position=order.index("predict"), clock=time.time
        )
        progress.record_prediction(2, lessons[2].answer[0], correct=True, clock=time.time)
        progress.record_sort_answer(5, "aircraft-am", "legal", correct=True, clock=time.time)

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
