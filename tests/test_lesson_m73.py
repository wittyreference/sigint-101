# ABOUTME: Unit, integration and end-to-end tests for Lesson 73 "Meet the handheld" (Unit 16).
# ABOUTME: Covers untethered power, Core2 controls/anatomy, Unit 16 tiles, and read-through routes.

from __future__ import annotations

import re
from html import unescape
from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.events import read_events
from sigint101.hardware import RadioProbe
from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_m41 import _assert_ordered, _assert_worked_stage, _check_teaching_order
from tests.test_templates import _console, _section

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
PACK = PACK_DIR / "73-meet-handheld-detector.yaml"

# Documented bench reference baselines (not measurements of an installed device).
CORE2_DOCUMENTED_REVISION = "v1.3"
CORE2_LCD_CHANGE = ("ILI9342C", "ILI9342E")
CORE2_M5GFX_MIN = "0.2.27"
CORE2_POWER_LED_ROLE = "power"
CORE2_REFERENCE_TARGETS = ("m5stack-core2-aws", "m5stack-core2-aws-ble")
CORE2_PUBLIC_VERSION_MARKERS = ("v2", "Unreleased")
CORE2_BOOT_VERSION_PATTERN = "[flockyou] vN"
CORE2_TOUCH_ZONES = ("A", "B", "C")

_DISALLOWED_NAMES_RE = re.compile(
    r"\breference\s+recon\b|\bnomad\b|\bmayhem\b|\bflockyou\s+(?:display\s+)?pro\b"
    r"|\batom\s+echo\b|\bcore2\b",
    re.I,
)
_DISALLOWED_SCOPE_RE = re.compile(
    r"\bdo\s+not\b|\bdon't\b|\bmust\b|\bforbidden\b|\byou\s+(?:cannot|may\s+not)\b"
    r"|\blicen[cs]e\b|\bfcc\b|\bpart\s+(?:15|95|97)\b"
    r"|\b(?:stays?|remains?)\s+(?:hidden|locked|sealed)\s+until\b"
    r"|\bunlocks?\s+(?:the\s+)?(?:rest|next|later|stages?|reveal|answer)\b",
    re.I,
)
_COMRADE_RE = re.compile(r"\bcomrade\b", re.I)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def read_pack(pack: Path = PACK, lesson_id: int = 73):
    assert pack.is_file(), f"lesson {lesson_id} pack missing: {pack.name}"
    return load_lesson_file(pack)


def read_raw(pack: Path = PACK, lesson_id: int = 73) -> dict:
    assert pack.is_file(), f"lesson {lesson_id} pack missing: {pack.name}"
    raw = yaml.safe_load(pack.read_text(encoding="utf-8"))
    assert isinstance(raw, dict), f"lesson {lesson_id} pack must load as a YAML mapping"
    return raw


def learner_texts(lesson) -> list[tuple[str, str]]:
    """Every learner-visible string on a loaded Lesson."""
    items: list[tuple[str, str]] = [
        ("title", lesson.title),
        ("concept", lesson.concept),
    ]
    for stage, body in lesson.stages.items():
        items.append((f"stage:{stage}", body))
    if lesson.verdict:
        items.append(("verdict", lesson.verdict))
    for choice in lesson.choices:
        items.append((f"choice:{choice['key']}", choice["label"]))
    if lesson.check:
        items.append(("check.prompt", lesson.check["prompt"]))
        for choice in lesson.check["choices"]:
            items.append((f"check.choice:{choice['key']}.label", choice["label"]))
            items.append((f"check.choice:{choice['key']}.why", choice["why"]))
    if lesson.sort:
        for card in lesson.sort:
            items.append((f"sort:{card['key']}.text", card["text"]))
            items.append((f"sort:{card['key']}.why", card["why"]))
    if lesson.band_map:
        items.append(("band_map.note", lesson.band_map["note"]))
    for idx, hint in enumerate(lesson.hints):
        items.append((f"hint:{idx}", str(hint)))
    for idx, item in enumerate(lesson.quiz):
        items.append((f"quiz:{idx}", str(item)))
    return items


