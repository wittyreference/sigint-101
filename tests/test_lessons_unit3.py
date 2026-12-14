# ABOUTME: Tests the Unit 3 lesson packs (M6-M7) load together via load_lessons: both present,
# ABOUTME: each an intro with a final check, non-empty stages, and well-formed predict choices.

import re
from html import unescape
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import REQUIRED_STAGES, load_lessons
from sigint101.spectrum import DEFAULT_BIN, DEFAULT_HIGH, DEFAULT_LOW, Sweeper
from sigint101.units import unit_for_lesson
from tests.test_lesson_m6 import OFF_KIT_WORDING
from tests.test_spectrum import FedProc
from tests.test_templates import _section

# load_lessons takes a path relative to the working directory. The acceptance gate
# (make selftest) runs pytest from the repo root, but pin the cwd here so the test is correct
# no matter where pytest is invoked, while still calling the loader exactly as the console does.
REPO_ROOT = Path(__file__).resolve().parent.parent

# Unit 3 is the antenna pair: M6 resonance, M7 length and aim. Both are intro packs.
UNIT3_IDS = (6, 7)


@pytest.fixture
def unit3_lessons(monkeypatch):
    """Load every pack in lesson_packs/ the way the console does, from the repo root."""
    monkeypatch.chdir(REPO_ROOT)
    return load_lessons("lesson_packs")


def test_unit3_has_both_lessons(unit3_lessons):
    # Unit 3 is M6-M7; a missing id means a pack failed to load or was never written.
    for lesson_id in UNIT3_IDS:
        assert lesson_id in unit3_lessons, f"lesson {lesson_id} is missing from lesson_packs/"


def test_each_unit3_lesson_is_an_intro_with_a_final_check(unit3_lessons):
    for lesson_id in UNIT3_IDS:
        lesson = unit3_lessons[lesson_id]
        assert lesson.type == "intro", f"lesson {lesson_id} must be an intro lesson"
        assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                      "check")
        for stage in REQUIRED_STAGES["intro"]:
            assert lesson.stages[stage].strip(), (
                f"lesson {lesson_id} stage {stage!r} must carry real teaching text"
            )


def test_every_unit3_choice_has_a_key_and_a_label(unit3_lessons):
    # Guard against the past bug: predict choices once used `value` instead of `key`, which the
    # console's loader cannot record a tap against. Each antenna pack carries predict choices, and
    # every entry must have both a non-empty key and a non-empty label.
    for lesson_id in UNIT3_IDS:
        lesson = unit3_lessons[lesson_id]
        assert lesson.choices, f"lesson {lesson_id} must offer predict choices"
        for choice in lesson.choices:
            assert choice.get("key"), f"lesson {lesson_id} has a choice missing 'key'"
            assert choice.get("label"), f"lesson {lesson_id} has a choice missing 'label'"


def _unit3_app(tmp_path, *, radio_present=False, sweeper=None):
    def app_probe():
        return RadioProbe(radio_present, "test", "sweep process boundary")

    sweep = sweeper if sweeper is not None else Sweeper(
        radio_present=lambda: radio_present, spawn=FedProc, clock=lambda: 0.0
    )
    return create_app(pack_dir=REPO_ROOT / "lesson_packs", data_dir=tmp_path, probe=app_probe,
                      list_devices=lambda: [], sweeper_factory=lambda: sweep)


def test_both_antenna_lessons_keep_the_default_fm_sweep(unit3_lessons, tmp_path):
    sweeper = Sweeper(radio_present=lambda: False, spawn=FedProc)
    restored = {}
    with TestClient(_unit3_app(tmp_path, sweeper=sweeper)) as client:
        for lesson_id in UNIT3_IDS:
            # Simulate leaving the rack on another band before opening each lesson.
            sweeper.retune(118_000_000, 120_000_000, 31_250)
            page = client.get(f"/lesson/{lesson_id}")
            assert page.status_code == 200
            assert f'src="/static/lesson-tuning.js" data-lesson-id="{lesson_id}"' in page.text
            response = client.post(f"/api/tuning?lesson_id={lesson_id}")
            assert response.status_code == 200
            assert response.json() == {"tuned": True, "lesson_id": lesson_id}
            restored[lesson_id] = (sweeper.low, sweeper.high, sweeper.bin_size)
    tune_blocks = {lid: unit3_lessons[lid].tune for lid in UNIT3_IDS}
    fm_default = (DEFAULT_LOW, DEFAULT_HIGH, DEFAULT_BIN)
    assert (tune_blocks, restored) == (
        {6: None, 7: None}, {6: fm_default, 7: fm_default}
    )


