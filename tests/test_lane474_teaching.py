# ABOUTME: Pins the exact teaching, Predict cases and Explain openers for lane 474.
# ABOUTME: Uses the loaded packs to check teaching order within and across lessons.

from dataclasses import dataclass
from pathlib import Path

import pytest

from sigint101.lessons import load_lessons

PACK_DIR = Path(__file__).resolve().parents[1] / "lesson_packs"


@dataclass(frozen=True)
class Item:
    pack: int
    teaching: tuple[tuple[int, str, str], ...]
    stem: str
    choices: tuple[tuple[str, str], ...] = ()
    answer: tuple[str, ...] = ()
    verdict: str | None = None
    opener: str | None = None


ITEMS = {
    "L49": Item(
        pack=49,
        teaching=(
            (49, "frame", "The HackRF is the kit's radio: it picks up signals."),
            (49, "frame", "The Recon is a separate unit with its own antenna and its own radio."),
            (49, "try", "The Recon takes no part: this screen belongs to the kit."),
        ),
        stem=(
            "Imagine the Recon is switched off in its bag. The kit's sliding metal rod is out "
            "and you open Receive on the kit. Can the kit still pick up a station?"
        ),
        choices=(("needs-recon", "No, it needs the Recon"), ("works-alone", "Yes, it works alone"),
                 ("cable-only", "Only with a cable")),
        answer=("works-alone",),
        verdict=(
            "Yes, it works alone: the HackRF inside the kit is its own radio and needs no Recon."
        ),
        opener="Yes, it works alone. The HackRF is the radio.",
    ),
    "L50": Item(
        pack=50,
        teaching=(
            (50, "frame", "The kit's FM listening app, WFM, turns the one station you tune into "
             "sound. A waterfall shows power; it plays no sound."),
            (50, "try", "Then open Receive, Audio, WFM and listen."),
        ),
        stem=(
            "Two stations draw equal stripes, at 96.3 and 101.5 MHz. You tune the kit's "
            "listening app to 96.3 MHz. What do you hear?"
        ),
        choices=(("mixed", "Both mixed together"), ("silence", "Silence, stripes equal"),
                 ("one", "Just the 96.3 one")),
        answer=("one",),
        verdict="Just the 96.3 one: the listening app turns one tuned signal into sound.",
        opener="Just the 96.3 one.",
    ),
    "L54": Item(
        pack=54,
        teaching=(
            (54, "frame", "Here you compare three jobs. Host mode, also called HackRF mode, lets "
             "a computer use the kit's receiver while its installed software stays as it is. "
             "A firmware update rewrites the kit's built-in software. Transmit sends."),
            (54, "demo", "Receive is the kit listening on its own. HackRF starts host mode: "
             "desktop software then runs the receiver over a USB data cable."),
            (54, "try", "Read the version you saw in the PortaPack's corner at startup."),
        ),
        stem=(
            "On Monday a laptop tunes the kit in host mode over USB. On Tuesday you power the "
            "kit off and on. Which firmware version appears at startup?"
        ),
        choices=(("unchanged", "The same one"), ("updated", "A newer one"),
                 ("blank", "None shown")),
        answer=("unchanged",),
        verdict=(
            "The same firmware version. Host mode lets a computer use the receiver without "
            "rewriting the installed software."
        ),
        opener="The same firmware version appears at startup.",
    ),
    "L58": Item(
        pack=58,
        teaching=(
            (58, "predict", "In the US broadcast FM band, each channel gets 200\u00a0kHz."),
            (58, "predict", "The first two channel centers are 162.400 and 162.425\u00a0MHz."),
            (58, "predict", "The width of a stripe, also called a trace, is the distance "
             "between its edges."),
        ),
        stem=(
            "On the same kHz scale, how wide would you expect a Weather Radio stripe to look "
            "beside a 200\u00a0kHz broadcast FM channel?"
        ),
    ),
    "L59": Item(
        pack=59,
        teaching=(
            (59, "frame", "Download reads the radio's current channels and settings into the "
             "app. Save that, untouched, as an .img backup before any edit: it is your way back. "
             "Uploading is Download in reverse: it writes a saved .img from the app back into "
             "the radio."),
            (59, "try", "Uploading an edited copy puts the edit on the radio. "
             "Think about how to keep your current settings."),
        ),
        stem=(
            "An edit you uploaded left one radio's squelch wrong. You still hold the untouched "
            ".img backup saved before the edit. Which step restores the old settings? Lock it in."
        ),
        choices=(("download-again", "Download the radio again"),
                 ("reset-all", "Reset to factory settings"), ("upload-img", "Upload that file")),
        answer=("upload-img",),
        verdict=(
            "Upload that file: the untouched .img backup, saved before any edit, holds your "
            "radio's old channels and settings."
        ),
        opener="Upload that file: it is the .img you downloaded and saved before any edit.",
    ),
    "L60": Item(
        pack=60,
        teaching=(
            (59, "frame", "Each channel also has Tone columns. A receive tone filter, such as "
             "a CTCSS tone of 100 Hz, keeps the speaker quiet until a signal carries that tone. "
             "Worked example: with an 88.5 Hz receive tone, a radio stays silent for a toneless "
             "signal and opens for one carrying 88.5 Hz."),
        ),
        stem=(
            "Radio A expects a 100 Hz receive tone. Radio B sends on A's frequency with a "
            "100 Hz tone, C with a 123 Hz tone, D with none. Whose signal opens A's speaker? "
            "Lock it in."
        ),
        choices=(("all-three", "Radios B, C and D"), ("only-b", "Only radio B"),
                 ("none", "None of them")),
        answer=("only-b",),
        verdict=(
            "Only radio B: the receive tone filter mutes the speaker for any signal without "
            "the expected tone."
        ),
        opener=(
            "Only radio B. Worked example: Radio A expects an R-CTCS tone of 100 Hz. Radio B "
            "sends T-CTCS 100 Hz, so A opens its speaker. C sends 123 Hz and D sends no tone, "
            "so A mutes for both: the tone is missing or wrong."
        ),
    ),
    "L61": Item(
        pack=61,
        teaching=(
            (61, "frame", "A strong signal right at the antenna can push the receiver past its "
             "limit, spreading false copies and wide smears across a sweep. Distance weakens "
             "that signal."),
        ),
        stem=(
            "Imagine you key the same handheld twice on 146.520 MHz: once right beside the "
            "Recon's SDR antenna, once across the room. Which key-up is more likely to smear the "
            "sweep? Lock it in."
        ),
        choices=(("near", "The nearer one"), ("far", "The farther one"), ("same", "Both the same")),
        answer=("near",),
        verdict=(
            "The nearer one: a strong nearby signal can overload the receiver and smear the sweep."
        ),
        opener="The nearer one.",
    ),
    "L65": Item(
        pack=65,
        teaching=(
            (65, "frame", "Rayhunter's SIM-dependent checks need a seated SIM card, "
             "not a paid plan."),
        ),
        stem=(
            "Orbic P has a seated SIM card with no paid plan. Orbic Q has an empty SIM slot. "
            "Orbic R has a seated card with a paid plan. Which can run Rayhunter's SIM-dependent "
            "checks? Lock it in."
        ),
        choices=(("only-paid", "Only R, the paid one"), ("p-and-r", "Both P and R"),
                 ("all-three", "P, Q and R alike")),
        answer=("p-and-r",),
        verdict=(
            "Both P and R: a seated SIM card lets the modem talk to cell towers, and no paid data "
            "plan is needed."
        ),
        opener="Both P and R.",
    ),
    "L67": Item(
        pack=67,
        teaching=(
            (67, "frame", "The Orbic's modem is 4G LTE, so it hears only 4G tower messages. A 5G "
             "standalone tower uses 5G with no 4G. Its messages are in a form that modem cannot "
             "join or read, so Rayhunter has no such messages to examine there and the status "
             "line stays as it is."),
        ),
        stem=(
            "The Orbic records all evening with a green line, but a fake tower nearby speaks "
            "only 5G standalone. What does the green line tell you? Lock it in."
        ),
        choices=(("nothing-either", "Nothing either way"), ("no-fake", "No fake tower is near"),
                 ("harmless", "The tower is harmless")),
        answer=("nothing-either",),
        verdict=(
            "Nothing either way: the 4G Orbic cannot observe 5G standalone traffic, so a green "
            "line proves no absence."
        ),
        opener="Nothing either way.",
    ),
    "L68": Item(
        pack=68,
        teaching=((66, "demo", "It never uses the Recon's SDR."),),
        stem=(
            "The APRS decoder is holding the Recon's SDR. You open the Rayhunter panel and let "
            "it poll. What happens to the decoder? Lock it in."
        ),
        choices=(("sdr-paused", "It loses the SDR"), ("sdr-free", "It keeps running"),
                 ("sdr-retunes", "It retunes to 4G")),
        answer=("sdr-free",),
        verdict=(
            "It keeps running: Rayhunter runs on the Orbic over Wi-Fi and leaves the built-in "
            "SDR free."
        ),
        opener="It keeps running, and the Recon still receives other signals.",
    ),
    "L19": Item(
        pack=39,
        teaching=(
            (39, "frame", "Each entry is an access point's own announcement of itself: its band, "
             "channel, name and security. An access point counts as open when it announces no "
             "security at all. The panel lists only these announcements, never what devices "
             "send."),
        ),
        stem=(
            "One network on the list is open, one is locked with a password. Which one's traffic "
            "does this panel show? Lock it in."
        ),
        choices=(("everything", "The open one"), ("envelope-only", "Neither one"),
                 ("nothing", "The locked one")),
        answer=("envelope-only",),
        verdict=(
            "Neither one. A row counts access points for one band and channel and never shows "
            "what people send."
        ),
        opener="Neither one: metadata only, never payload.",
    ),
    "L28": Item(
        pack=25,
        teaching=(
            (25, "demo", "The worked strip marks the VIS header: it opens a transmission and "
             "names the picture format."),
        ),
        stem=(
            "You join a pass halfway. Line sync is clear, but the decoder cannot tell which "
            "picture format to expect. Which cue did you miss? Lock it in."
        ),
    ),
}


