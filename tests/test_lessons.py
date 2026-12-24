# ABOUTME: Unit tests for the lesson-pack loader, its per-type stage rules, and the
# ABOUTME: commit-before-reveal gate — a malformed or mis-ordered pack must fail loudly.

from pathlib import Path
from types import MappingProxyType

import pytest
import yaml

from sigint101 import lessons, radio_control, spectrum
from sigint101.bandmap import RADIO_NOTE
from sigint101.lessons import (
    DEFAULT_TYPE,
    HARDWARE_BADGES,
    KNOWN_HARDWARE,
    REQUIRED_STAGES,
    SORT_WHY_MAX_CHARS,
    LessonError,
    load_lesson_file,
    load_lessons,
    parse_lesson,
)


def _consolidation(**overrides) -> dict:
    """Build a minimal valid consolidation pack (the four-stage default shape)."""
    data = {
        "id": 1,
        "slug": "see-the-invisible",
        "title": "See the Invisible",
        "concept": "a radio turns the invisible RF world into something you can read",
        "stages": {"predict": "p", "operate": "o", "observe": "b", "explain": "e"},
    }
    data.update(overrides)
    return data


def _intro(**overrides) -> dict:
    """Build a minimal valid intro pack (the six-stage frame->explain shape)."""
    data = {
        "id": 2,
        "slug": "what-is-a-radio",
        "title": "What Is a Radio",
        "concept": "the vocabulary a beginner needs before the first real reception",
        "type": "intro",
        "stages": {
            "frame": "f",
            "demo": "d",
            "try": "t",
            "predict": "p",
            "observe": "b",
            "explain": "e",
        },
    }
    data.update(overrides)
    return data


def _write(path: Path, text: str) -> None:
    """Drop a YAML pack file on disk for the directory-loading tests."""
    path.write_text(text, encoding="utf-8")


def test_lesson_declares_exact_carry_fields(tmp_path):
    _write(tmp_path / "02-source.yaml", yaml.safe_dump(_intro()))

    def load(**metadata):
        pack = _intro(id=3, **metadata)
        _write(tmp_path / "03-carry.yaml", yaml.safe_dump(pack))
        return load_lessons(tmp_path)[3]

    carry = getattr(load(carries_radio_state={
        "from_lesson": 2, "settings": ["sweep_center_hz"],
    }), "carries_radio_state", None)
    assert carry is not None, "the pack's declared radio carry was discarded"
    assert type(carry.from_lesson) is int and carry.from_lesson == 2
    assert carry.settings == ("sweep_center_hz",)

    gain = load(carries_radio_state={"from_lesson": 2, "settings": ["sweep_gain"]})
    assert gain.carries_radio_state.from_lesson == 2
    assert gain.carries_radio_state.settings == ("sweep_gain",)
    settings = ["decoder:decode", "sweep_span_hz", "sweep_bin_hz", "sweep_center_hz", "sweep_gain"]
    multiple = load(carries_radio_state={"from_lesson": 2, "settings": settings})
    assert multiple.carries_radio_state.settings == tuple(settings)
    assert getattr(load(), "carries_radio_state", None) is None
    for setting in ("region", "tx_power", "tx_enabled", "decoder:adsb"):
        with pytest.raises(LessonError):
            load(carries_radio_state={"from_lesson": 2, "settings": [setting]})
    with pytest.raises(LessonError):
        load(carries_radio_state={"from_lesson": "2", "settings": ["sweep_gain"]})


def test_a_pack_can_name_the_gain_its_sweep_starts_with():
    assert parse_lesson(_intro()).sweep_gain is None
    assert parse_lesson(_intro(sweep_gain=20.7)).sweep_gain == 20.7
    assert parse_lesson(_intro(sweep_gain=0)).sweep_gain == 0.0
    for wrong in ("20.7", True, -1, 50, float("nan"), [20.7]):
        with pytest.raises(LessonError, match="sweep_gain"):
            parse_lesson(_intro(sweep_gain=wrong))


def test_lesson_radio_baseline_is_one_constant():
    baseline = getattr(radio_control, "LESSON_RADIO_BASELINE", None)
    assert isinstance(baseline, MappingProxyType), "the read-only lesson baseline is missing"
    assert baseline == {
        "sweep_low_hz": 88_000_000, "sweep_high_hz": 108_000_000,
        "sweep_bin_hz": 125_000, "sweep_target_hz": None, "sweep_gain": None,
        "display_mode": "live", "decoder_hz": "home",
    }
    with pytest.raises(TypeError):
        baseline["sweep_gain"] = 29.7
    assert (baseline["sweep_low_hz"], baseline["sweep_high_hz"], baseline["sweep_bin_hz"]) == (
        spectrum.DEFAULT_LOW, spectrum.DEFAULT_HIGH, spectrum.DEFAULT_BIN,
    )


# --- pack type and stage order ------------------------------------------------


def test_consolidation_pack_loads_with_the_four_stage_order():
    lesson = parse_lesson(_consolidation())
    assert lesson.type == "consolidation"
    assert lesson.stage_order == ("predict", "operate", "observe", "explain")
    for stage in REQUIRED_STAGES["consolidation"]:
        assert lesson.stages[stage]


def test_intro_pack_loads_with_the_six_stage_order():
    lesson = parse_lesson(_intro())
    assert lesson.type == "intro"
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage]


def test_lesson_visuals_mapping_and_known_ids(tmp_path):
    _write(tmp_path / "02-visual.yaml", yaml.safe_dump(
        _intro(visuals={"frame": "lora-dechirp"})))
    _write(tmp_path / "01-plain.yaml", yaml.safe_dump(_consolidation()))
    packs = load_lessons(tmp_path)
    assert getattr(packs[2], "visuals", None) == {"frame": "lora-dechirp"}
    assert getattr(packs[1], "visuals", None) == {}
    assert {
        "am-fm-rows", "ook-burst-gap", "ook-pulse-time", "fsk-bin-width", "lora-dechirp",
        "phase-clock-hand", "mixer-difference", "iq-clock-window", "nyquist-foldback",
    } <= set(getattr(lessons, "KNOWN_VISUALS", ()))


@pytest.mark.parametrize("raw", [
    pytest.param(_intro(visuals=["lora-dechirp"]), id="not-a-mapping"),
    pytest.param(_consolidation(visuals={"frame": "lora-dechirp"}), id="missing-stage"),
    pytest.param(_intro(visuals={"predict": "lora-dechirp"}), id="wrong-stage"),
    pytest.param(_intro(visuals={"demo": "lora-dechirp"}, hardware=["rtl-sdr"]),
                 id="hardware-demo"),
    pytest.param(_intro(visuals={"demo": "lora-dechirp"}, panels=["rds"]), id="panel-demo"),
    pytest.param(_intro(visuals={"frame": "unknown"}), id="unknown-id"),
    pytest.param(_intro(visuals={"frame": 12}), id="non-text-id"),
])
def test_invalid_visuals_are_refused(raw):
    refused = False
    try:
        parse_lesson(raw)
    except LessonError:
        refused = True
    assert refused, "the pack loader accepted an invalid visual declaration"


def test_a_pack_without_a_type_defaults_to_consolidation():
    data = _consolidation()
    assert "type" not in data
    lesson = parse_lesson(data)
    assert lesson.type == DEFAULT_TYPE == "consolidation"


def test_an_intro_pack_missing_a_required_stage_is_refused():
    # An intro lesson must frame/demo/try before it asks for a prediction; drop one and
    # the pack is half-defined, which must fail at load rather than mid-lesson.
    data = _intro()
    del data["stages"]["demo"]
    with pytest.raises(LessonError, match="stage 'demo' is required"):
        parse_lesson(data)


def test_a_consolidation_pack_missing_a_required_stage_is_refused():
    data = _consolidation()
    del data["stages"]["operate"]
    with pytest.raises(LessonError, match="stage 'operate' is required"):
        parse_lesson(data)


def test_an_unknown_type_is_refused():
    with pytest.raises(LessonError, match="unknown lesson type"):
        parse_lesson(_consolidation(type="masterclass"))


# --- commit-before-reveal gate ------------------------------------------------


