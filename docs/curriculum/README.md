# Curriculum map

This directory holds the curriculum reference data for SIGINT 101 alongside this prose map of
the course. The source of truth for unit order and display numbering is `sigint101/units.py`;
the source of truth for what each lesson teaches is its pack in `lesson_packs/*.yaml`.

SIGINT 101 currently ships 54 built lessons across 15 units (`U1`–`U15`, `L1`–`L54`). Display
tiles number units and built lessons contiguously in teaching order. Underlying unit IDs
(`1`, `3`–`16`; unit ID 2 is retired) and pack IDs (`1`–`4`, `6`–`80`; pack ID 5 is retired)
remain the stable keys used in filenames, URLs, and saved progress. Planned lesson slots without
a pack on disk simply stay hidden on the home grid rather than showing locks, and lessons with
missing hardware or quiet bands warn without blocking the learner. The course never turns
transmit on; the few lessons that transmit show the learner how to do so themselves.

## Units in teaching order

| Unit | Lessons | Built / planned | Builds toward |
| --- | --- | --- | --- |
| U1 — Instrument | L1–L4 | 4 / 4 | Read the waterfall, manage gain and SNR, catch a deaf radio against a baseline, and measure ppm frequency error. |
| U2 — Antennas | L5–L6 | 2 / 2 | Match antenna length to wavelength and polarization tilt to the wave before reaching for gain. |
| U3 — Modulation | L7–L11 | 5 / 5 | Tell AM, FM, OOK, FSK, LoRa chirps, and PSK (FM RDS) apart, moving from eye-readable shapes to decoders. |
| U4 — Decode | L12–L18 | 7 / 7 | Turn received signals into structured meaning across air, amateur, pager, marine, digital voice, and Wi-Fi metadata. |
| U5 — Under the Hood | L19–L22 | 4 / 4 | Trace the SDR path from front-end amplifier and mixer through I/Q sampling, Nyquist, and the FFT to every pixel. |
| U6 — Counter-Surveillance | L23–L25 | 3 / 3 | Read recorded ALPR and fake-tower clues passively while separating a warning from proof. |
| U7 — Images | L26–L27 | 2 / 2 | Decode still images sent as analog audio tones from weather satellites (APT) and voice channels (SSTV). |
| U8 — Mesh | L28 | 1 / 1 | Move from LoRa chirps to multi-hop Meshtastic text on the Recon's built-in LoRa radio. |
| U9 — Flipper | L29 | 1 / 10 | Distinguish the learner's own Flipper Zero from the kit's Marauder Wi-Fi board using a recording on the Recon. |
| U10 — Field | L30 | 1 / 1 | Step out of the console to run a real rack decoder in Terminal and share the Recon's single SDR cleanly. |
| U11 — Cardputer | L31–L33 | 3 / 8 | Use the Cardputer and its LoRa cap as a second Meshtastic radio and verify receipt on the Recon. |
| U12 — PortaPack | L34–L39 | 6 / 8 | Operate the HackRF + PortaPack standalone, capture I/Q, compare decodes with the Recon, and distinguish host mode, updates, and replay. |
| U13 — Baofeng Handhelds | L40–L45 | 6 / 8 | Listen on weather and simplex channels, program a shared channel plan with CHIRP-next, and use handhelds beside the Recon. |
| U14 — Orbic + Rayhunter | L46–L50 | 5 / 8 | Run Rayhunter on the Orbic hotspot, read its web page and heuristic results, mirror status on the Recon, and check versions. |
| U15 — Flock-You Handheld | L51–L54 | 4 / 8 | Read standalone handheld detector alerts, compare them with the Recon's Wi-Fi monitor, and record match reasons. |

## Core Recon track (U1–U9)

The first nine units keep the learner inside the SIGINT 101 console, building fundamentals on
the Recon's built-in RTL-SDR, built-in LoRa radio, recordings, and worked examples.

**U1 Instrument (L1–L4)** establishes measurement habits before any protocol decoding. Learners
read frequency, time, and power on the FM waterfall (L1), separate signal-to-noise ratio from
front-end overload (L2), save a known-good baseline so a deaf receiver is not mistaken for a
quiet band (L3), and measure clock and tuning offset in parts per million (L4). **U2 Antennas
(L5–L6)** moves upstream of gain and tuning to wavelength, quarter-wave sizing on the ANT500
telescopic whip beside the fitted LoRa whip (L5), and polarization tilt (L6).

**U3 Modulation (L7–L11)** teaches how carriers carry information: height versus pitch in
airband AM and broadcast FM (L7), on-off keying bursts (L8), two-tone frequency-shift keying
that calls for a decoder (L9), LoRa spread-spectrum chirps that decode below the noise floor
(L10), and phase-shift keying read from FM RDS subcarriers (L11).

