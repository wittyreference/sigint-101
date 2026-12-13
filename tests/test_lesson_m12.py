# ABOUTME: Tests the M12 "The Hidden Text" RDS/PSK lesson pack loads as a valid intro.
# ABOUTME: Covers its final check, non-empty teaching stages, choices, and FM-band decoder.

import re
from pathlib import Path

import pytest

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from sigint101.rds import DEFAULT_RDS_HZ, RDSDecoder, is_fm_channel
from sigint101.spectrum import Sweeper, validate_target_span
from tests.child_fakes import Child
from tests.test_app import _absent, _present, _rows, _StubSweeper
from tests.test_lesson_m9 import (
    _complete_from_page,
    _lesson_page,
    _only,
    _picture,
    _text,
    _unit46_client,
    _view,
)

PACK = Path(__file__).resolve().parent.parent / "lesson_packs" / "12-rds.yaml"
NONDEFAULT_FM_HZ = 107_900_000  # Existing band-edge test value from tests/test_rds.py.

# The pack said three ways that a phase shift leaves the wave's height and frequency alone: the
# concept's "leaving the height and the frequency untouched", the observe's "changes neither
# height nor frequency" and the explain's "PSK holds both steady". For RDS it is false: the
# 57 kHz subcarrier is suppressed and amplitude-modulated by the shaped, biphase-coded data
# (NRSC-4-A §1.4; ITU-R BS.643-4 (12/2022), Annex 1, §1.4), so its height follows the data.
# PHASE finds a sentence about shifting the phase (PSK, phase-shift, a phase that shifts, flips,
# moves or changes), not one that only names the phase, so a true contrast such as "FM holds the
# height steady and moves the frequency, and with it the phase" is left alone. HELD_STEADY finds
# the claim in the wordings met so far: height, amplitude or frequency (or both) held steady,
# untouched, unchanged, constant, fixed, alone, the same or as they were; a shift that changes
# neither of them or does not change them; one that moves only the phase, or the phase and
# nothing else.
PHASE = re.compile(r"\bpsk\b|\bphase[- ]shift|\bshift(?:s|ed|ing)?\s+(?:only\s+)?(?:the\s+)?phase\b"
                   r"|\bflip(?:s|ped|ping)?\s+(?:the\s+)?phase\b"
                   r"|\bphase\s+(?:flips?|flipped|flipping|moves?|moved|moving|changes?|changed"
                   r"|changing)\b")
HELD_STEADY = re.compile("|".join((
    r"\bneither\s+(?:the\s+)?(?:height|amplitude|frequency)\b",
    r"\b(?:height|amplitude|frequency|both)\b[^.?!]*\b(?:steady|untouched|unchanged|constant|fixed"
    r"|alone|the\s+same|as\s+(?:it|they)\s+(?:was|were))\b",
    r"\b(?:height|amplitude|frequency|both)\b[^.?!]*\b(?:does\s+not|doesn['’]t|do\s+not|don['’]t"
    r"|never)\s+change",
    r"\b(?:does\s+not|doesn['’]t|do\s+not|don['’]t|never)\s+change[sd]?\b[^.?!]*"
    r"\b(?:height|amplitude|frequency)\b",
    r"\b(?:shifts?|moves?|changes?|flips?)\s+only\s+(?:the\s+)?phase\b",
    r"\bonly\s+(?:the\s+)?phase\s+(?:shifts|moves|changes|flips)\b",
    r"\b(?:shifts?|moves?|changes?|flips?)\s+(?:the\s+)?phase\s+and\s+nothing\s+else\b",
)))

# What the explain's sentence about the waterfall must name: the energy or the power, and not as
# something there is none of ("no energy").
ENERGY = re.compile(r"\b(?:energy|power)\b")
NO_ENERGY = re.compile(r"\bno\s+(?:\w+\s+)?(?:energy|power)\b")

