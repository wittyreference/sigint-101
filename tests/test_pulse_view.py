# ABOUTME: Checks cu8 pulse envelopes using only synthetic I/Q pairs.
# ABOUTME: Checks annotated bounds, unavailable recordings and descriptor lifetime.

import errno
import importlib
import importlib.util
import math
import os

import pytest

from sigint101 import replay
from tests.test_replay import _metadata, _pair

STEM = "u4-ism-bench"
UNAVAILABLE = {
    "available": False, "reason": "No recording on this kit yet", "stem": STEM, "bins": [],
    "rate": None, "start": None, "count": None, "duration_ms": None,
}


def _pulse_view():
    name = "sigint101.pulse_view"
    assert importlib.util.find_spec(name) is not None, "the lesson needs a pulse-view module"
    module = importlib.import_module(name)
    assert hasattr(module, "cu8_envelope")
    assert hasattr(module, "load_pulse_view")
    return module


def test_cu8_pulse_envelope_picks_the_peak_and_preserves_gaps():
    pulse = _pulse_view()
    assert getattr(pulse, "PULSE_BINS", None) == 160
    quiet, loud = bytes((128, 128)), bytes((255, 128))
    envelope = pulse.cu8_envelope(quiet * 2 + quiet + loud + quiet * 2, bins=3)
    assert len(envelope) == 3
    assert all(0 <= magnitude <= 1 for magnitude in envelope)
    assert envelope == pytest.approx([
        math.hypot(0.5, 0.5) / math.hypot(127.5, 0.5), 1,
        math.hypot(0.5, 0.5) / math.hypot(127.5, 0.5)])
    assert pulse.cu8_envelope(quiet + loud) == pytest.approx(envelope[:2])
    assert len(pulse.cu8_envelope(quiet * 180)) == 160


def test_cu8_zero_bytes_are_full_scale_not_silence():
    pulse = _pulse_view()
    # docs/audit/captures/2026-11-03/iq_carrier.py, spectra(): pre-window
    # I + jQ = (i - 127.5) + j(q - 127.5). Peak normalization divides
    # the zero-byte pairs' nonzero magnitude by that same magnitude.
    magnitude = abs(complex(0 - 127.5, 0 - 127.5))
    expected = magnitude / magnitude
    assert pulse.cu8_envelope(bytes(8), bins=2) == pytest.approx([expected, expected])


def test_load_pulse_view_reads_only_annotated_pairs_and_closes_the_fd(tmp_path, monkeypatch):
    pulse = _pulse_view()
    meta = _metadata()
    meta["global"]["core:sample_rate"] = 32
    meta["annotations"] = [{"core:sample_start": 2, "core:sample_count": 4}]
    quiet, loud = bytes((128, 128)), bytes((255, 128))
    window = quiet + loud + quiet * 2
    _pair(tmp_path, STEM, meta=meta, data=bytes(4) + window + bytes(4))
    descriptors = []
    open_data = replay.open_data

    def checked_open(recording):
        fd = open_data(recording)
        descriptors.append(fd)
        return fd

    monkeypatch.setattr(replay, "open_data", checked_open)
    if getattr(pulse, "open_data", None) is open_data:
        monkeypatch.setattr(pulse, "open_data", checked_open)
    result = pulse.load_pulse_view(tmp_path, bins=2)
    assert result == {
        "available": True, "reason": None, "stem": STEM,
        "bins": pulse.cu8_envelope(window, bins=2), "rate": 32,
        "start": 2, "count": 4, "duration_ms": 125,
    }
    assert descriptors, "pulse replay did not use the checked data descriptor"
    for fd in set(descriptors):
        with pytest.raises(OSError) as closed:
            os.fstat(fd)
        assert closed.value.errno == errno.EBADF


@pytest.mark.parametrize("annotation", [
    pytest.param(None, id="missing-pair"),
    pytest.param({"core:sample_start": "0", "core:sample_count": 1}, id="malformed"),
    pytest.param({"core:sample_start": -1, "core:sample_count": 1}, id="negative"),
    pytest.param({"core:sample_start": 0, "core:sample_count": 0}, id="empty"),
    pytest.param({"core:sample_start": 1, "core:sample_count": 4}, id="past-end"),
])
def test_bad_pulse_window_has_no_replay_trace(tmp_path, annotation):
    pulse = _pulse_view()
    if annotation is not None:
        meta = _metadata()
        meta["annotations"] = [annotation]
        _pair(tmp_path, STEM, meta=meta)
    assert pulse.load_pulse_view(tmp_path) == UNAVAILABLE
