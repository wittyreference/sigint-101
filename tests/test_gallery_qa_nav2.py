# ABOUTME: Pins the gallery's lesson, hunt, exam, and receiver behavior through the real console.
# ABOUTME: Uses temporary learner stores and injected probes without starting radio tools.

import random

from fastapi.testclient import TestClient

from sigint101 import lessons
from sigint101.app import PACK_DIR, create_app
from sigint101.challenges import CHALLENGES, challenge_for
from sigint101.exam import build_exam
from sigint101.hardware import RadioProbe
from sigint101.progress import Progress
from sigint101.retrieval import DAY_S
from sigint101.solos import find_leaked_words
from tests.test_app import FIXTURE_PACKS, _absent, _client, _present
from tests.test_gallery_qa_nav import SOLO_ROUTES
from tests.test_gallery_qa_nav import _client as _shipped_client
from tests.test_instrument_panels_fit import _LayoutHTML, _one
from tests.test_lesson_m9 import (
    _lesson_page,
    _only,
    _put_unit46_pulse_pair,
    _text,
    _unit46_client,
    _view,
)
from tests.test_meteor_routes import Sweep
from tests.test_solos import _solo_client
from tests.test_templates import CHOICES, _console, _section, _text_lesson

MISSING_RECORDING = "No recording on this kit yet"
SHOWN_RECORDING = "Recording shown earlier"
SOLO_GOAL = "Goal: one live reception in this band before time runs out."
CAPSTONE_TITLE = "Capstone · hear all 3 bands"
SOLO_NOTICE = "No RTL-\u2060SDR attached: the timer still runs."
POCSAG_PROMPT = (
    "Log a live ADS-B, APRS, pager (POCSAG), ACARS, AIS or DMR/P25 reception within 15 minutes."
)
TOPIC_TITLES = {
    "T1": "COMMISSION'S RULES",
    "T2": "OPERATING PROCEDURES",
    "T3": "RADIO WAVE PROPAGATION",
    "T4": "AMATEUR RADIO PRACTICES",
    "T5": "ELECTRICAL PRINCIPLES",
    "T6": "ELECTRONIC AND ELECTRICAL COMPONENTS",
    "T7": "PRACTICAL CIRCUITS",
    "T8": "SIGNALS AND EMISSIONS",
    "T9": "ANTENNAS AND FEED LINES",
    "T0": "SAFETY",
}


def _page(client, path):
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 200, f"GET {path} returned {response.status_code}"
    return _LayoutHTML(response.text).root


def _veil_axis(html):
    predict = _view(html, "predict")
    frozen = _one(predict.descendants(), "decoder--frozen")
    return _text(_one(frozen.descendants(), "decoder__axis"))


def test_veil_caption_names_a_recording_only_when_one_was_shown(tmp_path, monkeypatch):
    failures = []
    with _unit46_client(tmp_path, monkeypatch) as client:
        for pack_id in (18, 19, 29):
            html = _lesson_page(client, pack_id, "predict")
            axis = _veil_axis(html)
            if axis != MISSING_RECORDING or SHOWN_RECORDING in html:
                failures.append(f"/lesson/{pack_id} without recording: {axis!r}")

        recording = tmp_path / "lesson-recordings" / "flock-detections.webp"
        recording.parent.mkdir()
        recording.write_bytes(b"nonempty stage figure")
        monkeypatch.setattr(lessons, "STATIC_DIR", tmp_path)
        axis = _veil_axis(_lesson_page(client, 18, "predict"))
        if axis != SHOWN_RECORDING:
            failures.append(f"/lesson/18 with recording: {axis!r}")
    assert not failures, "incorrect predict veil caption: " + "; ".join(failures)


def test_meteor_status_reports_no_radio_without_a_dongle(tmp_path):
    def status(probe, directory):
        with TestClient(create_app(data_dir=directory, pack_dir=FIXTURE_PACKS,
                                   probe=probe, sweeper_factory=Sweep)) as client:
            response = client.get("/api/meteor")
        assert response.status_code == 200
        return response.json()

    present = status(_present, tmp_path / "present")
    assert (present["available"], present["state"], present["reason"]) == (
        True, "idle", "Ready to listen",
    )
    absent = status(_absent, tmp_path / "absent")
    assert isinstance(absent["passes"], list) and absent["passes"] == present["passes"]
    expected = {
        "available": False,
        "cause": "no_radio",
        "reason": "no RTL-SDR on the USB bus — plug in the RTL-SDR",
        "message": "No RTL-\u2060SDR on the USB bus.",
        "next_step": "Plug in the RTL-\u2060SDR.",
    }
    assert {key: absent.get(key) for key in expected} == expected, "idle Meteor misses its refusal"