# The predict said "RDS hides its data in the carrier's phase — not its height or frequency". That
# holds only when the subcarrier is read as two-phase PSK, the second view NRSC-4-A §1.4 allows.
# Both standards describe the data as amplitude-modulating a suppressed 57 kHz subcarrier
# (NRSC-4-A §1.4; ITU-R BS.643-4 (12/2022), Annex 1, §1.4), so the subcarrier's height follows the
# data, and the subcarrier deviates the station's own FM carrier (§1.3 of both), so the data moves
# the station's frequency too. In a sentence about the phase or PSK, RULES_OUT_HEIGHT finds the
# height, amplitude, pitch or frequency ruled out: "not", "never", "neither", "nor", "rather than",
# "instead of" or "without" just before it, or it "carries nothing"; or the data "only in the
# phase", "in the phase alone". A negation in front of the phase itself is left alone, so "eyes see
# amplitude and frequency, never phase" (true of a waterfall) passes, and so does "not only in the
# phase". In a sentence that also names the data, HELD_STEADY's wordings count too, so "hides its
# data in the phase, leaving its height and frequency untouched" fails; the FM contrast named for
# PHASE above names no data, and still passes.
ABOUT_PHASE = re.compile(r"\bphase|\bpsk\b")
DATA_WORD = re.compile(r"\b(?:data|bits?|text|hid(?:e|es|den|ing)|carr(?:y|ies|ied|ying)"
                       r"|rid(?:e|es|ing))\b")
RULES_OUT_HEIGHT = re.compile("|".join((
    r"(?:\b(?:not|never|neither|nor|rather\s+than|instead\s+of|without)|n['’]t)\s+"
    r"(?:(?:in|on|by|through)\s+)?(?:(?:its|the|their|any)\s+)?(?:\w+['’]s\s+)?"
    r"(?:height|amplitude|pitch|frequency)\b",
    r"\b(?:height|amplitude|pitch|frequency)\b[^.?!]*\b(?:carr(?:y|ies)|holds?|says?|tells?)\s+"
    r"(?:nothing|none|no)\b",
    r"(?<!not )\b(?:only|solely|purely|just)\s+in\s+(?:(?:its|the|their)\s+)?(?:\w+['’]s\s+)?"
    r"phase\b",
    r"(?<!not )\bin\s+(?:(?:its|the|their)\s+)?(?:\w+['’]s\s+)?phase\s+(?:alone|only)\b",
)))

# The demo had the subcarrier "flipping phase nearly twelve hundred times a second", the explain
# "flips phase 1187.5 times a second". 1187.5 is the bit rate: the clock is the subcarrier
# frequency divided by 48, so the basic data rate is 57 000 / 48 = 1187.5 bit/s (NRSC-4-A §1.5;
# ITU-R BS.643-4 (12/2022), Annex 1, §1.5). Each bit goes out as a biphase symbol (NRSC-4-A §1.7),
# so how often the phase flips depends on the data. BIT_RATE finds the figure as the pack has
# written it, or near it (1187.5, 1,188, 1,200, eleven or twelve hundred); wherever it stands, it
# must count bits. ONE_FLIP_PER_BIT finds the same claim without a number: a phase that flips once
# a bit, one flip per bit, every bit a flip.
BIT_RATE = re.compile(r"\b(?:1,?18[78](?:\.5)?|1,?200|(?:eleven|twelve)[ -]hundred)\b")
COUNTS_BITS = re.compile(r"\s+(?:\w+\s+)?(?:bits?\b|bit/s|bps\b)")
ONE_FLIP_PER_BIT = re.compile("|".join((
    r"\b(?:flip|revers|chang|shift)\w*\s+(?:(?:its|the)\s+)?phase\s+once\s+"
    r"(?:a|per|each|every|for\s+(?:each|every))\s+bit\b",
    r"\bphase\s+(?:flip|revers|chang|shift)\w*\s+once\s+(?:a|per|each|every|for\s+(?:each|every))"
    r"\s+bit\b",
    r"\b(?:a|one)\s+(?:phase\s+)?(?:flip|reversal)\s+(?:a|per|each|every|for\s+(?:each|every))"
    r"\s+bit\b",
    r"\b(?:each|every)\s+bit\s+is\s+(?:a|one)\s+(?:phase\s+)?(?:flip|reversal)\b",
)))


def _sentences(text):
    return re.split(r"(?<=[.?!])\s+", text.lower())


