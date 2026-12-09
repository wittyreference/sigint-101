# ABOUTME: Pins the Cardputer parts lesson, its power order, and its route through Unit 12.
# ABOUTME: Shares the Cardputer pack and intro-navigation assertions with Lessons 43 and 44.

import re

import yaml
from fastapi.testclient import TestClient
from markupsafe import escape

from sigint101.app import PACK_DIR, create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import HARDWARE_BADGES, load_lessons, parse_lesson
from sigint101.safety import ANTENNA_NOTICE
from sigint101.units import teaching_order, unit_for_lesson
from tests.test_item_lint import lint_pack
from tests.test_legal_surfaces_retired import _assert_neutral, _strings
from tests.test_predict_prompt_chips import prompt_option_mismatch
from tests.test_templates import _section

PACK = PACK_DIR / "41-meet-cardputer.yaml"
INTRO = ("frame", "demo", "try", "predict", "observe", "explain")
LOCKOUT = re.compile(r"\b(?:do not|don['’]t|must|forbidden|you cannot|you may not)\b", re.I)
DEVICE_SOURCES = {
    "https://docs.m5stack.com/en/cap/Cap_LoRa-1262",
    "https://docs.m5stack.com/en/core/Cardputer_Mesh_Kit",
    "https://docs.m5stack.com/en/guide/cardputer_mesh_kit/meshtastic",
}


def _load_raw():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return yaml.safe_load(PACK.read_text(encoding="utf-8"))


def _load_pack():
    return parse_lesson(_load_raw())


def _check_intro(lesson, lesson_id, hardware=()):
    assert lesson.id == lesson_id
    assert lesson.type == "intro" and lesson.stage_order == INTRO
    assert tuple(lesson.hardware) == tuple(lesson.panels) == hardware
    assert lesson.requires_tx is False and lesson.tune is None
    assert "Takeaway:" in lesson.stages["explain"]
    for stage, cap in {"frame": 141, "demo": 60, "try": 60, "observe": 60, "explain": 120}.items():
        assert len(lesson.stages[stage].split()) <= cap, f"{stage} exceeds {cap} words"


def _check_predict(raw, keys, answer, urls):
    lesson = parse_lesson(raw)
    assert raw["predict_kind"] == "knowledge" and lesson.reveal_label == "In fact"
    assert tuple(choice["key"] for choice in lesson.choices) == keys
    assert tuple(lesson.answer) == (answer,)
    assert lesson.verdict and len(lesson.verdict) <= 150
    assert len(raw["verdict"].strip().splitlines()) == 1
    assert lint_pack(raw) == []
    assert prompt_option_mismatch(lesson.stages["predict"], lesson.choices) is None
    assert sorted((source["url"], source["read"]) for source in raw["sources"]) == [
        (url, "2026-12-08") for url in sorted(urls)
    ]


def _check_prose(raw):
    # All learner-facing fields, including the concept, answer labels and any check explanations.
    prose = "\n".join(" ".join(s.split()) for key, value in raw.items()
                      if key != "sources" for s in _strings(value))
    assert not re.search(r"\bkit[ -]+card\b", prose, re.I)
    assert not re.search(r"\b(?:reference Recon|SpecFive|Nomad)\b", prose, re.I)
    assert not re.search(r"(?<!\bthe )\bRecon\b", prose, re.I)
    assert not LOCKOUT.search(prose)
    assert not re.search(r"\bLesson\s+\d+\b", prose, re.I)
    _assert_neutral(prose)
    return prose


def _matches(text, **claims):
    normalized = " ".join(text.split())
    for claim, pattern in claims.items():
        assert re.search(pattern, normalized, re.I), f"missing {claim.replace('_', ' ')}"


def _assert_ordered(field, text, *anchors):
    remaining = " ".join(text.split())
    for anchor in anchors:
        before, match, remaining = remaining.partition(anchor)
        assert match, f"{field}: expected {anchor!r} in order, found {before!r}"


def _check_teaching_order(*lesson_ids):
    order = teaching_order()
    positions = [order.index(lesson_id) for lesson_id in lesson_ids]
    assert positions == sorted(set(positions)), f"out of teaching order: {lesson_ids}"


def _assert_worked_stage(client, lesson_id, stage, *diagrams):
    if stage != "frame":
        step = client.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": stage})
        assert step.status_code == 200 and step.json()["recorded"] is True
    html = _page(client, f"/lesson/{lesson_id}")
    section = _section(html, stage)
    assert section and " hidden" not in section.split(">", 1)[0]
    assert f'class="btn-back" href="/unit/{unit_for_lesson(lesson_id).id}"' in html
    for diagram in diagrams:
        assert str(escape(diagram)) in section, f"L{lesson_id} {stage} did not render {diagram!r}"
    _enabled_button(section, "data-complete" if stage == "explain" else 'data-nav="next"')