def test_consolidation_reveal_is_available_before_and_after_prediction():
    lesson = parse_lesson(
        _consolidation(
            hints=["listen wide first", "watch the noise floor", "it is near 100 MHz"],
            quiz=[{"q": "what band?", "a": "FM broadcast"}],
            artifact="waterfall.png",
        )
    )
    # Post-predict material is never blocked; `predicted` records whether a call was made.
    unpredicted = lesson.reveal(prediction_committed=False)
    assert unpredicted["predicted"] is False
    assert unpredicted["stages"] == {"operate": "o", "observe": "b", "explain": "e"}
    assert "predict" not in unpredicted["stages"]
    assert unpredicted["hints"] == [
        "listen wide first", "watch the noise floor", "it is near 100 MHz",
    ]
    assert unpredicted["quiz"] == [{"q": "what band?", "a": "FM broadcast"}]
    assert unpredicted["artifact"] == "waterfall.png"

    revealed = lesson.reveal(prediction_committed=True)
    assert revealed["predicted"] is True
    assert revealed["stages"] == {"operate": "o", "observe": "b", "explain": "e"}


def test_intro_reveal_is_available_before_and_after_prediction():
    lesson = parse_lesson(
        _intro(hints=["start at the top of the dial"], quiz=[{"q": "?", "a": "!"}])
    )
    unpredicted = lesson.reveal(prediction_committed=False)
    assert unpredicted["predicted"] is False
    assert unpredicted["stages"] == {"observe": "b", "explain": "e"}
    assert "frame" not in unpredicted["stages"]
    assert "try" not in unpredicted["stages"]
    assert unpredicted["hints"] == ["start at the top of the dial"]
    assert lesson.reveal(prediction_committed=True)["predicted"] is True


def test_sealed_stages_are_everything_past_predict_for_each_type():
    assert parse_lesson(_consolidation()).sealed_stages == ("operate", "observe", "explain")
    assert parse_lesson(_intro()).sealed_stages == ("observe", "explain")


# --- lifted loader validation (carried over from an earlier loader) -----------


def test_missing_required_field_raises():
    with pytest.raises(LessonError, match="missing required field"):
        parse_lesson({"id": 9})


def test_stages_must_be_a_mapping():
    with pytest.raises(LessonError, match="must be a mapping"):
        parse_lesson(_consolidation(stages=["predict", "operate"]))


def test_panels_default_to_none_declared():
    assert parse_lesson(_consolidation()).panels == []


def test_a_declared_panel_loads():
    assert parse_lesson(_consolidation(panels=["gain"])).panels == ["gain"]


def test_an_unknown_panel_refuses_to_load():
    # A pack asking for a panel the console does not have would render nothing, silently,
    # mid-lesson — refuse at load instead.
    with pytest.raises(LessonError, match="unknown panel"):
        parse_lesson(_consolidation(panels=["flux-capacitor"]))


def test_panels_must_be_a_list():
    # The message matters: a bare string would otherwise fail letter-by-letter with a
    # baffling "unknown panel 'g'".
    with pytest.raises(LessonError, match="must be a list"):
        parse_lesson(_consolidation(panels="gain"))


def test_the_decode_panel_loads_and_selects_the_decoder():
    lesson = parse_lesson(_consolidation(panels=["decode"]))
    assert lesson.panels == ["decode"]
    assert lesson.uses_decoder is True


def test_a_lesson_without_the_decode_panel_uses_the_waterfall():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_decoder is False
    assert parse_lesson(_consolidation()).uses_decoder is False


def test_decode_panel_cannot_combine_with_waterfall_overlays():
    # decode replaces the waterfall; gain/provenance/ppm overlay the waterfall, so mixing them
    # is a contradiction that would render a decoder with orphaned overlay chrome.
    with pytest.raises(LessonError, match="decode"):
        parse_lesson(_consolidation(panels=["decode", "gain"]))


def test_the_lora_panel_loads_and_selects_the_lora_instrument():
    lesson = parse_lesson(_consolidation(panels=["lora"]))
    assert lesson.panels == ["lora"]
    assert lesson.uses_lora is True
    assert lesson.uses_decoder is False


def test_a_lesson_without_the_lora_panel_does_not_use_lora():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_lora is False
    assert parse_lesson(_consolidation()).uses_lora is False


def test_an_instrument_panel_cannot_combine_with_another_instrument_or_an_overlay():
    # One instrument per stage: lora + decode, or lora + an overlay, is a contradiction.
    with pytest.raises(LessonError, match="lora"):
        parse_lesson(_consolidation(panels=["lora", "decode"]))
    with pytest.raises(LessonError, match="lora"):
        parse_lesson(_consolidation(panels=["lora", "gain"]))


def test_the_rds_panel_loads_and_selects_the_rds_instrument():
    lesson = parse_lesson(_consolidation(panels=["rds"]))
    assert lesson.panels == ["rds"]
    assert lesson.uses_rds is True
    assert lesson.uses_decoder is False and lesson.uses_lora is False


def test_the_rds_panel_is_an_instrument_and_cannot_combine():
    with pytest.raises(LessonError, match="rds"):
        parse_lesson(_consolidation(panels=["rds", "decode"]))
    with pytest.raises(LessonError, match="rds"):
        parse_lesson(_consolidation(panels=["rds", "ppm"]))


def test_the_adsb_panel_loads_and_selects_the_adsb_instrument():
    lesson = parse_lesson(_consolidation(panels=["adsb"]))
    assert lesson.panels == ["adsb"]
    assert lesson.uses_adsb is True
    assert lesson.uses_decoder is False and lesson.uses_lora is False
    assert lesson.uses_rds is False


def test_a_lesson_without_the_adsb_panel_does_not_use_adsb():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_adsb is False
    assert parse_lesson(_consolidation()).uses_adsb is False


def test_the_adsb_panel_is_an_instrument_and_cannot_combine():
    with pytest.raises(LessonError, match="adsb"):
        parse_lesson(_consolidation(panels=["adsb", "rds"]))
    with pytest.raises(LessonError, match="adsb"):
        parse_lesson(_consolidation(panels=["adsb", "gain"]))


def test_the_aprs_panel_loads_and_selects_the_aprs_instrument():
    lesson = parse_lesson(_consolidation(panels=["aprs"]))
    assert lesson.panels == ["aprs"]
    assert lesson.uses_aprs is True
    assert lesson.uses_adsb is False and lesson.uses_rds is False


def test_a_lesson_without_the_aprs_panel_does_not_use_aprs():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_aprs is False
    assert parse_lesson(_consolidation()).uses_aprs is False


def test_the_aprs_panel_is_an_instrument_and_cannot_combine():
    with pytest.raises(LessonError, match="aprs"):
        parse_lesson(_consolidation(panels=["aprs", "adsb"]))
    with pytest.raises(LessonError, match="aprs"):
        parse_lesson(_consolidation(panels=["aprs", "ppm"]))


def test_the_pocsag_panel_loads_and_selects_the_pocsag_instrument():
    lesson = parse_lesson(_consolidation(panels=["pocsag"]))
    assert lesson.panels == ["pocsag"]
    assert lesson.uses_pocsag is True
    assert lesson.uses_aprs is False and lesson.uses_adsb is False


def test_a_lesson_without_the_pocsag_panel_does_not_use_pocsag():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_pocsag is False
    assert parse_lesson(_consolidation()).uses_pocsag is False


def test_the_pocsag_panel_is_an_instrument_and_cannot_combine():
    with pytest.raises(LessonError, match="pocsag"):
        parse_lesson(_consolidation(panels=["pocsag", "aprs"]))
    with pytest.raises(LessonError, match="pocsag"):
        parse_lesson(_consolidation(panels=["pocsag", "gain"]))


def test_the_acars_panel_loads_and_selects_the_acars_instrument():
    lesson = parse_lesson(_consolidation(panels=["acars"]))
    assert lesson.panels == ["acars"]
    assert lesson.uses_acars is True
    assert lesson.uses_pocsag is False and lesson.uses_adsb is False


def test_a_lesson_without_the_acars_panel_does_not_use_acars():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_acars is False
    assert parse_lesson(_consolidation()).uses_acars is False


