# SIGINT 101 HIL evidence, 2026-11-27 to 2026-11-30: public-scrubbed copy

Built 2026-12-03 by a lab Claude session (a subagent did the scrub and first reading; the owning session
corrected four readings from its own observations, marked **[owner]**). Paths are relative to `public-scrubbed/`.
The private, unchanged original is in the lab's private record (never public).

## What this folder carries

This set was curated for the public repo on 2026-12-03 from the scrubbed copy the sections below describe. Paths are
relative to this folder, which stands where `public-scrubbed/` stood. It carries 79 of that copy's 899 files (898
plus this SUMMARY): this SUMMARY, 71 text logs and data files, one script and six screenshots.

- Screenshots: only six are carried, each the visual half of a verdict: `kiosk-checks-20261127/r01-home.png`, the three
  `kiosk-checks-20261127/r18/L04-dark-00-check*.png`, `kiosk-checks-20261127/r39p/send/r39-send2.png` and
  `bench-20261130/r20/waterfall-dark.png`. The ~750 static lesson screenshots of the R13 walk and the other screenshots
  that don't show a verdict were left out.
- R39 paired send: the paired PASS rests on that one screenshot, `kiosk-checks-20261127/r39p/send/r39-send2.png`.
  `r39-send1.png` was a byte-identical duplicate and is left out; the receive-side shot was removed earlier for a node ID.
- C59 kiosk exit/reopen: its two kept frames showed only the home screen, so C59 has no screenshot here, and no file
  records its verdict.
- Privacy: the journal cursors (`kiosk-checks-20261127/r19/cursor.txt`) were left out; the provision checks' hand-over
  lines that counted how the unit can be reached now read `[unit configuration counts removed]`; the 0.3 wide-sweep
  spectrum (`bench-20261130/sweep.csv`) was left out because it covers the FM band, and its reading is kept in words in
  §3. FM broadcast-band frequencies tied to a reception or measurement, and retune values that the repo does not
  already hold, read `[a local FM station]` or `[FM station]`; course defaults and test values already in the repo stay.
- All times in this folder are UTC; local-clock stamps were converted. The stamps in `kiosk-checks-20261128/r19.log`
  could not be confirmed as local or UTC, so they read as offsets from its first line (T+0s to T+30s).
- Also not carried: 16 of the 17 harness scripts (only `bench-20261130/cap433.sh`, the evidence for 0.4, is here), the
  10 empty logs and the 14 binaries (course SQLite files, lock files, the satdump product stub and its empty CADU).
- In §3 a path to a file that is not here is marked "(not carried)". The appendix lists every PNG and binary of the
  scrubbed copy and is not marked row by row: of its rows, only the six screenshots above are carried.

## 1. Sizes