@pytest.fixture(scope="module")
def packs():
    return load_lessons(PACK_DIR)


@pytest.mark.parametrize("item_id", ITEMS)
def test_added_teaching_precedes_the_predict(packs, item_id):
    item = ITEMS[item_id]
    assert item.pack in packs and "predict" in packs[item.pack].stage_order
    for pack_id, stage, text in item.teaching:
        assert pack_id in packs
        lesson = packs[pack_id]
        assert stage in lesson.stage_order
        if stage == "predict" and pack_id == item.pack:
            question, = (s for s in lesson.screens if s.kind == "question")
            assert any(s.step == stage and s.kind == "text" and s.number < question.number
                       and text in s.text for s in lesson.screens)
            continue
        assert stage not in {"predict", "observe", "explain"}
        if pack_id == item.pack:
            assert lesson.stage_order.index(stage) < lesson.stage_order.index("predict")
        else:
            assert pack_id < item.pack
        assert text in lesson.stages[stage], (item_id, pack_id, stage, text, lesson.stages[stage])


@pytest.mark.parametrize("item_id", ITEMS)
def test_new_predict_matches_exact_values(packs, item_id):
    item = ITEMS[item_id]
    assert item.pack in packs and "predict" in packs[item.pack].stage_order
    lesson = packs[item.pack]
    assert lesson.predict_prompt == item.stem
    if item.choices:
        assert tuple((choice["key"], choice["label"]) for choice in lesson.choices) == item.choices
        assert lesson.answer == item.answer
        assert lesson.verdict == item.verdict
    if item_id == "L28":
        assert "VIS" not in lesson.stages["predict"]


@pytest.mark.parametrize("item_id", [item_id for item_id, item in ITEMS.items() if item.opener])
def test_explain_opens_with_the_answer(packs, item_id):
    item = ITEMS[item_id]
    assert item.pack in packs and "explain" in packs[item.pack].stage_order
    assert packs[item.pack].stages["explain"].startswith(item.opener)