def _learner_lines(lesson):
    """(where, sentence) for every sentence the learner reads in M12: the title, the concept, each
    stage, the predict chips, the verdict, and a check's prompt, chips and whys if one is added."""
    texts = {"title": lesson.title, "concept": lesson.concept, **lesson.stages,
             "verdict": lesson.verdict}
    texts.update({f"chip {choice['key']}": choice["label"] for choice in lesson.choices})
    if lesson.check:
        texts["check"] = lesson.check["prompt"]
        texts.update({f"check {choice['key']}": f"{choice['label']}. {choice['why']}"
                      for choice in lesson.check["choices"]})
    return [(where, sentence) for where, text in texts.items() for sentence in _sentences(text)]


def test_m12_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 12
    assert lesson.slug == "rds"


def test_m12_has_all_intro_stages_and_a_final_check():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain",
                                  "check")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m12_needs_a_radio_and_does_not_transmit():
    lesson = load_lesson_file(PACK)
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False


def test_m12_uses_the_rds_instrument_not_the_waterfall():
    lesson = load_lesson_file(PACK)
    assert lesson.uses_rds is True
    assert lesson.panels == ["rds"]


def test_m12_tunes_to_an_fm_station():
    lesson = load_lesson_file(PACK)
    assert lesson.tune is not None, "M12 must point redsea at an FM station"
    assert 88_000_000 <= lesson.tune["center_hz"] <= 108_000_000


def test_m12_starts_its_dial_on_a_real_channel_the_decoder_defaults_to():
    # The site's station comes from SIGINT101_RDS_HZ and rds.js moves the dial to it; before the
    # first answer the dial shows the pack's band, which must be the same real FM channel.
    center = load_lesson_file(PACK).tune["center_hz"]
    assert is_fm_channel(center)
    assert center == DEFAULT_RDS_HZ


def test_m12_predict_choices_are_well_formed_string_key_label():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M12 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        key = choice.get("key")
        label = choice.get("label")
        assert isinstance(key, str) and key, f"choice {choice!r} needs a non-empty string key"
        assert isinstance(label, str) and label, f"choice {choice!r} needs a non-empty string label"


def test_m12_never_says_a_phase_shift_holds_height_and_frequency_steady():
    lesson = load_lesson_file(PACK)
    texts = {"concept": lesson.concept, "verdict": lesson.verdict, **lesson.stages}
    claims = [f"{where}: {sentence}" for where, text in texts.items()
              for sentence in _sentences(text)
              if PHASE.search(sentence) and HELD_STEADY.search(sentence)]
    assert not claims, f"M12 still says a phase shift holds height and frequency steady: {claims}"


def test_m12_explain_says_the_waterfall_shows_the_energy_but_not_the_phase():
    # The waterfall paints one pixel per rtl_power bin, coloured by that bin's power (spectrum.py
    # SweepRow, waterfall.js drawRow): a PSK signal's energy shows, which phase each bit took never
    # does. "Invisible, every time" said a PSK signal never shows at all, against the explain's own
    # last line. The verdict above the explain carries the answer, so the explain needs no
    # "invisible" in any wording. One sentence must name the waterfall and the phase, and the
    # energy or the power without saying there is none; the wording around them stays free.
    explain = load_lesson_file(PACK).stages["explain"]
    assert "invisible" not in explain.lower(), "the explain must not call a PSK signal invisible"
    assert any("waterfall" in sentence and "phase" in sentence and ENERGY.search(sentence)
               and not NO_ENERGY.search(sentence) for sentence in _sentences(explain)), (
        "the explain must say, in one sentence, that a waterfall shows a PSK signal's energy (or "
        "power) and never its phase")


def test_m12_never_says_the_data_is_in_the_phase_and_not_the_height_or_frequency():
    lines = _learner_lines(load_lesson_file(PACK))
    claims = [f"{where}: {sentence}" for where, sentence in lines
              if ABOUT_PHASE.search(sentence) and (RULES_OUT_HEIGHT.search(sentence) or (
                  DATA_WORD.search(sentence) and HELD_STEADY.search(sentence)))]
    assert not claims, (
        f"M12 says the data is in the phase and not in the height or the frequency: {claims}")


