# ABOUTME: Pins the scrubbed SigMF recording shipped for the Unit 4 ISM bench.
# ABOUTME: Checks replay compatibility, metadata privacy, attribution, and Git binary handling.

import json
import re
import stat
import subprocess
from collections import Counter, defaultdict
from hashlib import file_digest
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101 import challenges, lessons
from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.replay import load_recording
from sigint101.units import teaching_order
from tests.test_instrument_panels_fit import _LayoutHTML
from tests.test_public_repo import (
    DOTTED_QUAD,
    foreign_home_lines,
    pacific_timezone_lines,
    private_name_lines,
    real_hardware_address_lines,
    tailnet_address_lines,
)

REPO = Path(__file__).resolve().parents[1]
RECORDINGS = REPO / "recordings"
STEM = "u4-ism-bench"
META = RECORDINGS / f"{STEM}.sigmf-meta"
DATA = RECORDINGS / f"{STEM}.sigmf-data"
NOTICE = RECORDINGS / "NOTICE.txt"
KNOWN_MISSING_LESSON_RECORDINGS = frozenset({
    (18, "demo", "static:lesson-recordings/flock-detections.webp"),
    (18, "try", "static:lesson-recordings/flock-detections.webp"),
    (18, "observe", "static:lesson-recordings/flock-detections.webp"),
    (19, "demo", "static:lesson-recordings/orbic-rayhunter-status.webp"),
    (19, "try", "static:lesson-recordings/orbic-rayhunter-status.webp"),
    (19, "observe", "static:lesson-recordings/orbic-rayhunter-status.webp"),
    (29, "demo", "static:lesson-recordings/flipper-marauder-tools.webp"),
    (29, "try", "static:lesson-recordings/flipper-marauder-tools.webp"),
    (29, "observe", "static:lesson-recordings/flipper-marauder-tools.webp"),
})
META_SHA256 = "13a7ed99fb08c75c85275d6acf4aa0dc53d98131d01c2fad17190d887a7ced3f"
DATA_SHA256 = "19359957294f160711e32cae682d73d99a574a70567dad48da9e1c6970fd5787"
MODEL, SENSOR_ID = "Acurite-Tower", "16262"
LICENSE_LINE = (
    "License: MIT, the same as this repository (see LICENSE). "
    "The course author made this file and offers it under that license."
)

GLOBAL_KEYS = {
    "core:version", "core:datatype", "core:sample_rate", "core:hw", "core:license",
    "core:extensions", "core:num_channels", "core:sha512", "sigint101:instrument",
    "sigint101:source",
}
CAPTURE_KEYS = {"core:sample_start", "core:frequency", "core:datetime"}
ANNOTATION_KEYS = {
    "core:sample_start", "core:sample_count", "core:freq_lower_edge", "core:freq_upper_edge",
    "core:label",
}
IDENTIFYING_KEYS = {"serial", "host", "user", "lat", "lon", "alt"}
COORDINATE = r"[+-]?\d+\.\d{4,}"
COORDINATE_PAIR = re.compile(rf"{COORDINATE}(?:\s*[,;]\s*|\s+){COORDINATE}")
COORDINATE_LABEL = re.compile(
    r"\b(?:lat|lon|latitude|longitude|alt)\b[\"']?\s*[:=]?\s*[\"']?[+-]?(?:\d|\.\d)", re.I,
)


def _digest(path: Path, algorithm: str) -> str:
    with path.open("rb") as handle:
        return file_digest(handle, algorithm).hexdigest()


def _u4_shipped_annotation() -> tuple[str, int, str]:
    annotation = json.loads(META.read_text(encoding="utf-8"))["annotations"][0]
    model, id_label = annotation["core:label"].rsplit(" id ", 1)
    return model, int(id_label), id_label


