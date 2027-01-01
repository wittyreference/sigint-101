# SIGINT 101: quick start

## Turn it on
Power on the Nomad. In a minute or two the Raspberry Pi desktop starts and the course opens
full-screen on top of it, by itself. Everything is driven by touch. **Back** is in the status bar at
the top of every screen except home, and the home screen lists the units in order.

**The check.** Each lesson invites you to predict before you watch, with no score shown for that
call. Lessons 1–11 and 40–45 end on a scored, one-question **check** about a new situation on the same idea.
Your answer shows **Right** or **Missed** with the reason. You can tap **Try another** to see the
reason for a different choice. Your first answer stays on record. Tap **Complete lesson** to finish.

## Leaving the course, and coming back
- **Exit.** On the home screen, the top-left control is **Exit SIGINT 101**. Tap it to close the
  course window. You are left on the Pi desktop, and your progress is kept.
- **The desktop.** Everything a Pi desktop has is there:
  - the menu (top left), with a terminal, the file manager and **Shutdown**;
  - the network menu (top right, the Wi-Fi icon).
- **Joining Wi-Fi.**
  1. Tap the Wi-Fi icon at the top right and pick your network.
  2. The on-screen keyboard comes up for the password. If it doesn't, tap the keyboard icon in the
     top panel.
  3. Type the password and connect.
- **Back to the course.** Double-tap the **SIGINT 101** icon on the desktop, or pick **SIGINT 101**
  from the menu (under Education). It opens full-screen again.
- **If the course crashes,** it reopens by itself within about ten seconds. After you Exit, it stays
  closed until you open it again or restart the box. A restart always comes back into the course.

**Before the box is powered, put an antenna on the LoRa jack, and leave it on.** The LoRa radio
runs Meshtastic and can transmit by itself, and transmitting into an open jack can damage it.

## What's in the box
- **A Raspberry Pi 4** running Debian Bookworm. That is the computer, and the course runs on it.
- **The built-in RTL-SDR receiver** (RTL2832U, about 24 MHz to 1.7 GHz). It is the radio behind
  the waterfall and most of the decoders.
- **The LoRa HAT** (900 MHz) running `meshtasticd`. It is a Meshtastic node of its own.
- **The 800×480 touch panel.**

The course never draws a signal it didn't receive. An empty band is the honest answer when
nothing is on the air, or when the antenna doesn't suit the band.

## Themes
Tap the theme button in the status bar to cycle **dark → sunlight → red-night**. Sunlight is
for outdoors. Red-night keeps your night vision. The box remembers your choice.

## License exam trainer
Tap the **License exam** tile (EXAM) on the home screen: it follows the units at the end of the
tile grid, so scroll the grid down to reach it. It has study cards drawn from the official
Technician question pool and a 35-question practice exam.

## Kit pieces some lessons use
| Piece | Lessons |
|---|---|
| ANT500 telescopic antenna (75 MHz–1 GHz, 20–88 cm, SMA male) | Ships on the Nomad's SDR jack. M6–M7 antennas, plus FM reception for M1–M4 and M12 |
| Fitted 915 MHz LoRa whip (about 17 cm) | Stays on the Nomad's LoRa jack whenever it is powered. The fixed 915 MHz example in M6; live radio for M11, M28 and M44 |
| Your own Flipper Zero (not shipped; use a **data** USB cable) | L29 meets it. The shipped Marauder Wi-Fi board fits it |
| Marauder Wi-Fi board (shipped; it fits your own Flipper Zero) | L24 Flock detector and L53 compare two receivers use it as the Wi-Fi monitor |
| Orbic hotspot running Rayhunter (SIM card seated) | L25 and Unit 14's live panels (L46 to L50). Power it from its own battery, or from a charger if you have one. Join the Orbic's Wi-Fi to read its reports. You can finish the lessons without pairing. |
| A second Meshtastic node | L10 LoRa and L28 Meshtastic need someone to hear. Attach the antenna before powering it and leave it on. Match the box's region, Long Turbo preset and default primary channel. The Cardputer with its LoRa cap, below, is that node |
| PortaPack H4M handheld SDR (shipped, with its antennas and a fitted microSD card) | L34 to L39 use it |
| Baofeng handheld radio (hand-over) | L40 to L45 use it |
| M5Stack Cardputer pocket computer (hand-over) | L31 meets it. L32 and L33 use it too. With its LoRa cap it is also the second node for L10 and L28 |
| Flock-You handheld detector (hand-over) | L51 to L54 use it |

