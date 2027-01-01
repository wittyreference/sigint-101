Kind: BUILD, because it adds a program that changes what a device runs and copies and restores the learner's saved progress.
<!-- ABOUTME: Specification of the device updates for the course: how a device finds, checks, offers, installs and leaves a signed version. -->
<!-- ABOUTME: Written for the public repository: no names, addresses or hosts of ours in it. -->

# Device updates: specification

**Goal.** A device that runs the course finds a new version by itself, checks that it comes from the publisher, asks its user, installs it after a tap, and can go back without us and without a network. A power cut at any moment leaves a whole course with its progress.

**Not in this version:** anything that needs administrator rights, new Python packages, big content, the desktop look (a specification of its own), reports back to the publisher, updating this program by itself.

## 1. Words
- **First folder:** `~/sigint-101`, the checkout the device was set up with. Never changed by this program. Its `.venv` and its `data` folder serve every version.
- **Version:** a commit with a number, released by a signed tag.
- **Switch file:** `~/.config/systemd/user/sigint101.service.d/50-device-updates.conf`. It says which version the course's service starts. Without it the service starts the first folder.

## 2. Parts

All in `device_updates/`, Python's standard library only, Python 3.11 and later. Nothing in it is imported by the course, and it imports nothing of the course.

| File | Does |
|---|---|
| `signed.py` | reads a tag object, checks its signature, reads its text |
| `store.py` | folders, state file, lock, safe writing, room on the disk |
| `fetch.py` | looks for and loads a version |
| `switch.py` | copies the progress, switches, waits for the answer, goes back, finishes after a power cut |
| `page.py` | the page on the screen |
| `__main__.py` | commands `look`, `at-start`, `open` |
| `install.sh`, `remove.sh` | put it on a device and take it off, as the user, without administrator rights |
| `release.py` | the publisher's side (section 7) |
| `releases/course/N` | the text of each release |

On the device:

| Place | Holds |
|---|---|
| `~/.local/lib/device-updates/` | the program |
| `~/.local/state/device-updates/` (mode 0700) | `config.json`, `state.json`, `lock`, `keys/`, `course/repo.git`, `course/versions/N/`, `course/N.ready`, `course/copies/` |
| `~/.config/systemd/user/device-updates.service`, `.timer` | the look |
| `~/.config/autostart/sigint101.desktop` | one changed `Exec` line (section 6) |
| `~/.local/share/applications/device-updates.desktop` | the menu entry "Updates" |

The names `sigint101-updater` and `sigint101/updater*` belong to another program and are not used.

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

- `from`: the first folders this version was tried on. A device whose first folder is at another commit isn't offered it.
- `back`: `keeps` or `loses`: whether the version before still shows every answer after this one has run.
- `says`: one to four lines, each at most 160 characters.

**Checking, in this order; the first failure ends it and the version counts as not there:**
1. The object is a tag of at most 8 KB that holds exactly one SSH signature block, at its end. Everything before the block is the signed part.
2. `ssh-keygen -Y verify -n git -I release -f keys/release` accepts the signed part. **Only the exit code counts.** (Its output and `git verify-tag` say "Good signature" for a foreign key, too.)
3. Everything else is read from the signed part alone: `type commit`, one `object` line of 40 hex digits, and the `tag` line equals the name of the ref that was fetched.
4. The text has exactly the fields above, each once (`says` up to four times), in this order, no others; the number is 1 to 999999999 without leading zeros and equals the one in the tag's name; no control characters and no characters that change the writing direction.

The check runs before the version's files are loaded, again before the page is shown, and again right before the switch.

Every call of Git runs with a cleaned environment: no system or user configuration, no hooks, no prompts, `https` only, `transfer.fsckObjects` on, a time limit.

**The second key.** A tag `updates/keys/N`, accepted only if `keys/recovery` has signed it, with the text:

```
device-key 1
number: 1
release-key: ssh-ed25519 AAAA...
course: 12
```

It replaces `keys/release` and sets the course's last taken number to the one given. It has a counter of its own. The recovery key can't release a version, the release key can't replace a key. A version that was waiting is checked again with the new key.

## 4. Looking

A user timer runs `look` three minutes after the start and then every hour; it does nothing if the last look that reached the repository is less than 20 hours ago. No network is no error. It sends nothing but Git's ordinary request.

