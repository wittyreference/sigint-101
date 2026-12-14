# ABOUTME: Tests the M11 "Below the Noise Floor" LoRa lesson pack loads as a valid intro.
# ABOUTME: Covers its final check, non-empty teaching stages, choices, and LoRa decode instrument.

import re
from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_instrument_fit import wrapped_lines
from tests.test_lesson_m9 import _lesson_page, _only, _picture, _unit46_client, _view
from tests.test_lessons_unit4 import _learner_text

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "11-lora.yaml"
HANDHELD = PACK.with_name("43-send-handheld-text.yaml")
LORA_SEND_STEP = "press Enter to send"
LORA_BENCH_SPACING = "50 cm"


def test_m11_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 11
    assert lesson.slug == "lora"


def test_m11_has_all_intro_stages_and_a_final_check():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m11_needs_a_radio_and_does_not_transmit():
    # M11 reads packets the Nomad's LoRa radio received; node B does the transmitting, so the
    # console only receives and must not flag requires_tx.
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m11_uses_the_lora_instrument_not_the_waterfall():
    lesson = load_lesson_file(PACK)
    assert lesson.uses_lora is True
    assert lesson.panels == ["lora"]


def test_m11_predict_choices_are_well_formed_string_key_label():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M11 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"


def test_m11_try_keeps_the_second_nodes_antenna_on():
    # The try asks for a transmission from a second node. A LoRa radio powered with no antenna on
    # its jack can be damaged, so the try keeps the antenna on. Any of three wordings will do:
    # "antenna always on", "antenna ... before ... power", or Meshtastic's own "never power ...
    # without ... antenna".
    lesson = load_lesson_file(PACK)
    ask = lesson.stages["try"].lower()
    assert re.search(r"\bantenna always on\b"
                     r"|\bantenna\b[^.?!]*\bbefore\b[^.?!]*\bpower"
                     r"|\bnever power\b[^.?!]*\bwithout\b[^.?!]*\bantenna\b", ask), (
        "the try must keep the second node's antenna on: 'antenna always on', "
        "'antenna ... before ... power' or 'never power ... without ... antenna'")


# The preset as Meshtastic writes it, or its alt name, or its config name.
LONGFAST = re.compile(r"\blong[\s_-]?fast\b", re.I)
LONG_TURBO = re.compile(r"\blong[\s_-]?turbo\b", re.I)


def test_m11_frame_names_the_region_and_preset_the_cardputer_shares_with_the_recon():
    # A Meshtastic node sends nothing until its region is set, and nodes need the same region and
    # modem preset to communicate. Provisioning sets the kit to US / LONG_TURBO, so the second node
    # must match Long Turbo — never LongFast.
    lesson = load_lesson_file(PACK)
    frame = lesson.stages["frame"]
    assert "region" in frame.lower(), "Frame must name the shared region"
    assert LONG_TURBO.search(frame), "Frame must name the Long Turbo preset"
    assert not LONGFAST.search(lesson.stages["try"]), (
        "the try must not tell the second node to use LongFast")


def test_m11_try_keeps_its_distance_and_the_path_with_no_second_node():
    # Fitting the try into its 60 words must not cost the half metre between the two radios, or
    # the line that tells a learner with no second node that an empty list is a result.
    lesson = load_lesson_file(PACK)
    ask = lesson.stages["try"]
    assert "50 cm" in ask
    assert "an empty list is the honest answer" in ask.casefold()
    assert re.search(r"\bno Cardputer\b", lesson.stages["frame"], re.I)


def test_m11_try_measures_the_50_cm_from_the_recon():
    # The half metre keeps a close transmitter from overloading the Recon's own LoRa receiver.
    lesson = load_lesson_file(PACK)
    assert f"{LORA_BENCH_SPACING} from the Recon" in lesson.stages["try"], (
        "Try must measure the half-metre spacing from the Recon")


# SF11's limit, about -17 dB: Semtech gives -17.5 dB as the typical LoRa demodulator SNR at
# SF11, Long Turbo's spreading factor (SX1261/2 datasheet, Table 6-1; TN1300.05, Table 1). Digits
# after a minus sign or a hyphen, "minus seventeen", or "seventeen dB under the noise".
SEVENTEEN = r"(?:17(?:\.5)?(?!\d)|seventeen\b)"
SF11_LIMIT = re.compile(rf"(?:[\N{{MINUS SIGN}}-]\s?|\bminus\s+){SEVENTEEN}"
                        rf"|\b{SEVENTEEN}\s*dB\s+(?:below|under)\b", re.I)


# Fails first, gives up, drops or loses the packet, or needs a stronger signal.
FAILS = re.compile(r"\b(?:fail\w*|give\w* up|drop\w*|los(?:e|es|t|ing)\b"
                   r"|need\w* (?:a )?(?:strong|more))")


def _a_clause_has_short_or_medium_presets_failing(text):
    # One clause names the Short or Medium presets and has them fail. Not "faster" presets: Long
    # Turbo is faster than LongFast but keeps SF11, so its SNR limit is -17.5 dB too.
    for clause in re.split(r"[.;:!?]", text.lower()):
        if (re.search(r"\bpresets?\b", clause)
                and re.search(r"\b(?:short|medium)\b", clause)
                and FAILS.search(clause)):
            return True
    return False