def test_the_acars_panel_is_an_instrument_and_cannot_combine():
    with pytest.raises(LessonError, match="acars"):
        parse_lesson(_consolidation(panels=["acars", "pocsag"]))
    with pytest.raises(LessonError, match="acars"):
        parse_lesson(_consolidation(panels=["acars", "gain"]))


def test_the_flock_panel_loads_and_selects_the_flock_instrument():
    lesson = parse_lesson(_consolidation(panels=["flock"]))
    assert lesson.panels == ["flock"]
    assert lesson.uses_flock is True
    assert lesson.uses_acars is False and lesson.uses_adsb is False


def test_a_lesson_without_the_flock_panel_does_not_use_flock():
    assert parse_lesson(_consolidation(panels=["gain"])).uses_flock is False
    assert parse_lesson(_consolidation()).uses_flock is False


def test_the_flock_panel_is_an_instrument_and_cannot_combine():
    with pytest.raises(LessonError, match="flock"):
        parse_lesson(_consolidation(panels=["flock", "acars"]))
    with pytest.raises(LessonError, match="flock"):
        parse_lesson(_consolidation(panels=["flock", "gain"]))


def test_hints_must_be_a_list():
    with pytest.raises(LessonError, match="must be a list"):
        parse_lesson(_consolidation(hints="not-a-list"))


def test_needs_hardware_reflects_the_hardware_field():
    assert parse_lesson(_consolidation()).needs_hardware is False
    assert parse_lesson(_consolidation(hardware=["rtlsdr"])).needs_hardware is True


# --- directory loading --------------------------------------------------------


def test_load_lessons_reads_both_pack_types_from_a_directory(tmp_path):
    _write(
        tmp_path / "01-intro.yaml",
        "id: 1\ntype: intro\nslug: a\ntitle: A\nconcept: c\n"
        "stages:\n  frame: f\n  demo: d\n  try: t\n  predict: p\n  observe: b\n  explain: e\n",
    )
    _write(
        tmp_path / "02-drill.yaml",
        "id: 2\nslug: b\ntitle: B\nconcept: c\n"
        "stages:\n  predict: p\n  operate: o\n  observe: b\n  explain: e\n",
    )
    lessons = load_lessons(tmp_path)
    assert set(lessons) == {1, 2}
    assert lessons[1].type == "intro"
    assert lessons[2].type == "consolidation"


def test_duplicate_lesson_ids_are_refused(tmp_path):
    pack = (
        "id: 1\nslug: a\ntitle: A\nconcept: c\n"
        "stages:\n  predict: p\n  operate: o\n  observe: b\n  explain: e\n"
    )
    _write(tmp_path / "a.yaml", pack)
    _write(tmp_path / "b.yaml", pack)
    with pytest.raises(LessonError, match="duplicate lesson id"):
        load_lessons(tmp_path)


def test_a_non_mapping_pack_file_is_refused(tmp_path):
    _write(tmp_path / "bad.yaml", "- just\n- a\n- list\n")
    with pytest.raises(LessonError, match="must be a mapping"):
        load_lessons(tmp_path)


# --- optional keyboard-free predict choices -----------------------------------


def test_choices_default_to_empty_when_a_pack_omits_them():
    # A pack need not carry choices; without them the predict gate simply renders no chips.
    assert parse_lesson(_consolidation()).choices == []


def test_choices_parse_onto_the_lesson_in_order():
    lesson = parse_lesson(_consolidation(choices=[
        {"key": "a", "label": "The gap grows"},
        {"key": "b", "label": "The gap holds"},
    ]))
    assert lesson.choices == [
        {"key": "a", "label": "The gap grows"},
        {"key": "b", "label": "The gap holds"},
    ]


def test_choices_must_be_a_list():
    with pytest.raises(LessonError, match="must be a list"):
        parse_lesson(_consolidation(choices="a,b,c"))


def test_a_choice_needs_both_a_key_and_a_label():
    # The key is what the commit records and the label is what the learner reads; a chip
    # missing either would be unrecordable or unreadable, so the pack is refused at load.
    with pytest.raises(LessonError, match="choice"):
        parse_lesson(_consolidation(choices=[{"key": "a"}]))


def test_a_choice_key_coerced_to_a_yaml_boolean_is_refused():
    # YAML 1.1 parses bare yes/no/true/false/on/off as booleans, so a pack written with
    # `key: yes` hands parse_lesson the bool True, not the string "yes". Left alone it would
    # str()-coerce to a "True" chip — a silent wrong label the key/label check cannot catch
    # (both are non-empty). Refuse it, telling the author to quote the word.
    with pytest.raises(LessonError, match="quote"):
        parse_lesson(_consolidation(choices=[{"key": True, "label": "Yes"}]))


def test_a_choice_label_coerced_to_a_yaml_boolean_is_refused():
    with pytest.raises(LessonError, match="quote"):
        parse_lesson(_consolidation(choices=[{"key": "n", "label": False}]))


def test_quoted_yes_no_choices_still_load():
    # The fix rejects the *bool*, not the word: quoting in the pack yields real strings that load.
    lesson = parse_lesson(_consolidation(choices=[
        {"key": "yes", "label": "Yes"},
        {"key": "no", "label": "No"},
    ]))
    assert lesson.choices == [{"key": "yes", "label": "Yes"}, {"key": "no", "label": "No"}]


# --- per-lesson tune band (the instrument's starting frequency) ---------------
# Every instrument lesson before M9 lived on the default FM sweep; a lesson that teaches a
# signal elsewhere on the dial (OOK at 433.92 MHz) must be able to point the sweep at its
# own band. A pack declares it with `tune: {center_hz, span_hz, step_hz?}`; the band must be
# one the radio can actually reach, checked at load so an unreachable pack fails here, not
# in front of a learner.


def test_a_lesson_without_a_tune_band_keeps_the_default_band():
    # The eight existing packs declare no band; they must stay on the FM default (tune is None).
    assert parse_lesson(_consolidation()).tune is None


def test_a_tune_band_parses_to_its_centre_span_step_and_edges():
    lesson = parse_lesson(_consolidation(tune={
        "center_hz": 433_920_000, "span_hz": 2_000_000, "step_hz": 100_000}))
    assert lesson.tune["center_hz"] == 433_920_000
    assert lesson.tune["span_hz"] == 2_000_000
    assert lesson.tune["step_hz"] == 100_000
    # The sweep needs edges; they are derived from the centre and span.
    assert lesson.tune["low_hz"] == 432_920_000
    assert lesson.tune["high_hz"] == 434_920_000


def test_a_tune_band_defaults_its_step_when_omitted():
    lesson = parse_lesson(_consolidation(tune={"center_hz": 433_920_000, "span_hz": 2_000_000}))
    assert lesson.tune["step_hz"] == 100_000


def test_a_tune_band_the_radio_cannot_reach_is_refused():
    # 10 MHz is below the R82xx tuner floor (24 MHz); unreachable, so the pack must not load.
    with pytest.raises(LessonError, match="tune"):
        parse_lesson(_consolidation(tune={"center_hz": 10_000_000, "span_hz": 2_000_000}))


def test_a_tune_span_outside_the_sweep_limits_is_refused():
    # A span narrower than the sweeper's minimum (100 kHz) cannot be swept; fail at load.
    with pytest.raises(LessonError, match="span"):
        parse_lesson(_consolidation(tune={"center_hz": 433_920_000, "span_hz": 1_000}))


def test_a_tune_band_missing_its_centre_is_refused():
    with pytest.raises(LessonError, match="tune"):
        parse_lesson(_consolidation(tune={"span_hz": 2_000_000}))


def test_a_tune_band_carries_its_own_bin_size():
    # A narrow signal needs finer bins than the FM default; the pack names the bin it sweeps at.
    lesson = parse_lesson(_consolidation(tune={
        "center_hz": 1_090_000_000, "span_hz": 2_000_000, "bin_hz": 31_250}))
    assert lesson.tune["bin_hz"] == 31_250


def test_a_tune_band_without_a_bin_size_leaves_the_sweep_default():
    lesson = parse_lesson(_consolidation(tune={"center_hz": 433_920_000, "span_hz": 2_000_000}))
    assert lesson.tune["bin_hz"] is None