def _metadata_strings(value):
    if isinstance(value, dict):
        for key, item in value.items():
            assert key.lower() not in IDENTIFYING_KEYS, "metadata has an identifying key"
            yield key
            yield from _metadata_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _metadata_strings(item)
    elif isinstance(value, str):
        yield value


def test_the_u4_bench_recording_ships_and_replay_accepts_it():
    assert META.is_file(), "the Unit 4 bench must ship its SigMF metadata"
    assert DATA.is_file(), "the Unit 4 bench must ship its SigMF data"
    recording = load_recording(RECORDINGS, STEM)
    assert recording.instrument == "ism"
    assert abs(recording.frequency_hz - 433_920_000) <= 500_000
    assert recording.bytes <= 5_000_000
    meta = json.loads(META.read_text(encoding="utf-8"))
    assert meta["global"]["core:sha512"] == _digest(DATA, "sha512")
    assert _digest(META, "sha256") == META_SHA256
    assert _digest(DATA, "sha256") == DATA_SHA256


def test_the_recording_metadata_holds_no_identifying_field():
    assert META.is_file(), "the Unit 4 bench must ship its SigMF metadata"
    meta = json.loads(META.read_text(encoding="utf-8"))
    strings = tuple(_metadata_strings(meta))

    assert set(meta) == {"global", "captures", "annotations"}
    global_ = meta["global"]
    assert set(global_) == GLOBAL_KEYS
    assert global_["core:datatype"] == "cu8"
    assert global_["core:license"] == "https://spdx.org/licenses/MIT.html"
    assert "receive-only" in global_["sigint101:source"].lower()
    extensions = global_["core:extensions"]
    assert [extension["name"] for extension in extensions] == ["sigint101"]
    assert all(set(extension) <= {"name", "version", "optional"} for extension in extensions)
    hw = global_["core:hw"]
    assert "serial" not in hw.lower() and not re.search(r"\d{5,}", hw)

    assert len(meta["captures"]) == 1
    capture = meta["captures"][0]
    assert set(capture) == CAPTURE_KEYS
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", capture["core:datetime"])
    assert all(set(annotation) == ANNOTATION_KEYS for annotation in meta["annotations"])

    for scan in (real_hardware_address_lines, pacific_timezone_lines, tailnet_address_lines,
                 foreign_home_lines, private_name_lines):
        assert not any(scan(value) for value in strings), f"metadata failed {scan.__name__}"
    for kind, pattern in (
        ("Meshtastic node ID", re.compile(r"![0-9a-fA-F]{8}")),
        ("IMSI or IMEI digit run", re.compile(r"\d{15,}")),
        ("coordinate pair", COORDINATE_PAIR),
        ("coordinate label", COORDINATE_LABEL),
        ("IPv4 address", DOTTED_QUAD),
    ):
        assert not any(pattern.search(value) for value in strings), f"metadata contains a {kind}"


def test_the_recording_notice_names_the_sensor_hashes_and_license():
    assert NOTICE.is_file(), "the Unit 4 bench must ship with NOTICE.txt"
    assert META.is_file(), "the Unit 4 bench must ship its SigMF metadata"
    annotations = json.loads(META.read_text(encoding="utf-8"))["annotations"]
    assert annotations, "the recording must annotate the decoded sensor"
    assert all(annotation["core:label"] == f"{MODEL} id {SENSOR_ID}" for annotation in annotations)

    notice = NOTICE.read_text(encoding="utf-8")
    lines = notice.splitlines()
    assert MODEL in notice and re.search(rf"\bid\s+{SENSOR_ID}\b", notice, re.I)
    assert LICENSE_LINE in lines
    assert "receive-only" in notice.lower()
    changes = notice.partition("Changes:")[2].partition("sha256")[0].lower()
    assert all(word in changes for word in ("metadata", "removed", "cut", "samples"))
    for path, digest in ((META, META_SHA256), (DATA, DATA_SHA256)):
        assert any(path.name in line and digest in line.lower() for line in lines)