def test_m12_gives_the_rds_rate_in_bits_never_as_phase_flips():
    lines = _learner_lines(load_lesson_file(PACK))
    flips = [f"{where}: {sentence}" for where, sentence in lines
             if any(not COUNTS_BITS.match(sentence, rate.end())
                    for rate in BIT_RATE.finditer(sentence))
             or ONE_FLIP_PER_BIT.search(sentence)]
    assert not flips, f"M12 gives RDS's bit rate as a rate of phase flips: {flips}"


def test_m12_teaches_energy_and_phase_before_the_new_radiotext_prediction():
    lesson = load_lesson_file(PACK)
    assert getattr(lesson, "visuals", {}) == {"frame": "phase-clock-hand"}
    frame = lesson.stages["frame"]
    for sentence in (
        "Picture a clock hand (above): two hands pointing opposite ways have equal length — "
        "equal energy — yet opposite phase.",
        "The FM block is the station's wide stripe on the waterfall; "
        "RadioText is the scrolling text RDS sends.",
    ):
        assert sentence in frame
    assert "a waterfall plots energy, never phase." in lesson.stages["demo"]
    assert lesson.stages["predict"] == (
        "Does the FM block change when the RadioText changes? Lock it in.")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("widens", "Widens with text"), ("same", "Stays the same"),
        ("brightens", "Brightens with text")]
    assert list(lesson.answer) == ["same"]
    assert lesson.stages["explain"].startswith("Stays the same.")
    assert lesson.verdict.startswith("Stays the same:")


def test_m12_try_and_observe_compare_the_same_station_or_use_the_worked_picture():
    lesson = load_lesson_file(PACK)
    assert lesson.stages["try"] == (
        "Tap Sweep FM for the FM block; the same button then reads Decode RDS. Tap it for program "
        "type and RadioText. No signal or decoder? Use the worked picture in Frame.")
    assert lesson.stages["observe"] == (
        "Compare the held FM block with the RDS card. What tool reads the text? "
        "If either view is empty, use the worked picture in Frame.")


def test_m12_renders_the_equal_energy_clock_hands_and_two_messages(tmp_path, monkeypatch):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 12, "frame")
    _picture(html, "frame", "phase-clock-hand", "equal energy", "opposite phase",
             "RadioText", "same FM")


@pytest.mark.parametrize("stage", ["demo", "try", "observe"])
def test_m12_instrument_pairs_the_card_and_waterfall_without_extra_page_keys(
    tmp_path, monkeypatch, stage,
):
    with _unit46_client(tmp_path, monkeypatch) as client:
        html = _lesson_page(client, 12, stage)
        rack = client.get("/operate/rds")
    assert rack.status_code == 200
    assert "data-rds-panel" in rack.text and "data-rds-mode-toggle" not in rack.text
    current = _view(html, stage)
    row = next((el for el in current.descendants() if "instrument__row--rds" in el.classes), None)
    assert row is not None, "RDS needs the paired instrument row"
    waterfall = _only(row, "data-rds-waterfall")
    rds = _only(row, "data-rds-panel")
    assert "instrument__row" in row.classes and waterfall in row.children and rds in row.children
    assert any(el.tag == "canvas" and "waterfall" in el.classes for el in waterfall.descendants())
    toggle = _only(current, "data-rds-mode-toggle")
    dial = next(el for el in current.descendants() if toggle in el.children)
    assert "tune" in dial.classes and "stage-foot" not in dial.classes
    assert toggle.tag == "button" and toggle.attrs["type"] == "button" and "btn" in toggle.classes
    assert toggle.attrs["data-mode"] == "rds" and toggle.attrs["aria-pressed"] == "false"
    assert _text(toggle) == "Sweep FM"
    assert _only(current, "data-nav", "prev").tag == "button"
    assert _only(current, "data-nav", "next").tag == "button"


class _PairedSweeper(_StubSweeper):
    target = None

    def retune(self, low, high, bin_size=None, *, target=None):
        super().retune(low, high, bin_size)
        self.target = target