1. List the tags `updates/keys/*` and `updates/course/*`.
2. Keys first, rising. Then the versions above the last taken number, highest first, at most ten.
3. Load the tag and its commit alone, without files. Check (section 3). Only then load the files of that one commit.
4. Is there room for the files, three times over, plus the progress twice, plus 1 GB? If not: note "no room", load nothing.
5. Write the files to `versions/N/` as a detached Git worktree; lay a link `data` to the first folder's `data` in it. Compare every file with the commit by its content, not by Git's stored times. Sync. Then write `N.ready`.

A folder without its `.ready` mark is thrown away at the next look and made again. A repository that Git finds damaged, too: it holds nothing that can't be loaded again.

"Last taken" is the highest number that was ever switched to. It never falls, except by a tag of the second key.

## 5. Switching

Precondition: the version is ready and checks out, the battery isn't low (below 30 percent and not charging, from the course's `/api/battery`; no reading counts as not low), the course's browser isn't open.

| Step | Writes | After a power cut here |
|---|---|---|
| 1 | `state.json`: under way, from X to N | nothing has changed; the note is removed |
| 2 | stops the service; makes sure that it has stopped | the service starts X |
| 3 | copies `data` to `copies/before-N.part`, syncs, renames to `copies/before-N` | X; the part is thrown away |
| 4 | `state.json`: last taken is N, on trial | X; the trial is ended, N is not offered again by itself, but stands in "Updates" |
| 5 | the switch file, by rename | N starts; at the next desktop start the trial goes on at step 6 |
| 6 | `daemon-reload`, start, wait for the answer | as 5 |
| 7 | `state.json`: N runs, X is the one before | N |
| 8 | throws away versions and copies older than X | the rest goes at the next look |

**The answer:** within 60 seconds `/api/version` names N's commit and `/` answers 200, three times in a row, one second apart. If not: the switch file goes back to X, the service starts, the page says "The update didn't start. You have the version from before." N isn't offered again. The progress stays as it is, unless N had changed it (`back: loses`): then the copy is put back, since nobody has worked in between.

Every file is written beside its place, synced, renamed, and the folder synced. One lock covers `look`, `at-start` and `open`; the one who doesn't get it within ten seconds does nothing.

**Going back** from N to X: note it; stop; switch file to X (or none, if X is the first folder); start; wait for the answer. With `back: loses` the page offers two ways:
- **"With today's progress"**: some answers from before the update may not show.
- **"With the progress of (date)"**: the copy from before the update. What was learned since isn't shown; it is kept in `copies/after-N`.

Putting a copy back: today's `data` is copied to `copies/after-N` first. The chosen copy is made ready beside `data` and the two folders change places in one call (`renameat2` with `RENAME_EXCHANGE`), after the switch file points to X. So a cut leaves one whole folder or the other, and never the old answers under the new version.

## 6. What the user sees

`Exec` in the autostart entry becomes:
`sh -c 'timeout -k 5 1200 python3 -I "$HOME/.local/lib/device-updates" at-start; exec /usr/local/bin/sigint101-course watch'`
So the course starts whatever becomes of this program.

`at-start`: finish what a power cut left; if a version is ready, not put off and the battery isn't low, show the page; then end. With nothing to show it ends within two seconds.

The page comes from a small server on `127.0.0.1`, on a free port, under a random path, in Chromium with a profile of its own, for 800x480 and touch: text from 20 px, buttons from 72 px, in the course's dark theme. It answers only requests with the random path and its own `Host`; every change is a POST. The signed text is shown as text, never as HTML. The browser runs as a user unit of its own, and only that unit is stopped.

| When | Page |
|---|---|
| at the start | **An update is ready.** the `says` lines. "Your progress stays. You can go back." Buttons **Not now**, **Yes, update** |
| no answer for 60 s | closes, the course opens, the page comes again at the next start |
| Not now | quiet for seven days; if the clock has jumped back, until the seven days from the new time |
| working | "Updating. This takes a few minutes. If the power goes, nothing is lost." |
| done, once | **Updated.** "If something is wrong: Exit SIGINT 101, then Menu, Updates, Go back." Button **Start** |
| battery low after the tap | "Plug it in first." Nothing has changed |
| no room | only under "Updates": "There is an update, but not enough room for it." |

**Updates** in the menu shows the running version with its date, when it last looked, a version that is ready (also one put off), and **Go back** if there is one before. With the course open it says "Exit SIGINT 101 first." After a change it opens the course through `sigint101-course open`.

