# ABOUTME: Build disposable full course logbooks and compare them across two Git commits.
# ABOUTME: Run with OLD NEW from the checkout, or with --fill DIRECTORY for a reusable fixture.
import asyncio
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cases():
    from sigint101 import progress as p

    # Each (lesson, kind) and each lesson position has just one slot per database.
    answers = defaultdict(list)
    for lesson, kind, body in sorted(p.RETIRED_ANSWER_KEYS):
        answers[lesson, kind].append(body)
    for lesson in {1, *p.RETIRED_LESSONS}:
        for kind in (p.PREDICTION, p.PREDICTION_AFTER_REVEAL, p.CHECK, p.CHECK_RETRY):
            answers[lesson, kind].append(f"saved-{lesson}-{kind}")
    stages = {lid: list(spec["from_order"]) for lid, spec in p.STAGE_LAYOUT_MIGRATIONS.items()}
    for lesson in {1, *p.RETIRED_LESSONS}:
        stages.setdefault(lesson, ["predict"])
    for i in range(max(map(len, [*answers.values(), *stages.values()]))):
        yield dict(
            answers=[
                [lid, kind, values[i]] for (lid, kind), values in answers.items() if i < len(values)
            ],
            stages=[
                [lid, values[i % len(values)], i % len(values)] for lid, values in stages.items()
            ],
            lessons=sorted({1, *p.RETIRED_LESSONS}),
        )


def fill(folder, case):
    from sigint101.capture_store import CaptureStore
    from sigint101.exam import ExamStore
    from sigint101.progress import Progress

    folder.mkdir(mode=0o700)
    Progress(folder / "progress.db").close()
    exam = ExamStore(folder / "exam.db")
    exam.record("T1A01", True)
    exam.start_sim(["T1A01", "T1A02"])
    exam.record_sim_answer("T1A01", "A")
    exam.close()
    with sqlite3.connect(folder / "progress.db") as db:
        for lesson in case["lessons"]:
            db.execute("INSERT INTO progress VALUES (?,1,1,1)", (lesson,))
            db.execute("INSERT INTO sort_answers VALUES (?,'card','saved',1,1)", (lesson,))
            db.execute("INSERT INTO retrieval VALUES (?,2,1,1,1,'remembered')", (lesson,))
        db.executemany(
            "INSERT INTO responses(lesson_id,kind,body,updated,correct) VALUES (?,?,?,1,1)",
            case["answers"],
        )
        db.executemany("INSERT INTO stages VALUES (?,?,?,1)", case["stages"])
        db.executescript("""
        INSERT INTO places VALUES ('instrument','fm',1);
        INSERT INTO stamps VALUES ('fm',1,1,'{}','sample');
        INSERT INTO stamp_events VALUES (x'0102');
        INSERT INTO replays_seen VALUES ('fm',1,1,'sample','digest');
        INSERT INTO challenges VALUES (1,1,60,'first');
        INSERT INTO challenge_passes VALUES (1,1,2,'fm','{}','digest','first');
        INSERT INTO solo_attempts VALUES ('solo','first',1,60,'boot',1);
        INSERT INTO solo_passes VALUES ('solo','first',1,1,2,'fm','{}','digest');
        INSERT INTO solo_calls VALUES ('solo','first',1,1,'call','why',1,1,2,'revision');
        INSERT INTO bench_attempts VALUES (1,'first',1,60,'run','sample','digest','id',1);
        INSERT INTO bench_challenge_passes VALUES (1,'first',1,2,60,'sample','digest',1,'key','A');
        """)
    CaptureStore(folder).save(b"\x80\x80", b'{"global":{"core:datatype":"cu8"}}')
    for table, rows in snapshot(folder).items():
        if not rows:
            raise RuntimeError(f"Empty fixture table {table}")


def snapshot(folder):
    result = {}
    for file in ("progress.db", "exam.db"):
        with sqlite3.connect((folder / file).as_uri() + "?mode=ro", uri=True) as db:
            for (name,) in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ):
                cursor = db.execute('SELECT * FROM "' + name.replace('"', '""') + '"')
                columns = [item[0] for item in cursor.description]
                result[file, name] = {frozenset(zip(columns, row)) for row in cursor}
    return result


def books(plan, data):
    # The first book occupies data itself, exactly as on a device. Putting all
    # books under the link would bypass the store's final-component link check.
    yield data
    for i in range(1, len(json.loads(plan.read_text()))):
        yield plan.parent / f"book-{i}"


async def start(plan):
    from sigint101.app import app as default_app
    from sigint101.app import create_app

    for folder in books(plan, None):
        app = default_app if folder is None else create_app(data_dir=folder)
        async with app.router.lifespan_context(app):
            if len(app.state.capture.store.catalog()) != 1:
                raise RuntimeError("Cannot open saved recording")
            if not app.state.lessons or not app.state.exam_pool:
                raise RuntimeError("Cannot open lessons or exam")


def run(folder, action, plan):
    subprocess.run(
        [sys.executable, "-IB", Path(__file__).resolve(), action, plan],
        cwd=folder,
        check=True,
        timeout=240,
    )


def trial(old, new, base, root):
    sys.path.insert(0, str(ROOT))
    from device_updates.signed import git

    before, after = root / "before", root / "after"
    first = before if base == old else root / "first"
    for folder, commit in {first: base, before: old, after: new}.items():
        git(
            root,
            "clone",
            "--no-checkout",
            "--no-hardlinks",
            "--template=",
            str(Path.cwd()),
            folder,
            protocol="file",
        )
        git(folder, "checkout", "--detach", commit)
        if (folder / "data").exists():
            shutil.rmtree(folder / "data")
    data = first / "data"
    if before != first:
        (before / "data").symlink_to(data)
    (after / "data").symlink_to(data)
    plan = root / "plan"
    run(after, "--plan", plan)
    run(first, "--seed", plan)
    run(before, "--start", plan)
    saved = {folder: snapshot(folder) for folder in books(plan, data)}
    run(after, "--start", plan)
    run(before, "--start", plan)
    missing = set()
    for folder, tables in saved.items():
        current = snapshot(folder)
        for table, rows in tables.items():
            remaining = current.get(table, set())
            for row in rows - remaining:
                if not any(row <= item for item in remaining):
                    missing.add((table, tuple(sorted(row))))
    for table, row in sorted(missing, key=repr):
        print(old, *table, dict(row))
    return 2 if missing else 0


def main(action, arg, base=None):
    sys.path.insert(0, str(Path.cwd()))
    path = Path(arg).resolve()
    if action == "--plan":
        path.write_text(json.dumps(list(cases())))
    elif action == "--seed":
        for folder, case in zip(
            books(path, Path.cwd() / "data"), json.loads(path.read_text()), strict=True
        ):
            fill(folder, case)
    elif action == "--fill":
        path.mkdir(mode=0o700)
        for i, case in enumerate(cases()):
            fill(path / str(i), case)
    elif action == "--start":
        asyncio.run(start(path))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            return trial(action, arg, base or action, Path(tmp))


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