**Tower clues.** The Rayhunter panel only reads reports. Use Rayhunter's own web page to stop or
start recordings or export files. In the panel, **CONNECTED** can mean waiting for analysis or
not recording. Stopped warnings, if shown, say **Last recording**. A quiet report does not prove
there is no catcher.

## Set it up for your site
A few lessons need facts about where the box lives. Set them once, at provisioning. Each one has a
default, but the defaults describe the place this course was built, not yours.

| Variable | What it is | Default | Used by |
|---|---|---|---|
| `SIGINT101_RDS_HZ` | Your strongest local FM station, in Hz (e.g. `94700000`) | `106500000` | M12: the station redsea decodes RDS from |
| `SIGINT101_REF_HZ` | A steady local FM station, in Hz: the reference a baseline is measured against | `106500000` | M3: the provenance panel's reference level |
| `SIGINT101_RX_LAT`, `SIGINT101_RX_LON` | The box's latitude and longitude, in decimal degrees | not set | M13: places aircraft on the radar by range and bearing |
| SIGINT101_FLOCK_SOURCE | The Flock detector's Wi-Fi monitor. Set marauder for the kit's Marauder board on your Flipper (Flipper: GPIO → USB-UART Bridge, USB Channel 1) | not set (a USB Wi-Fi adapter on wlan1, not in this kit) | L53 and the Operate Flock panel (L24 plays a recording) |

- **Finding your stations.** Open Lesson 1 and look at the FM band. The brightest stripe is your
  strongest station. Tap it, or step to it with − and +, and read its frequency off the dial. Pick
  a station that stays bright night after night for the reference. Both must be real US FM
  channels: 88.1 to 107.9 MHz on an odd tenth, such as 94.7. Any other value is ignored, and the
  lesson's dial shows which station is actually in use.
- **Without a location,** the ADS-B scope says "receiver location not set" and still counts
  aircraft. It never guesses where you are.

To set them, add a drop-in to the lesson server. It survives updates:

```
systemctl --user edit sigint101
```

In the editor that opens, add:

```
[Service]
Environment=SIGINT101_RDS_HZ=94700000
Environment=SIGINT101_REF_HZ=94700000
Environment=SIGINT101_RX_LAT=40.7128
Environment=SIGINT101_RX_LON=-74.0060
Environment=SIGINT101_FLOCK_SOURCE=marauder
```

Save it, then run `systemctl --user restart sigint101`.

## Getting a terminal
Exit the course and open **Terminal** from the desktop menu, or SSH in. The course lives in
`~/sigint-101`.

## Updating
If the desktop menu has **Updates** under **Education**, exit SIGINT 101 and use that entry or
accept the offer at startup. See [Device updates](device-updates.md) for going back offline
and removing it.

The instructions below cover manual provisioning, including devices without Updates.
Running `deploy/provision.sh` or `deploy/install.sh` by hand can change the first installation
and restore the original startup entry. The switch file still selects the downloaded course.
Run `device_updates/install.sh` again with the two trusted public keys and `course` to
restore the startup page. A changed first commit must be supported by future releases.

Connect the box to a network to update. When the box is offline, keep using the installed course
and retry the update once it is online.

### One-time update for older checkouts
If `~/sigint-101/deploy/provision.sh --help` omits the line about restarting after a guarded
checkout update, run this one-time pull before running provisioning. Finish any other installer
or desktop Open first. Use it on a clean `main` checkout with the public course repository as
`origin`.
If you follow another branch, fast-forward that branch explicitly using `pull --ff-only origin`
with its branch name. If Git refuses, keep the current checkout and resolve the error before
continuing. Save local edits first if Git reports any. The command stops on a diverged branch.

```
git -C ~/sigint-101 pull --ff-only origin main
```

### Preview the update
The preview reports the changes using the current checkout. Review its output before applying.
If it reports local edits, save them before retrying. If it reports a different branch or origin,
verify the checkout and origin, and use `--branch NAME` in both commands for an intentional branch.
If it cannot reach the repository, keep using the installed course until the connection is back.

