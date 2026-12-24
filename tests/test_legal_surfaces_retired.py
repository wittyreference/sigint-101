# ABOUTME: Pins removal of the kiosk's operating-law surfaces without losing technical teaching.
# ABOUTME: Exercises the shipped packs and real routes on a scratch console with no radios.

import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101.app import PACK_DIR, create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lessons
from sigint101.safety import ANTENNA_NOTICE
from sigint101.units import get_unit, teaching_position, unit_for_lesson

ROOT = Path(__file__).resolve().parent.parent
KIOSK = {"Accept": "text/html"}
RETIRED_LAW = re.compile(
    r'/(?:law(?:[?#/"\s]|$)|api/sort\b|static/card-sort\.js\b)'
    r"|\b(?:The One Rule|The Law|FCC grant|Part\s+15|Part\s+97"
    r"|legal to (?:listen|receive|transmit)|not legal|authors accept no liability"
    r"|licen[cs]e[- ]free|(?:needs?|requires?) (?:an? )?(?:amateur (?:radio )?)?licen[cs]e"
    r"|no (?:individual )?licen[cs]e|without (?:an? )?(?:individual )?licen[cs]e"
    r"|statutory (?:limit|exception)|wiretap (?:act|law|limits)|call[- ]sign ID)\b"
    r"|\b(?:47\s*CFR\s*(?:§\s*)?(?:15|97)\.|2511\(1\)\(a\)|605\(a\))"
    r"|\bdata-(?:lora-legal|solo-legal-prompt|solo-call-choice|solo-law)\b",
    re.I,
)


def _assert_neutral(prose):
    hits = sorted(set(RETIRED_LAW.findall(prose)))
    assert not hits, f"retired operating-law content: {hits}"


def _strings(data):
    if isinstance(data, str):
        yield data
    elif isinstance(data, dict):
        for item in data.values():
            yield from _strings(item)
    elif isinstance(data, list):
        for item in data:
            yield from _strings(item)


@pytest.fixture
def kiosk(tmp_path):
    now = [1_700_000_000.0]
    app = create_app(data_dir=tmp_path, pack_dir=PACK_DIR,
                     probe=lambda: RadioProbe(False, "test", "no radio attached"),
                     list_devices=lambda: [], clock=lambda: now[0])
    with TestClient(app, headers=KIOSK, follow_redirects=False) as client:
        yield client, now


def test_b_m5_pack_and_kiosk_assets_are_retired():
    assert 5 not in load_lessons(PACK_DIR), "M5 remains a shipped pack"
    for name in ("lesson_packs/05-the-rules.yaml", "sigint101/templates/law.html",
                 "sigint101/static/card-sort.js"):
        assert not (ROOT / name).exists(), f"retired kiosk asset is still shipped: {name}"


def test_b_curriculum_leaves_l5_unused_without_renumbering_live_lessons():
    assert get_unit(2) is None and unit_for_lesson(5) is None
    assert teaching_position(5) is None
    assert {lid: teaching_position(lid) for lid in (4, 6, 13, 15, 26, 39, 28, 40)} == {
        4: 4, 6: 5, 13: 12, 15: 14, 26: 16, 39: 18, 28: 28, 40: 30,
    }


def test_b_m13_predict_offers_only_technical_choices():
    lesson = load_lessons(PACK_DIR)[13]
    assert len(lesson.choices) == 3
    assert all(choice["key"] != "licence" for choice in lesson.choices)
    assert not any(re.search(r"\blicen[cs]e\b", choice["label"], re.I)
                   for choice in lesson.choices)
    assert set(lesson.answer) <= {choice["key"] for choice in lesson.choices}
    assert "Nothing extra" in lesson.verdict
    assert "Anyone can read them because the data is sent unscrambled" in lesson.stages["explain"]
    _assert_neutral(" ".join((lesson.concept, lesson.verdict, *lesson.stages.values())))


