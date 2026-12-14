# ABOUTME: Pins the PortaPack capture steps, file pairing and honest save outcomes.
# ABOUTME: Checks the sealed Predict frame, FM chrome and completion with no radio or recording.

from sigint101.lessons import load_lesson_file
from tests.test_lesson_m49 import (
    PACK_DIR,
    assert_in_order,
    assert_unit_tile,
    check_pack,
    finish_without_reception,
    offline_client,
    page_html,
)
from tests.test_lesson_m50 import assert_fm_chrome
from tests.test_templates import _section

PACK = PACK_DIR / "51-portapack-capture.yaml"

BENCH_CAPTURE_HOME = "main menu"
BENCH_CAPTURE_START_LABEL = "Rec"
BENCH_CAPTURE_STOP_LABEL = "Stop"
BENCH_CAPTURE_RATE_KHZ = 500
BENCH_CAPTURE_PATH = ("Utilities", "File Manager", "CAPTURES")


def _load_pack():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return load_lesson_file(PACK)


def test_m51_save_steps_find_c16_and_txt_with_center_and_rate():
    lesson = _load_pack()
    check_pack(
        PACK, lesson, identity=(51, "portapack-capture", "Save a signal", "intro"),
        hardware=["rtl-sdr", "portapack"], panels=[], fit=((58, 3),),
        choices=[("kit-card", "The microSD card"), ("console-disk", "The Recon's disk"),
                 ("usb-disk", "A computer's disk")],
        answer="kit-card",
        verdict="The capture and the matching information file stay on the kit's card.",
    )
    assert lesson.tune is None
    stages = lesson.stages
    assert_in_order(stages["demo"], f"Open Capture on the kit's {BENCH_CAPTURE_HOME}",
                    "C16 (sample-pair format)",
                    f"Set Rate, the sample rate, to {BENCH_CAPTURE_RATE_KHZ} kHz")
    assert_in_order(stages["try"], "Start recording on the kit", f"tap {BENCH_CAPTURE_STOP_LABEL}",
                    "file name and dropped (missed) samples", "The Recon keeps sweeping")
    assert_in_order(stages["observe"], *BENCH_CAPTURE_PATH, "Find the C16 and TXT pair",
                    "Selecting C16 opens Replay")
    assert_in_order(stages["explain"], "C16 file holds the sample pairs",
                    "matching TXT file is plain text", "center frequency", "sample rate")


def test_m51_failed_or_partial_save_never_claims_reception():
    lesson = _load_pack()
    frame = lesson.stages["frame"]
    assert "A quiet band still yields noise samples." in frame
    assert "No station, kit or storage today? Follow the explanation and tap Next step." in frame
    explain = lesson.stages["explain"]
    assert "A missing or full card can leave no file pair." in explain
    assert "A failed save can leave an incomplete pair." in explain
    assert "A dropped count means samples are missing." in explain
    assert "These are save results, not signs of a quiet band." in explain
    assert "The Recon reads neither file." in explain


def test_m51_frozen_predict_keeps_the_sealed_frame_without_a_strip(tmp_path):
    lesson = _load_pack()
    assert lesson.tune is None
    with offline_client(tmp_path) as client:
        assert_unit_tile(page_html(client, "/unit/13"), lesson.id)
        html = page_html(client, "/lesson/51")
        predict = _section(html, "predict")
        assert "waterfall__sealed" in predict
        assert "waterfall__axis" not in predict
        assert_fm_chrome(client, html)
        finish_without_reception(client, lesson, html)