# The wave picture and one change at a time make the lesson usable even without a stripe.
M7_PLAIN_WORD_TEXTS = (
    (
        "concept",
        "Match the ANT500's length to the wavelength and its tilt to the wave. Past the widest "
        "signal-to-noise gap, excess gain fixes neither.",
    ),
    (
        "frame",
        "Tonight you compare length and aim on the 88–108 MHz FM sweep. Aim here is the tilt of "
        "the ANT500. A wave's polarization is the direction its electric field swings: upright, "
        "flat or in between. It is not the direction to the station. On a clear path, an antenna "
        "hears best when its tilt matches the wave. The ANT500's rotating shaft and elbow "
        "change the angle without changing its length.",
    ),
    (
        "demo",
        "Watch, hands off. Match: wave | with antenna |, or wave — with antenna —. Upright "
        "against flat does not match.",
    ),
    (
        "try",
        "On one FM stripe, move the ANT500 between stops, then tilt it at fixed length. Compare "
        "both antenna angles. No antenna, stripe or change? Use the Demo's match rule.",
    ),
    (
        "predict",
        "The ANT500 is near a quarter wave at 88 MHz. Now use 108 MHz. Should you shorten it, "
        "extend it, or keep that length? Lock it in.",
    ),
    (
        "observe",
        "At 108 MHz, slide the ANT500 to 70 cm; indoors the SNR gap may not change. Hold "
        "ANT500 length and tilt fixed. Step gain: AUTO, lowest, higher. No reading or change? "
        "Move on.",
    ),
    (
        "explain",
        "Shorten it. At 108 MHz a quarter wave is about 69 cm, compared with 85 cm at 88 MHz. "
        "The 88 cm limit is an end stop, not exact resonance or a guarantee of a stronger stripe. "
        "On a clear path, a flat antenna matches a flat wave. Indoor reflections can change what "
        "works best. A blank or steady trace is a real result. As an aside, overload is when "
        "strong signals swamp the receiver's front end, where the antenna signal first enters. "
        "Takeaway: match length and tilt at the ANT500. Past the widest signal-to-noise gap, "
        "excess gain fixes neither.",
    ),
)

M7_CHECK_WHYS = {
    "upright": "An upright antenna lines up with the upright wave.",
    "flat": "Flat is across the upright wave, not along it.",
    "angled": "Halfway is only partly aligned with the upright wave.",
}

FORBIDDEN_M7_WORDING = re.compile(r"\bneighbou?r\w*\b|\bradios?['’]s?\s+ears?\b", re.I)
OVERLOAD_WORDING = re.compile(r"overload|front end|swamp", re.I)
TILE_NEED = re.compile(r'tile__need">\s*([^<]*?)\s*<')


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _shown_fields(lesson) -> dict[str, str]:
    fields = {"title": lesson.title, "concept": lesson.concept, **lesson.stages,
              "verdict": lesson.verdict}
    fields.update((f"chip {choice['key']}", choice["label"]) for choice in lesson.choices)
    if lesson.check:
        fields["check prompt"] = lesson.check["prompt"]
        for choice in lesson.check["choices"]:
            fields[f"check {choice['key']} label"] = choice["label"]
            fields[f"check {choice['key']} why"] = choice["why"]
    return fields


@pytest.mark.parametrize(
    ("part", "expected"),
    M7_PLAIN_WORD_TEXTS,
    ids=[part for part, _ in M7_PLAIN_WORD_TEXTS],
)
def test_m7_texts_are_the_length_and_aim_texts(unit3_lessons, part, expected):
    lesson = unit3_lessons[7]
    actual = lesson.concept if part == "concept" else lesson.stages[part]
    assert _collapse(actual) == expected


def test_l7_check_whys_are_the_upright_wave_whys(unit3_lessons):
    whys = {choice["key"]: _collapse(choice["why"])
            for choice in unit3_lessons[7].check["choices"]}
    assert whys == M7_CHECK_WHYS


def test_m7_shows_no_neighbour_and_no_radios_ear(unit3_lessons):
    hits = [
        f"{where}: {match.group(0)!r}"
        for where, text in _shown_fields(unit3_lessons[7]).items()
        for match in FORBIDDEN_M7_WORDING.finditer(_collapse(text))
    ]
    assert not hits, f"lesson 7 still uses neighbour or radio's ear wording: {hits}"


def test_unit3_lessons_need_no_extra_hardware(unit3_lessons):
    for lesson_id in UNIT3_IDS:
        lesson = unit3_lessons[lesson_id]
        assert lesson.hardware == ["rtl-sdr"], (
            f"lesson {lesson_id} needs only the built-in radio; got {lesson.hardware!r}"
        )
        assert lesson.hardware_badges == [], (
            f"lesson {lesson_id} needs no kit badge; got {lesson.hardware_badges!r}"
        )
    assert unit3_lessons[6].title == "Antennas Are Tuning Forks"
    assert unit3_lessons[7].title == "Length & Aim"
    assert all(not unit3_lessons[lid].requires_tx for lid in UNIT3_IDS)
    assert all(unit3_lessons[lid].predict_kind == "knowledge" for lid in UNIT3_IDS)