@pytest.mark.parametrize("override", [True, False], ids=["configured", "default"])
def test_m12_dial_and_both_receiver_claims_use_one_station(tmp_path, monkeypatch, override):
    if override:
        monkeypatch.setenv("SIGINT101_RDS_HZ", str(NONDEFAULT_FM_HZ))
    else:
        monkeypatch.delenv("SIGINT101_RDS_HZ", raising=False)
    expected = NONDEFAULT_FM_HZ if override else DEFAULT_RDS_HZ
    assert is_fm_channel(expected)
    tuned = []

    def spawn(freq_hz, _device):
        tuned.append(freq_hz)
        return Child(("redsea",))

    decoder = RDSDecoder(spawn=spawn, which=lambda name: name, radio_present=lambda: True)
    sweeper = _PairedSweeper(_rows())
    with _unit46_client(tmp_path, monkeypatch, probe=_present, rds_factory=lambda: decoder,
                        sweeper_factory=lambda: sweeper) as client:
        html = _lesson_page(client, 12, "demo")
        assert client.post("/api/tuning?lesson_id=12").json()["tuned"]
        decoded = client.get("/api/rds")
        assert decoded.status_code == 200 and decoded.json()["freq_hz"] == expected
        assert tuned == [expected]
        assert decoder.running and not sweeper.running
        swept = client.get("/api/spectrum?limit=40")
        assert swept.status_code == 200
        assert sweeper.running and not decoder.running
    dial = _only(_view(html, "demo"), "data-rds-freq")
    assert _text(dial).replace(" ", "") == f"{expected / 1e6:.1f}MHz"
    assert swept.json()["center"] == expected
    tune = load_lesson_file(PACK).tune
    low, high, bin_hz = validate_target_span(expected, tune["span_hz"], tune["bin_hz"])
    assert (swept.json()["freq_low"], swept.json()["freq_high"], swept.json()["bin_size"]) == (
        low, high, bin_hz)
    # The default path must also exercise the missing paired display, not be a baseline-pass ID.
    _only(_view(html, "demo"), "data-rds-mode-toggle")


@pytest.mark.parametrize("radio_present", [False, True], ids=["no-sdr", "no-decoder"])
def test_m12_missing_receiver_surfaces_do_not_block_next_or_completion(
    tmp_path, monkeypatch, radio_present,
):
    def which(name):
        return None if name == "redsea" and radio_present else name

    with _unit46_client(
        tmp_path, monkeypatch, probe=_present if radio_present else _absent,
        rds_factory=lambda: RDSDecoder(radio_present=lambda: radio_present, which=which),
        sweeper_factory=lambda: Sweeper(radio_present=lambda: False),
    ) as client:
        html = _lesson_page(client, 12, "demo")
        for route in ("/api/rds", "/api/spectrum?limit=40"):
            reply = client.get(route)
            assert reply.status_code == 503 and not reply.json()["available"]
            assert reply.json()["reason"]
            if route == "/api/rds":
                assert ("redsea" if radio_present else "RTL-SDR") in reply.json()["reason"]
        assert "disabled" not in _only(_view(html, "demo"), "data-nav", "next").attrs
        check = _lesson_page(client, 12, "check")
        _complete_from_page(client, check, "check", 12)
    _only(_view(html, "demo"), "data-rds-mode-toggle")


class _RetuningSweeper(_PairedSweeper):
    """Paired sweeper stand-in that stops and clears old rows on retune, like Sweeper.retune."""

    def retune(self, low, high, bin_size=None, *, target=None):
        self.stop()
        super().retune(low, high, bin_size, target=target)
        self._rows.clear()


