Kind: BUILD, because it adds a program that changes what a device runs and copies and restores the learner's saved progress.
<!-- ABOUTME: Specification of the device updates for the course: how a device finds, checks, offers, installs and leaves a signed version. -->
<!-- ABOUTME: Written for the public repository: no names, addresses or hosts of ours in it. -->

# Device updates: specification

**Goal.** A device that runs the course finds a new version by itself, checks that it comes from the publisher, asks its user, installs it after a tap, and can go back without us and without a network. A power cut at any moment leaves a whole course with its progress.

**Not in this version:** anything that needs administrator rights, new Python packages, big content, the desktop look (a specification of its own), reports back to the publisher, updating this program by itself.

## 1. Words
- **First folder:** `~/sigint-101`, the checkout the device was set up with. Never changed by this program. Its `.venv` and its `data` folder serve every version.
- **Version:** a commit with a number, released by a signed tag.
- **Switch file:** `~/.config/systemd/user/sigint101.service.d/50-device-updates.conf`. It says which version the course's service starts. Without it the service starts the first folder. **It alone decides which version the device has;** every note elsewhere is corrected by it.
- **Trial file:** the same under `$XDG_RUNTIME_DIR/systemd/user/`, named `60-device-updates-trial.conf`. It lies in memory: after a power cut it is gone.

## 2. Parts

All in `device_updates/`, Python's standard library only, Python 3.11 and later. Nothing in it is imported by the course, and it imports nothing of the course. The course itself needs one line that is a request of its own: `DATA_DIR` in `sigint101/app.py` is resolved, because saved recordings are opened without following links (`capture_store.py`), and a version's `data` is a link.

| File | Does |
|---|---|
| `signed.py` | reads a tag object, checks its signature, reads its text |
| `store.py` | folders, state file, lock, safe writing, room on the disk |
| `fetch.py` | looks for and loads a version |
| `switch.py` | copies the progress, switches, waits for the answer, goes back, finishes after a power cut |
| `page.py` | the page on the screen |
| `__main__.py` | commands `look`, `at-start`, `open`, `cleanup` |
| `install.sh`, `remove.sh` | put it on a device and take it off, as the user, without administrator rights |
| `release.py` | the publisher's side (section 7) |
| `releases/course/N` | the text of each release |

On the device:

| Place | Holds |
|---|---|
| `~/.local/lib/device-updates/` | the program |
| `~/.local/state/device-updates/` (mode 0700) | `config.json`, `state.json`, `lock`, `keys/`, `versions/`, `copies/` |
| `~/.config/systemd/user/device-updates.service`, `.timer` | the look |
| `~/.config/autostart/sigint101.desktop` | one changed `Exec` line (section 6) |
| `~/.local/share/applications/device-updates.desktop` | the menu entry "Updates", beside the course under Education |

`install.sh` puts executable `~/.local/lib/device-updates/remove.sh`, its Python package and the original course autostart entry together. Removal works even when the first folder has no `device_updates/`. It disables the timer, restores course startup, removes the menu entry and updater units and reloads the user manager. The command remains available to repeat after an interruption until those steps finish. It reports the selected version and leaves that version, the switch file and progress copies in place.

The names `sigint101-updater` and `sigint101/updater*` belong to another program and are not used.

**Exact forms.** The switch file and the trial file hold these lines:

```
[Service]
WorkingDirectory=%h/.local/state/device-updates/versions/2-0123456789ab
Environment=PYTHONPYCACHEPREFIX=%h/.cache/device-updates/pycache
```

The second line keeps Python's compiled files out of the version's folder, so that it stays equal to its commit. `ExecStart` stays the one of the first folder: its packages serve every version, and the program `uvicorn` takes the course from the working folder. `config.json`, written by `install.sh` and never by a version: `thing` (`course`), `repository` (the public https address), `first_folder`, `service` (`sigint101.service`), `address` (`http://127.0.0.1:8008`), `answer_seconds` (60). `keys/release` and `keys/recovery` hold one line each, `release namespaces="git" ssh-ed25519 KEY` and `recovery namespaces="git" ssh-ed25519 KEY`; a key is taken only as the word `ssh-ed25519` and base64 that decodes to an ed25519 key of 51 bytes, and nothing else on the line is copied from outside.