def test_unit3_tiles_show_no_hardware_badge(tmp_path):
    with TestClient(_unit3_app(tmp_path)) as client:
        response = client.get(f"/unit/{unit_for_lesson(6).id}")
    assert response.status_code == 200
    needs_by_lesson = {}
    for lesson_id in UNIT3_IDS:
        tiles = re.findall(rf'href="/lesson/{lesson_id}">(.*?)</a>', response.text, re.S)
        assert len(tiles) == 1, f"expected one tile for /lesson/{lesson_id}, found {len(tiles)}"
        needs_by_lesson[lesson_id] = [unescape(need) for need in TILE_NEED.findall(tiles[0])]
    assert needs_by_lesson == {6: [], 7: []}


def test_lesson_6_and_7_try_stages_name_the_ant500(unit3_lessons):
    missing = {lid: unit3_lessons[lid].stages["try"] for lid in UNIT3_IDS
               if "ANT500" not in unit3_lessons[lid].stages["try"]}
    assert not missing, missing


def test_lesson_6_frame_and_explain_name_the_fitted_whip(unit3_lessons):
    stages = unit3_lessons[6].stages
    for stage in ("frame", "explain"):
        assert "fitted 915 MHz LoRa whip" in stages[stage] and "jack" in stages[stage], stage


def test_lesson_6_says_the_end_stop_is_not_resonance(unit3_lessons):
    explain = unit3_lessons[6].stages["explain"]
    assert "end stop, not exact resonance or a guarantee of a stronger FM stripe" in explain


def test_lesson_7_says_the_end_stop_is_not_resonance(unit3_lessons):
    explain = unit3_lessons[7].stages["explain"]
    assert "end stop, not exact resonance or a guarantee of a stronger stripe" in explain


def test_lesson_6_predict_asks_a_new_case_with_the_old_keys(unit3_lessons):
    lesson = unit3_lessons[6]
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("longer", "Longer"), ("shorter", "Shorter"), ("same", "Same length"),
    ]
    assert lesson.answer == ("longer",)
    stem = lesson.stages["predict"]
    assert "162.55 MHz" in stem and "100 MHz" in stem
    assert _collapse(lesson.verdict) == (
        "Longer: a lower frequency has a longer wavelength, so a quarter wave grows from about "
        "46 cm to 75 cm."
    )


def test_lesson_7_predict_asks_length_on_a_new_case(unit3_lessons):
    lesson = unit3_lessons[7]
    keys = [choice["key"] for choice in lesson.choices]
    assert keys == ["shorten", "extend", "hold-length"] and not {"yes", "no", "little"} & set(keys)
    assert [c["label"] for c in lesson.choices] == ["Shorten it", "Extend it", "Keep it"]
    assert lesson.answer == ("shorten",)
    stem = lesson.stages["predict"]
    assert "88 MHz" in stem and "108 MHz" in stem
    assert _collapse(lesson.verdict) == (
        "Shorten it. The higher frequency has a shorter wavelength, so its quarter wave is "
        "shorter too."
    )


def test_lesson_7_check_asks_aim_on_a_new_case(unit3_lessons):
    check = unit3_lessons[7].check
    keys = [choice["key"] for choice in check["choices"]]
    assert keys == ["upright", "flat", "angled"] and not {"notch", "legs", "gain"} & set(keys)
    assert [c["label"] for c in check["choices"]] == ["Straight upright", "Laid flat",
                                                    "Tilted halfway"]
    assert check["answer"] == "upright"
    assert "clear path" in check["prompt"] and "fixed length and gain" in check["prompt"]
    assert _collapse(check["prompt"]) == (
        "An FM wave changes from flat to upright on a clear path. At fixed length and gain, "
        "which ANT500 angle now matches?"
    )


def test_lesson_7_overload_stays_in_explain(unit3_lessons):
    fields = {
        lid: [where for where, text in _shown_fields(unit3_lessons[lid]).items()
              if OVERLOAD_WORDING.search(_collapse(text))]
        for lid in UNIT3_IDS
    }
    assert fields == {6: [], 7: ["explain"]}