def check_common_pack_contracts(lesson, raw: dict, *, allow_comrade_in_frame: bool = False) -> None:
    """Shared Unit 16 contracts: explicit metadata, word caps, approved names/scope, sources."""
    assert raw.get("predict_kind") == "knowledge", "predict_kind must be explicitly knowledge"
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"
    assert raw.get("requires_tx") is False, "requires_tx must be explicitly set to false"
    assert lesson.requires_tx is False
    assert lesson.check is None
    assert lesson.tune is None
    assert lesson.sort is None
    assert lesson.band_map is None
    assert lesson.field_instrument is None

    if "frame" in lesson.stages:
        assert len(lesson.stages["frame"].split()) <= 141
    for action_stage in ("demo", "try", "operate", "observe"):
        if action_stage in lesson.stages:
            words = len(lesson.stages[action_stage].split())
            assert words <= 60, f"lesson {lesson.id} {action_stage} is {words} words (cap 60)"
    assert len(lesson.stages["predict"].split()) <= 40, (
        f"lesson {lesson.id} predict is {len(lesson.stages['predict'].split())} words (cap 40)"
    )
    assert len(lesson.stages["explain"].split()) <= 120, (
        f"lesson {lesson.id} explain is {len(lesson.stages['explain'].split())} words (cap 120)"
    )
    assert lesson.verdict and "\n" not in lesson.verdict and len(lesson.verdict) <= 150
    assert "Takeaway:" in lesson.stages["explain"]

    comrade_fields = []
    for field, text in learner_texts(lesson):
        bad_names = _DISALLOWED_NAMES_RE.findall(text)
        assert not bad_names, f"lesson {lesson.id} {field} uses unapproved name(s): {bad_names}"
        bad_scope = _DISALLOWED_SCOPE_RE.findall(text)
        assert not bad_scope, f"lesson {lesson.id} {field} breaks scope/voice rules: {bad_scope}"
        if _COMRADE_RE.search(text):
            comrade_fields.append(field)

    if allow_comrade_in_frame:
        assert comrade_fields == ["stage:frame"], (
            f"lesson {lesson.id} must use 'Comrade' only in stage:frame, got {comrade_fields}"
        )
    else:
        assert comrade_fields == [], (
            f"lesson {lesson.id} must not use 'Comrade', got {comrade_fields}"
        )

    sources = raw.get("sources")
    assert isinstance(sources, list) and len(sources) >= 4, (
        f"lesson {lesson.id} must record non-learner sources"
    )
    for entry in sources:
        assert isinstance(entry, dict)
        assert isinstance(entry.get("title"), str) and entry["title"].strip()
        assert isinstance(entry.get("url"), str) and entry["url"].startswith("https://")
        assert isinstance(entry.get("read"), str) and _ISO_DATE_RE.match(entry["read"])


def _absent() -> RadioProbe:
    return RadioProbe(present=False, reason="test: no radio attached")


def make_test_app(tmp_path: Path, *, flock_factory=None):
    return create_app(
        pack_dir=PACK_DIR,
        data_dir=tmp_path,
        probe=_absent,
        list_devices=lambda: (),
        flock_factory=flock_factory,
    )


def visible_stage(html: str) -> str:
    visible_names = [
        m.group(2)
        for m in re.finditer(r'<section\b([^>]*)\bdata-stage="([^"]+)"([^>]*)>', html)
        if not re.search(r"\bhidden\b", m.group(1) + " " + m.group(3))
    ]
    assert len(visible_names) == 1, f"expected 1 visible stage, got {visible_names}"
    return visible_names[0]


