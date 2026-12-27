# SIGINT 101 — Learnings

The running ledger of surprising discoveries. Capture inline the moment you learn something
non-obvious (doc-flywheel skill: Capture → Promote → Clear). Dated section headers, newest
first; bold the finding, then the context.

## 2026-11-30: Open a lock inside its pinned directory, then confirm the path still names it
**Finding.** install.sh's lock lives in `~/.cache/sigint101`. Checking the lock and its own
directory was not enough. A symlinked `~/.cache` let `mkdir -p` make the lock directory wherever
it pointed. Between a `chmod` of the directory by path and the lock's open by path, the directory
could be swapped for a 0775 one, and the lock then opened there. On a directory, GNU `chmod 0700`
also keeps a setgid bit; `chmod 00700` clears it.
**How to apply.** Check every path component you create under, from `~/.cache` down, before any
`mkdir`. Then `cd -P` into the checked directory and work on `.`. Check the owner and `pwd -P`,
run `chmod 00700 .`, read the mode back, and open the file by its relative name. After the open,
require `/dev/fd/N -ef <path>`, or stop: a lock opened anywhere else is a different lock. Test
the swap with a `chmod` stand-in that replaces the directory just before and just after the real
`chmod`.

## 2026-11-30: The provision test boxes run install.sh on a stub-only PATH, with `stat` stubbed
**Finding.** `tests/test_provision.py` and `tests/test_legacy_provisioning.py` run the real
install.sh with PATH set to the box's own `bin`. Every tool install.sh calls must be linked
there: `flock`, `chmod` and `ls` were each added when install.sh started using them. Both boxes
also stub `stat` to answer only the I2C group check, so a `stat -c %a` in install.sh read
nothing there and refused a correct directory.
**How to apply.** When install.sh gains a command, link it in both boxes, with a one-line reason
beside it. Read a directory's mode with `ls -ld .` rather than `stat` (`ls` is linked in both).
Run both files, not only `tests/test_kiosk_deploy.py`, before calling an install.sh change done.

## 2026-11-30: A deadline test must wait for the waiter to be inside Condition.wait
**Finding.** Two TuningGate deadline tests slept 50 ms "so the claim is waiting", then held the
gate's condition past the claim's deadline. Under a loaded suite the claim had not reached
`Condition.wait` yet. The test took the condition first, and the claim later found the gate
idle and was admitted.
**How to apply.** Wrap the condition's `wait` on that one instance: the wrapper sets an Event
and records the timeout on its first call, then calls the real `wait`. The test waits for the
Event, takes the condition, and holds it past `started + timeout`. Check that the test fails
with the old gate code swapped back in, and run it 30 times beside a full suite.

## 2026-11-30: In WSL, run the suite from a login shell
**Finding.** After a merge the suite showed 117 failures with nothing wrong in the code. pytest
had been started by `wsl.exe ... bash script.sh`, not a login shell, so node was not on PATH and
every JS-backed test failed.
**How to apply.** Start suites with `wsl.exe -d Ubuntu -- bash -lc "bash script.sh"`. When many
JS-backed tests fail at once, check `command -v node` first.

## 2026-11-30: A fixed reading region can overflow without resizing
**Finding.** Filling the capstone's Result cards changed `scrollHeight` while the visible
reading region kept its size, so the scroll cue stayed hidden. Chromium also used a 15 px gutter
when the scroll frame's `scrollbar-color` overrode the 16 px WebKit track.
**How to apply.** Refresh the cue after inserting asynchronous content. When a region uses a
WebKit track, check its rendered width with the cue active and leave `scrollbar-color` at `auto`.

## 2026-11-28: Private capture directories inherit a parent's setgid bit
**Finding.** A mkdir requesting 0700 under a setgid data directory is born 02700 on Linux.
A strict private-mode check refused the capture store on its first open.
**How to apply.** Verify the newly created directory by descriptor, set its exact mode there,
and sync the directory and parent. Test both ordinary and setgid parents.

## 2026-11-28: keep a failed calibration reap visible after the request
**Finding.** A queued spectrum request can pass the release checks while ppm is still capturing.
When the request wakes, the calibration may have returned with its child still alive.
**How to apply.** Store an unconfirmed calibration child before releasing the reservation.
Check it before joining the queue and again after acquiring the reservation. Confirm the
child's exit before starting the next receiver.
## 2026-11-28: A blocked receive can outlive closing its UDP descriptor
**Finding.** A reader blocked in recvmsg can still hold a kernel reference while another thread
closes the descriptor. A sender may briefly see the receiver as open.
**How to apply.** To test the companion's closed-peer send error, wake the reader and wait for it
to return before telling the child to send. The child can stay alive until the send is observed.