def test_unit3_names_no_part_off_the_kit(unit3_lessons):
    # The reference Recon is the test target; its learner copy calls it the Recon.
    quickstart = (REPO_ROOT / "docs" / "quickstart.md").read_text(encoding="utf-8")
    rows = [row for row in quickstart.splitlines()
            if row.startswith(("| ANT500 telescopic antenna", "| Fitted 915 MHz LoRa whip"))]
    hits = []
    for lid in UNIT3_IDS:
        for where, text in _shown_fields(unit3_lessons[lid]).items():
            hits.extend((lid, where, match.group()) for pattern in OFF_KIT_WORDING
                        for match in pattern.finditer(_collapse(text)))
            if "reference recon" in _collapse(text).lower():
                hits.append((lid, where, "reference Recon"))
    assert not hits, hits
    assert all("reference recon" not in row.lower() for row in rows)
    sdr_row, = (row for row in rows if row.startswith("| ANT500 "))
    assert "the Recon's" in sdr_row
    assert "the recon's" in unit3_lessons[6].stages["frame"].lower()


def test_lesson_7_declares_the_gain_panel(tmp_path):
    app = _unit3_app(tmp_path)
    with TestClient(app) as client:
        m6 = client.get("/lesson/6")
        m7 = client.get("/lesson/7")
        assert m6.status_code == m7.status_code == 200
        assert "data-gain-meter" not in m6.text
        sections = {stage: _section(m7.text, stage) for stage in ("demo", "try", "observe")}
        assert all(sections.values())
        meter_stages = [stage for stage, html in sections.items() if "data-gain-meter" in html]
        assert (app.state.lessons[7].panels, meter_stages) == (
            ["gain"], ["demo", "try", "observe"]
        )
        assert "data-gain-step" not in sections["demo"]
        for stage in ("try", "observe"):
            for step in (-1, 1):
                assert f'data-gain-step="{step}"' in sections[stage], stage


@pytest.mark.parametrize("lesson_id", UNIT3_IDS)
@pytest.mark.parametrize("radio_present", [False, True], ids=["no-radio", "no-data"])
def test_unit3_stages_complete_with_no_radio_and_no_sweep(tmp_path, lesson_id, radio_present):
    app = _unit3_app(tmp_path, radio_present=radio_present)
    with TestClient(app, follow_redirects=False) as client:
        lesson = app.state.lessons[lesson_id]
        query = f"?lesson_id={lesson_id}"
        live_pages = {}
        for stage in ("frame", "demo", "try", "predict", "observe", "explain", "check"):
            step = client.post(f"/api/stage{query}", data={"stage": stage})
            assert step.status_code == 200 and step.json()["stage"] == stage
            page = client.get(f"/lesson/{lesson_id}")
            assert page.status_code == 200
            panel = _section(page.text, stage)
            assert panel and " hidden" not in panel.partition(">")[0]
            if stage in ("demo", "try", "observe"):
                live_pages[stage] = panel
                assert 'data-wf-reason' in panel and "Checking receiver" in panel
                assert 'data-lora-panel' not in panel and 'data-rayhunter-panel' not in panel
                spectrum = client.get("/api/spectrum")
                state = spectrum.json()
                assert state["rows"] == []
                if radio_present:
                    assert spectrum.status_code == 200 and state["available"] is True
                    assert state["stale"] == "waiting"
                else:
                    assert spectrum.status_code == 503 and state["available"] is False
                    assert "no RTL-SDR" in state["reason"]
            elif stage == "predict":
                assert "SIGNAL HIDDEN" in panel and "<canvas" not in panel
                predict = client.post(f"/api/predict{query}",
                                      data={"prediction": lesson.answer[0]})
                assert predict.status_code == 303
            elif stage == "check":
                check = client.post(f"/api/check{query}", data={"choice": lesson.check["answer"]})
                assert check.status_code == 303
                checked = client.get(check.headers["location"])
                assert checked.status_code == 200
                assert 'data-complete ' in _section(checked.text, "check")

            if lesson_id == 7 and stage == "observe":
                # These requests change only gain: the ANT500 stays at the same length and tilt.
                for gain in (None, 0.0, 7.7):
                    result = client.post("/api/gain", json={"gain": gain})
                    if radio_present:
                        assert result.status_code == 200
                        assert result.json() == {"set": True, "gain": gain}
                    else:
                        assert result.status_code == 503 and result.json()["set"] is False

        done = client.post(f"/api/complete{query}")
        assert done.status_code == 200 and done.json() == {"completed": True, "lesson": lesson_id}
        assert app.state.progress.get(lesson_id)["completed"] == 1
        assert app.state.progress.get_prediction(lesson_id) == lesson.answer[0]
        assert app.state.progress.get_check(lesson_id)["choice"] == lesson.check["answer"]

    missing = [stage for stage in ("try", "observe") if "ANT500" not in live_pages[stage]]
    if lesson_id == 7:
        observe = live_pages["observe"]
        missing.extend(marker for marker in (
            "data-gain-meter", 'data-gain-step="-1"', 'data-gain-step="1"',
            "Hold ANT500 length and tilt fixed", "AUTO, lowest, higher",
        ) if marker not in observe)
    assert not missing, f"missing live ANT500 or gain instructions/controls: {missing}"