def drive_lesson_through_routes(
    tmp_path: Path,
    lesson_id: int,
    *,
    choice_key: str | None,
    case_name: str | None = None,
    flock_factory=None,
    on_stage=None,
):
    """Walk a real lesson page end-to-end via GET + POST /api/stage|/api/predict + /api/complete."""
    case_dir = tmp_path / (case_name or (f"chip-{choice_key}" if choice_key else "skip"))
    case_dir.mkdir(parents=True, exist_ok=True)
    app = make_test_app(case_dir, flock_factory=flock_factory)
    with TestClient(app) as client:
        resp = client.get(f"/lesson/{lesson_id}")
        assert resp.status_code == 200, (
            f"GET /lesson/{lesson_id} expected 200, got {resp.status_code}"
        )
        lesson = app.state.lessons[lesson_id]
        order = lesson.stage_order
        assert visible_stage(resp.text) == order[0]

        for idx, stage in enumerate(order):
            assert visible_stage(resp.text) == stage
            if on_stage is not None:
                on_stage(stage, resp.text, client)

            if stage == "predict":
                predict_sec = _section(resp.text, "predict")
                assert "Lock it in" in predict_sec
                assert 'data-nav="next"' in predict_sec
                assert f'/api/stage?lesson_id={lesson_id}&amp;redirect=1' in predict_sec
                first_sealed = lesson.sealed_stages[0]
                if choice_key is None:
                    skip = client.post(
                        f"/api/stage?lesson_id={lesson_id}&redirect=1",
                        data={"stage": first_sealed},
                        follow_redirects=False,
                    )
                    assert skip.status_code == 303
                    assert skip.headers["location"] == f"/lesson/{lesson_id}"
                    resp = client.get(skip.headers["location"])
                    assert resp.status_code == 200
                    assert visible_stage(resp.text) == first_sealed
                    assert app.state.progress.get_prediction(lesson_id) is None
                    assert app.state.progress.get_latest_prediction(lesson_id) is None
                else:
                    pred = client.post(
                        f"/api/predict?lesson_id={lesson_id}",
                        data={"prediction": choice_key},
                        follow_redirects=False,
                    )
                    assert pred.status_code == 303
                    assert pred.headers["location"] == f"/lesson/{lesson_id}"
                    resp = client.get(pred.headers["location"])
                    assert resp.status_code == 200
                    assert visible_stage(resp.text) == first_sealed
                    assert app.state.progress.get_prediction(lesson_id) == choice_key
            elif idx < len(order) - 1:
                section = _section(resp.text, stage)
                assert 'data-nav="next"' in section, f"missing Next control on {stage}"
                next_stage = order[idx + 1]
                step = client.post(
                    f"/api/stage?lesson_id={lesson_id}",
                    data={"stage": next_stage},
                )
                assert step.status_code == 200
                assert step.json()["recorded"] is True
                resp = client.get(f"/lesson/{lesson_id}")
                assert resp.status_code == 200
                assert visible_stage(resp.text) == next_stage
            else:
                assert stage == "explain"
                explain_sec = _section(resp.text, "explain")
                assert "data-complete" in explain_sec and "Complete lesson" in explain_sec
                assert 'data-stage="check"' not in resp.text
                for score_word in ("RIGHT", "MISSED", "verdict--hit", "verdict--miss"):
                    assert score_word not in explain_sec
                if choice_key is None:
                    assert "No prediction logged" in explain_sec
                else:
                    assert "Your call:" in explain_sec
                    assert "In fact:" in explain_sec
                assert lesson.stages["explain"] in unescape(explain_sec)

                comp = client.post(f"/api/complete?lesson_id={lesson_id}")
                assert comp.status_code == 200
                assert comp.json() == {"completed": True, "lesson": lesson_id}

                saved = app.state.progress.get(lesson_id)
                assert saved is not None and saved["completed"] == 1
                assert app.state.progress.stamps() == []

        events = read_events(case_dir / "events.jsonl")
        assert not any(ev["kind"] == "completion_refused" for ev in events)
        completed_events = [ev for ev in events if ev["kind"] == "completed"]
        assert completed_events
        assert completed_events[-1]["payload"] == {
            "lesson": lesson_id,
            "predicted": choice_key is not None,
        }
        assert not any(ev["kind"] == "reception" for ev in events)
        return lesson


# --- semantic validators (paired fair rewordings vs false claims) -----------------------------

_UNTETHERED_RE = re.compile(r"\bno\s+cable\b|\bwithout\s+a\s+cable\b|\bunplugged\b", re.I)
_RECON_OFF_RE = re.compile(r"\bthe Recon (?:is off|is powered down|has shut down)\b", re.I)
_LIT_SEARCH_RE = re.compile(
    r"\b(?:lit|on)\b[^.?!]*\bsearch\s+screen\b|\bsearch\s+screen\b[^.?!]*\b(?:is\s+on|lit)\b",
    re.I,
)
_OWN_BATTERY_RE = re.compile(r"\b(?:own|internal|built[- ]in)\s+battery\b", re.I)
_FALSE_POWER_SOURCE_RE = re.compile(
    r"\bruns?\s+(?:only\s+)?(?:from|on)\s+(?:a\s+)?(?:wall\s+charger|power\s+bank|the\s+recon)\b"
    r"|\bpowered\s+by\s+the\s+recon\b",
    re.I,
)
_DARK_VS_QUIET_RE = re.compile(
    r"\bdark\s+screen\b[^.?!]*\bdifferent\b[^.?!]*\bsearch\s+screen\b"
    r"|\bsearch\s+screen\b[^.?!]*\bnot\s+the\s+same\b[^.?!]*\bdark\b",
    re.I,
)


