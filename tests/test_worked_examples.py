# ABOUTME: Exercises the decode lessons' worked examples through real kiosk routes.
# ABOUTME: Keeps worked examples distinct from live receivers, receptions, and learner records.

import json
import math
import re
import subprocess
from dataclasses import dataclass, field
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.events import read_events
from sigint101.hardware import RadioProbe
from tests.test_lesson_m25 import M25_ANSWER


@dataclass
class Element:
    tag: str
    attrs: dict
    content: list = field(default_factory=list)

    def nodes(self, *, tag=None, attr=None, value=None, cls=None):
        if ((tag is None or tag == self.tag)
                and (attr is None or attr in self.attrs)
                and (value is None or self.attrs.get(attr) == value)
                and (cls is None or cls in (self.attrs.get("class") or "").split())):
            yield self
        for child in self.content:
            if isinstance(child, Element):
                yield from child.nodes(tag=tag, attr=attr, value=value, cls=cls)

    def one(self, **selector):
        found = list(self.nodes(**selector))
        assert len(found) == 1, f"expected one element for {selector}, found {len(found)}"
        return found[0]

    def words(self):
        return " ".join(" ".join(
            child.words() if isinstance(child, Element) else child for child in self.content
        ).split())


class Markup(HTMLParser):
    VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())

    def __init__(self, html):
        super().__init__()
        self.root = Element("#document", {})
        self.stack = [self.root]
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.handle_startendtag(tag, attrs)
        if tag not in self.VOID:
            self.stack.append(self.stack[-1].content[-1])

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].content.append(Element(tag, dict(attrs)))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].content.append(data)


@pytest.fixture
def kiosk(tmp_path):
    # Missing USB/tool discovery at the filesystem boundary, with real receiver objects.
    app = create_app(
        data_dir=tmp_path, recordings_dir=tmp_path / "no-recordings",
        probe=lambda: RadioProbe(False, "test", "no attached USB radio"),
        list_devices=lambda: (), clock=lambda: 1_800_000_000,
        power_notice_path=tmp_path / "no-power-notice",
    )
    with TestClient(app) as client:
        yield client, tmp_path / "events.jsonl"


def _get(client, path):
    response = client.get(path)
    assert response.status_code == 200, path
    return Markup(response.text).root


def _stage(page, name):
    return page.one(tag="section", attr="data-stage", value=name)


def _worked(stage, name):
    panel = stage.one(attr=f"data-{name}-worked-example")
    assert "WORKED EXAMPLE" in panel.words()
    for node in panel.nodes():
        assert not any(
            attr == "data-command" or
            (attr.startswith("data-") and attr.endswith(("-panel", "-badge", "-dots")))
            for attr in node.attrs
        ), f"{name} worked example exposes a live hook"
        assert "decoder--fits-refusal" not in (node.attrs.get("class") or "").split()
        assert node.tag != "script", f"{name} worked example must be static"
    return panel


def _read_only_look(client, path, events_path):
    progress = client.app.state.progress
    before = list(read_events(events_path)), progress.stamps()
    page = _get(client, path)
    assert (list(read_events(events_path)), progress.stamps()) == before
    return page


# Evaluate the served poller with the actual page's attribute names and a fetch recorder.
# No poll request ever leaves the test, and even the live script cannot start a radio tool.
POLL_PROBE = """
const fs = require("node:fs"), vm = require("node:vm");
const {source, attributes} = JSON.parse(fs.readFileSync(0, "utf8"));
const calls = [];
vm.runInNewContext(source, {
  document: {querySelectorAll: selector =>
    attributes.includes(selector.slice(1, -1)) ? [{}] : []},
  window: {},
  setTimeout: () => {},
  fetch: url => { calls.push(url); return new Promise(() => {}); }
}, {timeout: 500});
process.stdout.write(JSON.stringify(calls));
"""


def _polls(client, page, instrument):
    path = f"/static/{instrument}.js"
    scripts = list(page.nodes(tag="script"))
    if not any(node.attrs.get("src") == path for node in scripts):
        return []
    response = client.get(path)
    assert response.status_code == 200
    result = subprocess.run(
        ["node", "-e", POLL_PROBE],
        input=json.dumps({"source": response.text,
                          "attributes": sorted({attr for node in page.nodes()
                                                for attr in node.attrs})}),
        capture_output=True, text=True, check=True, timeout=5,
    )
    assert not result.stderr
    return json.loads(result.stdout)


def _onward(stage):
    stage.one(attr="data-nav", value="next")
    stage.one(attr="data-nav", value="prev")