## 2026-11-28: Provision keeps its loaded recipes after pulling the course
**Finding.** A running provision script pulls the checkout before building decoders, but its
build functions still come from the script that started the run.
**How to apply.** A decoder needed on that same run can be provisioned by the updated kiosk
installer. Update the server unit so the old script sees a difference and invokes that installer.
## 2026-11-28: setting the first Meshtastic region can enable transmit
**Finding.** The firmware enables transmit when a LoRa write moves the region off UNSET.
The region change schedules a reboot. The local CLI writes the whole LoRa config and can
return before the change is visible.
[Firmware region handling](https://github.com/meshtastic/firmware/blob/6d41e279f1f5/src/modules/AdminModule.cpp#L816-L839)
[Firmware save and reboot](https://github.com/meshtastic/firmware/blob/6d41e279f1f5/src/modules/AdminModule.cpp#L1364-L1374)
[CLI config write](https://github.com/meshtastic/python/blob/2.7.11/meshtastic/node.py#L192-L210)
[CLI acknowledgment handling](https://github.com/meshtastic/python/blob/2.7.11/meshtastic/__main__.py#L1186-L1190)
**How to apply.** Read the enabled state first. If it was off, wait for the new region before
restoring it and confirm the restored state. Retry both the restore and its readback across a
daemon restart. Keep the original state across an interrupted write.

## 2026-11-27: Meshtastic's radio power value is narrower than its protobuf field
**Finding.** The LoRa protobuf accepts a signed 32-bit `tx_power`. The firmware stores it in a
signed byte before interpreting zero as automatic power. For example, a value of -226 can become
30 after narrowing. [Meshtastic RadioInterface](https://github.com/meshtastic/firmware/blob/master/src/mesh/RadioInterface.cpp)
**How to apply.** Validate the representable range and reject zero before comparing a requested
power against a module ceiling. Keep the configured value's readback separate from RF measurement.

## 2026-11-27: xdist workers still share loopback ports
**Finding.** Worker processes isolate module patches and pytest gives each worker a temporary
directory. Closing a socket after selecting a port leaves the port available to other workers.
**How to apply.** Keep a refused-connection test's socket bound without listening. For SBS, where
the decoder and its child must bind the port themselves, take a shared file lock before probing
the candidate and hold the lock through test teardown.

## 2026-10-27: M12 decodes RDS (PSK) with rtl_fm|redsea — but the reference Recon's FM antenna can't hear it
**Finding.** RDS is the data on an FM station's 57 kHz subcarrier (PSK — phase, which the waterfall
can never show). M12 decodes it with `rtl_fm -M fm -l 0 -A std -s 171k -F 9 -f <hz> | redsea -r
171000` (171 kHz MPX keeps the 57 kHz subcarrier). `redsea` is NOT in apt — built from source on
the reference Recon (meson/ninja + libsndfile1-dev + libliquid-dev), installed to `/usr/local/bin`.
redsea 1.3.1 works: it decoded real RDS from its own test MPX recording (`pi:0x6201`, `prog_type`,
groups 0A/1A). `sigint101/rds.py` mirrors the rtl_433 Decoder: `parse_rds_group` (one redsea JSON
line → a group), `RDSStation` assembles pi/ps/radiotext/prog_type across groups, `RDSDecoder` runs
the pipeline (two Popens wrapped as `_Pipeline`) with release/resume — a THIRD SDR-exclusive tool
now shares the dongle with the sweeper and rtl_433 decoder, so every exclusive start releases the
other two and /api/spectrum resumes the sweep. **BLOCKER (same as M4's ppm): the reference Recon's
FM reception can't recover the subcarrier.** Strongest station 96.0 MHz at ~29 dB over the sweep
floor, but a full-band scan decoded RDS on NONE of the 4 audible stations, and /api/rds runs the
live pipeline to an honest-empty station (group_count 0). M4 saw the same (no 19 kHz stereo pilot
there). It is the FM antenna — the RTL-SDR has no proper tuned FM antenna. The live RDS *decode* is
deferred until a dipole/good telescopic is on the SDR; the lesson, backend and pipeline are built
and the plumbing is HIL-proven.
**CSS gotcha caught by the render:** `.rds { display:flex }` beat the UA `[hidden]` rule, so the empty
station card leaked over the "listening..." state — needed `.rds[hidden] { display:none }`. Watch any
flex/grid element that also toggles the `hidden` attribute.
**How to apply.** redsea JSON keys: pi, group (0A/2A/...), ps (8-char name), radiotext, prog_type.
Decode redsea's LFS test files via the GitHub media URL (a shallow clone gets LFS pointers, not audio).
A below-`[hidden]` leak means a `display` rule is overriding it — add `<sel>[hidden]{display:none}`.

## 2026-10-27: M11 reads LoRa off the Nomad's own meshtasticd — node B is the M5 Cardputer
**Finding.** The Nomad already runs `meshtasticd` on its SPI LoRa radio (a MeshAdv-Mini sx1262,
US 900 MHz, config `/etc/meshtasticd/config.d/lora-MeshAdv-Mini-900M22S.yaml`), with the standard
TCP API on `0.0.0.0:4403`. M11 reads that API rather than touching the radio — the `meshtastic`
python lib's `TCPInterface(hostname, portNumber=4403)` plus a `pub.subscribe(_on_receive,
"meshtastic.receive")`; each MeshPacket dict carries `rxSnr`/`rxRssi`, and a *negative* rxSnr that
still decoded is the lesson. The LoRa radio is separate from the RTL-SDR, so there is NO contention
with the sweeper/decoder (no release/resume). Added `meshtastic` to requirements and installed it
into both venvs (the droplet's shared one and the reference Recon's own). lazy-import it inside the
connect so the pure parser tests run without the lib. **node B = the M5 Cardputer** (ESP32-S3, USB
id `303a:1001`, on `/dev/ttyACM0` where the Flipper used to be; the login user is in `plugdev`). It
is itself a Meshtastic node (US region 1, LongFast preset 0, default primary channel) so its packets
decode on node A. Drive it from the droplet with
`meshtastic.serial_interface.SerialInterface(devPath= "/dev/ttyACM0")` then `iface.sendText("...")`.
**HIL-verified end to end:** node B sent 3 texts, node A received and decoded all 3 on `/api/lora`
with real SNR.
**A below-floor (negative) SNR takes real path loss, and we got it.** The SX126x *floors its LoRa
SNR metric at ~+6 dB for any strong signal* — it only reports the true, lower SNR once RSSI nears
the noise floor (~-114 dBm). So RSSI is the live link indicator, SNR is not, until the link is weak.
Progression captured on 2026-10-27: bench 1 W → RSSI -12, SNR +6; down the hall → RSSI -53, SNR
still +6 (floored); antenna removed + end of hall → RSSI -91, SNR +1.25 (SNR finally came off the
floor); **antenna off + around a corner + held in a fist (body absorption at 900 MHz is ~10-20 dB)
→ RSSI -98, SNR -4.75 to -5.25 dB — four packets decoded cleanly BELOW the noise floor.** The fist
was the last ~10-15 dB that tipped it. Lowering tx_power alone could not (max ~39 dB, not enough and
awkward on the Cardputer UI); removing the antenna + losing line-of-sight + body absorption did.
**Do not repeat the antenna-off step on a node that can transmit:** keep an antenna or a 50-ohm load
on every LoRa jack, and weaken the link with distance, lower power or an attenuator.
One HIL fix the render caught:
the panel was listing the node's OWN telemetry (sender present, no `rxSnr`) — a no-rxSnr packet is
locally originated, not an air reception, so `parse_lora_packet` now skips it.
**How to apply.** For a meshtasticd feature, read its 4403 API with the `meshtastic` lib; a real air
reception always carries `rxSnr`, so filter on it. To drive node B, SerialInterface + sendText over
`/dev/ttyACM0`. A below-floor SNR is a field measurement, not a bench one.

## 2026-10-27: headless --window-size is NOT a faithful 800x480 — force the viewport or the fit lies
**Finding.** `chromium --headless=new --window-size=800,480 --screenshot` lays the page out in a
viewport whose height is NOT 480 (measured `window.innerHeight` = 337 on the reference Recon), then
scales the shot — so a render that "fits" there is checked against a shorter screen than the real
kiosk, and a render that overflows the true 480 can still look fine. This is why earlier predict-fit
checks were unreliable: re-measured at a *forced* 800x480, M9's shipped predict put its Commit
button at 513 px (33 px below the fold) and M10's at 582 — both "verified" before but actually
overflowing. The honest render drives DevTools
`Emulation.setDeviceMetricsOverride {width:800,height:480, deviceScaleFactor:1}` over the
stdlib-WebSocket client before measuring/screenshotting; then `window.innerHeight` reads 480 and
`getBoundingClientRect().bottom <= 480` is the real fit test. Root cause of the predict overflow
itself: the eyebrow reprinted the full lesson `concept` on the predict stage (4 lines), on top of
the prompt + frozen frame + chips. Dropping the concept on predict (it already rode the frame)
pulled Commit to 474 for both M9 and M10; M10 also needed a 2-line prompt, one-phrase chip labels,
and a compact 104px frozen decoder.
**How to apply.** NEVER trust a headless `--window-size` screenshot for an 800x480 fit claim — force
the viewport with `Emulation.setDeviceMetricsOverride` first, then assert the Commit/Next button's
`getBoundingClientRect().bottom <= 480`. Predict is the tightest stage: keep prompts ~2 lines, chip
labels one short phrase, and watch the eyebrow (no repeated concept). **FOLLOW-UP:** M8's predict
still sits 1 px over (481) — its prompt is ~60 words / 5 lines, over the 35-40 guideline; trim it.

## 2026-10-27: M10 reads FSK with rtl_433 — a decode panel that takes turns on the dongle
**Finding.** FSK's two tones sit tens of kHz apart but the sweep uses 125 kHz bins, so FSK does not
resolve on the waterfall — M10's instrument is the rtl_433 decoder instead (`panels: [decode]`,
MC's call). `sigint101/decode.py` (a Decoder sibling of Sweeper) owns one long-lived `rtl_433 -F
json` process and parses each line into a Decode (model, mod, freq_hz, **freq2_hz** for the FSK
mark/space pair, snr, readings). The catch: rtl_433 and rtl_power both need the one RTL-SDR
exclusively, so `/api/decode` calls `sweeper.release()` (release, not stop — a lazy spectrum poll
would otherwise reclaim it mid-decode) before starting the decoder, and `/api/spectrum` releases the
decoder and `resume()`s the sweeper to take the dongle back. The console renders the decode panel
instead of the waterfall when `lesson.uses_decoder`, driven by `static/decode.js`. **HIL-verified on
the reference Recon:** the live panel listed a real ambient Acurite-Tower sensor (18.2 °C, 51 % RH,
mod ASK) — the decoder instrument works end to end. **But ambient 433 at the reference Recon is all
ASK/OOK** (Acurite temp, Smoke-GS558 beacon), so the FSK-specific two-tone read is NOT captured — it
needs an actual FSK transmitter on-frequency (a real FSK sensor, or a crafted Flipper 2-FSK via
`tx_from_file`), the same way M9's blink needed a live OOK source.
**How to apply.** rtl_433 FSK reads carry `freq1`/`freq2` (not `freq`); that pair IS the lesson.
A new SDR-exclusive tool (rtl_433, rtl_fm) must `release()` the sweeper and be released on the way
back, or the lazy /api/spectrum restart steals the dongle. For M10's FSK payoff capture, stage a
real FSK source — ambient ISM here won't oblige.

## 2026-10-27: the Flipper CLI drives sub-GHz TX from the droplet — it WAS the charge-only cable
**Finding.** Swapping the Flipper's USB cable for a data cable made it enumerate on the reference
Recon exactly as predicted: `0483:5740` in `lsusb`, `/dev/ttyACM0` (root:dialout 660; the login user
is in `dialout`), a clean `cdc_acm` attach in `dmesg`, product "Flipper <the Flipper's device
name>". System `python3` has `pyserial` 3.5 (the `.venv` does NOT — use system python for serial).
Full CLI works over 115200: `device_info` (Flipper Zero, official fw 1.4.3, region US,
`radio_alive: true`) and, crucially,
`subghz tx <3-byte key hex> <freq Hz> <te us> <repeat> <device: 0=CC1101_INT>` — e.g.
`subghz tx 0x00F7F7F7 433920000 350 60 0`. So the droplet can key a 433.92 OOK transmitter on
demand. **A `subghz tx` left running when the serial port is closed can leave a command pending;
send `\x03` (Ctrl-C) + CR to abort and confirm the `>: ` prompt returns before trusting the device
is idle (it was not stuck keying — the PA stops at burst end — but the CLI read was mid-command).**
**How to apply.** Flipper-over-USB features are now unblocked on the reference Recon. Open
`/dev/ttyACM0` with system `python3`+`pyserial`; drive the CLI by writing `<cmd>\r\n` and reading
after a short settle. Only one process can hold the port — stop any background TX task before a
script that needs it.

## 2026-10-27: a LIVE dynamic panel render needs a REAL-time wait, not --virtual-time-budget
**Finding.** Capturing the M9 waterfall with a *lit* carrier exposed that `chromium --headless
--virtual-time-budget=N --screenshot` snapshots an EMPTY waterfall ("WAITING"): virtual time races
the page's `setTimeout` polls but does NOT wait for the real `rtl_power` sweeps (~1 row/sec) to land
over the network, so 0 rows are painted at snapshot. (The prior empty-band captures looked fine only
because empty is empty regardless of row count.) Pre-warming the buffer doesn't help either —
`waterfall.js` auto-POSTs `/api/tune` on load and `retune()` ALWAYS clears the buffer (no same-band
short-circuit), wiping the warm rows. The fix that worked: drive DevTools directly. The reference
Recon has no node/wscat/websocket libs, so a ~60-line **pure-stdlib WebSocket client** (raw socket,
manual `Sec-WebSocket-Key` handshake, masked client frames, 126/127 length + continuation
reassembly) sends `Page.captureScreenshot` after a genuine `time.sleep`. One foreground ssh runs:
launch chromium with `--remote-debugging-port=9222 --remote-allow-origins=*` (newer Chrome rejects
the ws upgrade without the allow-origins flag), poll `/json` for the page target, real-sleep while
rows accumulate, capture, kill chromium — all in one call so the process lives the whole time.
Newest sweep paints at the TOP, scrolling down (`drawRow`), and colour is normalised per-row
(min/max eased), so a no-carrier row is greenish noise, not black. To capture "the carrier that
vanishes" in one frame: key ON ~14s (lit rows fill), stop keying, wait ~9s (quiet rows push in at
top over the red carrier band below).
**Near-field overload:** the Flipper sitting on the SDR whip is so strong it overloads the RTL front
end and smears energy broadband-red across the whole 2 MHz span instead of a clean 433.92 column
(real overload + OOK keying splatter — honest, not invented). A crisp single column needs the Flipper
moved ~1 m off the antenna (physical).
**How to apply.** For any live-data panel with real async backing, do NOT trust `--virtual-time-budget`
to wait — use the stdlib-WS + `Page.captureScreenshot` + real-sleep recipe. Reuse the band-clear fact:
the page re-tunes (and clears) on load, so the carrier must be live DURING the chromium session.

## 2026-10-27: before M9 every instrument lesson ran the FM default sweep, whatever its copy said
**Finding.** The Sweeper defaults to 88-108 MHz (`DEFAULT_LOW/HIGH`) and nothing was per-lesson:
`lesson_view` passed no `tuned_hz`/`step_hz`, so `console.html`'s `|default(100300000)` stood for
every lesson, and the live `/api/spectrum` sweep stayed on the global FM band. So M6's copy ("tune
up to 1090 MHz") rode an FM waterfall — a latent copy-vs-instrument mismatch no test caught. The
manual tune buttons step 100 kHz, so a learner cannot hand-walk from FM to 433 MHz either. Fixed by
a per-lesson `tune: {center_hz, span_hz, step_hz?}` (`8ed4c3e`): `lessons.py` validates the band at
load against `TUNER_MIN/MAX_HZ` + `MIN/MAX_SPAN_HZ` (imported from spectrum.py — no cycle), the
route passes centre/step/edges, the live waterfall canvas carries `data-tune-low/high`, and
`waterfall.js` POSTs `/api/tune` once on load (reusing the existing retune-clears-the-canvas path).
**How to apply.** Any lesson off the FM band MUST declare `tune:` or it silently shows FM. The pure
bit (`parseTuneBand`) is node-tested; the DOM read + POST is browser-only (verified by HIL render).
To HIL-verify the retune: run the server ON the reference Recon (live SDR), commit a prediction to
unseal observe, render `/lesson/N` — the axis + dial read the band. The *empty* band is the honest
state when nothing is keying; a signal needs a real transmitter on that frequency.

## 2026-10-27: the Flipper does not enumerate as USB CDC on the reference Recon (charge-only cable suspected)
**Finding.** With the Flipper "plugged in" to the reference Recon there was no `/dev/ttyACM*` and
`lsusb` showed only the RTL-SDR (`0bda:2838`) and the MeshAdv HAT (`0484:5750`) — not the Flipper's
`0483:5740` (STM32 virtual COM) — and `dmesg` logged no recent CDC attach. Almost always a
charge-only USB cable (very common with the Flipper) or USB not "connected" on its screen. M9's live
OOK demo does NOT need the CDC: the Flipper transmits at 433.92 over the air and the RTL-SDR hears
it over the air, so hand-operating it works; the USB link only matters to drive its TX from the
droplet (the plan's host-driven FAP / an automated blink capture). **433 ISM at the reference
Recon:** ambient OOK is intermittent — a 15s `rtl_power` sweep caught one +40 dB burst above floor,
otherwise quiet; `rtl_433` is NOT installed there (M10's dependency, a system install).
**How to apply.** For a Flipper-over-USB feature, first confirm `0483:5740` in `lsusb` and a
`/dev/ttyACM*` on the reference Recon — if absent, it is the cable, not the code. For an OOK blink
capture you need a real transmitter on-frequency during the render window; don't expect ambient 433
to oblige.

## 2026-10-27: the instrument narration is a ~27-65px scroll band — the eyebrow concept was eating it
**Finding.** At 800x480 the instrument stage's narration (`.instrument > .stage-panel__body`) is a
tiny scrolling band: the fixed chrome (status bar, stage rail, eyebrow, title, the 120px waterfall
row, the tune strip) consumes almost the whole 480px. Measured with a throwaway same-origin iframe
fit-view that flips a hidden `.stage-panel[data-stage=...]` visible and prints
`scrollHeight - clientHeight`: the shipped M2 demo (78 words) left a 46px band and scrolled 157px;
M7's demo left only **27px** (one line) because its eyebrow reprinted the full lesson `concept` and
wrapped to 3 lines. The eyebrow `Step N of M · STAGE · <concept>` repeats on EVERY stage, so the
concept (already shown on the frame) was the single biggest band-eater on the tight instrument
stages. Dropping it there (keeping it on frame/predict/explain + no-hardware stages) grew the band
27px -> 65px (~one line -> two) uniformly, zero content lost (`85d126d`). Copy-trimming the narration
helps proportionally but cannot make a dense demo "fit" — a 150-180-word demo still scrolls ~450px in
a 65px band. The narration is a scroll band BY DESIGN (592bf84); trimming reduces the scroll, it does
not eliminate it.
**How to apply.** Treat any instrument-stage prose as scrolling (~1-2 lines show at once), and spend
the fixed vertical budget carefully — don't repeat chrome (like the concept) on stages that already
showed it. To measure a stage's real scroll, render a throwaway same-origin fit-view (iframe to
`/lesson/N`, flip the target `data-stage` panel visible, print `body.scrollHeight - body.clientHeight`)
and screenshot it on the reference Recon. **Delete the fit-view before committing.**

## 2026-10-26: Harness installed

- **Feature-factory harness seeded (TDD + self-learning + self-documenting, solo footprint).**
  Hooks, pipeline/self-learning commands, and six skills are in place; this ledger is the
  self-learning substrate — append findings here, promote stable ones to the relevant doc.

## 2026-10-26: parallel workers sharing a schema need identical field names
**Finding.** Two parallel workers built against a shared "choices" contract from separate
briefs: the console's `lessons.py` parser required `{key,label}` and fails closed (refuses an
entry missing `key`), while the M1 pack was authored with `{label,value}`. Each branch's suite
passed alone; once both merged, M1 refused to load and its tests went red — a latent contract
conflict a clean textual merge does not catch.
**How to apply.** When fanning out parallel workers that share a data contract (a field name,
an enum, a file format), pin the exact names in every brief, and run the FULL suite on the
integration branch before landing, never only per-branch.

## 2026-10-26: YAML coerces yes/no choice keys into booleans
**Finding.** Authoring M7's predict `choices` as `{key: yes, label: Yes}` / `{key: no, label: No}`
silently loaded as `key='True'`/`'False'` with labels `'True'`/`'False'`: PyYAML parses YAML 1.1,
where `yes|no|Yes|No|on|off|true|false` are booleans, and `lessons.py` then `str()`-coerces them.
The loader's key+label check still passed (both non-empty), so the test stayed green while the
learner would have seen "True / False" chips instead of "Yes / No".
**How to apply.** Quote any lesson-choice key or label that is a YAML 1.1 boolean word
(`yes/no/on/off/true/false`, any case) — e.g. `{key: "yes", label: "Yes"}`. **The loader now fails
loud on this** (`ca3ba48`): `parse_lesson` refuses a bool choice key/label with a message telling you
to quote it, so an unquoted word is caught at load instead of silently becoming a "True"/"False"
chip. (The guard is bool-only — numeric keys still str-coerce; eyeball those.)

## 2026-10-26: ☭ (U+262D) renders via system fallback, not our bundled fonts
**Finding.** The eyebrow/predict hammer-and-sickle (`content:"\262D"` / `&#9773;`) renders fine on
the reference Recon, but NOT because of our self-hosted fonts: the PT Mono @font-face
`unicode-range` lists only Latin/Cyrillic blocks and excludes U+262D, so the browser uses a system
monospace fallback (DejaVu Sans Mono, which has the glyph). The offline-font guarantee does not
cover it.
**How to apply.** A glyph outside every bundled @font-face `unicode-range` depends on the renderer's
system fonts — it can tofu on a different target even when it renders on your dev box. Before kiosk
ship, confirm U+262D on the real Pi image's fontconfig, or bundle an inline SVG. Verify symbol
glyphs on the ACTUAL target, not just the render host.

## 2026-10-26: a nohup background process dies when the Bash tool call returns
**Finding.** `nohup .venv/bin/uvicorn ... &` from a Bash tool call looked launched but left no
process and no log — the backgrounded child is torn down when the tool's shell exits. Cost a couple
of confused retries.
**How to apply.** For a server/daemon that must outlive the call, use the harness background runner
(run_in_background), not `nohup ... &` inside a one-shot Bash call.

## 2026-10-26: predict is the tightest screen at 800x480 — keep prompts short
**Finding.** The predict prompt is rendered as the stage `<h1>` title; a 75-word prompt in the
Russo One display face pushed the tap chips and Commit button ~200px below the fold (Commit
unreachable on the fixed kiosk). Chips (72px touch) + Commit + eyebrow + frozen frame already fill
the ~360px stage area, leaving almost nothing for a multi-line title.
**How to apply.** Write predict prompts to ~35-40 words. The fix that landed: trim the prompt, hold
the title at the 18px floor (predict-scoped font-size), and reclaim chrome height (statusbar
`--bar-h` 72→66, rail `--rail-h` 48→40). Render-check every new lesson's predict screen at 800x480.

## 2026-10-26: HIL render recipe for a LIVE panel (server on the reference Recon, not the droplet)
**Finding.** The waterfall and the gain meter are LIVE (poll `/api/spectrum`). A droplet-served
render shows the honest "no radio" state — the droplet has no SDR. To see a live panel with real
data the server must run ON the reference Recon (its checkout is `~/sigint-101`, has a `.venv` and
`rtl_power`). Recipe that worked: (1) on the reference Recon `git fetch origin <branch> &&
git checkout -b <branch> FETCH_HEAD`; (2) hold the server open as a droplet background task:
`ssh <user>@<reference Recon's address> 'cd ~/sigint-101 && exec .venv/bin/uvicorn
sigint101.app:app --host 127.0.0.1 --port 8008'` (backgrounding uvicorn *inside* a one-shot ssh
fails with exit 255 — hold the connection open instead); (3) warm the sweep: `curl /api/spectrum`
then wait ~8s for real rows; (4) to show a hidden instrument stage, POST a prediction
(`/api/predict?lesson_id=N`) so the first SEALED stage (observe) becomes the visible one, then
screenshot `/lesson/N` DIRECTLY — a headless iframe wrapper renders blank, but a real stage
renders; (5) restore the reference Recon: kill procs, `git checkout main && git branch -D <branch>`,
remove any scp'd wrapper. ssh to the reference Recon
is flaky on long/compound commands (intermittent 255) — keep each ssh call simple and retry.
**How to apply.** Any live-data panel (gain/provenance/ppm, the waterfall) is a HIL check — verify
structure + no-radio on the droplet, then the live reading on the reference Recon with this recipe.

## 2026-10-26: the demo/try/observe instrument stages were over-subscribed at 800x480
**Finding.** Only home/FRAME/predict were ever render-verified. The instrument stages (waterfall +
tune + a long "I-do/you-do" narration + Next-step footer + title + eyebrow) overflowed 800x480 on
EVERY instrument lesson (reproduced on M1, which has no gain panel) — the narration spilled over the
controls. Measured: 0px was left for the narration after the fixed chrome. Fixed (`592bf84`) by
moving Next-step onto the tune strip, compacting the tune, scrolling the narration, and trimming M2's
copy.
**How to apply.** Render-verify EVERY stage of a lesson at 800x480, not just the first — a stage
that is hidden-by-default (demo/try/observe behind the predict gate) is easy to never look at. The
other instrument lessons (M1,M3,M4,M6,M7,M8) still need their copy trimmed (they scroll meanwhile).

## 2026-10-26: a per-stage live panel must drive ALL its panels, not querySelector the first
**Finding.** prov.js used `document.querySelector("[data-prov-panel]")` and updated only the first
match. But an M3 lesson renders the panel on every instrument stage (demo/try/observe), and the
first in the DOM is the hidden demo stage — so the VISIBLE (observe) panel never updated and showed
its placeholder "—". The waterfall already avoids this with `querySelectorAll` (one poll feeds all
canvases, so a hidden stage is already correct when you step to it).
**How to apply.** Any live panel driven by a poll must `querySelectorAll` and update every instance,
exactly like waterfall.js — a lesson shows the same panel on each of its instrument stages.

## 2026-10-28: M13 ADS-B — a 4th SDR-exclusive instrument, and the 1090 MHz antenna wall
**Finding.** dump1090-fa builds cleanly from source on the reference Recon (Bookworm/aarch64) with
just `librtlsdr-dev` + `libncurses-dev` and `make BLADERF=no`; it is not in Debian's repos. It
serves a line-oriented BaseStation (SBS-1) feed on TCP 30003 — one CSV message per decoded Mode S
frame — so the backend reuses the exact parse→accumulate→reader-thread pattern of the RDS/rtl_433
decoders, with a per-ICAO `AircraftTracker` assembling identity (MSG,1) + position (MSG,3) +
velocity (MSG,4) into one aircraft. The authoritative field layout (incl. the trailing `H` on a
geometric altitude and the -1/0 flags) is in dump1090-fa's `net_io.c:modesSendSBSOutput`; TDD
against those exact shapes beats a rate-mismatched IQ sample (the classic antirez `modes1.bin` is 2
MHz; dump1090-fa demods at a fixed 2.4 MSPS, so it decodes 0 frames). dump1090 becomes a **4th**
SDR-exclusive consumer — every exclusive start releases the other three (sweeper, rtl_433, rtl_fm),
and /api/spectrum releases it.
**The antenna wall:** the reference Recon hears **411k Mode-S preambles but 0 pass CRC** at 1090
MHz, peak signal power blank — i.e. noise triggering the preamble detector, no real aircraft. This
is a UHF antenna problem (1090 MHz), **independent of the FM antenna** that blocks M4/M12. Gain is
not the lever (0 of 2M candidate frames is not a gain miss). So M13's live capture defers like
M9/M10/M12; the pipeline is HIL-proven honest-empty.
**Render gotcha (again):** the radar scope at 212px pushed the observe Next button to y=485 — 5px
below the 480 fold — and the **screenshot did not show it** (the button's top was visible). Only the
DevTools `getBoundingClientRect().bottom` measure at a FORCED 800x480 caught it; trimmed the panel to
200px (Next→473). Also `/json/new` is **PUT-only** on current Chromium (GET → 405) — grab the existing
`about:blank` page target from `/json` instead and reuse one WS connection for both render passes;
and never `rm` the running server's `progress.db` (unlinking it under the open sqlite handle 500s the
next write) — start the render on a fresh data dir instead.
**How to apply.** For a decode lesson over a line/stream source, reuse the parse_X/accumulator/reader
pattern and read the tool's own output-format source for fixtures. For a reception-limited lesson,
prove the pipeline honest-empty and defer the live capture on the right antenna — and always confirm
the 800x480 fit with the numeric bottom-measure, not the screenshot.

## 2026-10-28: M14 APRS — a 5th SDR consumer, and the release-list is growing
**Finding.** APRS reuses the RDS two-Popen pipeline pattern exactly (rtl_fm | multimon-ng), parsing
multimon-ng's TNC2 monitor output. The exact output format — the "APRS: " prefix, the
SRC>DST,DIGI,...:info shape, SSID shown only when nonzero, a repeated digi's trailing '*', and the
UI/CRC gating — is in multimon-ng's hdlc.c (aprs_disp_packet); reading that nailed the fixtures
without needing a decodable WAV. One `multimon-ng` apt package covers BOTH APRS (AFSK1200) and the
upcoming M15 POCSAG. The reference Recon is deaf at 2m too (0 packets on 144.390 in 50s), so APRS
live capture defers like ADS-B/RDS; the pipeline is HIL-proven honest-empty. The APRS roster reuses
the existing `.decoder__list` panel + `.decoder__item` grid, so M14 needed no new CSS. Predict-fit
bit again: a 3-line prompt + a chip that wrapped to 3 lines pushed Commit to y=488 (8px over);
trimmed to a 2-line prompt + one-phrase chips (Commit → 474).
**Follow-up (ask MC before doing).** The per-route dongle-arbitration release list is now 5 consumers
(sweeper, rtl_433, rds, adsb, aprs) and M15/M16 add two more. Each SDR route open-codes "release the
others, resume me". A small `claim(target)` helper on app.state that releases all SDR-exclusive
consumers except `target` and resumes it would collapse ~7 release calls per route into one and make
adding a consumer a one-line registration — but it edits the 4 existing working routes, so it needs
MC's OK (don't-reimplement gate). Until then, stay additive (one release line per new consumer).
**How to apply.** For a multimon-ng-based decode lesson, read hdlc.c / the demod source for the exact
output format, reuse the RDS pipeline + the decoder-list panel, and always re-check the predict fit
with the numeric bottom-measure after writing the pack.

## 2026-10-28: M15 POCSAG — same tool, different shape (a log, not a roster)
**Finding.** POCSAG reuses the exact multimon-ng pipeline as APRS — same binary, just different
demods (`-a POCSAG512 -a POCSAG1200 -a POCSAG2400`) — and the same rtl_fm front end. The output
format ("POCSAG<baud>: Address: <n>  Function: <f>  Alpha:/Numeric: <text>", dash address + a
label-less tone-only page) is in multimon-ng's pocsag.c. The one design difference from APRS: pager
traffic is a stream of one-off events, not stations that beacon, so the accumulator is a bounded
newest-first `PageLog` (deque) rather than a per-key roster — pick the data structure from whether the
signal is "who is on the air" (roster) or "what just came through" (log). Applying the predict-fit
rule preemptively (2-line prompt + one-phrase chips) meant both gates fit at 800x480 on the first
render (Commit=474, Next=423) — no second iteration. The reference Recon heard no pages
(silent/deaf), so live capture defers; pipeline HIL-proven honest-empty. The dongle arbitration is
now **6 consumers** — the `claim()` helper refactor flagged under M14 is increasingly worth doing
(still gated on MC's OK).
**How to apply.** A second lesson on the same decoder tool is mostly a new parser + panel + pack; reuse
the pipeline and the list panel. Choose roster-vs-log by the signal's nature. Keep applying predict-fit
up front so the render is a confirmation, not a debug loop.

## 2026-10-28: M16 ACARS — real data via the factory, and Unit 5 complete
**Finding.** acarsdec differs from the multimon-ng lessons: it opens the RTL-SDR **directly** (like
dump1090), so there is no rtl_fm front end — the decoder owns a single acarsdec process whose stdout
is line-delimited JSON (`-o 4`, printed unformatted per `cJSON_PrintPreallocated(...,0)`). The JSON
field names come from acarsdec's own source (netout.c/output.c cJSON_Add*ToObject calls), and —
crucially — acarsdec ships a `test.wav` that decodes to real ACARS, so fixtures are genuinely real
output captured with `acarsdec -o 4 -f test.wav`, not documented-format reconstructions. **Best HIL
trick of the session:** because the decoder is injected via `create_app(acars_factory=...)`, a tiny
demo app (`m16_demo.py`) wired an AcarsDecoder whose spawn runs `acarsdec -o 4 -f test.wav` instead of
the live radio — the REAL decoder + REAL recording, a simulator running real code. Pointed the same
chromium render at it and got the ACARS panel populated with 12 genuinely-decoded aircraft messages,
proving the whole decode→parse→/api→js→render chain with real data — something the antenna-limited
lessons (ADS-B/APRS/POCSAG, all deaf) could only prove empty. For any future decode lesson that has a
sample recording and a file-input decode mode, use this factory-injection demo to get a populated
render. **Unit 5 Decode (M13-M16) is complete; 7 SDR-exclusive consumers now share the dongle — the
`claim()` helper refactor (flagged M14) is overdue, still gated on MC.**
**How to apply.** Prefer a decoder's own test asset + its file-input mode for real fixtures and a real
populated render; inject it through the existing `*_factory` seam rather than changing production code.

## 2026-11-02: kiosk autostart on the reference Recon — two traps a reboot test would have hidden
**Finding.** `deploy/install.sh` makes the panel self-starting. The server is a systemd *user*
unit with linger, and tty1 autologin runs `~/.profile`, which execs `~/.local/bin/sigint101-kiosk`
(labwc plus a looping kiosk Chromium). Two traps turned up on the first real run:
- **Chromium asks the GNOME keyring for a password store.** On a fresh profile that puts a
  "Choose password for new keyring" dialog over the whole panel, and nobody can dismiss it
  without a keyboard. `--password-store=basic` stops it. Only a `grim` screenshot of the real
  panel showed this; the process list said "chromium running".
- **`systemctl restart getty@tty1` does not end the old session.** logind leaves session
  processes alive, so you get two labwc instances fighting over DRM, a dead `wayland-0`, and a
  `grim` that hangs.
A third trap only showed up after several minutes:
- **`/usr/bin/chromium` returns before the browser exits.** A `while true; do chromium …; done`
  relaunch loop therefore fires every few seconds. Each launch hands off to the running browser
  as another window, and the reference Recon reached load 20 with about 260 chromium processes.
- Orphaned autostart loops also outlive their labwc.
- The launcher is now a watchdog: it relaunches only when no
  `[u]ser-data-dir=…/chromium-kiosk` process is alive. Crash-tested by killing the browser: it
  relaunched exactly once.
**How to apply.**
- After any kiosk change, check `uptime` and the kiosk process count a few minutes later, not
  just "it's on screen".
- To restart the kiosk, kill the running `labwc` by PID. The login shell exits and autologin
  respawns a single fresh kiosk on its own. Never also restart getty.
- Screenshot the real panel with
  `XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-N grim` (the live socket's number
  climbs after restarts).
- The server now owns port 8008: `systemctl --user stop sigint101` before running a manual
  server there.

## 2026-11-02: headless Chromium on the reference Recon needs --password-store=basic
**Finding.**
- **What broke:** once the kiosk session existed (tty1 autologin starts `gnome-keyring-daemon`,
  and linger keeps a user D-Bus up), every *freshly launched* headless Chromium hung on its
  first http page:
  - `Page.navigate` and every later command went silent, while the browser endpoint still
    answered;
  - a `data:` URL rendered fine.
- **Why:** on first use of cookies, Chromium initialises its cookie encryption (OSCrypt) through
  the desktop keyring, and the keyring waits forever on a "choose a password" prompt nobody
  can answer. That is the same dialog that covered the kiosk panel. A `data:` page never
  touches cookies.
- **Why one instance kept working:** the UX auditor's instance launched at 20:55, before the
  kiosk session existed, so it never asked the keyring.
- **What it was not:** the CDP client, the server branch, the topology, `/dev/shm`, the
  respawn-storm kill, or a reboot (it still hung after one).
**How to apply.**
- Every Chromium on a course box, kiosk or headless, launches with `--password-store=basic`.
- The render recipe is `--headless=new --no-sandbox --disable-gpu --password-store=basic
  --remote-allow-origins=* --user-data-dir=<fresh> --disk-cache-size=1`.
- If a tab goes silent while the browser endpoint answers, suspect a blocking OS prompt (keyring,
  dialog) before suspecting the protocol client.

## 2026-11-02: provisioning inventory — what the reference Recon's hand setup actually was
**Finding.** `deploy/provision.sh --check` on the reference Recon, plus a read-only inventory,
showed:
- **wlan1 is back in managed mode.** Monitor mode was a manual step, so the 11-01 reboot undid
  it, and the Flock lesson on the reference Recon can't capture until monitor mode comes back.
  `provision.sh` now persists it with an NM unmanaged rule (driver `rtw_8821cu`), a udev rule,
  and a `sigint101-monitor@.service` oneshot.
- **The kiosk depends on raspi-config's "console autologin" (B2).** The reference Recon's
  `default.target`, `getty@tty1` `autologin.conf` and `lightdm.conf` all share one timestamp
  (2026-09-08 22:02), which is a B2 run. `install.sh` assumes it, but a stock Recon probably boots
  to the desktop. `provision.sh` sets B2.
- **A tcpdump upgrade drops its file caps.** apt replaces the binary. An apt `DPkg::Post-Invoke`
  hook re-applies `cap_net_raw,cap_net_admin+eip`.
- **`iw`, `getcap` and `setcap` live in /usr/sbin**, which is off the login user's PATH over
  non-login SSH. `command -v iw` says "missing" even though iw is installed. Check
  `/usr/sbin` before calling a tool absent.
- **Build provenance:** the checkouts in `~` are shallow and have no tags. They give the pins
  for dump1090 (`465e063`), acarsdec 3.7 (`339f63e`) and redsea (`7555c9f`). The rtl-ais
  checkout is gone. Its pin (`d84764b`) is inferred: the binary has `-U` (added 2026-08-05),
  and nothing has landed upstream since. acarsdec must stay on TLeconte 3.x: our argv
  (`-o 4 -r <dev>`) is 3.x syntax.
**How to apply.** Offline, side-effect-free probes to reuse:
- `pip install --dry-run --no-index -r requirements.txt` tells you whether a venv satisfies
  its requirements.
- `git --no-optional-locks status` reads status without rewriting the index.
- `fc-list ':charset=262d' family` lists the fonts that carry a glyph.

## 2026-11-02: a scrolling CSS grid never grows `minmax(N, auto)` rows
**Finding.** The home tiles used `grid-auto-rows: minmax(124px, auto)` to let a two-line tile
grow, yet every tile measured exactly 124px: the glyph was squashed to 38x13 (U7's to 0) and U7
clipped by 10px. In track sizing an `auto` maximum only grows into *free space*, and a grid that
overflows its scroll container has none, so rows stay at the 124px base. `max-content` rows with
`min-height` on the item fix it, and a flex-column child that must keep its size needs
`flex: none` or it absorbs the squeeze silently.
**How to apply.** In any grid that can overflow (home, unit pages, exam lists), size rows with
`max-content` or a fixed height, never `minmax(..., auto)`. Measure the item boxes (not the
screenshot) after any tile change.

## 2026-11-02: the lesson shell's vertical budget at 800x480 (where the pixels go)
**Finding.** Content below the 66px bar and 40px rail is 374px, and the stage panel pads 12px top
and bottom. On an instrument stage a separate eyebrow line plus the 30px title cost about 69px.
Moving the eyebrow onto the title's row (`.stage-panel--instrument` grid) and a 124px decoder
gave the narration about 90px (3 lines) instead of 35. A square instrument (the ADS-B radar)
can't shrink usefully; it goes beside the narration instead. Prev rides the existing Next row,
because a 72px-tall rail would eat the narration band.
**How to apply.** Before adding anything to a lesson stage, take its height from this budget.
Re-measure with `.instrument > .stage-panel__body` clientHeight at a forced 800x480; a band under
about 58px (2 lines) is a regression.

## 2026-11-02: a header above a scrolling body steals its height; scored gates leak by position
**Finding.** The explain verdict ("You said X · Answer: Y" plus a line) first went between the
title and the explain body as a `flex: none` block. At 800x480 it took ~100px, and under a long
eyebrow it squeezed the reading to 0px (M15) and 7px (M24/M27): the page "fit" because the body
had nothing left to show. Inside the scrolling body, as its first child, the reading kept 195px.
Separately, scoring exposed a pattern: with chip A committed everywhere, 14 of 28 lessons scored
RIGHT, because authors put the right answer first.
**How to apply.** Anything added to a reading stage goes inside `.stage-panel__body`, not beside
it. Measure the body's clientHeight, not only the button bottom. Keep answer positions spread
(`test_lesson_answers` caps any one chip at 40%). The YAML reloads only on a server restart, so
restart before re-rendering a pack change.

## 2026-11-02: PR_SET_PDEATHSIG fires when the forking *thread* exits, not the process
**Finding.** The parent-death signal is tied to the thread that called fork. FastAPI runs sync
routes on a pooled anyio worker that expires after ~10 s idle, so a tool forked from a request
thread with `preexec_fn=prctl(PR_SET_PDEATHSIG)` would be SIGKILLed seconds into a lesson.
`sigint101/childproc.py` forks every tool from one long-lived spawner thread instead;
`test_a_child_outlives_the_request_thread_that_started_it` fails if that is undone.
**How to apply.** Never Popen a radio tool directly: use `childproc.spawn` (own session,
parent-death SIGKILL) and `childproc.stop_process` (terminate, wait, kill the session, wait).

## 2026-11-02: a socket timeout is not end-of-stream
**Finding.** `socket.create_connection(..., timeout=1.0)` leaves that timeout on the socket, and
`TimeoutError` is an `OSError`, so the ADS-B reader's `except OSError: return` ended the feed
after one quiet second while dump1090 ran on: a LIVE panel with a dead reader. UDP (AIS) has no
end-of-stream at all, and `close()` from another thread does not wake a blocked `recv`.
**How to apply.** Feed readers catch `TimeoutError` first and keep reading while the process
lives; stop paths `shutdown(SHUT_RDWR)` before `close()`.

## 2026-11-02: a span centred on a target puts the target on rtl_power's one unmeasured bin
**Finding.** rtl_power cuts a span into the fewest equal hops <= 2.8 MHz and each hop's centre bin
is its DC copy (kept as None). Centred on 433.92 MHz, M9's 2 MHz span is one hop, so the carrier
sat exactly on the gap: measured on the reference Recon, the 433.92 bin read None with -17.9/-18.2
dB either side. An even hop count (the 20 MHz FM default) puts a tap on a hop edge instead, in the
roll-off. `spectrum.hop_plan` reproduces the hop/bin arithmetic (checked against the three real
captures, including the downsampled <1 MHz path: bins = smallest power of two with hop/bins <= bin),
and `target_span` shifts the span until the target is 4 bins from its hop's centre. Live: offset
span 432.9825-434.9825, 433.92 bin measured (-18.43 dB), the gap moved to 433.9825.
**How to apply.** Never build a sweep span by centring it on a frequency you want to see: tune
by `{center, span}` through /api/tune (or `Sweeper.retune_to`) and read the dial from the
response's `center`. A pack's default 125 kHz bin makes the 4-bin guard 500 kHz; give a narrow
pack a fine `bin_hz` (M9 uses 15625) so the offset stays a sliver of the span.

## 2026-11-02: an ssh-launched server outlives the ssh; Acurite sends each reading three times
**Finding.** A HIL server run as `ssh host 'exec flock … uvicorn …'` (no tty) did not get SIGHUP
when the local ssh was stopped: uvicorn, its flock and its rtl_433 child kept the dongle until the
uvicorn PID was killed by hand. Separately, rtl_433 decodes the Acurite-Tower's three repeats of
each transmission as three decodes, so the reception log gains three events per reading.
**How to apply.** After a HIL session, `pgrep -af` for your port and the rtl_* tools and kill your
own uvicorn PID (SIGTERM lets the lifespan stop the radio tool), then `rtl_test -t` in the flock.
Expect reception counts in threes from that sensor; deduplicating repeats is a follow-up.

## 2026-11-02: the RTL8821CU in monitor mode browns out the Nomad's USB
**Finding.**
- On the reference Recon, `provision.sh` brought wlan1 (RTL8821CU, `rtw_8821cu`) up in monitor mode
  at 10:26:27. Within two minutes `dmesg` showed 192 `usb 1-1-port3: over-current change` events.
- Each event reset the adapter: it came back in "Driver CDROM Mode" `0bda:1a2b` and then
  re-enumerated, 34 times.
- Each event also reset the touch panel's controller (MPI5001 `0484:5750`, on the same hub), 23
  times. Touch input dropped on the kiosk.
- While wlan1 sat DOWN (the state before provisioning), the bus was stable. With the radio up,
  the adapter draws more than the port supplies.
- Taking it down stopped the events: 0 in 30 s, with 0 touch resets.
**How to apply.**
- The Flock adapter needs a **self-powered USB hub** on a Nomad.
- `provision.sh` makes monitor mode opt-in (`--with-flock-adapter`), and the quick-start says
  to use the hub.
- On the reference Recon, the udev rule is parked at
  `/etc/udev/rules.d/70-sigint101-monitor.rules.disabled` until a hub is in place.
- After any USB or radio change, grep `dmesg` for `over-current` before calling it done.

## 2026-11-03: course on the Pi desktop — Chromium retitles itself; pcmanfm trusts only /usr/share
**Finding.**
- **Chromium rewrites its process title.** On the reference Recon, `/proc/<pid>/cmdline` for every
  kiosk Chromium process is ONE space-joined string with a single trailing NUL, not one element per
  flag. `pgrep -f` still matches (it searches the joined line). A test double that served neat
  argv lists passed, but an exact argv-element match found nothing on the real box. Only a dry
  run of `request_exit` against the reference Recon's real `/proc`, with signals recorded rather
  than sent, caught it.
- **pcmanfm prompts before running a desktop entry.** On a double-tap of a `Type=Application`
  `.desktop` in `~/Desktop`, libfm 1.3.2 (rpt18) treats any readable desktop entry as executable.
  It then asks "This text file seems to be an executable script. Execute / Execute in Terminal?"
  unless the global `quick_exec` is set. Neither the exec bit nor `gio` metadata helps: there is no
  trust attribute in this libfm.
  - The one prompt-free path is a `Type=Link` whose `URL` is a plain path (not `file://`) to an
    entry under `/usr/share/` or `/usr/local/share/`.
  - So the menu entry lives in `/usr/local/share/applications`, and the desktop icon links to it.
- **raspi-config B4 also writes the tty1 getty autologin.** The desktop boots and tty1 logs in too,
  so a leftover `~/.profile` kiosk hook would start a second compositor there. `install.sh`
  removes the hook by its markers.
**How to apply.**
- Match a Chromium process by a whole flag in the joined command line, never by argv element.
- Dry-run anything that picks processes to kill against the real target's `/proc`, recording
  signals instead of sending them.
- For a tap-to-launch desktop icon on Pi OS, use a Link to a `/usr/local/share/applications`
  entry; don't flip `quick_exec`, which changes every script on the desktop.
- Exit order matters: write the flag, then SIGTERM. The watchdog checks the browser first and the
  flag second, so it can never see "no browser" from an Exit without also seeing the flag.

## 2026-11-03: the instrument narration band shows ~30 words; a 120-word explain is ~3-4 screens
**Finding.** A render sweep of every lesson's demo/try/observe/explain at a forced 800x480 (dark
and red-night) measured the reading space. Under a live instrument the narration is a 90-94 px band
(224 px beside the M13 radar): three lines, about 30 words. A 60-word narration still scrolls
84-113 px in it. The explain body is 195 px tall; at 120 words its scrollHeight runs 550-980 px,
because the verdict box and the concept paragraph ride in the same scroll.
**How to apply.**
- Narration stays at 60 words or fewer and the explain at 120 or fewer.
  `tests/test_lesson_reading_load.py` enforces both.
- Put the one thing the learner must do in a narration's first ~30 words, where it shows without
  scrolling.

## 2026-11-03: theming the Pi desktop — where each setting actually lives
**Finding.**
- **`/usr/bin/labwc-pi` runs `rm ~/.config/gtk-3.0/gtk.css` at every login.** A user gtk.css
  disappears on the next boot. A named theme in `~/.themes/<name>/gtk-3.0/gtk.css`, selected with
  `gsettings set org.gnome.desktop.interface gtk-theme`, survives.
- **On Wayland pcmanfm reads one desktop file per screen.** On the reference Recon that file is
  `~/.config/pcmanfm/LXDE-pi/desktop-items-HDMI-A-1.conf`. A wallpaper written only to
  `desktop-items-0.conf` never shows. `apply-theme.sh` sets the keys in every
  `desktop-items-*.conf`.
- **wf-panel-pi is a GTK window named `PanelToplevel`.** Style it with `#PanelToplevel` in the GTK
  theme. Killing it is safe because `lwrespawn` restarts it with the new style.
- **`cmd | grep -q` fails under `set -o pipefail`.** grep exits on its first match, the writer
  takes SIGPIPE, and the pipeline returns non-zero even though the text was there. Capture the
  output first (`x="$(cmd || true)"`) and match it with `case`.
**How to apply.** Put desktop styling in a named theme rather than `~/.config/gtk-3.0`. Write
pcmanfm keys to every per-screen file. Check a `grep -q` pipeline under pipefail against the real
command, not a stub that prints one line.

## 2026-11-02: the ESP32-S2 Wi-Fi devboard — download mode needs a hand on RESET
**Finding.**
- The board on its own USB enumerates as `303a:0002 Espressif ESP32-S2`, which is the ROM
  download mode reached through its GPIO0 strap.
- esptool flashed Marauder and verified every region's hash. Its "hard reset" cannot leave ROM
  download mode over the S2's native USB, so the board stays in the bootloader until someone
  presses its RESET button.
- A full-flash read for a backup (`read_flash 0 ALL`) stalled at byte 159744 on every attempt,
  chunked reads included. The same run showed over-current events climbing on the reference Recon's
  bus (`overcurrent=177`), so power is a suspect, not proven.
- The official rollback image is the stock Blackmagic firmware from lab.flipper.net, used instead
  of a local backup.
- With the board on the Flipper's GPIO and the Flipper's USB-UART bridge on channel 1, the reference
  Recon has not yet shown the second CDC port.
**How to apply.**
- Budget one physical RESET press after any devboard flash.
- Take a devboard backup on a powered hub, or rely on the official image as the rollback.
- Prove the bridge's second CDC port (`ls /dev/ttyACM*` shows two) before building on it.

## 2026-11-03: the post-lesson check stage, and what fits beside it
**Finding.**
- A seventh rail pip (an intro lesson with a `check:`) squeezes "Locked until you predict" to two
  lines, 47px tall in the 37px rail, clipped top and bottom. `.rail--long` tightens its line height
  so both lines sit inside (measured 68–101px in the 66–103px rail).
- The check fits 800x480 with no scroll only if the prompt is 2 title lines, every chip label is
  2 lines or fewer, and the "Not yet" result (the chosen why plus the key's) is 4 lines or fewer.
  One 3-line chip pushed Complete to 481px; a 3-line prompt pushed it to 528px.
- A `why:` written as a plain YAML scalar must not contain ": " — the pack fails to parse and the
  whole server refuses to start.
**How to apply.** Keep check labels near 20 characters, each why near 90 with its label, and
re-run the 800x480 render (before and after commit, wrong answer) on any check copy change.

## 2026-11-15: deleting a PATH stub doesn't uninstall the tool; node's piped report isn't always TAP
**Finding.** On WSL (Ubuntu 26.04, node 26.13) the suite had two failures with no defect behind
either. Each test leaned on something its host supplied.
- **A `Box` stub can add a tool or stand in front of one, but deleting the stub only hands the
  name back to the host.** A box searches `/usr/bin` after its stubs. The no-fontconfig theme
  test deleted the `fc-cache` and `fc-list` stubs; where fontconfig is installed the real
  `fc-list` answered, found PT Mono in the box's own home (`apply-theme.sh` had just installed it
  there) and the script chose the font.
- **`node --test` has no one default report.** Up to node 22 a piped run prints TAP
  (`# fail 0`). From node 23 it prints the spec report (`ℹ fail 0`), piped or not. The wrapper in
  `tests/test_js_panels.py` read the default, so it failed with all 127 panel tests passing.
- **A `*.test.js` with no tests in it is reported as one passing test** (`# tests 1`,
  `# pass 1`, exit 0; seen on node 24.20 and 26.13). Fixed 2026-11-26: the wrapper runs each file
  on its own and takes that stand-in off the pass count, so a file must pass a test of its own.
**How to apply.**
- To stage "tool X is not installed", build a PATH with no X on it (`_path_without_fontconfig` in
  `tests/test_desktop_theme.py`) and assert X is absent before the run. Never rely on the dev
  host lacking it.
- Ask a tool for its machine-readable output by name (`--test-reporter=tap`) and read numbers
  from it. The default report is written for people and changes between versions.

## 2026-11-30: Zero card overflow can hide a third feedback line
**Finding.** At 800x480 the aviation sort feedback wrapped to three lines in every theme even
though the card reported zero overflow. The verdict, answer label, why and cite share the line budget.
**How to apply.** Check the rendered feedback's line count as well as card overflow, and tap every
choice. On a multi-answer card, let the why name both buckets and count misses by membership.

## 2026-12-24: What a browser test sees, and when
**Finding.** On a busy host several layout tests failed that were right about the page: they gave it two seconds to draw, or read a note that the next 900 ms poll had already replaced. Others passed
on broken pages, because they read `textContent` of hidden elements, or asked whether a text contains the expected words and not whether it is them.
**How to apply.**
- Hold the page's requests in the test's `fetch` and answer them one by one. Then no reading depends on the host's speed (`test_lesson_1_demo_waterfall_refused_restart_shows_reason_until_next_poll`).
- Read only what is painted, and compare a screen's title and copy as a whole. An extra word is as wrong as a missing one.
- A theme for a test or a picture is set on `.app[data-theme]`, not only on the html element.

## 2026-12-24: Comparing all lesson pages before and after a change
**Finding.** Clock, record id and lesson 28's send permit differ on every load. Masked, two runs of the same code are equal, and a change's reach shows page by page.
**How to apply.** Compare the tool with itself first. Don't store the pages' hashes in a test: every later change of a lesson would turn it red.

## 2026-12-24: The waterfall's colours and marks
**Finding.** The scale runs blue, green, yellow, red, so the strongest bin is darker than a weaker yellow one: colour shows power, brightness doesn't. The thin black lines are the unmeasured middle of
each 2.5 MHz hop (`spectrum.py`, `parse_line`); the dim seams are the hops' edges, 4 to 5 dB lower in the recorded sweep. A newcomer asks about both.
**How to apply.** Say "colour" in a lesson, and explain lines and seams before the first look. A short cue can be the resting text of a `data-tune-caption`: notes take its place while they last.

## 2026-12-24: Older tests know one screen per step
**Finding.** Twice the gate was red on a good change, both times in test files that no build order had named (`test_gallery_qa_*`, `test_exam_home_fit`, `test_renumber`, `test_updater_storage`, `test_challenges`, `test_theme_accessibility`,
`test_lane474_teaching`). They take the first panel of a step (`_section`), post answer keys a lesson never had, or pin words of a lesson.
**How to apply.** Before a lesson or a shared class changes, `git grep` tests/ for the lesson's number in `lesson_id=`, `/lesson/`, `pages[..]`, `lessons[..]` and `pack=`, for its old words and answer keys, and for the class. Name what you find in
the order. Use `_sections`, `_question_section`, `_panel_order` and `lesson.predict_prompt` in place of "the first".

## 2026-12-24: Locking an answer loads the page anew
**Finding.** What a script wrote into a panel is gone after "Lock it in": lesson 4 lost the clock error the learner had just measured, while the bar, drawn by the server, still showed it. A test that only switches `hidden` flags can't see that.
**How to apply.** Whatever must outlast the question comes from the server when the page is drawn. Test it with a real post to `/api/predict` and the page that follows.

## 2026-12-24: A confirmed retune must take the old sweep away
**Finding.** Between the answer of `/api/tune` and the next poll, the page showed the old stripes, command, Restart key and SNR beside the new frequency, marked LIVE.
**How to apply.** When the span changes, forget the last poll and clear everything drawn from it (`onResult` of the tuner in `waterfall.js`). A new readout that comes from the poll belongs there too.

## 2026-12-24: A test runner that got an empty list
**Finding.** `pytest` without a file runs the whole suite. A script that split a list of tests ran it five times at once, because the collection had failed and the list was empty. There is no `-n` on the development host, and `pytest | tail` ends with 0 all the same.
**How to apply.** Stop on an empty list, use `xargs -r`, print pytest's own exit code and compare the number run with the number collected.

## 2026-12-24: Save the newest state, not every step
**Finding.** A queue that sent every step of a lesson in order brought old places back: after an answer that had moved the lesson on, and from a page restored from memory. Three review rounds went into it.
**How to apply.** Where the server keeps only the last state, the page keeps one place and one mark "unsaved", sends one save at a time and then the newest, with `furthest` if the learner has been further. While an answer or Complete is on its way, nothing else goes out.

## 2026-12-24: The lesson's words and the controls screen
**Finding.** The controls screen hides panel headings (GAIN, CLOCK · PPM), and from AUTO one tap on + Gain goes to 0 dB. Texts that named a heading, or said "one tap up", sent the learner to nothing or the wrong way.
**How to apply.** Name what is printed on the button, and play each instruction from the state in which the lesson starts (`LESSON_RADIO_BASELINE`: AUTO, unless the pack has `sweep_gain` or `carries_radio_state`).

## 2026-12-24: A question is one line of text
**Finding.** The question is printed as one heading, so line breaks in the pack vanish and a small table runs together.
**How to apply.** Write comparisons in a question as sentences: "Left: ... Right: ...".

## 2026-12-24: Pictures that show what a finger never sees
**Finding.** A scripted `click()` makes the browser draw the keyboard frame around each heading; a press or a touch doesn't. For a day the pictures showed boxes the course doesn't have.
**How to apply.** Take pictures and test layout with real presses (`Input.dispatchMouseEvent`). A server left from an earlier run answers on the same port with the old code: check that yours came up.

## 2026-12-24: What a lesson carries over is gone at the next reload
**Finding.** `carries_radio_state` counts for the first opening only. An answer or a skip opens the page again, the radio goes back to the lesson's own start, and a baseline captured before no longer counts, since it belongs to its gain. A test with one opening stayed green.
**How to apply.** A setting that must hold through a lesson belongs to its pack (`sweep_gain`). Test it through answer, reload and the lesson after.

## 2026-12-24: A clean merge can leave an old answer key in a test
**Finding.** Two branches merged without a conflict there, but a test of one still posted answers the other had retired.
**How to apply.** After a merge, search tests/ for every key and sentence the other branch retired, then run the test files both touched.

## 2026-12-24: Looking at another process's open files
**Finding.** `os.path.realpath` on `/proc/PID/fd/N` raises when the file closes between its two looks. It failed a gate once in several runs.
**How to apply.** Use `os.readlink` and take FileNotFoundError as "not this one".

## 2026-12-25: A browser names the sending page when it loads a font
**Finding.** Font requests carry an Origin even on the same site. A proxy in front of the console that kept its own Origin made the render checks measure a fallback typeface.
**How to apply.** A proxy turns its own Origin into the console's.

## 2026-12-25: A test that calls the real kiosk exit leaves a marker
**Finding.** `sigint101-kiosk-exited` stays in the runtime folder of whoever ran the test.
**How to apply.** Give `create_app` a stand-in `kiosk_exit`.

## 2026-12-25: The render check isn't part of the gate
**Finding.** `make render-check` was red on main for a day without anyone noticing. It sees each page with every write refused, so what the course shows only when saving fails was on every screen it measured.
**How to apply.** Run it before each request that touches a screen, a style or a script, and compare with main: 688 pass on 2026-12-25.

## 2026-12-25: Measure the text, not the element around it
**Finding.** A check for hidden text that asked the elements passed a paragraph of no height and failed one with `display: contents`.
**How to apply.** Take the text's own place from a Range, and look whether anything between it and the scrolling body cuts it.

## 2026-12-25: A planted fault can be overridden
**Finding.** A stronger style rule won over the planted one, and the check looked blind.
**How to apply.** Plant with `!important`, in a copy of the tree, and look that the fault is there before trusting a green check.

## 2026-12-25: rsync passes a closed folder's rights on
**Finding.** `rsync -a root/ TARGET/` gives the target's `/` the 700 of the folder it came from.
**How to apply.** `chmod 755` on the target afterwards.

## 2026-12-27: A rehearsal presses what the reader presses
**Finding.** Exit was called directly in the rehearsal, so nobody saw that the home screen, and Exit with it, could not be reached with the recorded signal.
**How to apply.** Walk the rehearsal with real presses from the first screen to Exit.

## 2026-12-27: An always-on-top window covers a full-screen page
**Finding.** A status panel of the desktop lay over the course. Only a picture taken on the device showed it.
**How to apply.** Take a picture of the device's own screen after the start. Such a window may have no name: find it by its class.

## 2026-12-27: A word in an old test can be a rule
**Finding.** The learner scan banned the device's other name on purpose; the test wasn't out of date.
**How to apply.** Read where a test comes from before changing it, and turn the rule round on purpose.

## 2026-12-27: A renamed word also lives inside patterns
**Finding.** Replacing "Recon" left the word in lower case and inside search patterns. Twelve tests went red. Five bans stayed green and could no longer fail, because they still looked for the old word. One test expected a line of `deploy/provision.sh` that had not been changed.
**How to apply.** Search for the letters alone, whatever the case, in every folder. A ban that looks for the old word needs a look of its own, since it never goes red.

## 2026-12-27: The gate needs the commit in its mirror
**Finding.** The gate finds a branch's commit only after a review order on that very commit has put it there.
**How to apply.** Order the review first, then the gate, both on the same pushed commit.