def _check_m73_power_observation(
    predict: str, observe: str, explain: str, verdict: str,
) -> list[str]:
    issues = []
    if not _UNTETHERED_RE.search(predict) or not _LIT_SEARCH_RE.search(predict):
        issues.append("predict must pose an untethered handheld with its search screen on")
    if not _RECON_OFF_RE.search(verdict):
        issues.append("verdict must show it can run with the reference Recon switched off")
    if not _UNTETHERED_RE.search(observe) or not _LIT_SEARCH_RE.search(observe):
        issues.append("observe must link a lit search screen with no cable to own power")
    if not _DARK_VS_QUIET_RE.search(observe):
        issues.append("observe must distinguish a dark screen from a search screen with no alert")
    if not _OWN_BATTERY_RE.search(explain):
        issues.append("explain must reveal the handheld runs from its own battery")
    if not _OWN_BATTERY_RE.search(verdict):
        issues.append("verdict must name the handheld's own battery")
    combined = " ".join((predict, observe, explain, verdict))
    if _FALSE_POWER_SOURCE_RE.search(combined):
        issues.append("claims external or Recon power instead of the handheld's own battery")
    return issues


_LEFT_PRESS_START_RE = re.compile(
    r"\bpress\b[^.?!]*\bleft\b[^.?!]*\bbutton\b|\bleft\s+power\s+button\b",
    re.I,
)
_LEFT_HOLD_OFF_RE = re.compile(
    r"\b(?:hold|long[- ]press)\b[^.?!]*\bleft\s+(?:power\s+)?button\b[^.?!]*"
    r"\b(?:off|shut\s*down)\b",
    re.I,
)
_BOTTOM_RESET_RE = re.compile(
    r"\bbottom\b[^.?!]*\b(?:reset|restarts?)\b|\b(?:reset|restarts?)\b[^.?!]*\bbottom\b",
    re.I,
)
_POWER_LIGHT_NOT_MATCH_RE = re.compile(
    r"\bside\s+light\b[^.?!]*\bpower\b[^.?!]*\bnot\s+a\s+match\b"
    r"|\bpower\s+light\b[^.?!]*\bnot\b[^.?!]*\b(?:match|alert|camera)\b",
    re.I,
)
_FALSE_LED_MATCH_RE = re.compile(
    r"\b(?:side|green|blue|power)\s+(?:light|led)\b[^.?!]*\b(?:shows?|means?|signals?)\s+"
    r"(?:a\s+)?(?:camera|match|detection|alert)\b",
    re.I,
)
_SEPARATE_USBC_RE = re.compile(r"\bseparate\s+usb-?c\s+charger\b", re.I)
_OPTIONAL_BC_TAUGHT_RE = re.compile(
    r"\btouch\s+zone\s+[bc]\b[^.?!]*\b(?:brightness|channel\s+hop)\b",
    re.I,
)