@pytest.mark.parametrize("filename", ["11-lora.yaml", "28-meshtastic.yaml"])
def test_b_lora_pack_keeps_bench_facts_without_law_or_m5_reference(filename):
    pack = yaml.safe_load((PACK_DIR / filename).read_text(encoding="utf-8"))
    prose = " ".join(" ".join(s.split()) for s in _strings(pack))
    assert re.search(r"\b8\s*dBm\b", prose, re.I)
    assert re.search(r"\bLong Turbo\b", prose, re.I)
    assert re.search(r"\bantenna\b", prose, re.I)
    assert not re.search(r"\bLesson\s+0?5\b", prose, re.I), "references the retired lesson"
    _assert_neutral(prose)


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/law", None),
    ("GET", "/law?back=/operate/lora", None),
    ("GET", "/unit/2", None),
    ("GET", "/lesson/5", None),
    ("GET", "/static/card-sort.js", None),
    ("POST", "/api/sort?lesson_id=5", {"card": "aircraft-am", "choice": "legal"}),
    ("POST", "/api/solos/u4-solo/call", {}),
    ("POST", "/api/solos/u5-solo/call", {}),
    ("POST", "/api/solos/u8-solo/call", {}),
    ("POST", "/api/solos/u9-solo/call", {}),
    ("POST", "/api/solos/capstone-4-9/call", {}),
], ids=["law", "law-back", "unit2", "lesson5", "sort-js", "sort-api",
        "solo4-call", "solo5-call", "solo8-call", "solo9-call", "capstone-call"])
def test_b_retired_routes_return_404_with_kiosk_back(kiosk, method, path, body):
    client, _ = kiosk
    response = client.request(method, path, json=body)
    assert response.status_code == 404, (method, path, response.status_code)
    if method == "GET":
        assert response.headers["content-type"].startswith("text/html")
        assert "Not found" in response.text and 'class="btn-back" href="/"' in response.text


@pytest.mark.parametrize("path,kept", [
    ("/", ("License exam", "Solo capstone", 'href="/exam"', 'href="/operate"')),
    ("/unit/5", ('href="/lesson/13"', 'href="/lesson/15"', 'href="/lesson/39"')),
    ("/bands", ("Band map", "ADS-B")),
    ("/operate/lora", ("data-lora-send-permit=", "data-lora-send>", ANTENNA_NOTICE)),
    ("/lesson/28", ("data-lora-send-permit=", "data-lora-send>", ANTENNA_NOTICE)),
    ("/capture", ("data-capture-start", "data-capture-stop", "data-capture-clips")),
    ("/unit/4/solo", ('class="btn-back" href="/unit/4"', "data-solo-start")),
    ("/unit/5/solo", ('class="btn-back" href="/unit/5"', "data-solo-start")),
    ("/unit/8/solo", ('class="btn-back" href="/unit/8"', "data-solo-start")),
    ("/unit/9/solo", ('class="btn-back" href="/unit/9"', "data-solo-start")),
    ("/capstone", ('class="btn-back" href="/"', "data-solo-start")),
], ids=["home", "curriculum", "bands", "rack-send", "lesson-send", "capture",
        "solo4", "solo5", "solo8", "solo9", "capstone"])
def test_b_live_kiosk_surfaces_keep_controls_without_law(kiosk, path, kept):
    client, _ = kiosk
    response = client.get(path)
    assert response.status_code == 200, path
    assert all(marker in response.text for marker in kept), (path, kept)
    assert not re.search(r'href="/(?:unit/2|lesson/5)(?=["?#/])', response.text)
    _assert_neutral(response.text)


def test_b_due_recall_never_serves_legal_card(kiosk):
    client, now = kiosk
    assert client.post("/api/check?lesson_id=1", data={"choice": "moved"}).status_code == 303
    assert client.post("/api/complete?lesson_id=1").json()["completed"]
    now[0] += 2 * 86400
    response = client.get("/lesson/6")
    assert response.status_code == 200 and "FROM LESSON 1" in response.text
    assert "/api/recall?" in response.text
    assert 'class="btn btn--secondary recall__skip"' in response.text
    _assert_neutral(response.text)