def test_u4_shipped_annotation_id_is_bench_key():
    _, annotation_id, _ = _u4_shipped_annotation()
    assert [row.unit_id for row in challenges.BENCH_CATALOG] == [4]
    bench = challenges.bench_for(4)
    assert bench is not None
    assert type(bench.expected_value) is int
    assert bench.expected_value == annotation_id


def test_u4_shipped_annotation_id_is_an_offered_bench_choice():
    _, annotation_id, id_label = _u4_shipped_annotation()
    bench = challenges.bench_for(4)
    assert bench is not None
    assert any(
        type(choice.value) is int and choice.value == annotation_id and choice.label == id_label
        for choice in bench.choices
    ), f"Unit 4 does not offer the annotated sensor ID {id_label}"


def test_git_keeps_the_recording_data_binary():
    assert (REPO / ".gitattributes").is_file(), "the repo must ship its Git attributes"
    path = DATA.relative_to(REPO).as_posix()
    result = subprocess.run(
        ["git", "check-attr", "text", "diff", "--", path], cwd=REPO,
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.splitlines() == [f"{path}: text: unset", f"{path}: diff: unset"]


APT = "static:apt/noaa19-apt-2021-06-18.jpg"
ISM = f"sigmf:{STEM}"
RECORDING_STAGES = ("demo", "try", "observe")
REQUIRED_ROWS = frozenset((lid, stage, asset) for lid, asset in ((10, ISM), (24, APT))
                          for stage in RECORDING_STAGES)
LANE464_RECORDINGS = {
    18: ("flock-detections", "flock-detections-recording", {
        "kind": "recording",
        "caption": "Recording · Flock detections",
        "alt": "A prefix-only flag beside a strong hit with both clues matched.",
        "labels": ["Prefix only", "Full match", "STRONG HIT"],
    }),
    19: ("orbic-rayhunter-status", "orbic-rayhunter-recording", {
        "kind": "recording",
        "caption": "Recording · Rayhunter on the Orbic",
        "alt": ("Green recording line, yellow dotted warning, orange dashed warning, solid red "
                "warning, white paused line, and low, medium and high warning tags."),
        "labels": ["Green · recording, no warning", "Yellow dots · warning",
                   "Orange dashes · warning", "Solid red · warning", "White · paused",
                   "Low", "Medium", "High"],
    }),
    29: ("flipper-marauder-tools", "flipper-marauder-recording", {
        "kind": "recording",
        "caption": "Recording · Flipper Zero and Marauder",
        "alt": ("Flipper Zero alone with a short-range signal and wired contact, and the Marauder "
                "board monitoring Wi-Fi probes."),
        "labels": ["Flipper Zero alone", "Short-range signal", "Wired connection",
                   "Marauder board alone", "Wi-Fi probes"],
    }),
}
MISSING_RECORDING = "No recording on this kit yet"


def _recording_ref(name):
    return f"static:lesson-recordings/{name}.webp"


def _element_text(element):
    return " ".join(" ".join(node.text for node in (element, *element.descendants())).split())


def _labelled_figure(markup, caption):
    figures = [node for node in _LayoutHTML(markup).root.descendants()
               if node.tag == "figure" and any(
                   el.tag == "figcaption" and _element_text(el) == caption
                   for el in node.descendants())]
    assert len(figures) == 1, f"expected one figure captioned {caption!r}, found {len(figures)}"
    return figures[0]


@pytest.mark.parametrize("lesson_id", LANE464_RECORDINGS)
def test_lane464_stage_recording_slots(lesson_id):
    packs = lessons.load_lessons(REPO / "lesson_packs")
    lesson = packs[lesson_id]
    name, visual_id, figure = LANE464_RECORDINGS[lesson_id]
    assert lesson.recordings == dict.fromkeys(RECORDING_STAGES, _recording_ref(name))
    assert getattr(lesson, "visuals", {}) == dict.fromkeys(RECORDING_STAGES, visual_id)
    assert getattr(lessons, "STAGE_FIGURES", {}).get(visual_id) == figure
    visual_ids = {row[1] for row in LANE464_RECORDINGS.values()} | {"aprs-rack-stopped"}
    assert visual_ids <= set(getattr(lessons, "KNOWN_VISUALS", ()))
    assert KNOWN_MISSING_LESSON_RECORDINGS == frozenset(
        (lid, stage, _recording_ref(recording[0]))
        for lid, recording in LANE464_RECORDINGS.items() for stage in RECORDING_STAGES
    )

    path = REPO / "lesson_packs" / f"{lesson_id:02d}-{lesson.slug}.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    for bad in (
        {**raw, "recordings": {"try": _recording_ref(name), "observe": _recording_ref(name)}},
        {**raw, "visuals": {"demo": "unregistered-picture"}},
        {**raw, "visuals": {"predict": visual_id}, "recordings": {"predict": _recording_ref(name)}},
    ):
        with pytest.raises(lessons.LessonError):
            lessons.parse_lesson(bad)