def _check_m73_controls_and_anatomy(demo: str, try_text: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((demo, try_text, explain))
    if not _LEFT_PRESS_START_RE.search(try_text):
        issues.append("try must describe pressing the left power button to start")
    if not _LEFT_HOLD_OFF_RE.search(explain):
        issues.append("explain must describe holding the left button to turn off")
    if not (_BOTTOM_RESET_RE.search(demo) and _BOTTOM_RESET_RE.search(explain)):
        issues.append("demo and explain must give the bottom button its reset/restart role")
    if not _POWER_LIGHT_NOT_MATCH_RE.search(explain):
        issues.append("explain must state the side light shows power, not a match")
    if _FALSE_LED_MATCH_RE.search(combined):
        issues.append("falsely treats the side power light as a match or camera indicator")
    if not (_SEPARATE_USBC_RE.search(try_text) or _SEPARATE_USBC_RE.search(explain)):
        issues.append("must point to a separate USB-C charger")
    for part, pattern in (
        ("three touch zones", r"\bthree\s+touch\s+zones?\b"),
        ("USB-C charging port", r"\busb-?c\b"),
        ("speaker", r"\bspeaker\b"),
        ("vibration motor", r"\bmotor\b[^.?!]*\bbuzz\b|\bvibration\s+motor\b"),
        ("microSD slot", r"\bmicrosd\b"),
    ):
        if not re.search(pattern, demo, re.I):
            issues.append(f"demo missing anatomy part: {part}")
    if _OPTIONAL_BC_TAUGHT_RE.search(combined):
        issues.append("teaches unconfirmed optional B/C zone actions")
    return issues


# --- tests ------------------------------------------------------------------------------------


def test_untethered_power_key_matches_observation():
    # Prove semantic validator both directions before loading the pack.
    fair_args = (
        "With no cable attached, the search screen is on. How long can it keep searching?",
        "With no cable connected, a lit search screen shows own power. "
        "A dark screen is different from a search screen with no alert.",
        "The handheld runs from its own battery.",
        "Without a cable, it runs on its own battery when the Recon is powered down.",
    )
    assert _check_m73_power_observation(*fair_args) == []
    recon_on = fair_args[3].replace("powered down", "on")
    assert "verdict must show it can run with the reference Recon switched off" in (
        _check_m73_power_observation(*fair_args[:3], recon_on)
    )
    assert _check_m73_power_observation(
        fair_args[0],
        fair_args[1],
        "The handheld runs from a wall charger or is powered by the Recon.",
        "It runs from a wall charger.",
    )

    lesson = read_pack()
    assert lesson.type == "intro" and lesson.stage_order == REQUIRED_STAGES["intro"]
    _check_teaching_order(73, 74, 75, 76)
    assert lesson.stages["predict"] == (
        "You charged the handheld, unplugged it and carried it to a field with no outlet. Its "
        "search screen is on. How long can it keep searching?"
    )
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("recon-on", "As long as the Recon stays on"),
        ("built-in-battery", "Until its charge runs out"),
        ("cable", "Only while a cable is attached"),
    ]
    assert lesson.answer == ("built-in-battery",)
    assert [c["key"] for c in lesson.choices].index(lesson.answer[0]) == 1

    issues = _check_m73_power_observation(
        lesson.stages["predict"],
        lesson.stages["observe"],
        lesson.stages["explain"],
        lesson.verdict,
    )
    assert issues == [], f"L73 power/observation issues: {issues}"


def test_unit16_preludes_are_visible_before_their_items(tmp_path):
    lesson = read_pack()
    assert lesson.type == "intro" and lesson.stage_order == REQUIRED_STAGES["intro"]
    check_common_pack_contracts(lesson, read_raw(), allow_comrade_in_frame=True)
    _check_teaching_order(73, 74, 75, 76)
    stage_evidence = {
        "frame": ("A match is a clue it flags", "[one match] → [screen + sound + buzz]"),
        "try": ("match reason, the clue that triggered it", "[Match reason | Wi-Fi name pattern]"),
        "observe": ("baseline is the starting reading", "[Flock count 2] → [same row count 3]",
                    "rack's radio"),
        "explain": ("A readable note is a record you can open later",
                    "[time: morning | handheld reason: Wi-Fi name pattern]"),
    }
    with TestClient(make_test_app(tmp_path)) as client:
        for stage, anchors in stage_evidence.items():
            text = lesson.stages[stage]
            _assert_ordered(f"L73 {stage}", text, *anchors)
            _assert_worked_stage(client, 73, stage, *(a for a in anchors if a.startswith("[")))
    assert not re.search(r"\bhandheld\b[^.?!]*\b(?:optional|if you have one|if you own one)\b",
                         " ".join(lesson.stages["frame"].split()), re.I)


def test_power_and_reset_controls_have_distinct_roles():
    # Prove semantic validator both directions before loading the pack.
    fair_demo = (
        "Find the left power button, bottom reset button, three touch zones, USB-C port, "
        "speaker, motor that makes it buzz, and microSD card slot."
    )
    fair_try = "Press the left power button once. Try a separate USB-C charger if dark."
    fair_explain = (
        "Hold the left button to turn it off. The bottom button restarts it. "
        "The side light shows power, not a match. A separate USB-C charger charges it."
    )
    assert _check_m73_controls_and_anatomy(fair_demo, fair_try, fair_explain) == []
    assert _check_m73_controls_and_anatomy(
        fair_demo,
        fair_try,
        "The side light shows a camera match. Press the bottom button to power off.",
    )

    lesson = read_pack()
    raw = read_raw()
    issues = _check_m73_controls_and_anatomy(
        lesson.stages["demo"],
        lesson.stages["try"],
        lesson.stages["explain"],
    )
    assert issues == [], f"L73 control/anatomy issues: {issues}"

    # Documented bench reference constants match raw non-learner source metadata, never a guessed
    # installed device identity in learner prose.
    assert CORE2_BOOT_VERSION_PATTERN == "[flockyou] vN"
    assert CORE2_TOUCH_ZONES == ("A", "B", "C")
    source_titles = " | ".join(entry["title"] for entry in raw["sources"])
    assert CORE2_DOCUMENTED_REVISION in source_titles
    for controller in CORE2_LCD_CHANGE:
        assert controller in source_titles
    assert CORE2_M5GFX_MIN in source_titles
    assert CORE2_POWER_LED_ROLE in source_titles.lower()
    for target in CORE2_REFERENCE_TARGETS:
        assert target in source_titles
    for marker in CORE2_PUBLIC_VERSION_MARKERS:
        assert marker in source_titles
    assert "touch zones" in source_titles.lower()


