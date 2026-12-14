# ABOUTME: Tests the M9 "The Carrier That Vanishes" OOK lesson pack loads as a valid intro.
# ABOUTME: Covers its final check, non-empty teaching stages, choices, and 433.92 MHz tune.

import re
import socket
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.spectrum import SPAN_GUARD_BINS, hop_plan, target_span
from tests.test_app import _absent
from tests.test_instrument_panels_fit import _LayoutHTML
from tests.test_replay import _metadata, _pair
from tests.test_templates import _section

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "09-on-off-keying.yaml"


def test_m9_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 9
    assert lesson.slug == "on-off-keying"


def test_m9_has_all_intro_stages_and_a_final_check():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m9_needs_a_radio_and_does_not_transmit():
    # M9 watches a 433 MHz OOK carrier blink on the waterfall, so it needs a real RTL-SDR; the
    # console only receives (the Flipper does any transmitting), so it must not flag requires_tx.
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m9_starts_the_instrument_on_the_433_ism_band():
    # The whole lesson is "watch the carrier vanish" at 433.92 MHz; a learner cannot hand-tune the
    # FM default across to it, so the pack must point the sweep at the ISM band itself.
    lesson = load_lesson_file(PACK)
    assert lesson.tune is not None, "M9 must declare its own tune band"
    assert lesson.tune["center_hz"] == 433_920_000
    assert lesson.tune["low_hz"] < 433_920_000 < lesson.tune["high_hz"]