@pytest.mark.parametrize("bin_hz", [10, 0, 3_000_000, True])
def test_a_tune_bin_the_sweep_cannot_do_is_refused(bin_hz):
    # 10 Hz over 2 MHz is 200,000 bins a row; 0 and a boolean are not sizes; 3 MHz is wider than
    # rtl_power's own limit and the span itself.
    with pytest.raises(LessonError, match="bin"):
        parse_lesson(_consolidation(tune={
            "center_hz": 433_920_000, "span_hz": 2_000_000, "bin_hz": bin_hz}))


# --- answer key and verdict (the predict gate is scored) ----------------------
# A pack names which of its own chips is right (`answer`, a list so a lesson whose explain
# defends two keys can accept both) and a one-line `verdict` the explain header prints. The
# answer must be one of the pack's choice keys, checked at load, so a typo can never score
# every learner wrong in front of them.

_CHIPS = [
    {"key": "wider", "label": "Wider"},
    {"key": "same", "label": "About the same"},
    {"key": "narrower", "label": "Narrower"},
]


def test_a_pack_without_an_answer_scores_nothing():
    lesson = parse_lesson(_consolidation(choices=_CHIPS))
    assert lesson.answer == ()
    assert lesson.verdict == ""
    assert lesson.is_correct("same") is None
    assert lesson.score("same") is None


def test_an_answer_list_and_verdict_parse_onto_the_lesson():
    lesson = parse_lesson(_consolidation(
        choices=_CHIPS, answer=["narrower", "same"], verdict="The gap stalls, then shrinks."))
    assert lesson.answer == ("narrower", "same")
    assert lesson.verdict == "The gap stalls, then shrinks."


def test_a_single_answer_may_be_written_as_a_bare_key():
    lesson = parse_lesson(_consolidation(choices=_CHIPS, answer="same", verdict="Same width."))
    assert lesson.answer == ("same",)


def test_an_answer_that_is_not_a_choice_key_is_refused():
    with pytest.raises(LessonError, match="answer 'wide' is not one of its choice keys"):
        parse_lesson(_consolidation(choices=_CHIPS, answer=["wide"], verdict="v"))


def test_an_answer_without_choices_is_refused():
    with pytest.raises(LessonError, match="answer"):
        parse_lesson(_consolidation(answer=["same"], verdict="v"))


def test_an_answer_coerced_to_a_yaml_boolean_is_refused():
    chips = [{"key": "yes", "label": "Yes"}, {"key": "no", "label": "No"}]
    with pytest.raises(LessonError, match="quote"):
        parse_lesson(_consolidation(choices=chips, answer=[False], verdict="v"))


def test_an_answer_needs_a_verdict_and_a_verdict_needs_an_answer():
    with pytest.raises(LessonError, match="verdict"):
        parse_lesson(_consolidation(choices=_CHIPS, answer=["same"]))
    with pytest.raises(LessonError, match="answer"):
        parse_lesson(_consolidation(choices=_CHIPS, verdict="Same width."))


def test_a_verdict_must_be_one_line():
    with pytest.raises(LessonError, match="one line"):
        parse_lesson(_consolidation(choices=_CHIPS, answer=["same"], verdict="Same.\nWidth."))


def test_a_committed_key_is_scored_against_the_answer():
    lesson = parse_lesson(_consolidation(
        choices=_CHIPS, answer=["narrower", "same"], verdict="The gap stalls, then shrinks."))
    assert lesson.is_correct("same") is True
    assert lesson.is_correct("narrower") is True
    assert lesson.is_correct("wider") is False


def test_score_names_what_the_learner_said_and_the_answer_by_label():
    lesson = parse_lesson(_consolidation(
        choices=_CHIPS, answer=["narrower", "same"], verdict="The gap stalls, then shrinks."))
    assert lesson.score("wider") == {
        "said": "Wider",
        "answer": ["Narrower", "About the same"],
        "correct": False,
        "verdict": "The gap stalls, then shrinks.",
    }
    assert lesson.score("same")["correct"] is True


# The reveal names the answer as what the radio does when the predict is about the instrument, and
# as a plain fact when it is about what is true (the law, what a detection proves). A radio lesson
# is about the instrument unless its pack says `predict_kind: knowledge`.

def test_a_radio_lesson_reveals_what_the_radio_does():
    lesson = parse_lesson(_consolidation(hardware=["rtl-sdr"]))
    assert lesson.predict_kind == "instrument"
    assert lesson.reveal_label == "In fact"


def test_a_lesson_with_no_radio_reveals_a_fact():
    lesson = parse_lesson(_consolidation(hardware=[]))
    assert lesson.predict_kind == "knowledge"
    assert lesson.reveal_label == "In fact"


def test_a_radio_lesson_whose_predict_is_a_fact_says_so():
    lesson = parse_lesson(_consolidation(hardware=["rtl-sdr"], predict_kind="knowledge"))
    assert lesson.reveal_label == "In fact"


def test_an_unknown_predict_kind_is_refused():
    with pytest.raises(LessonError, match="predict_kind"):
        parse_lesson(_consolidation(predict_kind="trivia"))


def test_the_answer_rides_the_reveal_with_predicted_flag():
    lesson = parse_lesson(_intro(choices=_CHIPS, answer=["same"], verdict="Same width."))
    unpredicted = lesson.reveal(prediction_committed=False)
    assert unpredicted["predicted"] is False
    assert unpredicted["answer"] == ["same"]
    assert unpredicted["verdict"] == "Same width."
    revealed = lesson.reveal(prediction_committed=True)
    assert revealed["predicted"] is True
    assert revealed["answer"] == ["same"]
    assert revealed["verdict"] == "Same width."


@pytest.mark.parametrize("hardware, badges", [
    (["rtl-sdr"], []),                              # the built-in radio needs no badge
    ([], []),                                       # a no-RF lesson needs nothing
    (["wifi-monitor"], ["Wi-Fi monitor"]),          # wlan1's adapter or Marauder's devboard
    (["orbic-rayhunter"], ["Orbic"]),
    (["lora"], ["Cardputer"]),  # the LoRa radio is built in; add the Cardputer
    (["flipper"], ["Your own Flipper"]),
    (["rtl-sdr", "flipper"], ["Your own Flipper"]),
    pytest.param(["rtl-sdr", "portapack"], ["PortaPack"], id="rtl-sdr-portapack"),
    pytest.param(["portapack"], ["PortaPack"], id="portapack"),
])
def test_a_lesson_badges_the_hardware_it_needs_beyond_the_built_in_radio(hardware, badges):
    assert parse_lesson(_consolidation(hardware=hardware)).hardware_badges == badges


def test_dipole_is_not_a_known_hardware():
    registered = {name for name, keys in (("HARDWARE_BADGES", HARDWARE_BADGES),
                                          ("KNOWN_HARDWARE", KNOWN_HARDWARE),
                                          ("RADIO_NOTE", RADIO_NOTE)) if "dipole" in keys}
    assert not registered, f"dipole still registered in {sorted(registered)}"


def test_hardware_with_no_badge_label_is_named_as_written_never_hidden():
    # A pack naming kit the console has no label for still shows it, so a need is never invisible.
    assert parse_lesson(_consolidation(hardware=["hackrf"])).hardware_badges == ["hackrf"]


def test_baofeng_is_known_and_badged(tmp_path):
    rtl_only = parse_lesson(_consolidation(hardware=["rtl-sdr"]))
    assert rtl_only.hardware_badges == []

    lesson = parse_lesson(_consolidation(hardware=["rtl-sdr", "baofeng"]))
    assert "baofeng" in KNOWN_HARDWARE
    assert lesson.hardware_badges == ["Baofeng"]

    _write(
        tmp_path / "57-baofeng.yaml",
        yaml.safe_dump(
            _consolidation(id=57, slug="baofeng-fixture", hardware=["rtl-sdr", "baofeng"]),
            sort_keys=False,
        ),
    )
    loaded = load_lessons(tmp_path)
    assert loaded[57].hardware_badges == ["Baofeng"]


# --- optional card-sort block (M5's 12-card law sort) -----------------------------------------

_SORT_CARD = {
    "key": "airband",
    "text": "Listen to unencrypted VHF aircraft traffic.",
    "answer": "legal",
    "why": "Aviation broadcasts are open to listen to.",
    "cite": "18 USC 2511(2)(g)(ii)(IV)",
}