def test_solo_screens_state_the_goal(tmp_path):
    failures = []
    with _shipped_client(tmp_path) as client:
        for path in SOLO_ROUTES:
            page = _page(client, path)
            if path == "/capstone":
                title = _text(_one(page.descendants(), "statusbar__title"))
                if title != CAPSTONE_TITLE:
                    failures.append(f"{path}: status bar title {title!r}")
                if any("data-solo-goal" in node.attrs for node in page.descendants()):
                    failures.append(f"{path}: single-band goal shown on the multi-band hunt")
            else:
                hunt = _only(page, "data-solo-view", "hunt")
                goals = [
                    _text(node) for node in hunt.descendants() if "data-solo-goal" in node.attrs
                ]
                if goals != [SOLO_GOAL]:
                    failures.append(f"{path}: expected a goal in the hunt view, got {goals!r}")
    assert not failures, "; ".join(failures)


def test_started_solo_warns_when_no_radio_is_attached(tmp_path):
    api = "/api/solos/u4-solo"
    with _solo_client(tmp_path / "present", probe=_present) as client:
        response = client.post(f"{api}/start")
        assert response.status_code == 200
        assert response.json()["state"] == "active" and response.json().get("notice") is None

    with _solo_client(tmp_path / "absent", probe=_absent) as client:
        idle = client.get(api)
        assert idle.status_code == 200
        assert idle.json()["state"] == "idle" and idle.json().get("notice") is None
        assert _text(_only(_page(client, "/unit/4/solo"), "data-solo-evidence")) != SOLO_NOTICE

        started = client.post(f"{api}/start")
        active = client.get(api)
        evidence = _text(_only(_page(client, "/unit/4/solo"), "data-solo-evidence"))
        for response in (started, active):
            assert response.status_code == 200
            assert response.json()["state"] == "active" and response.json()["remaining_s"] > 0

        lora_api = "/api/solos/u9-solo"
        for response in (client.post(f"{lora_api}/start"), client.get(lora_api)):
            assert response.status_code == 200
            assert response.json()["state"] == "active" and response.json().get("notice") is None

    notices = (started.json().get("notice"), active.json().get("notice"), evidence)
    assert notices == (SOLO_NOTICE,) * 3, f"Start, poll, and Solo page notices: {notices!r}"
    assert find_leaked_words(notices[0]) == []


def test_started_live_find_warns_when_no_radio_is_attached(tmp_path):
    failures = []
    with _shipped_client(tmp_path / "absent", probe=_absent, list_devices=lambda: ()) as client:
        for challenge in CHALLENGES:
            unit = challenge.unit_id
            api, path = f"/api/challenges/{unit}", f"/unit/{unit}/challenge"
            idle = client.get(api)
            assert idle.status_code == 200 and idle.json()["state"] == "idle"
            idle_evidence = _text(_only(_page(client, path), "data-find-evidence")) or None
            idle_notices = (idle.json().get("notice"), idle_evidence)
            if idle_notices != (None, None):
                failures.append(f"unit {unit} idle poll and page notices: {idle_notices!r}")

            started = client.post(f"{api}/start")
            active = client.get(api)
            for response in (started, active):
                assert response.status_code == 200
                assert response.json()["state"] == "active" and response.json()["remaining_s"] > 0
            evidence = _text(_only(_page(client, path), "data-find-evidence")) or None
            notices = (started.json().get("notice"), active.json().get("notice"), evidence)
            expected = SOLO_NOTICE if unit in (4, 5) else None
            if notices != (expected,) * 3:
                failures.append(f"unit {unit} active Start, poll, and page notices: {notices!r}")
            elif expected is not None and (leaked := find_leaked_words(notices[0])):
                failures.append(f"unit {unit} notice leaks {leaked!r}")

    with _shipped_client(tmp_path / "present", probe=_present, list_devices=lambda: ()) as client:
        started = client.post("/api/challenges/4/start")
        assert started.status_code == 200 and started.json()["state"] == "active"
        if started.json().get("notice") is not None:
            failures.append(f"unit 4 with a radio: {started.json()['notice']!r}")
    assert not failures, "; ".join(failures)