| | du -sh | Files |
|---|---|---|
| source (unchanged copy of the reference Recon's four sets) | 779M | 5,006 |
| public-scrubbed/ | 54M | 898 (784 PNG, 14 other binaries, 100 text) |

Private original verified against the reference Recon by `rsync --checksum --dry-run`: 0 differing items in all four sets.

## 2. What was scrubbed (kinds and counts, never values)

Text replaced in file contents only; no file or folder name held an identifier.

| Kind | Replacements | Files | Replaced with |
|---|---|---|---|
| Home paths | 255 | 27 | `~/…` |
| User names | 362 | 15 | `<user>` (305 in `pytest-of-<user>` paths); 2 operator initials → "the operator" |
| Device serials (RTL-SDR serial, one 433 MHz sensor ID) | 20 | 6 | `<serial>` |
| Wi-Fi SSID | 5 | 3 | `<ssid>` |
| Journal cursor IDs | 2 | 1 | `<id>` |
| Host names, IPs, MACs, node IDs in text, secrets | 0 | 0 | none present (r04's password/api_key strings are the course's own test fixtures) |

Kept on purpose: commit SHAs; rtl_ais source/patch hashes; random capture/run/DevTools UUIDs; USB vendor/product IDs;
frequencies, FM spectrum and local-time stamps (measurement data; together they narrow the lab to a broadcast region).
This public copy leaves the FM spectrum and reception-tied station frequencies out (course defaults and test values the repo
already holds stay) and gives every stamp in UTC, or for `kiosk-checks-20261128/r19.log` as an offset from its first line
(see "What this folder carries").
**Open for the EM:** all 11 provision checks print the course's GitHub URL, which names the owner's handle. The repo
is already public under that handle, so it was kept; one substitution removes it if wanted.

Excluded:
- 19 Chromium profile folders (~700 MB): `r39-prof-*` ×6, `kc-prof-*`, `kc-look-*`, `walk-prof-*` ×3, `shot-prof-*` ×3,
  `f-prof-*`. `walk-data-*` kept (course SQLite only, checked clean).
- `bench-20261130/data8064/captures/c-…/…sigmf-data` (4.5 MB IQ); its `.sigmf-meta` kept, scrubbed.
- 11 PNGs, each viewed: desktop file manager with a home path (`panel-final`, `panel-0950`, `r01-before-open`,
  `r01-home-plus5`, `c59-kiosk-2`); RTL-SDR serial (`logbook/00-dark-logbook`); Meshtastic node ID
  (`r39p/recv/r39-receive`, `padded/send/r39-send1`, `padded/send/r39-send2`); Wi-Fi SSID (`stages/L39-dark-01-operate`,
  `stages/L39-dark-02-observe`).
- PNG vetting (no OCR): every one-off screenshot viewed; all 126 dark-theme lesson screens viewed; 60 red-night and
  sunlight live-decoder screens (lessons 10–16, 26–28) viewed; ~540 static lesson-text screens inferred clean, not
  viewed one by one. Lesson 19's screenshots show 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab
  address: kept.

## 3. Per-check results

Results without a printed verdict are readings of the logs, marked (inferred). SHAs: 11-27's R03 reports
`main @ 71ff5d6` (other 11-27 checks inferred on it); 11-28 prints none; 11-29 files carry their own; 11-30 bench
checks ran on `2226fbf` except 0.5a's re-run on `6508196` **[owner]**.

**2026-11-27 (71ff5d6)**

| Check | Result | Evidence |
|---|---|---|
| R01 course opens | no verdict; `r01-home.png` shows the course | `r01-home.png`, `course-open.log` |
| R03 provision check | partial: 2 pending, 3 warnings | `r03-provision-check.log` |
| R04 selftest | **FAIL**: 110 failed, 4 errors; cov 96.7%; Node.js and jq not on PATH | `r04-selftest.log` |
| R12 render-check run 1 | **FAIL** (harness): 12/12 pass, then cleanup OSError | `r12-render-check.log` |
| R12 run 2 | **PASS** 12/12 | `r12-render-check-run2.log` |
| R13 lesson walk, 3 themes | completed: 182 screens/theme, rc=0 | `r13-*.log`, `themes.log` |
| R17 early Commit | **FAIL** (inferred): browser validation fired | `r13-dark.log` |
| R18 failed save then retry | **PASS** (inferred) | `r18/` |
| R19 radio deauthorized | **FAIL** (inferred): radio still reported present | `r19/api-deauth.txt` |
| R20, R21, R22 sweep stall/recovery/fds | **PASS** (inferred) | `live-sweep.log` |
| ppm | no result: no 19 kHz pilot | `live-sweep.log` |
| R23 kill and retune | **FAIL** (inferred): 3 of 4 decoders stayed stopped | `live-decoders.log` |
| R24, R25, R26 | **PASS** (inferred) | `live-adsb-ais.log`, `live-decoders.log` |
| R27 receptions logged | **PASS** (inferred): 5 Acurite receptions | `live-r27.log` |
| LoRa tx_power 30 → 8 dBm | **PASS**, read back | `txpower-20261127T215737Z.log` |
| Battery gauge | 12.296 V, 92% | `gauge-raw.txt` |
| R39 run 1 | **FAIL** (harness): connection refused, no sends | `r39/r39.log` |
| R39 run 2 (negative path, no partner) | **PASS** as designed: 5 sends, all MAX_RETRANSMIT | `r39/r39-run2.log` |
| R39 paired | **PASS**: "a node repeated it" | `r39p/send/r39-send2.png` |

**2026-11-28 (no SHA printed)**

| Check | Result | Evidence |
|---|---|---|
| R04 selftest | **FAIL**: rc=2, 124 failed, 4 errors; cov 96.66% | `r04-selftest.log` |
| R19 re-run | **PASS** (inferred): absent via sysfs, honest refusal | `r19.log` |
| C59 kiosk exit/reopen | no verdict in files (home, desktop, home) | `c59-kiosk*.png` (not carried) |
| L05, L39 stage walk | completed: 10 screens | `drive.log`, `stages/` (only `stages/results-dark.json` carried) |
| L39 real nmcli survey | works: 1 cached AP | `nmcli-real.txt` |
| R39 padded, 50 dB stacks both ways | **PASS** both directions with ACK **[owner]**: −101/−113 dBm (screenshots excluded) | none kept |
| Padded SDR spectrum 906.5–911 MHz | no burst visible: max −38.04 vs −39.21 dB median | `padded/sdr.csv` |

**2026-11-29 deploys and render checks**: 9 deploys ok; 10 prov-checks partial (26 ok, 14 pending = Node line + 13
disarmed power-watcher lines, 3 hand-over warnings). render_check, all PASS, 0 FAIL:
none/11-29 06:46 133/133 · f11329e 187/187 · d25a649 193/193 · 2e80de5 199/199 · 842409a 214/214 · 7702d22 235/235 ·
129d69d 244/244 · 5f784ee 253/253 · 68780e1 253/253 · 30bf7cd 253/253
(`kiosk-checks-20261129/{install,prov-check,render_check}-<sha>.txt`). Lesson-1 stage walk on 129d69d: **PASS**
**[owner]**: all 7 stages opened before a prediction, no "Locked until you predict", nudge shown; output went to
stdout, so `walk/walk-console.log` is empty.

**2026-11-30 bench section 0 (2226fbf; 0.5a re-run on 6508196)**

| Check | Result | Evidence |
|---|---|---|
| 0.3 wide sweep 24–1000 MHz | completed, 349 rows; flat (stack on SDR jack), so no valid L3 pick. In words (the spectrum is not carried): median −29.1 dB, max −19.7 dB; in the FM band 1 local station showed through the stack, 6.7 dB above the band's median | `sweep.csv` (not carried) |
| 0.4 cap433.sh | prepared, not run by design (waits for the bare SDR jack) **[owner]** | `cap433.sh` |
| 0.5a learner capture 433.92 MHz | **FAIL** on 2226fbf ("could not set up the tuner", R828D's benign "PLL not locked"); **PASS** on 6508196 after PR 235: saved 4.5 MB **[owner]** | `data8064/events.jsonl`, `.sigmf-meta` |
| 0.5b satdump dry run (#98, #100) | **PASS**: serial selected, gain 49.6, offline start with missing TLE, no fetch | `satdump-dry/` (its two binaries not carried) |
| 0.5c R23 re-run | **PASS**: 4/4 decoders on new frequency, no stale reason, old group empty | `r23.jsonl` |
| 0.5d R20 rtl_test hold | **PASS**: reason shown in full (scrollable), recovery to one rtl_power | `r20/`, `events.jsonl` |
| 0.5f R15 larger text | out of scope (EM ruling; the owner's 11-27 rule); clip list is information only **[owner]** | `f.jsonl` |
| 0.5f R17 early Commit | **PASS** by design (EM ruling); close read: hint "Choose one, comrade" → "Choice set. Ready to commit.", Commit enabled **[owner]**; wording differs from #113's PR text | `f.jsonl`; close read was stdout |
| 0.5f R18 emblem, tile code, Unit 4 scroll, rack keys | **PASS** | `f.jsonl` |

## 4. Still open on the bench

1. LoRa delivered case (M28, r39d.py) and optional step 15, with all four stacks on, on the owner's "stacks on".
2. Then the owner bares the reference Recon's SDR jack (ANT500): FM sweep and the L3 quiet span, R30/R31, cap433.sh with the owner's sensor,
   0.5e (rtl_433 logbook stamp), 0.5g (R28, lesson 4 clock error); the panel walk; Meteor on a real pass (satdump and
   sstv ARE installed **[owner]**); the charger-out battery run.
3. Over-the-air decodes for ADS-B, AIS, APRS, ACARS, POCSAG, RDS, DMR need antennas or traffic; ppm needs a strong stereo
   FM station.
4. Selftest on the Recon: Node.js 20.11+ and jq, then re-run (11-28 also had 8 failures not due to missing tools).
5. Flock adapter (powered hub, lesson 18); Orbic/Rayhunter (lesson 19); Flipper on USB (lesson 29).
6. Hand-over: 14 pending provision items (Node + disarmed power watcher) and the three hand-over hygiene warnings [unit configuration counts removed].
7. The live panel itself: grim cannot capture HDMI-A-1, so on-panel looks remain the owner's eyes.

## Appendix: every kept PNG and binary (from the subagent)
| File | Could it show a host name or serial? |
|---|---|
| `bench-20261130/data8064/captures/.staging/.create.lock` | empty lock file |
| `bench-20261130/data8064/captures/.store.lock` | empty lock file |
| `bench-20261130/data8064/exam.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `bench-20261130/data8064/progress.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `bench-20261130/f/r15_-dark-x1.5.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r15_-red-night-x1.5.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r15_-sunlight-x1.5.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r15_exam-dark-x1.5.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r15_exam-red-night-x1.5.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r15_exam-sunlight-x1.5.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r17_exam-dark.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/f/r17_exam_sim-dark.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `bench-20261130/r17/walk-data-gw0j2u4z/exam.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `bench-20261130/r17/walk-data-gw0j2u4z/progress.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `bench-20261130/r17/walk-data-vbavtyvg/exam.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `bench-20261130/r17/walk-data-vbavtyvg/progress.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `bench-20261130/r20/waterfall-dark.png` | operator-mode waterfall STOPPED with rtl_power stderr (device name only, no serial); viewed |
| `bench-20261130/satdump-dry/meteor/work/dry/MSU-MR/product.cbor` | satdump MSU-MR product stub from the dry run (444 B); no identifier |
| `bench-20261130/satdump-dry/meteor/work/dry/meteor_m2-x_lrpt.cadu` | empty (0 B) satdump CADU from the dry run |
| `kiosk-checks-20261127/db-snapshot/exam.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `kiosk-checks-20261127/db-snapshot/progress.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `kiosk-checks-20261127/lora-strip/00-dark-operate_lora.png` | operator-mode LoRa panel, no packets; viewed; no identifier |
| `kiosk-checks-20261127/r01-home.png` | course home screen; viewed; no identifier |
| `kiosk-checks-20261127/r13-dark/L01-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L01-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L01-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L01-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L01-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L01-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L01-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L01-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L01-dark-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L01-dark-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L01-dark-06-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L01-dark-07-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L02-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L02-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L02-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L02-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L02-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L02-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L02-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L02-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L02-dark-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L02-dark-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L02-dark-06-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L02-dark-07-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L03-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L03-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L03-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L03-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L03-dark-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L03-dark-06-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-07-check-after-retry.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-07-check-save-failed.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L03-dark-07-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L04-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L04-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L04-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L04-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L04-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L04-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L04-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L04-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L04-dark-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L04-dark-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L04-dark-06-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L04-dark-07-check.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L05-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L05-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L05-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L05-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L05-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L05-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L05-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L05-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L06-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L06-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L06-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L06-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L06-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L06-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L06-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L06-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L07-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L07-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L07-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L07-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L07-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L07-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L07-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L07-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L08-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L08-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L08-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L08-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L08-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L08-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L08-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L08-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L09-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L09-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L09-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L09-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L09-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L09-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L09-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L09-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L10-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L10-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L10-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L10-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L10-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L10-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L10-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L10-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L11-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L11-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L11-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L11-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L11-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L11-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L11-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L11-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L12-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L12-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L12-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L12-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L12-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L12-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L12-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L12-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L13-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L13-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L13-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L13-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L13-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L13-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L13-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L13-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L14-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L14-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L14-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L14-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L14-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L14-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L14-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L14-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L15-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L15-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L15-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L15-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L15-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L15-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L15-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L15-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L16-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L16-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L16-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L16-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L16-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L16-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L16-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L16-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L17-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L17-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L17-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L17-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L17-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L17-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L17-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L17-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L18-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L18-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L18-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L18-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L18-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L18-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L18-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L18-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L19-dark-00-frame.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-01-demo.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-02-try.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-03-predict-chosen.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-03-predict-early-commit.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-03-predict.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-04-observe.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L19-dark-05-explain.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-dark/L20-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L20-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L20-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L20-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L20-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L20-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L20-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L20-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L21-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L21-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L21-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L21-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L21-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L21-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L21-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L21-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L22-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L22-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L22-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L22-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L22-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L22-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L22-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L22-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L23-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L23-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L23-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L23-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L23-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L23-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L23-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L23-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L24-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L24-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L24-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L24-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L24-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L24-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L24-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L24-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L25-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L25-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L25-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L25-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L25-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L25-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L25-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L25-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L26-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L26-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L26-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L26-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L26-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L26-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L26-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L26-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L27-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L27-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L27-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L27-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L27-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L27-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L27-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L27-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L28-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L28-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L28-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L28-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L28-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L28-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L28-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L28-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L29-dark-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L29-dark-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L29-dark-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L29-dark-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L29-dark-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L29-dark-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-dark/L29-dark-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-dark/L29-dark-05-explain.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L01-red-night-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L02-red-night-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L03-red-night-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L04-red-night-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L05-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L06-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L07-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L08-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L09-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L10-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L11-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L12-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L13-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L14-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L15-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L16-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L17-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L18-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-00-frame.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-01-demo.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-02-try.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-03-predict-chosen.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-03-predict-early-commit.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-03-predict.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-04-observe.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L19-red-night-05-explain.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L20-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L21-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L22-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L23-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L24-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L25-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L26-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L27-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-red-night/L28-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-red-night/L29-red-night-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L01-sunlight-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L02-sunlight-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L03-sunlight-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-06-check-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-06-check-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-06-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L04-sunlight-07-check.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L05-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L06-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L07-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L08-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L09-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L10-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L11-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L12-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L13-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L14-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L15-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L16-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L17-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L18-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-00-frame.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-01-demo.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-02-try.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-03-predict-chosen.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-03-predict-early-commit.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-03-predict.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-04-observe.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L19-sunlight-05-explain.png` | lesson 19 (Rayhunter) screen; shows 192.168.1.1:8080, the Orbic/Rayhunter factory default, not a lab address; no host name or serial |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L20-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L21-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L22-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L23-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L24-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L25-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L26-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L27-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-01-demo.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-02-try.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-04-observe.png` | course lesson screen, kiosk UI only; viewed; no host name, serial or node ID |
| `kiosk-checks-20261127/r13-sunlight/L28-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-00-frame.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-01-demo.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-02-try.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-03-predict-chosen.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-03-predict-early-commit.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-03-predict.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-04-observe.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r13-sunlight/L29-sunlight-05-explain.png` | course lesson screen, kiosk UI only (no OS chrome); not viewed one by one, inferred static lesson text like its viewed counterparts |
| `kiosk-checks-20261127/r18/L04-dark-00-check-after-retry.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261127/r18/L04-dark-00-check-save-failed.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261127/r18/L04-dark-00-check.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261127/r19/00-dark-lesson_10.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261127/r19/01-dark-lesson_1.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261127/r19/02-dark-.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261127/r39/paired/r39-send1.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261127/r39/paired/r39-send2.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261127/r39/paired/r39-send3.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261127/r39/paired/r39-send4.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261127/r39/solo/r39-send1.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261127/r39p/send/r39-send1.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261127/r39p/send/r39-send2.png` | operator-mode LoRa send screen; viewed; no node ID, no host name |
| `kiosk-checks-20261128/c59-kiosk-3.png` | course home screen; viewed; no identifier |
| `kiosk-checks-20261128/c59-kiosk.png` | course home screen; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-00-frame.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-01-demo.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-02-try.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-03-predict-chosen.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-03-predict-early-commit.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-03-predict.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-04-observe.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L05-dark-05-explain.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L39-dark-00-predict-chosen.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L39-dark-00-predict-early-commit.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L39-dark-00-predict.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261128/stages/L39-dark-03-explain.png` | course screen (lesson, home or exam), kiosk UI only; viewed; no identifier |
| `kiosk-checks-20261129/walk/walk-data-ybs_hj7x/exam.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
| `kiosk-checks-20261129/walk/walk-data-ybs_hj7x/progress.db` | SQLite course data (progress/exam); full dump and strings searched; no host, path, IP or serial |