def test_a_pack_without_a_sort_block_leaves_sort_none():
    assert parse_lesson(_intro()).sort is None


def test_a_valid_sort_block_parses_onto_the_lesson_and_scores_feedback():
    cards = [
        _SORT_CARD,
        {**_SORT_CARD, "key": "jam", "answer": "illegal"},
        {**_SORT_CARD, "key": "mesh", "answer": "depends"},
    ]
    lesson = parse_lesson(_intro(sort=cards))
    assert lesson.sort == cards
    assert lesson.sort_feedback("airband", "legal")["correct"] is True
    fb = lesson.sort_feedback("mesh", "legal")
    assert fb["correct"] is False
    assert fb["answer"] == "depends"
    assert fb["cite"] == _SORT_CARD["cite"]


def test_a_sort_card_accepts_two_distinct_buckets():
    card = {**_SORT_CARD, "answer": ["legal", "depends"]}
    assert parse_lesson(_intro(sort=[card])).sort == [card]


@pytest.mark.parametrize("bad_sort, complaint", [
    ("not-a-list", "list"),
    ([{**_SORT_CARD, "answer": "maybe"}], "answer"),
    pytest.param([{**_SORT_CARD, "answer": ["legal", "maybe"]}], "answer", id="unknown-bucket"),
    pytest.param([{**_SORT_CARD, "answer": []}], "answer", id="empty-answers"),
    pytest.param([{**_SORT_CARD, "answer": yaml.safe_load("[legal, yes]")}],
                 "YAML boolean", id="boolean-bucket"),
    pytest.param([{**_SORT_CARD, "answer": ["legal", ["depends"]]}], "answer", id="nested-answers"),
    pytest.param([{**_SORT_CARD, "answer": ["legal", "legal"]}],
                 "answer.*duplicate", id="duplicate-bucket"),
    pytest.param([{**_SORT_CARD, "answer": ["legal", "illegal", "depends"]}],
                 "answer.*at least one bucket incorrect", id="all-buckets"),
    ([{**_SORT_CARD, "why": ""}], "why"),
    ([{**_SORT_CARD, "why": "line one\nline two"}], "one line"),
    ([{**_SORT_CARD, "cite": ""}], "cite"),
    ([{**_SORT_CARD, "cite": "18 USC\n2511"}], "one line"),
    ([{**_SORT_CARD, "text": ""}], "text"),
    ([{**_SORT_CARD, "key": ""}], "key"),
    ([{**_SORT_CARD, "key": True}], "quote"),
    ([_SORT_CARD, _SORT_CARD], "duplicate"),
])
def test_a_malformed_sort_block_is_refused(bad_sort, complaint):
    with pytest.raises(LessonError, match=complaint):
        parse_lesson(_intro(sort=bad_sort))


# The cap keeps the why brief. The browser checks the rendered feedback with the tag and cite.
# YAML can fold a long why into one line with no newline, so the loader also checks its length.
_WHY_AT_CAP = (
    "Feedback shares the fixed card with the verdict tag, answer label and citation, so the "
    "on-screen explanation must remain readable without pushing the buttons past the edge."
)[:SORT_WHY_MAX_CHARS]


def test_sort_why_cap_is_78():
    assert SORT_WHY_MAX_CHARS == 78


def test_a_sort_why_at_the_length_cap_still_loads():
    assert len(_WHY_AT_CAP) == SORT_WHY_MAX_CHARS
    lesson = parse_lesson(_intro(sort=[{**_SORT_CARD, "why": _WHY_AT_CAP}]))
    assert lesson.sort[0]["why"] == _WHY_AT_CAP


@pytest.mark.parametrize("why", [
    _WHY_AT_CAP + "s",
    "A why that YAML folded from several pack lines into a single line with no newline at all, "
    "so checking for literal newlines alone could never catch this overlong feedback.",
])
def test_a_sort_why_over_the_length_cap_is_refused(why):
    assert "\n" not in why
    with pytest.raises(LessonError, match=r"'why' is \d+ characters"):
        parse_lesson(_intro(sort=[{**_SORT_CARD, "why": why}]))


def test_a_78_character_sort_why_loads():
    why = "Keep the reason brief so the answer and its citation fit on the feedback card."
    assert len(why) == 78 and "\n" not in why
    lesson = parse_lesson(_intro(sort=[{**_SORT_CARD, "why": why}]))
    assert lesson.sort[0]["why"] == why


def test_a_79_character_sort_why_is_refused():
    why = "Keep the reasons brief so the answer and its citation fit on the feedback card."
    assert len(why) == 79 and "\n" not in why
    try:
        parse_lesson(_intro(sort=[{**_SORT_CARD, "why": why}]))
    except LessonError as exc:
        assert "'why' is 79 characters" in str(exc)
    else:
        raise AssertionError("a 79-character sort why loaded without LessonError")


# --- optional stage cues (split text + picture / controls instrument) --------


def test_cues_default_to_empty_dict_and_accept_plain_text_and_mapping_forms():
    plain = parse_lesson(_intro(hardware=["rtl-sdr"], panels=[]))
    assert plain.cues == {}

    cue_text = "Watch the top edge. A new row arrives about once a second."
    cued_plain = parse_lesson(_intro(hardware=["rtl-sdr"], panels=[], cues={"demo": cue_text}))
    cued_map = parse_lesson(
        _intro(hardware=["rtl-sdr"], panels=[], cues={"demo": {"picture": cue_text}})
    )
    assert cued_plain.cues == {"demo": {"picture": cue_text}}
    assert cued_map.cues == cued_plain.cues

    both = parse_lesson(
        _intro(
            id=102,
            hardware=["rtl-sdr"],
            panels=["gain"],
            cues={
                "demo": {"picture": "On GAIN, read FLOOR, PEAK and SNR."},
                "try": {
                    "picture": "Look at the band first.",
                    "controls": "Step −/+ gain. Read SNR.",
                },
                "observe": {"controls": "Raise gain. Watch the floor."},
            },
        )
    )
    assert both.cues == {
        "demo": {"picture": "On GAIN, read FLOOR, PEAK and SNR."},
        "try": {
            "picture": "Look at the band first.",
            "controls": "Step −/+ gain. Read SNR.",
        },
        "observe": {"controls": "Raise gain. Watch the floor."},
    }

    cons = parse_lesson(
        _consolidation(
            id=103,
            hardware=["rtl-sdr"],
            panels=[],
            cues={
                "operate": {"picture": "See the band.", "controls": "Tune across the band."},
                "observe": "Watch the stripe hold.",
            },
        )
    )
    assert cons.cues == {
        "operate": {"picture": "See the band.", "controls": "Tune across the band."},
        "observe": {"picture": "Watch the stripe hold."},
    }

    # Picture cues are allowed on lesson 13's worked scope, whether id is int or text.
    for raw_id in (13, "13"):
        l13 = parse_lesson(
            _intro(
                id=raw_id,
                hardware=["rtl-sdr"],
                panels=["adsb"],
                cues={"demo": {"picture": "Plane A sits on the scope."}},
            )
        )
        assert l13.id == 13
        assert l13.cues == {"demo": {"picture": "Plane A sits on the scope."}}