## 3. The signed text

A version is an annotated tag `updates/course/N`. Its text, after Git's own header and an empty line:

```
device-update 1
thing: course
number: 2
from: 9c47d48...(40 hex) [more, separated by one space]
back: keeps
says: The course has new pictures and a clearer first lesson.
```

- `from`: the first folders this version was tried on. A device whose first folder is at another commit doesn't load it.
- `back`: `keeps` or `loses`: whether the version before still shows every answer after this one has run.
- `missing`: only after `back: loses`, and then one to four lines of at most 160 characters: what the version before wouldn't show any more, in the user's words, for example `missing: Your answers in lesson 4, where the question has changed.`
- `says`: one to four lines, each at most 160 characters.

**Checking, in this order; the first failure ends it and the version counts as not there:**
1. The object is a tag of at most 8 KB and passes Git's own check; it holds exactly one SSH signature block, at its end. Everything before the block is the signed part.
2. `ssh-keygen -Y verify -f keys/release -I release -n git -s SIGNATURE-FILE`, with the signed part as its input, accepts it. **Only the exit code counts.** (Its output and `git verify-tag` say "Good signature" for a foreign key, too.)
3. Everything else is read from the signed part alone: `type commit`, one `object` line of 40 hex digits, and the `tag` line equals the name of the ref that was fetched.
4. The text has exactly the fields above, each once (`says` and `missing` up to four times), in this order, no others; the number is 1 to 999999999 without leading zeros and equals the one in the tag's name; no control characters and no characters that change the writing direction.

The check runs before the version's files are written, again before the page is shown, and again right before the switch, each time on the tag that lies in the version's own folder, together with the comparison of its files (section 4, step 4).

Every call of Git runs with a cleaned environment: no system or user configuration, no hooks, no prompts, no packing in the background, `https` only, `transfer.fsckObjects` on, a time limit, and a limit of 200 MB for any file it writes.

`thing` has to be what this device was set up for (`config.json`), and so has the word in the tag's name. So a version for another kind of device isn't taken, though its signature is right.

**The second key.** A tag `updates/keys/N`, accepted only if `keys/recovery` has signed it, with the text:

```
device-key 1
number: 1
release-key: ssh-ed25519 AAAA...
course: 12
```

It replaces `keys/release` and sets the course's last taken number to the one given. It has a counter of its own, which stands behind the key in `keys/release` itself (`release namespaces="git" ssh-ed25519 KEY order-1`; 0 when the program is installed), so that it can't be lost without the key. Of several such tags the highest that passes is the one that counts. The recovery key can't release a version, the release key can't replace a key. Versions that were waiting are thrown away and loaded again. The version that runs and the one before were signed with the old key: for going back to them the comparison of their files is enough. A cut between the two writes of a replacement is finished before anything else is checked.

## 4. Looking

A user timer runs `look` three minutes after the start and then every hour; it does nothing if the last look that reached the repository is less than 20 hours ago. A last look in the future counts as none. No network is no error. It sends nothing but Git's ordinary request.

1. Throw away what is left over with `.part`. List the tags `updates/keys/*` and `updates/course/*` with their object names. Keys first, also when there is no room for a version: highest first, at most ten, up to the first that passes. Then the versions above the last taken number, highest first, at most ten. A version that lies here already, whole and with the same tag, is kept and not loaded again.
2. Check space only when a version number exceeds the last taken number and is at least as high as any waiting version. If there is less room than 1 GB plus twice the progress, note "no room" and load no version. Clear that note when there is room or no such number.
3. Make a fresh folder `versions/N-TAG.part` (`TAG`: the first 12 digits of the tag's object name) with a Git repository of its own. Load the one tag into it, without history. Check it (section 3), and `thing` and `from` too, before any file of the commit is written. If it fails, throw the folder away and look at the next number. The first one that passes is the one that is taken; no further one is loaded, and a lower one that was waiting is thrown away.
4. Write the files of the commit, detached. Take away the folder `data` that the commit brings and put a link to the first folder's `data` in its place. Compare every other file with the commit by its content, not by Git's stored times; a file that the commit doesn't have, `.git` and `data` apart, is a failure, too.
5. Sync, then rename to `versions/N-TAG`, sync the folder above.

So each version is whole in itself: files, commit, signed tag. Nothing is shared between versions, and a name without `.part` is a version that was loaded and checked to its end.

"Last taken" is the highest number that the user ever said yes to. It never falls, except by a tag of the second key. If `state.json` is lost, it is the number that the switch file names, or 0; a version that waits is then offered again. The folder that the switch file names is never thrown away, whatever the note says. Loading or replacing a waiting version also leaves alone the folders named by `previous` in the note and in the history of an interrupted return.

The look runs with a limit of 1 GB of memory (`MemoryMax` in its unit), and a connection that brings nothing for a minute is given up. What a commit's `.gitattributes` says about line ends, encodings and keywords isn't followed: the files are written as they are in the commit.

## 5. Switching

Precondition: the version checks out once more, there is still room, the battery isn't low (below 30 percent and not charging, read anew from the course's `/api/battery`; a device that answers that it has no gauge counts as not low), the course's browser isn't open. From step 1 to step 8 the program holds its own lock and the course's `~/.cache/sigint101/install.lock`, the way `start-kiosk.sh` takes it, so that neither the icon nor an installer starts the course in between.

