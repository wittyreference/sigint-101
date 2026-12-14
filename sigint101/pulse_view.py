# ABOUTME: Computes a normalized peak-envelope pulse view from a validated cu8 SigMF recording.
# ABOUTME: Reads only the first annotated window via replay's checked descriptor.

from __future__ import annotations

import math
import os

from . import replay
from .replay import RecordingNotFound, RecordingRefused

PULSE_BINS = 160
_UNAVAILABLE_REASON = "No recording on this kit yet"
STEM_LABELS: dict[str, str] = {
    "u4-ism-bench": "bench sensor, 433.92 MHz",
}


def display_stem(stem: str) -> str:
    """Return the learner-facing display name for a shipped recording stem."""
    return STEM_LABELS.get(stem, stem)


def _unavailable(stem: str) -> dict:
    return {
        "available": False,
        "reason": _UNAVAILABLE_REASON,
        "stem": stem,
        "bins": [],
        "rate": None,
        "start": None,
        "count": None,
        "duration_ms": None,
    }


def cu8_envelope(data: bytes, bins: int = PULSE_BINS) -> list[float]:
    """Return peak-normalized magnitudes in 0..1 across `bins` buckets of cu8 I/Q pairs."""
    n_pairs = len(data) // 2
    if n_pairs == 0 or bins < 1:
        return []
    out_bins = bins if n_pairs >= bins else n_pairs
    peaks: list[float] = []
    for idx in range(out_bins):
        lo = (idx * n_pairs) // out_bins
        hi = ((idx + 1) * n_pairs) // out_bins
        bin_peak = 0.0
        for pair in range(lo, hi):
            mag = math.hypot(data[2 * pair] - 127.5, data[2 * pair + 1] - 127.5)
            if mag > bin_peak:
                bin_peak = mag
        peaks.append(bin_peak)
    largest = max(peaks)
    if largest == 0.0:
        return [0.0] * out_bins
    return [value / largest for value in peaks]


def load_pulse_view(recordings_dir, stem: str = "u4-ism-bench", bins: int = PULSE_BINS) -> dict:
    """Read the annotated burst window of `stem` through checked replay identities."""
    try:
        recording = replay.load_recording(recordings_dir, stem)
        start, count = replay.annotated_window(recording)
        fd = replay.open_data(recording)
        try:
            handle = os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.seek(start * 2)
            raw = handle.read(count * 2)
        if len(raw) != count * 2:
            return _unavailable(stem)
        envelope = cu8_envelope(raw, bins=bins)
        return {
            "available": True,
            "reason": None,
            "stem": stem,
            "bins": envelope,
            "rate": recording.sample_rate,
            "start": start,
            "count": count,
            "duration_ms": count * 1000 / recording.sample_rate,
        }
    except (RecordingNotFound, RecordingRefused, OSError):
        return _unavailable(stem)