@pytest.mark.parametrize("raw", [
    pytest.param(_intro(id=9, hardware=["rtl-sdr"], cues=None),
                 id="empty-none"),
    pytest.param(_intro(id=10, hardware=["rtl-sdr"], cues={}),
                 id="empty-mapping"),
    pytest.param(_intro(id=11, hardware=["rtl-sdr"], cues="Watch the top edge."),
                 id="not-a-mapping-str"),
    pytest.param(_intro(id=12, hardware=["rtl-sdr"], cues=["Watch the top edge."]),
                 id="not-a-mapping-list"),
    pytest.param(_intro(id=28, hardware=["rtl-sdr"], cues=[]),
                 id="empty-list"),
    pytest.param(_intro(id=13, hardware=["rtl-sdr"], cues={"frame": "Watch the top edge."}),
                 id="other-stage-key-frame"),
    pytest.param(_intro(id=14, hardware=["rtl-sdr"],
                        cues={"demo": "Watch.", "explain": "Extra."}),
                 id="other-stage-key-explain"),
    pytest.param(_intro(id=30, hardware=["rtl-sdr"], cues={"try": {}}),
                 id="empty-step-mapping"),
    pytest.param(_intro(id=31, hardware=["rtl-sdr"], cues={"try": {"video": "Watch."}}),
                 id="other-cue-subkey"),
    pytest.param(_intro(id=32, hardware=["rtl-sdr"],
                        cues={"try": {"picture": "Watch.", "extra": "No."}}),
                 id="extra-cue-subkey"),
    pytest.param(_intro(id=15, hardware=["rtl-sdr"], cues={"demo": ""}),
                 id="blank-empty"),
    pytest.param(_intro(id=16, hardware=["rtl-sdr"], cues={"demo": "   \n\t  "}),
                 id="blank-whitespace"),
    pytest.param(_intro(id=33, hardware=["rtl-sdr"], cues={"try": {"controls": ""}}),
                 id="blank-controls"),
    pytest.param(_intro(id=34, hardware=["rtl-sdr"], cues={"try": {"picture": "   "}}),
                 id="blank-picture"),
    pytest.param(_intro(id=17, hardware=["rtl-sdr"], cues={"demo": None}),
                 id="non-text-none"),
    pytest.param(_intro(id=18, hardware=["rtl-sdr"], cues={"demo": 42}),
                 id="non-text-int"),
    pytest.param(_intro(id=19, hardware=["rtl-sdr"], cues={"demo": True}),
                 id="non-text-bool"),
    pytest.param(_intro(id=20, hardware=["rtl-sdr"], cues={"demo": ["Watch."]}),
                 id="non-text-list"),
    pytest.param(_intro(id=35, hardware=["rtl-sdr"], cues={"try": {"controls": True}}),
                 id="non-text-controls-bool"),
    pytest.param(_intro(id=36, hardware=["rtl-sdr"], cues={"demo": "Line one.\nLine two."}),
                 id="multiline-plain-cue"),
    pytest.param(_intro(id=37, hardware=["rtl-sdr"],
                        cues={"try": {"controls": "Line one.\nLine two."}}),
                 id="multiline-controls-cue"),
    pytest.param(
        _intro(
            id=38,
            hardware=["rtl-sdr"],
            cues={"demo": "Watch the top edge. A new row arrives about once a second. Extra line."},
        ),
        id="over-two-lines-of-35-plain",
    ),
    pytest.param(
        _intro(
            id=39,
            hardware=["rtl-sdr"],
            cues={"try": {"controls": "a" * 36}},
        ),
        id="single-word-over-35-controls",
    ),
    pytest.param(_consolidation(id=21, hardware=["rtl-sdr"], cues={"demo": "Watch."}),
                 id="consolidation-without-demo"),
    pytest.param(_consolidation(id=40, hardware=["rtl-sdr"], cues={"try": {"controls": "Tune."}}),
                 id="consolidation-without-try"),
    pytest.param(_intro(id=41, hardware=["rtl-sdr"], cues={"operate": {"controls": "Tune."}}),
                 id="intro-without-operate"),
    pytest.param(_intro(id=22, hardware=[], cues={"demo": "Watch."}),
                 id="no-hardware-demo"),
    pytest.param(_intro(id=42, hardware=[], cues={"try": {"controls": "Tune."}}),
                 id="no-hardware-try"),
    pytest.param(_consolidation(id=43, hardware=[], field_instrument="ism",
                                cues={"operate": {"picture": "Look."}}),
                 id="field-instrument-without-radio"),
    pytest.param(_intro(id=44, hardware=["rtl-sdr"], cues={"demo": {"controls": "Tune."}}),
                 id="controls-on-demo"),
    pytest.param(_intro(id=45, hardware=["rtl-sdr"],
                        cues={"demo": {"picture": "Watch.", "controls": "Tune."}}),
                 id="controls-alongside-picture-on-demo"),
    pytest.param(_intro(id=13, hardware=["rtl-sdr"], panels=["adsb"],
                        cues={"try": {"controls": "Read the scope."}}),
                 id="controls-on-worked-scope-13"),
    pytest.param(_intro(id="13", hardware=["rtl-sdr"], panels=["adsb"],
                        cues={"try": {"controls": "Read the scope."}}),
                 id="controls-on-worked-scope-13-text-id"),
    pytest.param(_intro(id=52, hardware=["rtl-sdr"], requires_tx=True,
                        cues={"demo": {"picture": "Watch the sweep."}}),
                 id="picture-on-requires-tx-antenna-notice"),
    pytest.param(_intro(id=53, hardware=["rtl-sdr"], requires_tx=True,
                        cues={"try": {"controls": "Tune across the band."}}),
                 id="controls-on-requires-tx-antenna-notice"),
    pytest.param(_intro(id=6, hardware=["rtl-sdr"],
                        cues={"demo": {"picture": "Watch the resonance dip."}}),
                 id="picture-on-antenna-lesson-6"),
    pytest.param(_intro(id="6", hardware=["rtl-sdr"],
                        cues={"try": {"controls": "Adjust the antenna."}}),
                 id="controls-on-antenna-lesson-6-text-id"),
    pytest.param(_intro(id=24, hardware=["rtl-sdr"], panels=["apt"],
                        cues={"try": {"controls": "Check the pass."}}),
                 id="controls-on-apt-recording"),
    pytest.param(_intro(id=26, hardware=["rtl-sdr"], recordings={"try": "sigmf:clip"},
                        cues={"try": {"controls": "Play clip."}}),
                 id="controls-on-sigmf-recording"),
    pytest.param(_intro(id=27, hardware=["rtl-sdr"], visuals={"try": "aprs-rack-stopped"},
                        cues={"try": {"controls": "Check panel."}}),
                 id="controls-on-worked-picture-visual"),
    pytest.param(
        _intro(
            id=46,
            hardware=["marauder-wifi"],
            panels=["flock"],
            visuals={"observe": "flock-detections-recording"},
            recordings={"observe": "static:lesson-recordings/flock-detections.webp"},
            cues={"observe": {"controls": "Check flags."}},
        ),
        id="controls-on-recording-visual",
    ),
    pytest.param(
        _intro(
            id=47,
            hardware=["lora"],
            panels=["lora"],
            cues={"demo": "Watch for a packet."},
        ),
        id="picture-on-lora-decoder",
    ),
    pytest.param(
        _intro(
            id=48,
            hardware=["rtl-sdr"],
            panels=["decode"],
            cues={"demo": {"picture": "Watch for a frame."}},
        ),
        id="picture-on-decode-panel",
    ),
    pytest.param(
        _intro(
            id=49,
            hardware=["rtl-sdr"],
            panels=["adsb"],
            cues={"demo": {"picture": "Watch for a plane."}},
        ),
        id="picture-on-non-13-adsb",
    ),
    pytest.param(
        _intro(
            id=50,
            hardware=["rtl-sdr"],
            recordings={"demo": "sigmf:clip"},
            cues={"demo": "Watch the clip."},
        ),
        id="picture-on-sigmf-recording",
    ),
    pytest.param(
        _intro(
            id=51,
            hardware=["rtl-sdr"],
            visuals={"demo": "aprs-rack-stopped"},
            cues={"demo": "Check the panel."},
        ),
        id="picture-on-worked-picture-visual",
    ),
    pytest.param(
        _intro(
            id=18,
            hardware=["marauder-wifi"],
            panels=["flock"],
            visuals={"demo": "flock-detections-recording"},
            recordings={"demo": "static:lesson-recordings/flock-detections.webp"},
            cues={"demo": {"picture": "Compare the two flags."}},
        ),
        id="picture-on-flock-recording",
    ),
])
def test_invalid_cues_raise_lesson_error_naming_the_lesson(raw):
    with pytest.raises(LessonError, match=rf"lesson {raw['id']}\b"):
        parse_lesson(raw)