def test_m9s_carrier_lands_on_measured_bins_close_to_the_middle_of_the_waterfall():
    # Centred exactly, the 2 MHz span is one rtl_power hop whose centre bin (433.92 itself) is never
    # measured, so the carrier vanished for the wrong reason. The console offsets the sweep a few
    # bins (spectrum.target_span); with bins fine enough, that offset stays a sliver of the span,
    # so the carrier still reads as the middle of the waterfall.
    lesson = load_lesson_file(PACK)
    tune = lesson.tune
    low, high, bin_size = target_span(tune["center_hz"], tune["span_hz"], tune["bin_hz"])
    plan = hop_plan(low, high, bin_size)
    assert all(abs(hop - 433_920_000) >= SPAN_GUARD_BINS * plan.step for hop in plan.centres)
    offset = abs((low + high) // 2 - 433_920_000)
    assert offset <= 0.05 * tune["span_hz"], f"the carrier sits {offset} Hz off the middle"


def test_m9_predict_choices_are_well_formed_string_key_label():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M9 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"


# The console renders no Markdown: stage text reaches the page as plain text, so a word wrapped in
# asterisks for emphasis shows the learner the asterisks themselves.
EMPHASIS = re.compile(r"\*[^\s*][^*]*?\*")


def _stage_texts(lesson):
    """Each stage's learner text in walk order; the check stage gives its prompt, chips and whys."""
    texts = [(stage, lesson.stages[stage]) for stage in lesson.stage_order
             if stage in lesson.stages]
    if lesson.check:
        texts.append(("check", lesson.check["prompt"]))
        texts += [("check", choice[field]) for choice in lesson.check["choices"]
                  for field in ("label", "why")]
    return texts


def test_m9_wraps_no_word_in_asterisks():
    marked = [f"{stage}: {match.group()}" for stage, text in _stage_texts(load_lesson_file(PACK))
              for match in EMPHASIS.finditer(text)]
    assert not marked, f"M9 shows Markdown emphasis as literal asterisks: {marked}"


@contextmanager
def _unit46_client(tmp_path, monkeypatch, **kwargs):
    """Run the real lesson app and store with no process, hardware or network access."""
    def forbidden(*_args, **_kwargs):
        pytest.fail("the in-process lesson crossed an external boundary")

    options = dict(data_dir=tmp_path / "store", recordings_dir=tmp_path / "recordings",
                   probe=_absent, list_devices=lambda: (), ppm_measure=forbidden,
                   battery_gauge=SimpleNamespace(read=lambda: None),
                   power_notice_path=tmp_path / "power-notice", kiosk_exit=forbidden)
    options.update(kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "Popen", forbidden)
        patch.setattr(socket.socket, "connect", forbidden)
        patch.setattr(socket.socket, "connect_ex", forbidden)
        patch.setattr(socket, "getaddrinfo", forbidden)
        with TestClient(create_app(**options)) as client:
            yield client


def _lesson_page(client, lesson_id, stage):
    response = client.post(f"/api/stage?lesson_id={lesson_id}", json={"stage": stage})
    assert response.status_code == 200 and response.json()["stage"] == stage
    response = client.get(f"/lesson/{lesson_id}")
    assert response.status_code == 200
    return response.text


def _view(html, stage):
    return _LayoutHTML(_section(html, stage)).root


def _text(node):
    return " ".join(" ".join([node.text, *(el.text for el in node.descendants())]).split())


def _only(root, attr, value=None):
    matches = [el for el in root.descendants()
               if attr in el.attrs and (value is None or el.attrs[attr] == value)]
    assert len(matches) == 1, f"expected one {attr} {value or ''}, found {len(matches)}"
    return matches[0]


def _picture(html, stage, visual_id, *labels):
    root = _view(html, stage)
    figure = _only(root, "data-visual", visual_id)
    assert figure.tag == "figure" and "lesson-visual" in figure.classes
    frames = [el for el in root.descendants() if "scroll-frame" in el.classes]
    assert len(frames) == 1
    body = list(frames[0].descendants())
    assert figure in body
    prose = [el for el in body if "scroll-copy" in el.classes]
    assert len(prose) == 1 and body.index(figure) < body.index(prose[0])
    svg = _only(figure, "role", "img")
    assert svg.tag == "svg"
    assert any(el.tag == "title" and _text(el) for el in svg.descendants())
    visible_labels = " ".join(_text(el) for el in svg.descendants()
                              if el.tag == "text" and "hidden" not in el.attrs)
    for label in labels:
        assert label.casefold() in f" {visible_labels} ".casefold(), (visual_id, label)
    for el in [svg, *svg.descendants()]:
        for attr in ("fill", "stroke", "style"):
            assert not re.search(r"#[\da-f]{3,8}\b|\brgba?\(", el.attrs.get(attr, ""), re.I), (
                f"{visual_id} hardcodes a colour")
    badges = [el for el in figure.descendants() if el.text.strip() == "WORKED EXAMPLE"]
    assert len(badges) == 1
    return figure


def _complete_from_page(client, html, stage, lesson_id):
    button = _only(_view(html, stage), "data-complete")
    assert button.tag == "button" and _text(button) == "Complete lesson"
    assert button.attrs["data-lesson"] == str(lesson_id)
    assert "disabled" not in button.attrs and "hidden" not in button.attrs
    reply = client.post(f"/api/complete?lesson_id={button.attrs['data-lesson']}")
    assert reply.status_code == 200 and reply.json()["completed"] is True
    assert client.app.state.progress.get(lesson_id)["completed"]


def _put_unit46_pulse_pair(root):
    meta = _metadata()
    meta["global"]["core:sample_rate"] = 32
    meta["annotations"] = [{"core:sample_start": 1, "core:sample_count": 4}]
    # One unused sample on each side of the four annotated synthetic pairs.
    _pair(root, "u4-ism-bench", meta=meta,
          data=bytes((0, 0, 128, 128, 255, 128, 128, 128, 128, 0, 0, 0)))


def test_m9_teaches_receive_only_ook_in_a_new_case():
    lesson = load_lesson_file(PACK)
    assert lesson.requires_tx is False
    assert list(lesson.answer) == ["floor"]
    frame, attempt = (lesson.stages[s] for s in ("frame", "try"))
    assert "pulse/time view" in frame
    assert "worked timing example in Frame" in attempt
    assert not re.search(r"\bFlipper\b|\b(?:press|key) (?:a|your|the) \w+", frame + attempt, re.I)
    assert lesson.stages["predict"] == (
        "An OOK sensor uses the 915 MHz band. After one burst ends and before the next, "
        "what sits where its column was? Lock it in.")
    assert "column's frequency" in lesson.stages["observe"]
    assert "worked timing example in Frame" in lesson.stages["observe"]
    assert "the carrier off in each gap" in lesson.stages["explain"]


def test_m9_shows_burst_gap_and_checks_pulse_timing():
    lesson = load_lesson_file(PACK)
    assert lesson.check["answer"] == "timing"
    assert next(c["label"] for c in lesson.check["choices"] if c["key"] == "timing") == (
        "Burst and gap lengths")
    assert lesson.check["prompt"] == (
        "In the pulse/time view, two doorbell messages blink at the same spot on the dial. "
        "Where does a difference in the messages show?")
    assert getattr(lesson, "visuals", {}) == {"frame": "ook-burst-gap", "explain": "ook-pulse-time"}


def test_m9_renders_the_worked_timing_picture_in_frame(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 9, "frame")
    _picture(html, "frame", "ook-burst-gap", "Message A", "Message B", "Time", "frequency")


@pytest.mark.parametrize("capture", [True, False], ids=["replay", "unavailable"])
def test_m9_pulse_replay_or_honest_fallback_still_allows_completion(tmp_path, monkeypatch, capture):
    if capture:
        _put_unit46_pulse_pair(tmp_path / "recordings")
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 9, "explain")
        nxt = _only(_view(html, "explain"), "data-nav", "next")
        assert "disabled" not in nxt.attrs
        check = _lesson_page(client, 9, "check")
        _complete_from_page(client, check, "check", 9)
    view = _only(_view(html, "explain"), "data-pulse-view")
    worked = _only(view, "data-pulse-worked")
    for label in ("WORKED EXAMPLE", "Message A", "Message B"):
        assert label in _text(worked)
    if capture:
        replay = _only(view, "data-pulse-replay")
        for label in ("REPLAY · bench sensor, 433.92 MHz", "0 ms", "125 ms"):
            assert label in _text(replay)
        traces = [el for el in replay.descendants() if el.tag == "polyline"]
        assert len(traces) == 1 and len(traces[0].attrs.get("points", "").split()) >= 4
        assert not any("data-pulse-unavailable" in el.attrs for el in view.descendants())
    else:
        assert _text(_only(view, "data-pulse-unavailable")) == "No recording on this kit yet"
        assert not any("data-pulse-replay" in el.attrs for el in view.descendants())