**U4 Decode (L12–L18)** turns those shapes into readable data: aircraft positions on a worked
ADS-B traffic scope because 1090 MHz sits above the ANT500's rated range (L12), amateur APRS
packets (L13), POCSAG pager framing with message text withheld at parse time by design (L14),
ACARS airline text (L15), marine AIS ship rosters (L16), digital voice signaling and vocoders
on DMR and P25 (L17), and a cached Wi-Fi broadcast survey that stops at access-point metadata
without using the SDR (L18).

**U5 Under the Hood (L19–L22)** opens the receiver the learner has been operating: the first
front-end amplifier (L19), mixing and downconversion (L20), I and Q sample streams (L21), and
sampling, Nyquist, and the FFT that produce each waterfall pixel (L22).

**U6 Counter-Surveillance (L23–L25)** turns passive listening toward leaked signatures from
ALPR cameras and cell-site simulators (L23), then practices reading a recorded Flock Wi-Fi
monitor match (L24) and a recorded Rayhunter status line (L25) on the Recon so evidence labels
and false-alarm limits are clear before handling the standalone devices later. **U7 Images
(L26–L27)** decodes analog pictures from a labeled NOAA-19 APT recording (NOAA ended APT in
August 2025; live 137 MHz passes are Meteor-M LRPT) (L26) and from SSTV audio tones (L27).
**U8 Mesh (L28)** layers Meshtastic multi-hop text onto the Recon's LoRa radio and shows how
the learner enables transmit in Terminal when ready. **U9 Flipper (L29)** introduces the
learner's own Flipper Zero and the kit's Marauder Wi-Fi board from a recording; nine further
capability slots are planned in `sigint101/units.py` and will appear as packs are built.

## Why Field sits where it does (U10)

**U10 Field (L30, pack 40 — *Leave the Garden*)** sits at the hinge between the Recon-centered
units (U1–U9, L1–L29) and the five hardware hand-over units (U11–U15, L31–L54; pack IDs 41–80).
Up through U9, every live panel is managed by the course server inside the kiosk. In L30, the
learner exits SIGINT 101, stops the course service to release the Recon's single RTL-SDR
dongle, runs the rack's real ISM sensor command from L9 directly in Terminal, sees why a second
program holding the dongle leaves the rack panel `STOPPED` rather than quietly listening, and
restarts the server to hand the SDR back.

Placing Field here does two jobs at once. First, it completes the Recon SDR arc by proving the
learner can run the underlying command-line tools outside the course. Second, as L30 explains,
stopping the console frees only the Recon's built-in SDR; kit pieces with their own radios keep
running independently. That sets up the multi-radio workflow used across U11–U15: start
battery-powered recorders and detectors first, check a known station before trusting a quiet
band, and give the Recon's SDR to one decoder at a time while other radios run beside it.

## Hardware hand-over units (U11–U15)

The last five units hand the learner the kit's separate radios one by one. Each unit reserves
eight planned pack IDs in `sigint101/units.py`, with the built lessons listed below.

**U11 Cardputer (L31–L33)** introduces the Cardputer and its LoRa cap (L31), sends handheld
Meshtastic texts once the learner enables transmit (L32), and verifies receipt across matching
settings on the Recon's LoRa panel (L33). **U12 PortaPack (L34–L39)** introduces the HackRF
and PortaPack as a standalone receiver (L34), sweeps and listens to FM (L35), saves raw I/Q
captures (L36), compares its ADS-B (L37) and POCSAG (L38) views with the Recon, and separates
standalone operation, host (HackRF) mode, firmware updates, and user-enabled replay (L39).

**U13 Baofeng Handhelds (L40–L45)** covers UV-5R and UV-5RM voice FM handhelds (L40), listening
on US NOAA Weather Radio and simplex calling frequencies (L41), backing up and editing channels
with CHIRP-next over a K1 cable (L42), loading one shared starter channel plan (L43), watching
simplex transmissions beside the Recon's sweep without overloading its input (L44), and keeping
saved channels distinct from device firmware (L45).

**U14 Orbic + Rayhunter (L46–L50)** runs EFF's Rayhunter on the standalone Orbic 4G LTE hotspot
under its own power (L46), manages recordings and exports on Rayhunter's port-8080 web page
(L47), interprets heuristic warnings, false alarms, and 4G-only blind spots (L48), mirrors
reports over Wi-Fi on the Recon while leaving the RTL-SDR free (L49), and explains how to check
versions and update from a separate computer (L50). **U15 Flock-You Handheld (L51–L54)**
introduces the standalone detector (L51), reads alerts and match reasons without equating match
counts to camera counts (L52), compares handheld alerts against the Recon's Marauder-backed
Flock panel (L53), and saves sessions plus written match-reason notes on a field walk (L54).

## Other files in this directory

- `numbering-2026-12.md` — Generated mapping between stable unit/pack IDs, previous tiles, and
  current `U1`–`U15` / `L1`–`L54` teaching-order tiles (`tools/renumber.py`).
- `kit_manifest.json` — Canonical inventory of kit hardware parts, aliases, and hardware keys.
- `term_registry.json` — Registry of curriculum terms and where they are defined or used.
- `known_gaps.json` — Tracked scanner limitations and unowned kit/term coverage gaps.