| Step | What | After a power cut here |
|---|---|---|
| 1 | note in `state.json`: under way, from X to N, last taken is N | X, its progress untouched |
| 2 | stop the service; make sure that it has stopped | X, untouched |
| 3 | copy `data` to `copies/before-N-TIME.part` with the rights and times of every file and folder (the course refuses recordings with looser rights), sync, rename without `.part` | X, untouched |
| 4 | a second copy for the trial; N's link `data` points to it | X, untouched |
| 5 | **trial file**, `daemon-reload`, `reset-failed`, start, wait for the answer | X, untouched: the trial file is gone |
| 6 | stop, make sure; take the trial file away, `daemon-reload`; N's link `data` points to the real progress | X, untouched |
| 7 | **switch file** names N; `daemon-reload`, `reset-failed`, start, wait for the answer | before the rename of the switch file X, after it N |
| 8 | note: N runs, X is the one before; throw away the trial's copy and every version and copy that belongs to neither of the two | N |

**The answer** comes within 60 seconds. `/api/version` names N's commit and `/` answers 200, three times in a row, one second apart. The commit comes from `updates/THING/N`, where `THING` is `thing` in `config.json`. The first folder uses `HEAD`.

**No answer in step 5, or any error in steps 1 to 6** (a full disk, a copy that fails): take the trial file away, discard the copies made for this try and bring the note into line with the switch file. Start X even if cleanup fails, then report that failure. If cleanup succeeds and X answers, say "The update didn't start. You have the version from before." The real progress was never touched. N isn't offered again by itself.

**No answer in step 7,** though the trial went well on the same progress: go back to X at once, with the copy from step 3, since nobody has worked in between; the copy comes into its place in the way described under going back, marker and exchange included. Until the note records the way back, a cut leaves N running. Once recorded, the same interruption rules apply as for a user choosing older progress. Keep X's own previous version, progress copy and `missing` lines throughout. When X is restored, those choices are still available. The last taken number remains N and N is no longer waiting.

If X fails to answer after either kind of failure, the result is `broken` and the page says "The course doesn't start".

**At every start of the desktop,** if a switch file is there, `at-start` waits for the answer of the version it names. If none comes, the page says "The course doesn't start" and offers **Go back**. So a version that fails days later isn't a dead end either.

**After a cut**, recovery stops any live trial. Before writing a link or the note it discards partial files, partial folders and trial copies. If the update never switched to N, it also discards that try's complete `before-N-TIME` copy before writing. It keeps complete progress copies needed to finish an interrupted exchange. It restores N's `data` link to the real progress and brings the note into line with the switch file.

**When the program is ended and the device runs on** (a crash, the time limit, a kill), systemd can still have the trial in memory even if the trial file is gone. The shell file `at-start` on exit and the program at each command check for a trial file or a pending change. If the file is there, they stop the service and take the file away. In either case they run `daemon-reload`. The program clears a pending change only after systemd has read the last change to the trial or switch file. The course's own start then brings up what the switch file names. Nothing is tried again by itself. A version that failed its trial remains in "Updates".