@pytest.mark.parametrize("panels", [
    ["gain", "provenance"],
    ["gain", "ppm"],
    ["provenance", "ppm"],
    ["gain", "provenance", "ppm"],
])
@pytest.mark.parametrize("cues", [
    {"demo": {"picture": "Watch the waterfall."}},
    {"try": {"controls": "Tune and read the panel."}},
], ids=["picture", "controls"])
def test_cues_refuse_more_than_one_overlay_panel_naming_lesson_and_panels(panels, cues):
    raw = _intro(id=77, hardware=["rtl-sdr"], panels=panels, cues=cues)
    with pytest.raises(LessonError) as exc:
        parse_lesson(raw)
    msg = str(exc.value)
    assert "lesson 77" in msg
    for panel in panels:
        assert panel in msg, f"missing panel {panel!r} in error: {msg!r}"


@pytest.mark.parametrize("cues_yaml", [
    pytest.param("cues:\n", id="bare-empty"),
    pytest.param("cues: {}\n", id="empty-dict"),
    pytest.param("cues: []\n", id="empty-list"),
    pytest.param("cues:\n  - Watch the top edge.\n", id="yaml-list"),
])
def test_empty_and_list_cues_yaml_are_refused(tmp_path, cues_yaml):
    base = yaml.safe_dump(_intro(id=29, hardware=["rtl-sdr"], panels=[]), sort_keys=False)
    pack = tmp_path / "29-bad-cues.yaml"
    pack.write_text(base + "\n" + cues_yaml, encoding="utf-8")
    with pytest.raises(LessonError, match=r"lesson 29\b"):
        load_lesson_file(pack)


# --- multi-screen lessons (`## ` splits and `cues`) --------------------------


def test_unsplit_lesson_without_cues_has_no_screens():
    plain_intro = parse_lesson(_intro(hardware=["rtl-sdr"], panels=[]))
    assert plain_intro.screens == ()

    plain_cons = parse_lesson(_consolidation(hardware=["rtl-sdr"], panels=[]))
    assert plain_cons.screens == ()


def test_cued_lesson_builds_one_ordered_screen_list_with_two_demo_screens_and_takeaway():
    cue_text = "Watch the top edge. A new row arrives about once a second."
    check = {
        "prompt": "What happened?",
        "choices": [
            {"key": "a", "label": "Alpha", "why": "Because alpha."},
            {"key": "b", "label": "Beta", "why": "Because beta."},
        ],
        "answer": "a",
    }
    lesson = parse_lesson(
        _intro(
            id=1,
            hardware=["rtl-sdr"],
            panels=[],
            cues={"demo": cue_text},
            check=check,
        )
    )
    assert [(s.number, s.step, s.kind, s.heading) for s in lesson.screens] == [
        (1, "frame", "text", "The setup"),
        (2, "demo", "text", "What you are about to see"),
        (3, "demo", "instrument", "Watch it happen"),
        (4, "try", "instrument", "Your turn"),
        (5, "predict", "question", "Predict first"),
        (6, "observe", "instrument", "Observe"),
        (7, "explain", "result", "What happened"),
        (8, "explain", "takeaway", "Takeaway"),
        (9, "check", "check", "Check"),
    ]
    assert lesson.screens[2].text == cue_text
    assert lesson.screens[7].text == lesson.concept
    assert lesson.screens[8].text == check["prompt"]


def test_split_consolidation_lesson_builds_screens_and_keeps_raw_stage_text():
    raw_predict = (
        "## First fact\n"
        "Broadcast FM is 200 kHz wide.\n\n"
        "## Second fact\n"
        "Weather Radio sits near 162 MHz.\n\n"
        "## Question\n"
        "How does its trace compare with broadcast FM?"
    )
    raw_explain = (
        "Much narrower on the same scale.\n\n"
        "## Presets\n"
        "Seven US NOAA channels sit 25 kHz apart.\n\n"
        "## Calling\n"
        "Calling channels are 146.520 and 446.000 MHz."
    )
    check = {
        "prompt": "A weak signal is quiet. What helps?",
        "choices": [
            {"key": "sql", "label": "Lower squelch", "why": "Opens weak audio."},
            {"key": "ptt", "label": "Press PTT", "why": "Transmits instead."},
        ],
        "answer": "sql",
    }
    raw = _consolidation(
        id=58,
        hardware=["rtl-sdr", "baofeng"],
        panels=[],
        concept="Seven NOAA channels plus two calling channels.",
        check=check,
    )
    raw["stages"] = {
        **raw["stages"],
        "predict": raw_predict,
        "explain": raw_explain,
    }
    lesson = parse_lesson(raw)

    assert lesson.stages["predict"] == raw_predict
    assert lesson.stages["explain"] == raw_explain
    assert [(s.number, s.step, s.kind, s.heading) for s in lesson.screens] == [
        (1, "predict", "text", "First fact"),
        (2, "predict", "text", "Second fact"),
        (3, "predict", "question", "Question"),
        (4, "operate", "instrument", "Operate the radio"),
        (5, "observe", "instrument", "Observe"),
        (6, "explain", "result", "What happened"),
        (7, "explain", "text", "Presets"),
        (8, "explain", "text", "Calling"),
        (9, "explain", "takeaway", "Takeaway"),
        (10, "check", "check", "Check"),
    ]
    assert lesson.screens[0].text == "Broadcast FM is 200 kHz wide."
    assert lesson.screens[2].text == "How does its trace compare with broadcast FM?"
    assert lesson.screens[5].text == "Much narrower on the same scale."
    assert lesson.screens[8].text == "Seven NOAA channels plus two calling channels."


def test_text_before_first_heading_and_no_hardware_splits_and_picture_kind():
    raw = _intro(
        id=41,
        hardware=[],
        panels=[],
        visuals={"frame": "am-fm-rows", "demo": "mixer-difference"},
        concept="Carry this idea.",
    )
    raw["stages"] = {
        "frame": "Opening line before heading.\n\n## Second frame\nMore frame prose.",
        "demo": "## Part A\nDemo part A.\n\n## Part B\nDemo part B.",
        "try": "Lead in try.\n\n## Check step\nTry step two.",
        "predict": "Lead before question.\n\n## Question\nWhich happens next?",
        "observe": "## Look closely\nObserve part one.",
        "explain": "## Why\nBecause of mixing.",
    }
    lesson = parse_lesson(raw)

    assert [(s.number, s.step, s.kind, s.heading) for s in lesson.screens] == [
        (1, "frame", "picture", "The setup"),
        (2, "frame", "text", "Second frame"),
        (3, "demo", "picture", "Part A"),
        (4, "demo", "text", "Part B"),
        (5, "try", "text", "Think it through"),
        (6, "try", "text", "Check step"),
        (7, "predict", "text", "Predict first"),
        (8, "predict", "question", "Question"),
        (9, "observe", "text", "Look closely"),
        (10, "explain", "result", "Why"),
        (11, "explain", "takeaway", "Takeaway"),
    ]
    assert lesson.screens[0].text == "Opening line before heading."
    assert lesson.screens[6].text == "Lead before question."
    assert lesson.screens[7].text == "Which happens next?"