def _client(data_dir, **overrides):
    app = create_app(data_dir=data_dir, probe=lambda: RadioProbe(False, "test", "no SDR"),
                     list_devices=lambda: (), **overrides)
    return TestClient(app, headers={"Accept": "text/html"}, follow_redirects=False)


def _page(client, path):
    response = client.get(path)
    assert response.status_code == 200, f"GET {path} should return 200, got {response.status_code}"
    return response.text


def _enabled_button(html, marker):
    buttons = re.findall(r"<button\b[^>]*>", html)
    matching = [button for button in buttons if marker in button]
    assert len(matching) == 1, f"expected exactly one button with {marker}"
    assert not re.search(r"\bdisabled\b", matching[0]), matching[0]
    return matching[0]


def _walk_intro(client, lesson_id, next_href, prediction):
    path = f"/lesson/{lesson_id}"
    assert client.app.state.progress.get_prediction(lesson_id) is None

    def on_stage(stage):
        html = _page(client, path)
        assert 'class="btn-back" href="/unit/12"' in html
        section = _section(html, stage)
        assert section, f"lesson {lesson_id} is missing the {stage} stage"
        assert " hidden" not in section.split(">", 1)[0], f"{stage} is not visible after navigation"
        if stage != "frame":
            _enabled_button(section, 'data-nav="prev"')
        if stage != "explain":
            _enabled_button(section, 'data-nav="next"')
        return section

    def move(stage):
        response = client.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": stage})
        assert response.status_code == 200, response.text
        assert response.json()["recorded"] is True and response.json()["stage"] == stage

    for stage in INTRO[:4]:
        if stage != "frame":
            move(stage)
        section = on_stage(stage)
        if stage == "demo":
            move("frame")
            on_stage("frame")
            move("demo")
    assert 'data-choice-commit' in section and 'class="btn btn--primary btn-commit"' in section
    assert f'action="/api/predict?lesson_id={lesson_id}"' in section
    if prediction is not None:
        assert f'name="prediction" value="{prediction}"' in section
        committed = client.post(f"/api/predict?lesson_id={lesson_id}",
                                data={"prediction": prediction})
        assert committed.status_code == 303, committed.text
        assert committed.headers["location"] == path
    else:
        move("observe")
    on_stage("observe")
    move("explain")
    complete = _enabled_button(on_stage("explain"), "data-complete")
    assert f'data-next-href="{next_href}"' in complete
    saved = client.app.state.progress.get_prediction(lesson_id)
    assert (saved is not None) == (prediction is not None)
    result = client.post(f"/api/complete?lesson_id={lesson_id}")
    assert result.status_code == 200, result.text
    assert not result.is_redirect and "location" not in result.headers
    assert result.headers["content-type"].startswith("application/json")
    assert result.json()["completed"] is True


def test_parts_and_power_order():
    lesson = _load_pack()
    _check_intro(lesson, 41)
    _check_teaching_order(41, 43, 44)
    frame, demo, attempt, _, observe, explain = (lesson.stages[stage] for stage in INTRO)
    _matches(frame, card=r"\bmicroSD\b.*\bstorage card\b",
             addon=r"\bLoRa add-on\b[^.]*\b(?:board|module)\b")
    _matches(demo, socket=r"\bantenna (?:socket|jack)\b",
             unpowered=r"\b(?:fit|attach)\b[^.]*\bremove\b[^.]*\bswitch off\b"
             r"[^.]*\bUSB unplugged\b",
             antenna_first=r"\bantenna\b[^.]*\bbefore\b[^.]*\b(?:switch|power) on\b[^.]*\bUSB\b")
    _matches(attempt, own_battery=r"\b(?:own|built-in) battery\b", switch=r"\bside power switch\b",
             charging=r"\bseparate USB charger\b[^.]*\bswitch on\b")
    _matches(observe, switch_on=r"\bantenna\b[^.]*\bswitch on\b[^.]*\bscreen\b")
    _matches(explain, matched_load=r"\bmatched load\b[^.]*\b(?:absorbs?|takes?)\b[^.]*\bbench\b")
    prose = _check_prose(_load_raw())
    assert re.search(r"\bComrade\b", frame)
    assert len(re.findall(r"\bComrade\b", prose, re.I)) == 1
    _matches(demo, bench_only=r"\bmatched load\b[^.]*\babsorbs?\b[^.]*\bbench checks\b")
    assert not re.search(
        r"\bantenna or (?:a )?matched load\b|\bmatched load\b[^.]*\bfor on[- ]air\b", prose, re.I
    ), "a bench load is not an on-air antenna"