def test_m12_spectrum_waits_for_pending_lesson_tuning_instead_of_returning_old_band(
    tmp_path, monkeypatch,
):
    import threading
    import time

    monkeypatch.setenv("SIGINT101_RDS_HZ", str(NONDEFAULT_FM_HZ))
    assert is_fm_channel(NONDEFAULT_FM_HZ)
    sweeper = _RetuningSweeper(_rows())
    entered, release = threading.Event(), threading.Event()
    real_retune = sweeper.retune
    hold_next = {"armed": False}

    def slow_retune(*args, **kwargs):
        if hold_next["armed"]:
            hold_next["armed"] = False
            entered.set()
            assert release.wait(5.0), "held Lesson 12 retune was never released"
        return real_retune(*args, **kwargs)

    sweeper.retune = slow_retune

    with _unit46_client(tmp_path, monkeypatch, probe=_present,
                        sweeper_factory=lambda: sweeper) as client:
        # Leave the sweeper running on a previous lesson's band (Lesson 9 ISM).
        assert client.post("/api/tuning?lesson_id=9").json()["tuned"]
        prev = client.get("/api/spectrum?limit=40")
        assert prev.status_code == 200 and sweeper.running
        prev_center = prev.json()["center"]
        assert prev_center != NONDEFAULT_FM_HZ

        # Open Lesson 12 resumed at Try and hold its tuning restore while it is still pending.
        _lesson_page(client, 12, "try")
        hold_next["armed"] = True
        restore_out = {}
        restore_thread = threading.Thread(
            target=lambda: restore_out.setdefault("resp", client.post("/api/tuning?lesson_id=12")),
            daemon=True,
        )
        restore_thread.start()
        assert entered.wait(5.0)
        try:
            sweep_out = {}
            sweep_thread = threading.Thread(
                target=lambda: sweep_out.setdefault("resp", client.get("/api/spectrum?limit=40")),
                daemon=True,
            )
            sweep_thread.start()
            time.sleep(0.15)
            assert sweep_thread.is_alive(), (
                "GET /api/spectrum returned the previous lesson's band while tuning was pending: "
                f"{sweep_out.get('resp') and sweep_out['resp'].json()}"
            )
            release.set()
            restore_thread.join(5.0)
            sweep_thread.join(5.0)
        finally:
            release.set()
            restore_thread.join(5.0)

        assert not restore_thread.is_alive() and not sweep_thread.is_alive()
        assert restore_out["resp"].status_code == 200 and restore_out["resp"].json()["tuned"]
        swept = sweep_out["resp"]
        assert swept.status_code == 200
        assert swept.json()["center"] == NONDEFAULT_FM_HZ
        tune = load_lesson_file(PACK).tune
        low, high, bin_hz = validate_target_span(NONDEFAULT_FM_HZ, tune["span_hz"], tune["bin_hz"])
        assert (swept.json()["freq_low"], swept.json()["freq_high"], swept.json()["bin_size"]) == (
            low, high, bin_hz)
        assert sweeper.running


def test_m12_spectrum_refuses_while_lesson_tuning_remains_pending(tmp_path, monkeypatch):
    import threading

    from sigint101 import radio_control

    monkeypatch.setattr(radio_control, "TUNING_WAIT_S", 0.2)
    monkeypatch.setenv("SIGINT101_RDS_HZ", str(NONDEFAULT_FM_HZ))
    assert is_fm_channel(NONDEFAULT_FM_HZ)
    sweeper = _RetuningSweeper(_rows())
    entered, release = threading.Event(), threading.Event()
    real_retune = sweeper.retune
    hold_next = {"armed": False}

    def slow_retune(*args, **kwargs):
        if hold_next["armed"]:
            hold_next["armed"] = False
            entered.set()
            assert release.wait(5.0), "held Lesson 12 retune was never released"
        return real_retune(*args, **kwargs)

    sweeper.retune = slow_retune

    with _unit46_client(tmp_path, monkeypatch, probe=_present,
                        sweeper_factory=lambda: sweeper) as client:
        assert client.post("/api/tuning?lesson_id=9").json()["tuned"]
        prev = client.get("/api/spectrum?limit=40")
        assert prev.status_code == 200 and sweeper.running
        assert prev.json()["center"] != NONDEFAULT_FM_HZ

        _lesson_page(client, 12, "try")
        hold_next["armed"] = True
        restore_out = {}
        restore_thread = threading.Thread(
            target=lambda: restore_out.setdefault("resp", client.post("/api/tuning?lesson_id=12")),
            daemon=True,
        )
        restore_thread.start()
        assert entered.wait(5.0)
        try:
            busy = client.get("/api/spectrum?limit=40")
            assert busy.status_code == 503, (
                "GET /api/spectrum returned HTTP 200 with the previous band while tuning was held: "
                f"{busy.json()}"
            )
            assert busy.json()["available"] is False
            assert busy.json()["reason"] == radio_control.TUNING_REASON
            assert busy.json()["rows"] == []
        finally:
            release.set()
            restore_thread.join(5.0)

        assert not restore_thread.is_alive()
        assert restore_out["resp"].status_code == 200 and restore_out["resp"].json()["tuned"]
        after = client.get("/api/spectrum?limit=40")
        assert after.status_code == 200
        assert after.json()["center"] == NONDEFAULT_FM_HZ


