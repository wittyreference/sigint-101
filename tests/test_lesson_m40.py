# ABOUTME: Pins L40's transfer from the APRS worked example to a busy ISM receiver.
# ABOUTME: Keeps the Field command handoff and teaching copy within the stage budgets.

import pytest

from sigint101.lessons import load_lessons
from tests.test_instrument_fit import BAND_MAX_LINES, BAND_WIDTH, INSTRUMENT_STAGES, wrapped_lines
from tests.test_lesson_closing import PACK_PATH, RESTART_CMD, STOP_CMD
from tests.test_lesson_reading_load import EXPLAIN_MAX_WORDS, NARRATION_MAX_WORDS

OPERATE = (
    "No command above? Run ISM once in the rack. Note the command and these steps, then exit "
    "SIGINT 101 from Home and open Terminal. On the physical keyboard, run "
    f"{STOP_CMD}, then the sensor command shown above. After a chirp or a quiet minute, press "
    f"Ctrl-C. Run {RESTART_CMD} and reopen SIGINT 101."
)
OBSERVE = (
    "Compare the rack's ISM panel with your Terminal. Quiet band, no radio or no tool? Note what "
    "happened. The console cannot see your Terminal."
)


@pytest.mark.parametrize("part", ["predict", "answer", "operate", "observe", "explain", "caps"])
def test_l40_external_holder_predict_and_operate_text(part):
    packs = load_lessons(PACK_PATH.parent)
    lesson = packs[40]
    assert lesson.type == "consolidation"
    assert lesson.stage_order == ("predict", "operate", "observe", "explain")
    assert lesson.field_instrument == "ism" and not lesson.needs_hardware
    operate = lesson.stages["operate"]
    assert operate.index(STOP_CMD) < operate.index("sensor command shown above")
    assert operate.index("sensor command shown above") < operate.index("Ctrl-C")
    assert operate.index("Ctrl-C") < operate.index(RESTART_CMD)
    if part == "predict":
        prompt = lesson.stages["predict"]
        assert ('A decoder from "The Carrier That Shifts" still holds the SDR dongle in Terminal.'
                in prompt)
        assert "You return and open the rack's ISM panel." in prompt
        assert "What will the ISM panel show?" in prompt
    elif part == "answer":
        assert lesson.answer == ("receiver-stopped",)
        assert [(c["key"], c["label"]) for c in lesson.choices] == [
            ("live-sensors", "Live sensor rows"), ("receiver-stopped", "STOPPED with an error"),
            ("quiet-listening", "Listening, no rows"),
        ]
        assert "STOPPED with a receiver-open error, not live readings" in lesson.verdict
    elif part == "operate":
        assert operate == OPERATE
    elif part == "observe":
        assert lesson.stages["observe"] == OBSERVE
    elif part == "explain":
        reveal = lesson.stages["explain"]
        assert "ISM panel shows STOPPED when its decoder cannot open a dongle" in reveal
        assert "A quiet panel that is listening is different." in reveal
        assert ("Tap Complete lesson whether you ran the command or worked through the example."
                in reveal)
    else:
        for lesson_id in (14, 18, 19, 29, 40):
            pack = packs[lesson_id]
            for stage, prose in pack.stages.items():
                words = len(prose.split())
                if stage == "frame":
                    assert words <= 141, (lesson_id, stage, words)
                elif stage == "explain":
                    assert words <= EXPLAIN_MAX_WORDS, (lesson_id, stage, words)
                elif stage in INSTRUMENT_STAGES:
                    assert words <= NARRATION_MAX_WORDS, (lesson_id, stage, words)
                    if lesson_id != 40:  # L40 has text stages and no live instrument.
                        lines = wrapped_lines(prose, BAND_WIDTH)
                        assert len(lines) <= BAND_MAX_LINES, (lesson_id, stage, lines)