@pytest.fixture
def lesson_recording_inventory(tmp_path):
    tracked = frozenset(subprocess.check_output(
        ["git", "ls-files", "--cached", "-z"], cwd=REPO, text=True,
    ).rstrip("\0").split("\0"))
    app = create_app(data_dir=tmp_path, pack_dir=REPO / "lesson_packs",
                     probe=lambda: RadioProbe(False, "lsusb", "no RTL-SDR"),
                     list_devices=lambda: ())
    declared, rendered = set(), []
    with TestClient(app) as client:
        loaded = app.state.lessons
        assert loaded.keys() <= set(teaching_order())
        for lid in teaching_order():
            if lid not in loaded:
                continue
            rows = getattr(loaded[lid], "recordings", {})
            declared.update((lid, stage, asset) for stage, asset in rows.items())
            page = client.get(f"/lesson/{lid}")
            assert page.status_code == 200, page.text
            for panel in _LayoutHTML(page.text).root.descendants():
                if panel.tag != "section" or "stage-panel" not in panel.classes:
                    continue
                stage = panel.attrs["data-stage"]
                for el in panel.descendants():
                    if "data-replay-toggle" in el.attrs:
                        stem = el.attrs.get("data-replay-stem")
                        if stem and lid == 10:
                            attrs = list(el.attrs)
                            assert "disabled" in attrs and (
                                attrs.index("disabled") < attrs.index("data-replay-stem")
                            ), f"M{lid} {stage} {stem}: lesson replay stem must follow disabled"
                        rendered.append((lid, stage, f"sigmf:{stem or '<unbound>'}"))
                    src = el.attrs.get("src", "")
                    if el.tag == "img" and src.startswith("/static/apt/"):
                        rendered.append((lid, stage, "static:" + src.removeprefix("/static/")))
                    if el.tag == "img" and src.startswith("/static/lesson-recordings/"):
                        rendered.append((lid, stage, "static:" + src.removeprefix("/static/")))
                    if el.tag == "figure" and MISSING_RECORDING in _element_text(el):
                        visual = getattr(loaded[lid], "visuals", {}).get(stage)
                        registered = getattr(lessons, "STAGE_FIGURES", {}).get(visual, {})
                        if registered.get("kind") == "recording" and stage in rows:
                            rendered.append((lid, stage, rows[stage]))
        rack = client.get("/operate/ism")
        assert rack.status_code == 200, rack.text
        [key] = [el for el in _LayoutHTML(rack.text).root.descendants()
                 if "data-replay-toggle" in el.attrs]
        assert "data-replay-stem" not in key.attrs
    notice = NOTICE.read_text(encoding="utf-8") if "recordings/NOTICE.txt" in tracked else ""
    return declared, rendered, tracked, notice