def test_an_unknown_probe_is_not_an_absent_radio(tmp_path):
    probes = (
        ("present", _present(), None),
        ("absent", RadioProbe(False, "lsusb", "no RTL2832U on USB bus"), SOLO_NOTICE),
        ("unknown", RadioProbe(False, "lsusb", "probe failed: test", known=False), None),
    )
    meteor_path = "/api/meteor"
    offenders = []
    plain_idle = None
    for label, probe, expected_notice in probes:
        with _shipped_client(tmp_path / label, probe=lambda: probe, sweeper_factory=Sweep,
                             list_devices=lambda: ()) as client:
            response = client.get(meteor_path)
            assert response.status_code == 200, (label, response.text)
            meteor = response.json()
            cause = meteor.get("cause")
            if label == "present":
                plain_idle = meteor
                status = (meteor["available"], meteor["state"], meteor["reason"], cause)
                if status != (True, "idle", "Ready to listen", None):
                    offenders.append(f"{label} GET {meteor_path}: {status!r}")
            elif label == "absent" and cause != "no_radio":
                offenders.append(f"{label} GET {meteor_path}: cause {cause!r}, expected 'no_radio'")
            elif label == "unknown" and meteor != plain_idle:
                offenders.append(f"{label} GET {meteor_path}: expected plain idle, cause {cause!r}")

            for path in ("/api/solos/u5-solo", "/api/challenges/5"):
                for method, url, state, notice in (
                    ("GET", path, "idle", None),
                    ("POST", f"{path}/start", "active", expected_notice),
                    ("GET", path, "active", expected_notice),
                ):
                    response = client.request(method, url)
                    assert response.status_code == 200, (label, method, url, response.text)
                    body = response.json()
                    assert body["state"] == state, (label, method, url, body)
                    actual = body.get("notice")
                    if actual != notice:
                        offenders.append(f"{label} {method} {url} ({state}): notice {actual!r}, "
                                         f"expected {notice!r}")
    assert not offenders, "; ".join(offenders)


def test_live_find_prompt_names_pocsag(tmp_path):
    with _shipped_client(tmp_path) as client:
        prompt = _text(_only(_page(client, "/unit/5/challenge"), "data-find-prompt"))
    assert (challenge_for(5).prompt, prompt) == (POCSAG_PROMPT,) * 2


def test_restart_is_not_primary_while_a_hunt_runs(tmp_path):
    cases = (
        ("/unit/4/solo", "/api/solos/u4-solo/start", "data-solo-start"),
        ("/capstone", "/api/solos/capstone-4-9/start", "data-solo-start"),
        ("/unit/4/challenge", "/api/challenges/4/start", "data-find-start"),
    )
    failures = []
    with _shipped_client(tmp_path) as client:
        for path, start_url, attr in cases:
            start = _only(_page(client, path), attr)
            assert _text(start) == "Start" and "disabled" not in start.attrs
            assert "btn--primary" in start.classes and "btn--secondary" not in start.classes

            response = client.post(start_url)
            assert response.status_code == 200 and response.json()["state"] == "active"
            restart = _only(_page(client, path), attr)
            assert _text(restart) == "Restart" and "disabled" not in restart.attrs
            if "btn--secondary" not in restart.classes or "btn--primary" in restart.classes:
                failures.append(f"{path}: running hunt's Restart classes: {restart.classes!r}")
    assert not failures, "; ".join(failures)


def _finish_practice_exam(app, *, misses=0):
    pool, store = app.state.exam_pool, app.state.exam_store
    sheet = build_exam(pool, rng=random.Random(306))
    assert len(sheet) == 35
    store.start_sim([q.id for q in sheet])
    for i, question in enumerate(sheet):
        answer = question.answer
        if i < misses:
            answer = next(choice for choice in question.options if choice != answer)
        assert store.record_sim_answer(question.id, answer)
    return sheet


def test_practice_exam_results_go_back_to_the_exam(tmp_path):
    with _client(tmp_path) as client:
        _finish_practice_exam(client.app)
        back = _one(_page(client, "/exam/sim/results").descendants(), "btn-back")
    assert (back.attrs.get("href"), _text(back)) == ("/exam", "Exam")


def test_recall_drops_skip_after_the_last_answer(tmp_path):
    packs = lessons.load_lessons(PACK_DIR)
    t0 = 1_700_000_000.0
    failures = []
    for sources in ((2, 3), (2,)):
        data = tmp_path / str(len(sources))
        data.mkdir()
        progress = Progress(data / "progress.db")
        try:
            for i, source in enumerate(sources):
                progress.record_check(source, packs[source].check["answer"], correct=True)
                progress.mark_completed(source)
                progress.enroll_recall([source], now=t0 + i)
        finally:
            progress.close()

        with _shipped_client(data, clock=lambda: t0 + 2 * DAY_S) as client:
            path = "/lesson/4"
            for card, source in enumerate(sources, 1):
                post_url = f"/api/recall?lesson_id=4&source={source}&card={card}"
                unanswered = _page(client, path)
                assert _only(unanswered, "data-choice-commit").attrs["action"] == post_url
                assert _text(_one(unanswered.descendants(), "recall__skip")) == "Skip"
                response = client.post(post_url, data={"choice": packs[source].check["answer"]},
                                       follow_redirects=False)
                assert response.status_code == 303
                answered = _page(client, response.headers["location"])
                assert _one(answered.descendants(), "verdict--hit")
                path = f"/lesson/4?recall=card&card={card + 1}"
                last = card == len(sources)
                action = _only(answered, "href", "/lesson/4?recall=done" if last else path)
                assert _text(action) == ("Start lesson" if last else "Next card")
                skips = [_text(el) for el in answered.descendants() if "recall__skip" in el.classes]
                if skips != ([] if last else ["Skip"]):
                    failures.append(f"answered card {card} of {len(sources)}: Skip links {skips!r}")
    assert not failures, "; ".join(failures)


