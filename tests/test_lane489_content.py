# ABOUTME: Pins the specified lesson transitions, kit handoffs and README introduction.
# ABOUTME: Checks the loaded stage copy without opening devices or running the shown commands.

from pathlib import Path

import pytest

from sigint101.lessons import load_lessons

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def lessons():
    return load_lessons(ROOT / "lesson_packs")


@pytest.mark.parametrize(
    ("lesson_id", "stage", "expected", "previous"),
    [
        pytest.param(
            40, "operate",
            "No command above? Run ISM once in the rack. Note the command and these steps, then "
            "exit SIGINT 101 from Home and open Terminal. On the physical keyboard, run "
            "systemctl --user stop sigint101, then the sensor command shown above. After a chirp "
            "or a quiet minute, press Ctrl-C. Run systemctl --user restart sigint101 and reopen "
            "SIGINT 101.",
            "Exit SIGINT 101 from Home. Open Terminal from the desktop menu. On the physical "
            "keyboard, free the radio with systemctl --user stop sigint101. Run the sensor command "
            "shown above. Wait for a sensor to chirp, then press Ctrl-C. Run systemctl --user "
            "restart sigint101 and reopen SIGINT 101 from the desktop.",
            id="01-l40-operate",
        ),
        pytest.param(
            40, "explain",
            "Follow the operate steps to hand the dongle back. This frees only the Recon's SDR; "
            "kit with its own radio keeps running, and later units hand it to you. In the field, "
            "start kit that records or searches on its own battery first, check a known station "
            "before trusting a quiet band, then give the SDR to one decoder at a time. Tap "
            "Complete lesson",
            "Follow the operate steps to hand the dongle back. Tap Complete lesson",
            id="02-l40-explain",
        ),
        pytest.param(
            76, "explain",
            "if it has one. On a field walk, start the Orbic recording and this handheld first, "
            "check a known station on the Recon, then compare with the PortaPack or the Marauder "
            "board, noting each reading's time and source. Takeaway:",
            "if it has one. Takeaway:",
            id="03-l76-explain",
        ),
        pytest.param(
            51, "observe",
            "Selecting C16 opens Replay, the kit's send app.",
            "Selecting C16 opens Replay.",
            id="04-l51-observe",
        ),
        pytest.param(
            39, "frame",
            'The decode lessons read signals off the SDR. Tonight the SDR rests: like "The '
            'Envelope Only," this lesson reads only the outside of the traffic. '
            "The device keeps a list",
            None,
            id="05-l39-frame",
        ),
        pytest.param(
            20, "frame",
            "Tonight, comrade, we lift the lid on the SDR. "
            "So far you mostly worked it from outside.",
            "Tonight, comrade, we lift the lid. So far you mostly worked the radio from outside.",
            id="06-l20-frame",
        ),
        pytest.param(
            24, "frame",
            "The watcher lessons asked who might be listening. Back to reading what a signal "
            "carries: tonight, comrade, the radio looks up.",
            "Tonight, comrade, the radio looks up.",
            id="07-l24-frame",
        ),
        pytest.param(
            6, "frame",
            "You set the gain and checked the clock; now the antenna in front of them. "
            "Tonight, comrade, meet wavelength,",
            None,
            id="08-l06-frame",
        ),
        pytest.param(
            65, "observe",
            'Read the status line "Catch the Catcher" showed as a recording.',
            "Read the status line.",
            id="09-l65-observe",
        ),
        pytest.param(
            73, "frame",
            'Comrade, pick up the handheld. "The Camera\'s Fingerprint" showed a recorded Flock '
            "match; this handheld looks for that kind of clue on its own.",
            None,
            id="10-l73-frame",
        ),
        pytest.param(
            52, "explain",
            "Each radio hears through its own antenna. The ANT500 is rated only to 1 GHz, below "
            "ADS-B's 1090 MHz, so the Recon's scope can stay empty while the kit lists aircraft.",
            None,
            id="11-l52-explain",
        ),
    ],
)
def test_lane489_lesson_copy(lessons, lesson_id, stage, expected, previous):
    actual = lessons[lesson_id].stages[stage]
    assert expected in actual and (previous is None or previous not in actual)


def test_lane489_readme_intro():
    opening = (ROOT / "README.md").read_text(encoding="utf-8").split("\n\nStatus:", 1)[0]
    actual = " ".join(opening.split())
    expected = (
        "A touch-screen, learn-by-doing course that takes a newcomer to radio to competent "
        "signals-intelligence fundamentals, running on the Recon and its kit, with your own "
        "Flipper Zero (not shipped). The console *is* the curriculum: lessons use the Recon's "
        "radios, recordings and worked examples to read the spectrum, tell modulations apart, "
        "tune an antenna, and decode real signals. Later units hand you the kit's other radios. "
        "The course never turns transmit on; the lessons that send show you how."
    )
    previous = (
        "A touch-screen, learn-by-doing course that takes a complete beginner to competent "
        "signals-intelligence fundamentals, running on the Recon paired with your own Flipper "
        "Zero (not shipped). The console *is* the curriculum: each lesson drives the device's "
        "real radios — read the spectrum, tell modulations apart, tune an antenna, and decode "
        "real signals — then transmit once you're ready."
    )
    assert expected in actual and previous not in actual