def _assert_lesson_recording_inventory(declared, rendered, tracked, notice, *,
                                       known_missing=KNOWN_MISSING_LESSON_RECORDINGS):
    def ships(path):
        if path not in tracked:
            return False
        try:
            info = (REPO / path).stat(follow_symlinks=False)
        except FileNotFoundError:
            return False
        return stat.S_ISREG(info.st_mode) and info.st_size > 0

    problems = defaultdict(set)
    bound = set(rendered)
    for row in bound - declared:
        problems[row].add("rendered hook is not declared")
    for row in declared - bound:
        problems[row].add("declared asset has no matching rendered hook")
    for row in REQUIRED_ROWS - (bound & declared):
        problems[row].add("required lesson binding missing")
    for row, count in Counter(rendered).items():
        if count > 1:
            problems[row].add("duplicate rendered hook")
        if row[0] in {10, 24} and row not in REQUIRED_ROWS:
            problems[row].add("unexpected asset or stage")

    missing = set()
    for row in declared:
        _, _, asset = row
        kind, _, name = asset.partition(":")
        if kind == "sigmf":
            available = all(ships(f"recordings/{name}.sigmf-{member}")
                            for member in ("meta", "data"))
            available = available and ships("recordings/NOTICE.txt") and bool(
                re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", notice)
            )
        elif kind == "static":
            available = ships(f"sigint101/static/{name}")
        else:
            available = False
        if not available:
            missing.add(row)
    for row in missing - known_missing:
        problems[row].add("asset or provenance missing from checkout")
    for row in known_missing - missing:
        problems[row].add("stale known-missing row")
    if problems:
        raise AssertionError("\n".join(
            f"M{lid} {stage} {asset}: {', '.join(sorted(problems[lid, stage, asset]))}"
            for lid, stage, asset in sorted(problems)
        ))


def test_lesson_recording_dependencies_are_shipped(lesson_recording_inventory):
    _assert_lesson_recording_inventory(*lesson_recording_inventory)


def test_lesson_recording_inventory_rejects_missing_or_wrong_assets(lesson_recording_inventory):
    declared, rendered, tracked, notice = lesson_recording_inventory

    def rejected(want, why, *, rows=declared, hooks=rendered, files=tracked, provenance=notice,
                 known_missing=KNOWN_MISSING_LESSON_RECORDINGS):
        with pytest.raises(AssertionError) as caught:
            _assert_lesson_recording_inventory(rows, hooks, files, provenance,
                                               known_missing=known_missing)
        lines = str(caught.value).splitlines()
        hits = [line.split(": ", 1)[0] for line in lines if why in line]
        assert hits == sorted(f"M{lid} {stage} {asset}" for lid, stage, asset in want), lines

    apt_rows = {row for row in declared | REQUIRED_ROWS if row[2] == APT}
    ism_rows = {row for row in declared | REQUIRED_ROWS if row[2] == ISM}
    missing = "asset or provenance missing from checkout"
    rejected(apt_rows, missing, files=tracked - {"sigint101/static/" + APT.split(":", 1)[1]})
    for path in (META, DATA):
        rejected(ism_rows, missing, files=tracked - {path.relative_to(REPO).as_posix()})
    rejected(ism_rows, missing, provenance=notice.replace(STEM, "a-different-stem"))
    wrong = [(lid, stage, "sigmf:m10-fsk-lesson" if lid == 10 else asset)
             for lid, stage, asset in rendered]
    rejected({row for row in REQUIRED_ROWS if row[0] == 10}, "required lesson binding",
             rows=set(wrong), hooks=wrong)

    row = (24, "demo", APT)
    rejected({row}, "stale known-missing row", known_missing=frozenset({row}))
    _assert_lesson_recording_inventory(
        declared, rendered, tracked - {"sigint101/static/" + APT.split(":", 1)[1]}, notice,
        known_missing=(KNOWN_MISSING_LESSON_RECORDINGS & declared) | frozenset(apt_rows),
    )