def _visit_stage(client, lesson_id, stage):
    saved = client.post(f"/api/stage?lesson_id={lesson_id}", data={"stage": stage})
    assert saved.status_code == 200 and saved.json()["stage"] == stage


@pytest.mark.parametrize("name", ("demo", "try", "observe"))
def test_m13_uses_a_static_plotted_scope_instead_of_a_receiver(kiosk, name):
    client, events = kiosk
    page = _read_only_look(client, "/lesson/13", events)
    source = client.get("/lesson/13").text
    # The sealed observation contains the only preloaded copy of the height.
    assert source.count("12,350") == 1
    assert "B 12,350 ft" in page.one(attr="data-screen", value="11").words()
    assert "12,345" not in source
    assert len(list(page.nodes(cls="radar__plane"))) == 3
    assert 'cx="52" cy="140"' not in source
    assert 'cx="46" cy="46"' not in source
    stage = next(node for node in page.nodes(attr="data-stage", value=name)
                 if node.attrs.get("data-screen-kind") == "instrument")
    panel = _worked(stage, "adsb")
    assert panel.attrs.get("aria-label", "").startswith("Worked example")
    assert panel.one(cls="decoder__title").words() == "dump1090 · worked example"
    assert [n.words() for n in panel.nodes(cls="radar__plane-label")] == ["A 8,000 ft"]
    assert not list(panel.nodes(attr="data-adsb-legend"))
    plot = panel.one(tag="svg")
    grid = plot.one(cls="radar__grid")
    rings = sorted((float(r.attrs["r"]) for r in grid.nodes(tag="circle")), reverse=True)
    assert rings == [90, 60, 30]
    assert len(list(grid.nodes(tag="line"))) == 2
    outer = max(grid.nodes(tag="circle"), key=lambda ring: float(ring.attrs["r"]))
    cx, cy = float(outer.attrs["cx"]), float(outer.attrs["cy"])
    grid_rings = list(grid.nodes(tag="circle"))
    dots = [dot for dot in plot.nodes(tag="circle") if dot not in grid_rings
            and (float(dot.attrs["cx"]), float(dot.attrs["cy"])) != (cx, cy)]
    assert len(dots) == 1, "each symbolic plane needs a static dot, not just a caption"
    inside = [(float(dot.attrs["cx"]) - cx, float(dot.attrs["cy"]) - cy) for dot in dots]
    inside = [(x, y) for x, y in inside if math.hypot(x, y) < rings[0]]
    assert inside == [(30, -30)]
    for attr in ("data-adsb-panel", "data-adsb-dots", "data-adsb-badge", "data-command"):
        assert not list(stage.nodes(attr=attr))
    assert _polls(client, page, "adsb") == []
    assert not any("/api/adsb" in script.words() for script in page.nodes(tag="script"))
    assert not client.app.state.adsb.running
    _onward(stage)
    page.one(cls="btn-back")

    sealed = page.one(attr="data-screen-kind", value="question")
    assert "SKY HIDDEN" in sealed.words()
    assert sealed.one(cls="decoder__axis").words() == "dump1090 · ADS-B on 1090 MHz"
    assert "12,350" not in sealed.words()
    assert not list(sealed.nodes(attr="data-adsb-worked-example"))
    assert list(sealed.nodes(attr="value", value="nothing"))
    definitions = page.one(attr="data-screen", value="8").words()
    assert "A decryption key unlocks scrambled data" in definitions
    assert "A radar query is a radio request asking a plane to reply" in definitions
    _visit_stage(client, 13, "try" if name == "demo" else "predict" if name == "try" else "explain")
    rack = _read_only_look(client, "/operate/adsb", events)
    assert list(rack.nodes(attr="data-adsb-panel"))
    assert not list(rack.nodes(attr="data-adsb-worked-example"))
    assert "12,350" not in rack.words()
    assert _polls(client, rack, "adsb") == ["/api/adsb"]
    bands = _read_only_look(client, "/bands", events)
    row = bands.one(tag="a", attr="data-lesson-id", value="13")
    assert row.one(cls="bandmap__line1").words() == "L12 · tunes 1090 MHz · The Sky Talks"
    assert row.one(cls="bandmap__line2").words() == "dump1090 · ADS-B"


