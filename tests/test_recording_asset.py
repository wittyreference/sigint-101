# ABOUTME: Pins the scrubbed SigMF recording shipped for the Unit 4 ISM bench.
# ABOUTME: Checks replay compatibility, metadata privacy, attribution, and Git binary handling.

import json
import re
import subprocess
from hashlib import file_digest
from pathlib import Path

from sigint101 import challenges
from sigint101.replay import load_recording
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