def test_m11_predict_names_the_long_turbo_preset_but_not_its_limit():
    # Twelve dB under the noise decodes on Long Turbo (SF11, typical limit -17.5 dB) and fails on
    # the Short presets (SF7 stops near -7.5 dB, SF8 near -10), so the predict names Long Turbo
    # without giving its limit away before the commit.
    predict = load_lesson_file(PACK).stages["predict"]
    assert LONG_TURBO.search(predict), "the predict must name the Long Turbo preset"
    assert not LONGFAST.search(predict), "the predict must not call this radio's preset LongFast"
    assert not re.search(rf"\b{SEVENTEEN}|\blimit", predict, re.I), (
        "the predict must not give Long Turbo's limit away")


def test_m11_verdict_gives_the_long_turbo_limit_and_short_and_medium_presets_failing_sooner():
    # The verdict says why the answer holds on this radio: it decodes cleanly on Long Turbo (SF11),
    # to about -17 dB, and the Short and Medium presets fail sooner.
    verdict = load_lesson_file(PACK).verdict
    assert re.search(r"\bdecodes\b", verdict, re.I), "the verdict must keep the answer: it decodes"
    assert LONG_TURBO.search(verdict), "the verdict must name the Long Turbo preset"
    assert not LONGFAST.search(verdict), "the verdict must not label this radio's preset LongFast"
    assert SF11_LIMIT.search(verdict), "the verdict must give SF11's limit, about -17 dB"
    assert _a_clause_has_short_or_medium_presets_failing(verdict), (
        "the verdict must say the Short and Medium presets fail sooner")


CALLS_8DBM_THE_GRANT = re.compile(
    r"\b8\s*dBm\s+(?:fcc\s+)?grant\b"
    r"|\b(?:fcc\s+)?grant\s+(?:of|is|at|:)\s+8\s*dBm\b"
    r"|\b8\s*dBm\s+is\s+(?:the|its)\s+(?:module['’]?s\s+)?(?:fcc\s+)?grant\b",
    re.I,
)


def test_m11_explain_names_long_turbo_500khz_and_the_bench_power_cap():
    lesson = load_lesson_file(PACK)
    explain = lesson.stages["explain"]
    assert LONG_TURBO.search(explain), "explain must name Long Turbo"
    assert not LONGFAST.search(explain), "explain must not label this radio's preset LongFast"
    assert re.search(r"\b500\s*kHz\b", explain, re.I), "explain must note 500 kHz"
    assert SF11_LIMIT.search(explain), "explain must state the SF11 SNR limit"
    assert re.search(r"\b8\s*dBm\b", explain, re.I), "explain must name the 8 dBm bench cap"
    assert not re.search(r"\blesson\s+0?5\b|\bFCC\s+grant\b", explain, re.I)
    all_prose = " ".join([lesson.concept, *lesson.stages.values(), lesson.verdict])
    assert not CALLS_8DBM_THE_GRANT.search(all_prose), (
        "M11 must not call 8 dBm the module's FCC grant "
        "(the E22-900M22S grant is ~9 dBm at 500 kHz)")


def test_m11_frame_shows_dechirping_and_sets_up_receive_only():
    lesson = load_lesson_file(PACK)
    assert lesson.requires_tx is False
    assert getattr(lesson, "visuals", {}) == {"frame": "lora-dechirp"}
    frame = lesson.stages["frame"]
    for part in ("Cardputer with its LoRa cap", "The console only listens.",
                 "region, Long Turbo preset and chat channel must match"):
        assert part in frame
    assert "LEGAL-NOTICE" not in frame


def test_m11_try_names_the_bench_send_step_after_antenna_and_before_repetition():
    # L43 confirms the same send key after its separate confirmation step.
    assert "Enter to confirm, Enter to send" in load_lesson_file(HANDHELD).stages["try"]
    attempt = load_lesson_file(PACK).stages["try"]
    assert attempt.startswith("Fit the antenna before power.")
    ordered = ("Cardputer (LoRa cap)", LORA_SEND_STEP, "repeat",
               f"{LORA_BENCH_SPACING} from the Recon")
    assert all(part in attempt for part in ordered)
    positions = [attempt.index(part) for part in ordered]
    assert positions == sorted(positions)
    assert len(wrapped_lines(attempt, 58)) <= 3


def test_m11_scores_a_conditional_clean_decode():
    lesson = load_lesson_file(PACK)
    assert lesson.stages["predict"] == (
        "On matching Long Turbo radios, a packet arrives twelve dB below the noise floor. "
        "Can it still decode cleanly? Lock it in.")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("decodes", "Clean is possible"), ("garbles", "Only garbled"),
        ("fails", "Always too weak")]
    assert list(lesson.answer) == ["decodes"]
    assert lesson.stages["explain"].startswith("A clean decode is possible below zero.")
    assert lesson.verdict == (
        "Long Turbo (SF11) sometimes decodes to about −17 dB. "
        "Short and Medium presets fail sooner.")


def test_m11_learner_copy_and_comments_use_the_recon():
    lesson = load_lesson_file(PACK)
    comments = re.findall(r"(?m)^[ \t]*#.*|[ \t]#.*", PACK.read_text(encoding="utf-8"))
    fields = [*(text for _, text in _learner_text(lesson)), *lesson.hints, *comments]
    old_name_found = any(re.search(r"\bNomad\b", field, re.I) for field in fields)
    assert not old_name_found, "Use the Recon consistently in learner copy and comments"


def test_m11_renders_the_worked_dechirp_picture(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 11, "frame")
    _picture(html, "frame", "lora-dechirp", "chirp", "tone", "noise", "SNR",
             "possible clean decode")


def test_m11_panel_names_the_recon_and_does_not_send(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 11, "try")
    assert "data-lora-send" not in html
    panel = _only(_view(html, "try"), "data-lora-panel")
    assert panel.attrs.get("aria-label") == "Live LoRa packets the Recon received"
