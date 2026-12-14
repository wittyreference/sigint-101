# ABOUTME: Tests the M27 "The Coded Voice" pack loads as a valid six-stage intro — id 27, the dmr
# ABOUTME: instrument on the UHF digital-voice band, and the IDs-always/voice-sometimes answer.

from pathlib import Path

from sigint101.lessons import REQUIRED_STAGES, load_lesson_file
from tests.test_lesson_m13 import assert_pack_remainder, assert_stage_copy

PACK = (Path(__file__).resolve().parent.parent / "lesson_packs" / "27-digital-voice.yaml")


def test_m27_pack_is_a_valid_intro_lesson():
    lesson = load_lesson_file(PACK)
    assert lesson.type == "intro"
    assert lesson.id == 27
    assert lesson.slug == "digital-voice"


def test_m27_has_all_six_intro_stages_non_empty():
    lesson = load_lesson_file(PACK)
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages[stage].strip(), f"stage {stage!r} must carry real teaching text"


def test_m27_uses_the_dmr_instrument_on_the_uhf_band():
    lesson = load_lesson_file(PACK)
    assert lesson.uses_dmr is True
    assert lesson.panels == ["dmr"]
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False
    assert lesson.tune is not None
    assert lesson.tune["center_hz"] == 450_000_000


def test_m27_offers_the_ids_always_voice_sometimes_answer():
    lesson = load_lesson_file(PACK)
    assert lesson.choices, "M27 must offer keyboard-free predict choices"
    for choice in lesson.choices:
        assert isinstance(choice.get("key"), str) and choice["key"]
        assert isinstance(choice.get("label"), str) and choice["label"]
    # The shared group and distinct source IDs identify two senders despite encryption.
    keys = {c["key"] for c in lesson.choices}
    assert "one-group-two-radios" in keys
    assert keys.isdisjoint({"always-voice", "ids-voice-sometimes", "nothing"})


def test_m27_explains_the_vocoder_and_encryption_in_the_reveal():
    """The explain stage (past the predict gate) names why a busy channel can decode no speech."""
    lesson = load_lesson_file(PACK)
    assert "explain" in lesson.sealed_stages
    reveal = lesson.stages["explain"].lower()
    assert "vocoder" in reveal
    assert "encrypt" in reveal


M27_CHOICES = (
    ("one-group-two-radios", "Same group, two senders"),
    ("two-groups-one-radio", "Two groups, one sender"),
    ("one-group-one-radio", "Same group, one sender"),
)
M27_FRAME = (
    "All unit long you turned energy into meaning — a plane's position, a ham's packet, a "
    "pager's line, an aircraft's typed note. One kind of meaning is still missing: a human voice. "
    "Back in the modulation lessons an FM voice was easy — demodulate, and you simply hear it. "
    "Tonight the voice is harder, because the radios that carry it went digital. DMR runs "
    "business and amateur radio. P25 runs public safety. Both turn speech into a bitstream "
    "before it ever leaves the antenna. You cannot just listen to it. You have to decode it."
)


def test_m27_loaded_copy_teaches_the_two_encrypted_calls_case():
    lesson = load_lesson_file(PACK)
    assert lesson.id == 27 and lesson.hardware == ["rtl-sdr"]
    assert lesson.predict_kind == "knowledge"
    assert_stage_copy(lesson, {
        "frame": (
            f"{M27_FRAME} A talkgroup ID names the set of radios a call goes to. A source ID "
            "names the radio that sent it. An encryption key unlocks scrambled voice."
        ),
        "demo": (
            "Watch — hands off. The decoder program DSD-FME reads IDs; a vocoder, or speech "
            "codec, packs speech. In the worked log both headers are readable, one voice is "
            "encrypted."
        ),
        "try": (
            "Look for talkgroup and source IDs in the live log. A quiet channel is normal; "
            "the demo's worked log showed both fields."
        ),
        "predict": (
            "Two P25 rows show the same talkgroup ID and different source IDs. Both voices "
            "are encrypted. What do the readable IDs tell you?"
        ),
        "observe": (
            "In the predict's case, one group, two radios: both IDs stayed readable while the "
            "voice did not. What does a readable header leave unsaid?"
        ),
        "explain": (
            "One group, two radios. Every call sends its talkgroup and source IDs where the "
            "network can read them, to connect the call. Voice is compressed by a vocoder (a "
            "speech codec); on an encrypted DMR or P25 talkgroup (DMR privacy modes, P25 DES or "
            "AES) a key locks only that voice, so IDs keep scrolling while the vocoder gives "
            "silence or garble. A readable header alone does not tell you what was said, and "
            "the live call log shows only the fields the decoder reports. Takeaway: digital "
            "voice adds stages: demodulate, frame, de-interleave, vocoder."
        ),
    })
    assert tuple((chip["key"], chip["label"]) for chip in lesson.choices) == M27_CHOICES
    assert lesson.answer == ("one-group-two-radios",)
    assert lesson.verdict == (
        "One group, two radios: IDs stay readable on every call, so a shared group with "
        "different sources is two radios in one conversation."
    )
    assert_pack_remainder(
        PACK, "c3774f8b6fed4346245b8162946417b61b8ce1fa2952c76571c6daf03494f5ff",
        stages=REQUIRED_STAGES["intro"], fields={"choices", "answer", "verdict"},
    )