def test_intro_has_no_radio_panel():
    lesson = read_pack()
    raw = read_raw()

    assert lesson.id == 73
    assert lesson.slug == "meet-handheld-detector"
    assert lesson.title == "Meet the handheld"
    assert lesson.type == "intro"
    assert lesson.stage_order == REQUIRED_STAGES["intro"]
    assert lesson.hardware == []
    assert lesson.panels == []
    assert lesson.needs_hardware is False
    assert lesson.hardware_badges == []

    check_common_pack_contracts(lesson, raw, allow_comrade_in_frame=True)

    html = _console(
        lesson=lesson,
        current_stage="demo",
        prediction_committed=True,
        predict_choices=lesson.choices,
        committed_choice="built-in-battery",
    )
    for forbidden in (
        "<canvas",
        "data-flock-panel",
        "data-decode-panel",
        "SIGNAL HIDDEN",
        "DEVICES HIDDEN",
        "stage-panel--instrument",
    ):
        assert forbidden not in html, f"unexpected receiver markup in L73: {forbidden}"
    assert ">The setup</h1>" in _section(html, "frame")
    assert ">The idea</h1>" in _section(html, "demo")
    assert ">Think it through</h1>" in _section(html, "try")
    assert ">Check your call</h1>" in _section(html, "observe")
    assert ">Why it holds</h1>" in _section(html, "explain")


def test_unit16_only_loaded_lessons_have_tiles(tmp_path):
    with TestClient(make_test_app(tmp_path)) as client:
        home_resp = client.get("/")
        assert home_resp.status_code == 200
        home_html = home_resp.text
        u16_match = re.search(r'<a class="tile[^"]*" href="/unit/16">.*?</a>', home_html, re.S)
        assert u16_match, "Unit 16 tile missing from GET /"
        u16_tile = u16_match.group(0)
        assert "U16" in u16_tile
        assert "Flock-You Handheld" in u16_tile
        assert '<svg class="tile__glyph"' in u16_tile
        assert '<circle cx="12" cy="12" r="8"/>' not in u16_tile

        unit_resp = client.get("/unit/16")
        assert unit_resp.status_code == 200
        unit_html = unit_resp.text

        tiles = re.findall(r'<a class="tile[^"]*" href="([^"]+)">(.*?)</a>', unit_html, re.S)
        pairs = []
        badges_by_href = {}
        for href, body in tiles:
            code_match = re.search(r'class="tile__code">\s*([^<]+?)\s*<', body)
            assert code_match, f"tile missing code for {href}"
            pairs.append((href, code_match.group(1)))
            badges_by_href[href] = re.findall(r'class="tile__need">\s*([^<]+?)\s*<', body)

        assert pairs == [
            ("/lesson/73", "L73"),
            ("/lesson/74", "L74"),
            ("/lesson/75", "L75"),
            ("/lesson/76", "L76"),
        ]
        assert badges_by_href == {
            "/lesson/73": [],
            "/lesson/74": [],
            "/lesson/75": ["Wi-Fi monitor"],
            "/lesson/76": [],
        }
        for unbuilt in (77, 78, 79, 80):
            assert f'href="/lesson/{unbuilt}"' not in unit_html
            assert client.get(f"/lesson/{unbuilt}").status_code == 404


def test_dark_and_absent_paths_continue(tmp_path):
    lesson = drive_lesson_through_routes(tmp_path, 73, choice_key=None, case_name="skip")
    assert re.search(r"\bdark\s+or\s+absent\b[^.?!]*\bnext\s+step\b", lesson.stages["try"], re.I)
    assert re.search(r"\babsent\b[^.?!]*\bnext\s+step\b", lesson.stages["observe"], re.I)

    for choice in lesson.choices:
        drive_lesson_through_routes(
            tmp_path,
            73,
            choice_key=choice["key"],
            case_name=f"chip-{choice['key']}",
        )