@pytest.mark.parametrize(("lesson_id", "kind", "key", "poll"), (
    (27, "dmr", "one-group-two-radios", "/api/dmr?limit=12"),
    (25, "sstv", "vis-format", "/api/sstv?limit=1"),
), ids=(
    "27-dmr-one-group-two-radios", "25-sstv-vis-format",
))
def test_decode_demo_is_worked_but_try_and_observe_keep_the_live_panel(
    kiosk, lesson_id, kind, key, poll
):
    client, events = kiosk
    path = f"/lesson/{lesson_id}"
    page = _read_only_look(client, path, events)
    demo = _stage(page, "demo")
    panel = _worked(demo, kind)
    for attr in ("data-dmr-panel", "data-sstv-panel", "data-command"):
        assert not list(demo.nodes(attr=attr))
    assert not list(panel.nodes(tag="img")), "the worked panel must not load a received image"
    if kind == "dmr":
        assert [row.words() for row in panel.nodes(cls="decoder__item")] == [
            "DMR · slot 1 · Group A · Radio 1 · CLEAR VOICE",
            "P25 · Group B · Radio 2 · ENCRYPTED VOICE",
        ]
    else:
        strip = panel.words().split("VIS header: picture format")
        assert len(strip) == 2 and "sync: line start" not in strip[0]
        assert strip[1].strip().startswith("sync: line start")
        assert strip[1].count("sync: line start") == 2
        # The worked rows show pixels, they do not just describe what the tones draw.
        shades = set()
        for node in panel.nodes():
            style = node.attrs.get("class", "") + " " + node.attrs.get("style", "")
            fill = node.attrs.get("fill")
            if fill or re.search(r"\b(?:pixel|light|dark)\b|background(?:-color)?\s*:", style):
                shades.add((style.strip(), fill))
        assert len(shades) >= 2, "the sample lines need light and dark pixel blocks"
    _onward(demo)
    page.one(cls="btn-back")
    try_stage = _stage(page, "try")
    try_stage.one(attr=f"data-{kind}-panel")
    assert _polls(client, page, kind) == [poll]
    _visit_stage(client, lesson_id, "try")
    _visit_stage(client, lesson_id, "predict")

    answer = client.post(f"/api/predict?lesson_id={lesson_id}", data={"prediction": key},
                         follow_redirects=False)
    assert answer.status_code == 303 and answer.headers["location"] == path
    assert client.app.state.progress.get_correct(lesson_id) is True
    revealed = _read_only_look(client, path, events)
    observe = _stage(revealed, "observe")
    observe.one(attr=f"data-{kind}-panel")
    assert not list(observe.nodes(attr=f"data-{kind}-worked-example"))
    assert _polls(client, revealed, kind) == [poll]
    if kind == "sstv":
        assert M25_ANSWER in _stage(revealed, "explain").words()
        assert not list(try_stage.nodes(tag="select"))
        assert not list(observe.nodes(tag="select"))
    _visit_stage(client, lesson_id, "explain")


def test_m28_demo_keeps_live_order_and_adds_a_static_two_hop_strip(kiosk):
    client, events = kiosk
    page = _read_only_look(client, "/lesson/28", events)
    demo = _stage(page, "demo")
    panel = _worked(demo, "mesh")
    labels = ("You", "one repeat left", "B", "zero repeats left", "C",
              "Second node: the Cardputer with its LoRa cap")
    pattern = r"\s+".join(map(re.escape, labels))
    strip = panel.words()
    assert len(re.findall(r"[→➔⟶]", strip)) <= 2
    assert re.search(pattern + r"$", re.sub(r"[→➔⟶]", " ", strip)), (
        "the two arrows must end at C"
    )
    order = ("data-lora-panel", "data-safety-notice", "data-lora-list", "data-mesh-worked-example")
    attrs = [attr for node in demo.nodes() for attr in node.attrs if attr in order]
    assert tuple(attrs) == order
    assert demo.one(cls="tune__freq").words() == "915 MHz"
    _onward(demo)
    page.one(cls="btn-back")
    try_stage = _stage(page, "try")
    try_stage.one(attr="data-lora-send")
    try_stage.one(attr="data-lora-send-permit")
    page.one(attr="data-lora-send")
    _onward(try_stage)
    assert "Next works without a peer." in try_stage.words()

    _visit_stage(client, 28, "try")
    _visit_stage(client, 28, "predict")
    answer = client.post("/api/predict?lesson_id=28", data={"prediction": "b-only"},
                         follow_redirects=False)
    assert answer.status_code == 303
    assert client.app.state.progress.get_correct(28) is True
    assert client.post("/api/complete?lesson_id=28").json()["completed"]
    assert not any(e["kind"] in ("reception", "transmission") for e in read_events(events))
    assert not client.app.state.progress.stamps()