def test_capture_states_its_purpose(tmp_path):
    with _shipped_client(tmp_path) as client:
        page = _page(client, "/capture")
    purpose = _only(page, "data-capture-purpose")
    assert _text(purpose) == (
        "Records 9 s of the tuned band as a private SigMF clip on this kit. Receive only."
    )


def test_pack_50_frame_says_a_waterfall_plays_no_sound():
    frame = lessons.load_lesson_file(PACK_DIR / "50-portapack-find-hear.yaml").stages["frame"]
    assert "A waterfall shows power; it plays no sound." in frame
    assert "only draws power" not in frame


def test_pack_9_replay_strip_names_the_recording_plainly(tmp_path, monkeypatch):
    _put_unit46_pulse_pair(tmp_path / "recordings")
    with _unit46_client(tmp_path, monkeypatch) as client:
        explain = _view(_lesson_page(client, 9, "explain"), "explain")
    text = _text(_only(explain, "data-pulse-replay"))
    assert "REPLAY · bench sensor, 433.92 MHz" in text and "u4-ism-bench" not in text, text


def test_observe_heading_without_a_call():
    args = {"lesson": _text_lesson(), "current_stage": "observe"}
    committed = _console(**args, prediction_committed=True, committed_choice=CHOICES[0]["key"])
    unlocked = _console(**args, unlocked_choice=CHOICES[0]["key"])
    assert ">Check your call</h1>" in _section(committed, "observe")
    assert ">Check your call</h1>" in _section(unlocked, "observe")
    no_call = _console(**args, prediction_committed=False)
    heading = _one(_view(no_call, "observe").descendants(), "stage-panel__title")
    assert _text(heading) == "Observe"


def test_unlocked_hint_names_the_next_step_button():
    args = {"lesson": _text_lesson(), "current_stage": "predict",
            "unlocked_choice": CHOICES[0]["key"]}
    exposed = _only(_view(_console(**args, reveal_exposed=True), "predict"), "data-choice-status")
    assert _text(exposed) == exposed.attrs["data-exposed-ready-text"] == (
        "Not locked in — call stays unscored"
    )
    predict = _view(_console(**args), "predict")
    assert _text(_only(predict, "data-nav", "next")) == "Next step"
    status = _only(predict, "data-choice-status")
    assert (_text(status), status.attrs.get("data-ready-text")) == (
        "Not locked in — Next step skips your call",
    ) * 2


def test_lesson_tune_keys_say_freq(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        page = _page(client, "/lesson/2")
    keys = [node for node in page.descendants() if "data-tune-step" in node.attrs]
    assert {key.attrs["data-tune-step"] for key in keys} == {"-1", "1"}
    missing = [key.attrs["data-tune-step"] for key in keys if key.tag != "button" or
               [_text(node) for node in key.descendants() if "rack__adjust-label" in node.classes]
               != ["Freq"]]
    assert not missing, f"lesson tune keys without a Freq label: {missing!r}"


def test_practice_exam_results_name_each_topic(tmp_path):
    with _client(tmp_path) as client:
        sheet = _finish_practice_exam(client.app, misses=3)
        answers = client.app.state.exam_store.sim()["answers"]
        page = _page(client, "/exam/sim/results")

    heading = _one(page.descendants(), "exam-results__breakdown-title")
    topics = _one(page.descendants(), "exam-results__breakdown")
    chips = [node for node in topics.children if node.tag == "li"]
    assert [chip.attrs.get("data-topic") for chip in chips] == list(TOPIC_TITLES), (
        "result chips are missing their ordered data-topic codes"
    )
    name = _only(heading, "data-topic-name")
    assert name.text == " · tap a topic for its name"
    assert _text(heading) == "By topic · tap a topic for its name"
    for chip, (code, title) in zip(chips, TOPIC_TITLES.items()):
        questions = [q for q in sheet if q.subelement == code]
        correct = sum(answers[q.id] == q.answer for q in questions)
        # The HTML parser decodes character references in attribute values.
        assert chip.attrs.get("data-topic-title") == title
        assert "title" not in chip.attrs
        assert _text(chip) == f"{code} {correct}/{len(questions)}"