@pytest.fixture
def m12_pending_restore(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    monkeypatch.setenv("SIGINT101_RDS_HZ", str(NONDEFAULT_FM_HZ))
    sweeper = _RetuningSweeper(_rows())
    retuning, release = Event(), Event()
    retune = sweeper.retune

    def held_retune(*args, **kwargs):
        retuning.set()
        assert release.wait(10), "the test did not release the lesson's restore"
        return retune(*args, **kwargs)

    fixture = _unit46_client(tmp_path, monkeypatch, probe=_present,
                             sweeper_factory=lambda: sweeper)
    with fixture as client, ThreadPoolExecutor(2) as requests:
        running = client.get("/api/spectrum?limit=40")
        assert running.status_code == 200 and sweeper.running
        assert running.json()["rows"] and running.json()["center"] != NONDEFAULT_FM_HZ
        _lesson_page(client, 12, "try")
        sweeper.retune = held_retune
        restore = requests.submit(client.post, "/api/tuning?lesson_id=12")
        try:
            assert retuning.wait(5), "the restore never reached the running sweeper"
            assert client.get("/api/tuning").json()["restoring"] and sweeper.running
            yield client, requests, release, running.json()
        finally:
            release.set()
            tuned = restore.result(timeout=5)
            assert tuned.status_code == 200 and tuned.json()["tuned"]


def test_rack_spectrum_keeps_running_rows_after_leaving_a_lesson_with_tuning_pending(
    m12_pending_restore,
):
    client, _, _, running = m12_pending_restore
    assert client.get("/").status_code == 200
    rack = client.get("/operate/waterfall")
    assert rack.status_code == 200 and 'data-instrument="waterfall"' in rack.text
    assert "lesson-tuning.js" not in rack.text

    # A same-origin fetch sends the rack's page URL, not a lesson id.
    sweep = client.get("/api/spectrum?limit=40", headers={"Referer": str(rack.url)})
    assert sweep.status_code == 200, sweep.json()
    assert sweep.json()["center"] == running["center"]
    assert sweep.json()["rows"] == running["rows"]
    assert client.get("/api/tuning").json()["restoring"]


@pytest.mark.parametrize("key", [
    pytest.param("clock", id="clock-keeps-running-rows"),
    pytest.param("health", id="health-keeps-running-rows"),
])
def test_rack_spectrum_views_read_running_sweep_during_pending_lesson_restore(
    m12_pending_restore, key,
):
    client, _, _, running = m12_pending_restore
    assert client.get("/").status_code == 200
    rack = client.get(f"/operate/{key}")
    assert rack.status_code == 200 and f'data-instrument="{key}"' in rack.text
    assert "lesson-tuning.js" not in rack.text

    sweep = client.get("/api/spectrum?limit=40", headers={"Referer": str(rack.url)})
    assert sweep.status_code == 200, sweep.json()
    assert sweep.json()["center"] == running["center"]
    assert sweep.json()["rows"] == running["rows"]
    assert client.get("/api/tuning").json()["restoring"]


def test_m12_spectrum_enters_tuning_wait_before_returning_restored_band(
    m12_pending_restore, monkeypatch,
):
    from threading import Event

    client, requests, release, _ = m12_pending_restore
    gate = client.app.state.tuning_gate
    wait_idle = gate.wait_idle
    waiter_entered, reached_wait_or_replied = Event(), Event()

    def observe_wait(*args, **kwargs):
        waiter_entered.set()
        reached_wait_or_replied.set()
        return wait_idle(*args, **kwargs)

    monkeypatch.setattr(gate, "wait_idle", observe_wait)
    poll = requests.submit(client.get, "/api/spectrum?limit=40",
                           headers={"Referer": str(client.base_url.join("/lesson/12"))})
    poll.add_done_callback(lambda _: reached_wait_or_replied.set())
    assert reached_wait_or_replied.wait(5), "the spectrum poll never reached the console"
    assert waiter_entered.is_set(), "the spectrum poll replied without waiting for lesson tuning"

    release.set()
    reply = poll.result(timeout=5)
    assert reply.status_code == 200
    assert reply.json()["center"] == NONDEFAULT_FM_HZ