@pytest.mark.parametrize("raw", [
    pytest.param(
        {**_intro(id=70, hardware=[]), "stages": {
            **_intro()["stages"], "frame": "## \nBody text.",
        }},
        id="empty-heading-at-start",
    ),
    pytest.param(
        {**_intro(id=71, hardware=[]), "stages": {
            **_intro()["stages"], "explain": "Lead text.\n\n##    \nBody text.",
        }},
        id="whitespace-only-heading",
    ),
    pytest.param(
        {**_intro(id=72, hardware=[]), "stages": {
            **_intro()["stages"], "explain": "Lead text.\n## ",
        }},
        id="empty-heading-at-end",
    ),
    pytest.param(
        {**_intro(id=73, hardware=[]), "stages": {
            **_intro()["stages"], "frame": "## First\n\n## Second\nBody text.",
        }},
        id="empty-part-between-headings",
    ),
    pytest.param(
        {**_intro(id=74, hardware=[]), "stages": {
            **_intro()["stages"], "explain": "## First\nBody text.\n\n## Second\n   ",
        }},
        id="empty-part-at-end",
    ),
    pytest.param(
        {**_consolidation(id=75, hardware=["rtl-sdr"]), "stages": {
            **_consolidation()["stages"],
            "predict": "## Setup\nBackground.\n\n## Almost\nForgot the question heading.",
        }},
        id="split-predict-missing-question",
    ),
    pytest.param(
        {**_consolidation(id=76, hardware=["rtl-sdr"]), "stages": {
            **_consolidation()["stages"],
            "predict": "## Question\nFirst question.\n\n## Question\nSecond question.",
        }},
        id="split-predict-second-question",
    ),
    pytest.param(
        {**_consolidation(id=77, hardware=["rtl-sdr"]), "stages": {
            **_consolidation()["stages"],
            "predict": "## Question\nThe question.\n\n## After\nExtra text after question.",
        }},
        id="split-predict-question-not-last",
    ),
    pytest.param(
        {**_consolidation(id=78, hardware=["rtl-sdr"]), "stages": {
            **_consolidation()["stages"],
            "predict": "## Setup\nBackground.\n\n## Question\n   \n",
        }},
        id="split-predict-empty-question-part",
    ),
    pytest.param(
        {**_intro(id=79, hardware=["rtl-sdr"]), "stages": {
            **_intro()["stages"], "demo": "## One\nWatch.\n\n## Two\nMore.",
        }},
        id="split-instrument-demo",
    ),
    pytest.param(
        {**_intro(id=80, hardware=["rtl-sdr"]), "stages": {
            **_intro()["stages"], "try": "## One\nTune.\n\n## Two\nMore.",
        }},
        id="split-instrument-try",
    ),
    pytest.param(
        {**_consolidation(id=81, hardware=["rtl-sdr"]), "stages": {
            **_consolidation()["stages"], "operate": "## One\nStep.\n\n## Two\nMore.",
        }},
        id="split-instrument-operate",
    ),
    pytest.param(
        {**_consolidation(id=82, hardware=["rtl-sdr"]), "stages": {
            **_consolidation()["stages"], "observe": "## One\nLook.\n\n## Two\nMore.",
        }},
        id="split-instrument-observe",
    ),
    pytest.param(
        {**_consolidation(id=83, hardware=[], field_instrument="ism"), "stages": {
            **_consolidation()["stages"], "operate": "## One\nRun.\n\n## Two\nMore.",
        }},
        id="split-field-instrument-operate",
    ),
])
def test_invalid_screen_splits_raise_lesson_error_naming_the_lesson(raw):
    with pytest.raises(LessonError, match=rf"lesson {raw['id']}\b"):
        parse_lesson(raw)


def test_cued_instrument_step_orders_text_screens_then_picture_then_controls():
    raw = _intro(
        id=88,
        hardware=["rtl-sdr"],
        panels=["gain"],
        cues={
            "demo": "Watch the meter.",
            "try": {
                "picture": "See the band first.",
                "controls": "Step −/+ gain. Read SNR.",
            },
            # observe intentionally uncued: stays a single legacy instrument screen.
        },
    )
    raw["stages"] = {
        **raw["stages"],
        "demo": "## First look\nRead FLOOR.\n\n## Second look\nRead PEAK.",
        "try": "Lead in try.\n\n## Move antenna\nShift the ANT500.",
    }
    lesson = parse_lesson(raw)

    assert [(s.number, s.step, s.kind, s.mode, s.heading) for s in lesson.screens] == [
        (1, "frame", "text", None, "The setup"),
        (2, "demo", "text", None, "First look"),
        (3, "demo", "text", None, "Second look"),
        (4, "demo", "instrument", "picture", "Watch it happen"),
        (5, "try", "text", None, "Your turn"),
        (6, "try", "text", None, "Move antenna"),
        (7, "try", "instrument", "picture", "Your turn"),
        (8, "try", "instrument", "controls", "Your turn"),
        (9, "predict", "question", None, "Predict first"),
        (10, "observe", "instrument", None, "Observe"),
        (11, "explain", "result", None, "What happened"),
        (12, "explain", "takeaway", None, "Takeaway"),
    ]
    assert lesson.screens[3].text == "Watch the meter."
    assert lesson.screens[6].text == "See the band first."
    assert lesson.screens[7].text == "Step −/+ gain. Read SNR."
    assert lesson.screens[9].text == raw["stages"]["observe"]


def test_lesson_02_builds_seventeen_screens_with_demo_picture_and_try_observe_controls():
    pack = Path(__file__).resolve().parent.parent / "lesson_packs" / "02-gain-and-snr.yaml"
    lesson = load_lesson_file(pack)
    assert [(s.number, s.step, s.kind, s.mode) for s in lesson.screens] == [
        (1, 'frame', 'text', None),
        (2, 'frame', 'text', None),
        (3, 'frame', 'text', None),
        (4, 'frame', 'text', None),
        (5, 'demo', 'text', None),
        (6, 'demo', 'instrument', 'picture'),
        (7, 'try', 'text', None),
        (8, 'try', 'instrument', 'controls'),
        (9, 'predict', 'text', None),
        (10, 'predict', 'question', None),
        (11, 'observe', 'text', None),
        (12, 'observe', 'text', None),
        (13, 'observe', 'instrument', 'controls'),
        (14, 'explain', 'result', None),
        (15, 'explain', 'text', None),
        (16, 'explain', 'takeaway', None),
        (17, 'check', 'check', None),
    ]
    assert set(lesson.cues) == {"demo", "try", "observe"}
    assert list(lesson.cues["demo"]) == ["picture"]
    assert list(lesson.cues["try"]) == ["controls"]
    assert list(lesson.cues["observe"]) == ["controls"]


def test_split_observe_marks_authored_headings_distinct_from_usual_heading():
    # Leading prose before the first '##' keeps the step's usual heading (authored_heading=False),
    # while every '##' heading — even one literally titled 'Observe' — is authored.
    raw = _intro(id=85, hardware=[], panels=[])
    raw["stages"] = {
        **raw["stages"],
        "observe": (
            "Lead text before heading.\n\n"
            "## Look closely\n"
            "Authored screen text.\n\n"
            "## Observe\n"
            "Authored screen literally titled Observe."
        ),
    }
    lesson = parse_lesson(raw)
    obs = [s for s in lesson.screens if s.step == "observe"]
    assert [(s.heading, s.authored_heading) for s in obs] == [
        ("Observe", False),
        ("Look closely", True),
        ("Observe", True),
    ]

    # An unsplit observe step on a screen-list lesson also carries the usual heading.
    unsplit_obs = _consolidation(id=86, hardware=[], panels=[])
    unsplit_obs["stages"] = {
        **unsplit_obs["stages"],
        "predict": "## Warmup\nContext.\n\n## Question\nPick one?",
    }
    lesson2 = parse_lesson(unsplit_obs)
    obs2 = [s for s in lesson2.screens if s.step == "observe"]
    assert [(s.heading, s.authored_heading) for s in obs2] == [("Observe", False)]


@pytest.mark.parametrize("stage,yaml_block", [
    pytest.param(
        "explain",
        "  explain: >-\n    First line.\n    ## Folded heading\n    Body text.\n",
        id="folded-explain-after-lead",
    ),
    pytest.param(
        "predict",
        "  predict: >-\n    ## Setup\n    Context.\n    ## Question\n    Pick one?\n",
        id="folded-predict-two-headings",
    ),
    pytest.param(
        "frame",
        "  frame: >-\n    Opening line.\n    ## Part two\n    More text.\n",
        id="folded-frame",
    ),
])
def test_folded_text_with_headings_is_refused_naming_lesson_step_and_pipe_dash(
    tmp_path, stage, yaml_block
):
    base = _intro(id=87, hardware=[], panels=[])
    base["stages"].pop(stage)
    text = yaml.safe_dump(base, sort_keys=False)
    # Append the folded stage under stages:
    lines = text.splitlines()
    idx = lines.index("stages:")
    insert_at = idx + 1
    while insert_at < len(lines) and (lines[insert_at].startswith("  ") or not lines[insert_at]):
        insert_at += 1
    lines.insert(insert_at, yaml_block.rstrip("\n"))
    pack = tmp_path / f"87-folded-{stage}.yaml"
    pack.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(LessonError) as excinfo:
        load_lesson_file(pack)
    msg = str(excinfo.value)
    assert "lesson 87" in msg
    assert stage in msg
    assert "|-" in msg