**Going back** from N to X, under the same two locks as the switch and with the course's browser closed: note it; stop the service; check X's files (not for the first folder); switch file to X, or taken away if X is the first folder; `daemon-reload`, start, wait for the answer. After that, "Updates" still offers the first folder, if it isn't what runs, with today's progress.

With `back: loses` the page shows the `missing` lines and offers two ways:
- **"Today's progress"**: what the `missing` lines name isn't shown.
- **"Progress of (date)"**: the copy from before the update. What was learned since isn't shown; it is kept.

Both buttons fit on one line each at 800×480. The date uses the full month this year ("Progress of 1 January") and a short month with the year otherwise ("Progress of 28 Sep 2026").

For the second: a copy of `copies/before-N-TIME` is prepared as `copies/back-TIME` with a small marker file in it, whose random name stands in the note; the service is stopped; the switch file goes to X; then `copies/back-TIME` and the real `data` change places in one call (`renameat2`, `RENAME_EXCHANGE`); then the service starts. Afterwards `copies/back-TIME` holds today's progress and is kept until the next successful update or progress exchange. If a cut comes before the exchange, the selected version may have started with today's progress, and somebody may have worked with it. So nothing is exchanged by itself: at the next start and whenever the user taps **Go back** in "Updates" while the return is interrupted, the page says "Going back was interrupted" and offers the two ways again, even with no `missing` lines. The marker tells whether the exchange was done: if it lies in `data`, it was, and the note is closed. The marker goes last. If `data` and `copies` don't lie on one file system, this way isn't offered.

While the note says `interrupted`, the program refuses to review or install an update.

**After a completed change** the device keeps at most three versions (the one that runs, the one before, one that waits), the first folder apart, and at most two copies of the progress (the one from before the running version, and the one from the last going back).

If the user's **Go back** fails, stop the service, discard any partial copy and bring the note into line with the switch file. Start the selected version even if cleanup fails, then report that failure.

Before each start, make sure the service has stopped, finish any unit file changes and run `daemon-reload` and `reset-failed`. Start the service and wait for the answer.

Every file is written beside its place, synced, renamed, and the folder synced. One lock covers `look`, `at-start` and `open`. At desktop startup the check and its cleanup each wait at most one second for the lock; if the check was killed or failed, its cleanup waits up to ten, because a look may be repairing. The menu, its cleanup, `look` and every change wait up to ten seconds. Whoever misses the lock leaves the switch, the versions and the progress alone.

## 6. What the user sees

`Exec` in the autostart entry becomes a line that first runs `~/.local/lib/device-updates/at-start` and then, whatever came of it, `exec /usr/local/bin/sigint101-course watch`. It is quoted by the rules of desktop entries (double quotes, `\\$HOME`), and a test reads it with GLib's own parser. So the course starts whatever becomes of this program, also when its folder is gone.

At desktop startup the shell file `at-start` runs `timeout -k 5 1200 python3 -I .../run at-start`. The menu calls `at-start open`, which runs `python3 -I .../run open` without a timeout so the course it launches can continue independently. `run` puts its own folder on Python's path and calls the package `device_updates` beside it.

Both paths run cleanup when Python exits for any reason. With the page lock, cleanup stops the page unit, so no dead page covers the course. It recovers the switch first if it also gets the shared lock. A second tap leaves an open page and its work alone. If cleanup fails, the shell stops the page unit itself.

After recovery, if the note says `interrupted`, startup and error recovery show the progress choices immediately, without waiting for the course to answer.

`at-start`: finish what a power cut left; if a version is ready and not put off, wait at most `answer_seconds` for the course's service to tell the battery (no answer: not today); if it isn't low, show the page; then end. It never uses the network: that is the timer's work alone. With nothing to show it adds at most two seconds to the start of the course; waiting for the answer of a version counts for nothing, since the course's own start waits for the same.

The page comes from a small server on `127.0.0.1`, on a free port, under a random path, in Chromium with the flags that `start-kiosk.sh` uses (Wayland, `--password-store=basic`, position and size) and a profile under `~/.local/state/device-updates/`, whose path doesn't match what `start-kiosk.sh` looks for, for 800x480 and touch: text from 20 px, buttons from 72 px, in the course's dark theme. It answers only requests with the random path and its own `Host`; every change is a POST. The signed text is shown as text, never as HTML. The browser runs as a user unit of its own, and only that unit is stopped. The session checks the unit about every two seconds. If the browser closes or fails, the session ends as soon as any change in progress finishes. A failed or timed-out check gives no information.