```
~/sigint-101/deploy/provision.sh --check
```

### Apply the update
Provisioning waits for any active installer or desktop Open, checks the checkout, fast-forwards
it, and restarts in the updated script before applying the remaining steps. If the fast-forward
fails, resolve the Git error before retrying. If provisioning reports enrollment, it stops without
changing the course. The installed course keeps working.

```
~/sigint-101/deploy/provision.sh && sudo reboot
```

The reboot also puts the desktop account in the `sigint101-capture` capture group; until then,
the Flock source reports that `tcpdump` is not installed.

The script can be re-run safely, and it skips anything already in place. Your progress lives in
`~/sigint-101/data` and survives updates. Routine provisioning reports the radio's region, preset,
power and transmit state and preserves those settings. It warns when the region is unset. A routine
apply attempts one transmit-off write only if an interrupted bench setup left that restoration
pending and the radio reports a set region with transmit on. `--check` previews any recovery.
If the region still reads unset, the pending marker stays. Rerun provisioning after the region
settles, or retry bench setup with `--configure-lora` if it stays unset. If recovery reads back
US and Long Turbo with the preset enabled, it records those one-time defaults as applied.
The Meshtastic CLI sends the whole LoRa configuration when it writes the transmit-off setting.

### Setting up the bench radio
Fit the antenna before bench setup because the firmware may transmit briefly when the region is
first set. To apply the course's US and Long Turbo defaults deliberately, run
`~/sigint-101/deploy/provision.sh --configure-lora`. Add `--check` to preview the changes.
The defaults use an 8 dBm ceiling for the 500 kHz Long Turbo setup on the Ebyte E22-900M22S.
The module's FCC grant lists 0.0076 W conducted.
Look up FCC ID 2ALPH-E22900M22S (grantee `2ALPH`, product `-E22900M22S`, granted October 29, 2021).
[FCC Equipment Authorization records](https://apps.fcc.gov/oetcf/eas/reports/GenericSearch.cfm)

The box ships with transmit off; lesson 28, "A Message That Hops", shows how to turn it on.

If provisioning reports pending restoration with a set region, rerun provisioning to check and
restore transmit-off before using the radio. If it reports that the region is still unset and
transmit reads off, wait for the region to settle and retry bench setup if it stays unset.

With `--configure-lora`, provisioning caps automatic power (0) and values above the ceiling.
It leaves lower settings alone. For a kit with a different module, use the conducted power listed
in its own FCC grant to choose the ceiling
`SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM`. Set `SIGINT101_MESHTASTIC_TX_POWER_DBM` only to request an
exact power at or below that ceiling. Both variables take nonzero whole numbers from -9 to 22 dBm,
the SX1262 range. For a module with an amplifier, configure its gain in meshtasticd with
`TX_GAIN_LORA` so the power setting accounts for that gain.
[Meshtastic amplifier gain handling](https://github.com/meshtastic/firmware/blob/6d41e279f1f5/src/mesh/RadioInterface.cpp#L951-L973)

### Optional decoders
Three decoders are not installed by default: digital voice (M27), SatDump (for the rack's Meteor-M
LRPT instrument) and SSTV (M25). Until they are, those instruments say so; lesson 26 ships a
recorded NOAA-19 APT image instead. To build them, run
`~/sigint-101/deploy/provision.sh --with-optional` (expect a few hours on a Pi 4).

## When something's off
- **The panel is blank or shows an error:** run `systemctl --user restart sigint101`. The panel
  reconnects on its own.
- **Logs:** run `journalctl --user -u sigint101 -b`. The journal is kept across reboots.
- **Powering off:** exit the course and use **Shutdown** in the desktop menu (or run
  `sudo poweroff`) before cutting power.

## Low-battery safe shutdown
`deploy/provision.sh` installs the non-root low-battery power watcher (`sigint101-power.service`)
and the learner-session desktop notice (`sigint101-power-notice.service`). When
`/etc/sigint101/power.conf` does not exist, `deploy/provision.sh` writes it with
`SIGINT101_POWER_THRESHOLD_V=9.9` (3.3 V per cell on the 3S pack), so provisioned units arm at
9.9 V; it never overwrites an existing file. The watcher code keeps no threshold of its own and
reads only `/etc/sigint101/power.conf`.

### Changing the threshold
1. Choose a threshold strictly between `8.0` and `12.6` V with enough margin for the 60 s hold,
   60 s notice, and clean OS shutdown.
2. Edit `/etc/sigint101/power.conf` as root (`deploy/provision.sh` never overwrites an existing
   file). Each line must be blank, a `#` comment, `SIGINT101_POWER_THRESHOLD_V=<decimal>`, or
   `SIGINT101_POWER_RECOVER_V=<decimal>` (no UTF-8 BOM, quotes, `export`, key whitespace, unknown
   keys, or duplicate assignments):

   ```
   sudo install -d -m 0755 /etc/sigint101
   sudo tee /etc/sigint101/power.conf >/dev/null <<'EOF'
   SIGINT101_POWER_THRESHOLD_V=<MEASURED_V>
   # Optional recovery hysteresis in (0.0, 1.0] V above the threshold:
   # SIGINT101_POWER_RECOVER_V=0.15
   EOF
   sudo chmod 0644 /etc/sigint101/power.conf
   ```

   Replace `<MEASURED_V>` with your chosen threshold (for example `9.50`, strictly between `8.0`
   and `12.6` V). Any unset, blank, non-numeric, or out-of-range value keeps the watcher disarmed
   with zero I2C reads.
3. Restart the watcher and confirm it is armed in the journal:

   ```
   sudo systemctl restart sigint101-power.service
   journalctl -u sigint101-power -b
   ```

   Look for `armed at <X.XX> V` (and no `not authorized to power off` error).

When armed and discharging below the threshold for 60 continuous seconds, the watcher writes
`/run/sigint101-power/notice.json` and starts a 60-second countdown. The course shows a high-contrast
`LOW BATTERY` banner below the status bar (leaving **Back** and **Exit** tappable), and
`sigint101-power-notice.service` shows a critical desktop notification in the learner's session so
anyone on the desktop or in Terminal is warned too. Plugging in the charger cancels the countdown
and clears both notices immediately. If the warning stops updating, the banner and the desktop
warning stay up until the countdown ends, with the line "This warning is no longer updating." If
automatic `systemctl poweroff` ever fails, both notices stay visible with the retry countdown and
tell you to save and shut down manually.

### Off switch
- **Disarm cleanly (keeps the service installed, zero I2C reads):** comment the
  `SIGINT101_POWER_THRESHOLD_V` line out in `/etc/sigint101/power.conf` (or empty the file) and
  restart the watcher. Do not delete the file: a deleted `/etc/sigint101/power.conf` comes back at
  9.9 V on the next `deploy/provision.sh` run, while an existing commented or empty file is kept.

  ```
  sudo sed -i 's/^SIGINT101_POWER_THRESHOLD_V=/# SIGINT101_POWER_THRESHOLD_V=/' /etc/sigint101/power.conf
  # Or empty the file:
  # sudo truncate -s 0 /etc/sigint101/power.conf
  sudo systemctl restart sigint101-power.service
  ```

- **Disable or mask completely (preserved across future `deploy/provision.sh` runs):**

  ```
  sudo systemctl disable --now sigint101-power.service
  # Or prevent any activation:
  sudo systemctl mask --now sigint101-power.service
  # Optional: also stop the learner-session desktop notice:
  systemctl --user disable --now sigint101-power-notice.service
  ```

- **Re-running `deploy/provision.sh` during a notice:** plug in the charger before running updates.
  If `provision.sh` restarts `sigint101-power.service` while a countdown is active, the watcher
  clears `/run/sigint101-power/notice.json` on shutdown and starts a fresh 60 s hold and 60 s notice
  if the pack is still low.

## Meteor LRPT gallery
An earlier pass's pictures stay servable during its receipts, even if the radio starts another
pass. A completed pass with pictures waits up to 3 seconds to enter publication; if the earlier
pass is still publishing or reporting when that wait ends, the next pass is interrupted with no
publication and no receipt credit. A reception hook that never returns keeps the slot, so later
publishable passes time out until the console restarts.