def test_sources_and_predict():
    raw = _load_raw()
    lesson = parse_lesson(raw)
    _check_intro(lesson, 41)
    _check_teaching_order(41, 43)
    _check_predict(raw, ("addon", "card", "battery"), "addon", DEVICE_SOURCES | {
        "https://docs.m5stack.com/en/core/Cardputer-Adv", "https://birdrf.com/rf-equipment/loads",
    })
    _matches(raw["verdict"],
             addon_radio=r"\b(?:module|add-on)\b[^.]*\b(?:adds|supplies)\b[^.]*\bradio\b",
             card_storage=r"\bcard\b[^.]*\b(?:files|storage)\b",
             battery_power=r"\bbattery\b[^.]*\bpower\b")
    _assert_ordered("L41 Predict", lesson.stages["predict"], "draft", "cap off",
                    "refitting the cap", "what capability")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("addon", "Over-the-air link"), ("card", "More file space"), ("battery", "Longer run time"),
    ]


def test_cardputer_terms_show_before_the_send_lesson(tmp_path):
    lesson = _load_pack()
    _check_intro(lesson, 41)
    _check_teaching_order(41, 43, 44)
    _assert_ordered("L41 concept", lesson.concept, "LoRa tiles", "Cardputer badge",
                    "Cardputer with its LoRa cap")
    stage_evidence = {
        "frame": ("An add-on rating is", "Worked rating", "868", "923 MHz"),
        "demo": ("matched load absorbs radio power for bench checks", "[radio → matched load]"),
        "try": ("[0 dBm = 1 mW]", "Recent Messages lists received texts",
                "[Recent Messages | Reply]"),
        "observe": ("A launcher is an app picker", "[app picker → Meshtastic]"),
        "explain": ("Band overlap is the part two ranges share", "[US 902–928 MHz]",
                    "[cap 868–923 MHz]", "[shared 902–923 MHz]"),
    }
    with _client(tmp_path) as client:
        for stage, anchors in stage_evidence.items():
            text = lesson.stages[stage]
            _assert_ordered(f"L41 {stage}", text, *anchors)
            diagrams = re.findall(r"\[[^\[\]]+\]", text)
            assert diagrams, f"L41 {stage} needs a bracketed worked example"
            _assert_worked_stage(client, 41, stage, *diagrams)


def test_lora_badge_names_the_shipped_device(tmp_path):
    lessons = load_lessons(PACK_DIR)
    _check_teaching_order(11, 28, 41, 43, 44)
    for lesson_id, hardware in ((41, ()), (43, ()), (44, ("lora",))):
        _check_intro(lessons[lesson_id], lesson_id, hardware)
    badge_lessons = (11, 28, 44)
    with _client(tmp_path) as client:
        tiles = {}
        legacy_unit_badges = {}
        for lesson_id in badge_lessons:
            unit_id = unit_for_lesson(lesson_id).id
            unit = _page(client, f"/unit/{unit_id}")
            tile = re.search(rf'<a\b[^>]*href="/lesson/{lesson_id}"[^>]*>.*?</a>', unit, re.S)
            assert tile, f"missing lesson {lesson_id} tile in unit {unit_id}"
            tiles[lesson_id] = re.findall(r'<span class="tile__need">([^<]+)</span>', tile[0])
            legacy_unit_badges[unit_id] = unit.count('<span class="tile__need">2nd node</span>')
    assert {
        "LoRa badge": HARDWARE_BADGES["lora"],
        "loaded lesson badges": {lid: lessons[lid].hardware_badges for lid in badge_lessons},
        "legacy prose": [(lid, field) for lid in (41, 43, 44)
                         for field, text in {"concept": lessons[lid].concept,
                                             **lessons[lid].stages}.items() if "2nd node" in text],
        "rendered tile badges": tiles,
        "legacy unit badges": legacy_unit_badges,
    } == {
        "LoRa badge": "Cardputer",
        "loaded lesson badges": dict.fromkeys(badge_lessons, ["Cardputer"]),
        "legacy prose": [],
        "rendered tile badges": dict.fromkeys(badge_lessons, ["Cardputer"]),
        "legacy unit badges": dict.fromkeys(legacy_unit_badges, 0),
    }


def test_text_only_and_missing_cardputer(tmp_path):
    for prediction in (None, "addon"):
        with _client(tmp_path / (prediction or "skip")) as client:
            html = _page(client, "/lesson/41")
            unit = _page(client, "/unit/12")
            assert re.findall(r'href="/lesson/(\d+)"', unit) == ["41", "43", "44"]
            assert client.get("/lesson/42").status_code == 404
            assert "data-lora-panel" not in html and "data-safety-notice" not in html
            assert ANTENNA_NOTICE not in html
            _matches(_section(html, "demo"), missing_cardputer=r"\bno Cardputer\b[^.]*\bpicture\b")
            _matches(_section(html, "observe"),
                     text_only=r"\b(?:the Recon|the console)\b[^.]*\bas text\b")
            _walk_intro(client, 41, "/lesson/43", prediction)