Each screen awaiting input reports when it has been drawn, including after a tap replaces the page. If the session has received neither a drawing report nor an accepted tap within `answer_seconds` of browser startup, the server stops the browser unit and starts it once more, allowing the full time for the first drawing again. An error preparing the startup page uses the ordinary answer timeout unless the course fails to answer or going back was interrupted.

| When | Page |
|---|---|
| at the start | **An update is ready.** the `says` lines. "Your progress stays. You can go back." Buttons **Not now**, **Yes, update** |
| no answer for 60 s, counted from when the page is drawn on the screen | closes, the course opens, the page comes **again at the next start** |
| Not now | the course opens, and it is **quiet for seven days**; if the clock has jumped back, until seven days from the new time |
| working | "Updating. This takes a few minutes. If the power goes, nothing is lost." |
| done, once | **Updated.** "If something is wrong: Exit SIGINT 101, then Menu, Education, Updates, Go back." Button **Start** |
| battery low after the tap | **Plug it in first.** "Nothing has changed." At startup add "The update asks again at the next start." |
| the course fails to start with a version to go back to | **The course doesn't start** "Tap Go back. You get the version from before, and your progress stays." |
| going back was interrupted | In **Updates**, "Finish going back first." replaces all news of a waiting version and only **Go back** is offered. |
| no room | only under "Updates": "There is an update, but not enough room for it." |

**Updates** in the menu shows the running version with its date, when it last looked, a version that is ready (also one put off), and **Go back** if there is one before. With the course open it says "Exit SIGINT 101 first." After a successful change it opens the course through `sigint101-course open`. If the user can return to **Updates** after a change, the page reads the note again and checks any waiting version before offering it.

## 7. The publisher's side

The text of a release is a file in this repository, `device_updates/releases/course/N`: the fields `from`, `back`, `missing` and `says`. It goes through the same review and merge as the code. The commit that is released is the one on `main` that brought this file.

`release.py` has two parts. Both read and check a signed text with the device's own `signed.py`, so that there is one set of rules.

**For preparing, run from a checkout:** `check N`. It refuses if anything differs between a `from` commit and the version in what the installer copies into the system or runs from there, in `requirements.txt`, the service file or the autostart entry. Then it starts the old course, the new one and the old one again on a filled logbook and compares answer by answer. Filled means: every table of `progress.db` and `exam.db`, every kind of answer, and every answer, lesson and stage that the new course names as retired or moved (`sigint101/progress.py`). `back` has to say what it finds, and it prints every answer that would be missing, for the `missing` lines. It does so for every `from` commit and, over each of them, for every earlier release. Saved recordings have to open in the new course through the link.

**For the owner, at a terminal:** `release.py` and `signed.py` in a folder under `/usr/local/lib`, and `/usr/local/bin/make-update-key` and `/usr/local/bin/release-update` that start them with `python3 -I`; all owned by root, put there by an administrator, with fixed paths for every program they call.
- `make-update-key` makes the release key with a passphrase. It refuses an empty passphrase, a key file that exists, and a terminal inside `tmux` or an agent's session. It prints the public half and its fingerprint; the owner writes the fingerprint down. After a replacement the old key file is renamed by hand before a new one is made.
- `release-update` clones the repository afresh from its public address into a folder of its own, never from a local checkout. It finds the release file that has no tag yet, repeats the comparison of files, checks the text by the rules of section 3, and only then shows the number, the whole commit, the `from` commits and, word for word, what the user will see. Then `ssh-keygen` asks for the passphrase. `ssh-keygen` runs without an agent and without any other way to get a passphrase. It signs the bytes it showed, checks the result with the same rules as a device, pushes this one tag with the account's ordinary login for GitHub, and reads it back from the public address. Cloning and reading back run in the cleaned environment of section 3, so that no setting can lead them elsewhere.
- `release-update --replace-key PUBLIC-KEY-FILE` prepares a tag of the second key: it writes the bytes to be signed into a file and ends. They are signed on **another computer**, where the owner's phone lends its key for one login (agent forwarding). There the owner looks at FILE and compares the fingerprint of the key in it with the one written down, then signs: `ssh-keygen -Y sign -f recovery.pub -n git FILE`. Then `release-update --replace-key PUBLIC-KEY-FILE --signature FILE.sig` checks the result as a device would, shows it, and pushes after a typed "yes". So the second key is never within reach of the account that holds the first. The other computer has the same limit as the first: while the login is open, a program under the same account there could use the key, too.