## 7. The publisher's side

The text of a release is a file in this repository, `device_updates/releases/course/N`: the fields `from`, `back` and `says`. It goes through the same review and merge as the code. The commit that is released is the one on `main` that brought this file.

`release.py` is one file that needs nothing beside it. It has two parts:

**For preparing, run from a checkout:** `check N`. It refuses if anything differs between a `from` commit and the version in what the installer copies into the system or runs from there, in `requirements.txt`, the service file or the autostart entry. Then it starts the old course, the new one and the old one again on a filled logbook and compares answer by answer: `back` has to say what it finds.

**For the owner, at a terminal:** the same file, installed by an administrator as `/usr/local/bin/make-update-key` and `/usr/local/bin/release-update`, owned by root, started with `python3 -I`, with fixed paths for every program it calls.
- `make-update-key` makes the release key with a passphrase. It refuses an empty passphrase, a key file that exists, and a terminal inside `tmux` or an agent's session. It prints the public half and its fingerprint.
- `release-update` clones the repository afresh from its public address into a folder of its own, never from a local checkout. It finds the release file that has no tag yet, repeats the comparison of files, and shows the number, the whole commit, the `from` commits and, word for word, what the user will see. Then `ssh-keygen` asks for the passphrase. It signs the bytes it showed, checks the result with the same rules as a device, pushes this one tag, and reads it back from the public address.
- `release-update --replace-key PUBLIC-KEY-FILE` prepares a tag of the second key: it writes the bytes to be signed into a file and ends. They are signed on **another computer**, where the owner's phone lends its key for one login (agent forwarding): `ssh-keygen -Y sign -f recovery.pub -n git FILE`. `release-update --replace-key PUBLIC-KEY-FILE --signature FILE.sig` checks the result as a device would, shows it, and pushes after a typed "yes". So the second key is never within reach of the account that holds the first.

## 8. Tests

Written first, seen red. With real Git, real `ssh-keygen`, real files, throwaway keys made in the test, and a repository on the disk in place of the one on the network.

- **Signature:** right key; foreign key; key 2 on a version; key 1 on a key tag; each field changed, missing, doubled, in another order; text after the signature; two signatures; a tag under another number's name; a commit in the ref that isn't the signed one; a signature for another purpose (`-n file`); hostile user configuration for Git and SSH.
- **Looking:** nothing new; a lower number; an unsigned higher number above a good one; another `from`; no network; no room; a cut in the middle; a damaged repository.
- **Switching:** the program is ended hard (`SIGKILL`) before and after **every** call that changes a file or the service, each in its own run; after each one `at-start` has to end with a whole course that answers, with every answer in its logbook.
- **A version that doesn't start, one that answers with another commit, one that ends after two answers.**
- **Going back:** both ways; twice in a row; to the first folder; without a network.
- **The publisher's side:** a release file that says `keeps` where an answer is lost; a changed system part; a local checkout that differs from the public one; an empty passphrase; a wrong passphrase; the second key through an agent; the signed tag read by the device's own check.
- **Page:** yes, not now, no answer, foreign `Host`, wrong path, GET in place of POST, text with HTML in it; once in a real Chromium at 800x480.

## 9. Done when

On an emulated Raspberry Pi with the system, the course and the start files of a device in the field, each of these ends with a whole course that shows its progress:

| Case | Expected |
|---|---|
| tap | the new version runs |
| no tap | the old one runs, asked again at the next start |
| foreign key | nothing is shown |
| a lower or equal number | nothing is shown |
| full disk | nothing is shown at the start; "Updates" says why |
| a version that doesn't start | the old one runs, the page says so |
| ten power cuts: while loading, while writing the files, in each of steps 1 to 7, while going back | old or new, whole |
| go back, no network | the old one runs |

The emulator is slower than the device, so the 60 seconds stand in `config.json` and are longer there. A finger on real glass, the start time and the battery are left to the trial on a real device.

## 10. Known limits
- The publisher's account on the computer that holds the key can lie in wait for the passphrase. A key in a device of its own would end that.
- Whoever gets into the repository can hold updates back or offer none. They can't offer their own.
- A flaw in this program itself is mended by hand, over the present login.
- Somebody who runs `deploy/provision.sh` by hand changes the first folder, while the switch file still names a version; the page is gone from the start until `install.sh` of this program runs again. The quickstart says so.
