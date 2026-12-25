# ABOUTME: Tests what the decode lessons' render check asks of a step cut into short screens.
# ABOUTME: Also pins the stand-in answer for a saved place that every render check loads pages with.

import copy
import importlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

RENDER = Path(__file__).resolve().parent.parent / "tools" / "render"
PAGE = "/lesson/13"
EXAMPLE = "[data-adsb-worked-example]"


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.syspath_prepend(str(RENDER))
    return importlib.import_module("render_decode_lessons")


def _control(name):
    return {"name": name, "width": 96, "height": 76, "inView": True, "clipped": False}


def _screen(stage, kind, *names, panels=(), **more):
    """What the browser measures on one screen on which everything fits."""
    return {"viewport": [800, 480], "doc": [800, 480], "theme": "dark", "stage": stage,
            "kind": kind, "last": False, "controls": [_control(name) for name in names],
            "controlsOverlap": False, "panelsOverlap": False, "forbiddenFound": [],
            "panels": [{"selector": one, "present": True, "fits": True} for one in panels],
            "narrationFits": True, "readingShown": True,
            "readingOverflow": 0, "readingScroll": 0, **more}


WORDS = _screen("demo", "text", "Back", "Prev", "Next step")
PICTURE = _screen("demo", "instrument", "Back", "Prev", "Next step", panels=[EXAMPLE])
QUESTION = _screen("predict", "question", "Back", "Prev", "Next step", "A", "B", "C", "Lock it in")
BEFORE_IT = _screen("predict", "text", "Back", "Prev", "Next step")
LAST = _screen("explain", "takeaway", "Back", "Prev", "Complete lesson", last=True)


@pytest.mark.parametrize("stage, screens", [
    ("demo", [WORDS, PICTURE]), ("predict", [BEFORE_IT, BEFORE_IT, QUESTION]),
    ("explain", [_screen("explain", "result", "Back", "Prev", "Next step"), LAST]),
])
def test_a_step_of_short_screens_passes(tool, stage, screens):
    assert [tool.failures(PAGE, "dark", stage, one) for one in screens] == [[]] * len(screens)
    assert tool.step_failures(PAGE, stage, screens) == []


def _changed(screen, **changes):
    return {**copy.deepcopy(screen), **changes}


@pytest.mark.parametrize("stage, screen, words", [
    ("demo", _changed(PICTURE, panels=[{"selector": EXAMPLE, "present": False, "fits": False}]),
     "missing, clipped"),
    ("demo", _changed(PICTURE, panels=[]), "panel measurement count"),
    ("demo", _changed(PICTURE, narrationFits=False), "narration"),
    ("demo", _changed(WORDS, readingOverflow=40), "overflows without scrolling"),
    ("demo", _changed(WORDS, readingShown=False), "nothing to read"),
    ("explain", _changed(LAST, readingShown=False), "nothing to read"),
    ("demo", _changed(WORDS, controls=[_control("Back"), _control("Prev")]), "Next step"),
    ("predict", _changed(QUESTION, controls=QUESTION["controls"][:-1]), "Lock it in"),
    ("explain", _changed(LAST, controls=LAST["controls"][:-1]), "Complete lesson"),
])
def test_a_faulty_short_screen_fails(tool, stage, screen, words):
    assert words in " ".join(tool.failures(PAGE, "dark", stage, screen))


@pytest.mark.parametrize("stage, screens, words", [
    ("demo", [WORDS], "no instrument screen"),
    ("predict", [BEFORE_IT], "no question screen"),
    ("demo", [], "missing stage panel"),
])
def test_a_step_without_its_instrument_or_question_fails(tool, stage, screens, words):
    assert words in " ".join(tool.step_failures(PAGE, stage, screens))


def test_a_step_on_one_screen_is_held_to_everything(tool):
    whole = _screen("predict", None, "Back", "Prev", "Next step", "A", "B", "C", "Lock it in")
    assert tool.failures("/lesson/24", "dark", "predict", whole) == []
    assert tool.step_failures("/lesson/24", "predict", [whole]) == []
    bare = _screen("demo", None, "Back", "Prev", "Next step")
    assert "panel" in " ".join(tool.failures("/lesson/24", "dark", "demo", bare))


def test_a_check_answers_a_saved_place_and_nothing_else(monkeypatch):
    # The render proxy refuses every write, and the course then says "Place not saved" on each
    # screen. A learner sees that line only when saving fails, so the check must not measure it.
    monkeypatch.syspath_prepend(str(RENDER))
    scroll = importlib.import_module("render_scroll")
    calls = []

    class Client:
        def call(self, method, params=None):
            calls.append((method, params))

    scroll.block_console_api(Client(), exit_check=False)
    script, = [params["source"] for method, params in calls
               if method == "Page.addScriptToEvaluateOnNewDocument"]
    node = shutil.which("node")
    assert node, "node runs the panels' tests"
    ran = subprocess.run([node, "--input-type=module", "-e", """
      globalThis.location = {href: 'http://127.0.0.1:8008/lesson/28'};
      const passed = [];
      globalThis.window = {fetch: input => { passed.push(String(input)); return 'passed on'; }};
      """ + script + """
      const save = await window.fetch('/api/stage?lesson_id=28', {method: 'POST'});
      const post = {method: 'POST'};
      const other = [['/api/lora', post], ['/api/opened?lesson_id=28', post], ['/api/stages', post],
                     ['/api/stage', {}], ['http://127.0.0.1:9/api/stage', post]];
      const rest = other.map(([path, init]) => window.fetch(path, init));
      console.log(JSON.stringify({ok: save.ok, body: await save.json(), rest, passed}));
    """], capture_output=True, text=True, timeout=20)
    assert ran.returncode == 0, ran.stderr
    assert json.loads(ran.stdout) == {
        "ok": True, "body": {"recorded": True}, "rest": ["passed on"] * 5,
        "passed": ["/api/lora", "/api/opened?lesson_id=28", "/api/stages", "/api/stage",
                   "http://127.0.0.1:9/api/stage"]}


def test_a_worked_scope_has_to_show_its_picture(tool):
    assert "[data-worked-picture]" in tool.PANEL_PARTS[EXAMPLE]
    assert "[data-worked-picture]" not in tool.OPTIONAL_ON_SHORT_SCREENS


@pytest.mark.parametrize("parts, shown", [
    ([("The answer.", True, False), ("What to keep.", True, False)], True),
    ([("The answer.", True, False), ("Not saved.", False, True)], True),
    ([("The answer.", True, False), ("What to keep.", False, False)], False),
    ([("What to keep.", False, False)], False),
    ([("Not saved.", False, True)], False),
    ([("  ", True, False)], False),
])
def test_text_a_style_hides_is_not_shown(tool, parts, shown):
    # Each part: its text, whether the browser draws it, whether the page itself marks it hidden.
    node = shutil.which("node")
    assert node, "node runs the panels' tests"
    ran = subprocess.run([node, "--input-type=module", "-e", tool.MEASURE + """
      const parts = %s.map(([data, drawn, marked]) => ({
        childNodes: [{nodeType: 3, data}],
        checkVisibility: () => drawn,
        closest: selector => (selector === '[hidden]' && marked ? {} : null),
      }));
      const body = {childNodes: [], querySelectorAll: () => parts, closest: () => null,
                    checkVisibility: () => true};
      console.log(JSON.stringify(wordsShown(body)));
    """ % json.dumps(parts)], capture_output=True, text=True, timeout=20)
    assert ran.returncode == 0, ran.stderr
    assert json.loads(ran.stdout) is shown