## 8. Tests

Written first, seen red. With real Git, real `ssh-keygen`, real files, throwaway keys made in the test, and a repository on the disk in place of the one on the network.

- **Signature:** right key; foreign key; key 2 on a version; key 1 on a key tag; each field changed, missing, doubled, in another order; text after the signature; two signatures; a tag under another number's name; a commit in the ref that isn't the signed one; a signature for another purpose (`-n file`); a right signature on a version for another kind of device; a right mark under another name; hostile user configuration for Git and SSH.
- **Looking:** nothing new; a lower number; an unsigned higher number above a good one; another `from`; no network; no room; a cut in the middle; a tag that was refused once and is right the next time; a clock that jumps.
- **Switching:** the program is ended hard (`SIGKILL`) before and after **every** call that changes a file or the service, each in its own run; and after each, in two ways: as a power cut (the files in memory gone, the service started as at boot, then `at-start`), and as a killed program on a device that runs on (the files in memory still there, then the shell file's own clean-up). It has to end with a whole course that answers, with every answer in its logbook; before the switch file names N, the real `data` is the same byte for byte.
- **A version that doesn't start, one that answers with another commit, one that ends after two answers, one that starts today and not tomorrow.** Saved recordings open after an update.
- **Going back:** both ways, each answer compared with what it was, not only counted; twice in a row; to the first folder; without a network.
- **The publisher's side:** a release file that says `keeps` where an answer is lost; a changed system part; a local checkout that differs from the public one; an empty passphrase; a wrong passphrase; the second key through an agent; the signed tag read by the device's own check.
- **Battery:** low; low after the tap; no gauge; a course that doesn't answer.
- **Page:** yes; not now, then quiet for a week; no answer, then asked at the next start; foreign `Host`, wrong path, GET in place of POST, a number and a text with HTML in them, shown letter by letter; once in a real Chromium at 800x480.

## 9. Done when

On an emulated Raspberry Pi with the system, the course and the start files of a device in the field, each of these ends with a whole course that shows its progress:

| Case | Expected |
|---|---|
| tap | the new version runs |
| no answer | the old one runs, asked again at the next start |
| "Not now" | the old one runs, asked again after a week |
| foreign key | nothing is shown |
| a lower or equal number | nothing is shown |
| full disk | nothing is shown at the start; "Updates" says why |
| a version that doesn't start | the old one runs, the page says so |
| a version that starts once and not at the next start | the page offers the way back, and it works |
| ten power cuts: while loading, while writing the files, in steps 2 to 7, while going back with the older progress, twice | old or new, whole; no progress lost |
| go back, no network | the old one runs |
| a tag of the second key puts another release key in place | a version marked with the old release key isn't shown; the release key can't sign such a tag |
| a right mark in the wrong place: a version for another kind of device, a mark that was renamed | nothing is shown |
| no network, or a very slow one, at the start | the course opens as fast as without this program, two seconds allowed |
| going back with a filled logbook from a version that put answers aside | the page says what would be missing and offers the copy, with its day; every answer is compared |
| two updates one after the other, then one back | the right version runs; the one that was left isn't offered again; no more folders than section 5 allows |

The emulator is slower than the device, so the 60 seconds stand in `config.json` and are longer there. A finger on real glass, the start time and the battery are left to the trial on a real device.

## 10. Known limits
- The publisher's account on the computer that holds the key can lie in wait for the passphrase. A key in a device of its own would end that.
- Whoever gets into the repository can hold updates back or offer none. They can't offer their own.
- The second key helps against a stolen first key only as long as no version of the thief has run: a version runs with the user's rights and can change everything here.
- A flaw in this program itself is mended by hand, over the present login.
- Somebody who runs `deploy/provision.sh` or `deploy/install.sh` by hand changes the first folder, while the switch file still names a version; the page is gone from the start until `install.sh` of this program runs again. The quickstart says so.
