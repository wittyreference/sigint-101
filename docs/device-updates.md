# Device updates

## Using the device

If **Updates** is in the desktop menu under **Education**, the device looks for a signed
course update about once a day when online. You can keep learning offline. It downloads in
the background.
Nothing changes until you agree.

When **An update is ready** appears at startup, read what's changing.

- **Yes, update** saves a copy of your progress and tries the course with a separate copy.
  Leave the device plugged in while it works. Tap **Start** when it's done.
- **Not now** keeps the offer quiet for seven days. If you leave the startup offer
  untouched for a minute, the course opens and you'll be asked again at the next start.
- To see the offer sooner, exit SIGINT 101 and choose **Menu → Education → Updates → See update**.
  **Back** returns to Updates. The menu also shows your version and when it last checked.

If you see **Plug it in first.**, nothing has changed. Connect the charger. A startup
offer returns at the next start. From the menu, open **Updates** and try again.

If there isn't room, ask for help
freeing space. Keep the progress and update folders intact. If the page closes during
an update, let it finish. Opening **Updates** again won't cancel the change.
After a power cut, switch on again.

If the trial fails, the course tries to restart your version with your progress untouched.
If the update passes its trial but fails to start right away, the device restores your
version and the progress you had before the update. You can still go back to the same
earlier version with the same choice of progress.

### Going back

Exit SIGINT 101 and choose **Menu → Education → Updates → Go back**. This works offline. If the
startup page says **The course doesn't start**, tap **Go back**. You get the version
from before, and your progress stays. If there's no earlier version,
switch off and on again and ask the person who gave you the device for help if needed.

Usually your progress comes with you. If the page lists answers the older course
won't show, read the list before choosing.

- **Today's progress** keeps working from your current logbook.
- **Progress of 1 January** restores the copy made on the date shown. For a copy from
  another year, the button reads **Progress of 28 Sep 2026**, for example. Later work stays
  in a separate copy until the next successful update or progress exchange.
  This choice needs a saved copy on the same file system.

If going back was interrupted, choose again. This also applies if the device was
restoring your version after an unsuccessful update. After going back one
version you can also return to the original course with today's progress.

### Removing Updates

Exit the course and close Updates. In Terminal, run `~/.local/lib/device-updates/remove.sh`
as the desktop user. This stops scheduled checks and restores normal desktop startup.
If removal stops partway through, run the same command again.
It prints the version you keep. Your progress, saved copies and selected course stay on disk.
To keep the original course, go back to it **before** removing Updates.

## Publishing updates

### Set up once

1. Have an administrator review the publisher files and run
   `sudo device_updates/install-publisher.sh` from that trusted checkout. Compare the
   printed SHA-256 hashes with the reviewed files and command wrappers. The commands
   use isolated system Python 3.11 or later, Git and OpenSSH. Install the GitHub CLI at
   `/usr/bin/gh`. Run `gh auth login` with an account that can push to the repository
   and check it with `gh auth status`. Publishing uses that login for the HTTPS push
   only. Public reads use HTTPS without a login.
2. In your own terminal outside tmux and coding agent sessions, run `make-update-key`.
   Enter a nonempty passphrase twice. Write down the SHA-256 fingerprint separately.
   Keep `~/.ssh/device-update` private. Only its `.pub` file goes to devices.
3. Make a separate recovery key on another trusted computer, in an account that no coding
   agent uses. Let a password manager generate a password of 32 letters and digits for it.
   Don't reuse the release passphrase. Run
   `ssh-keygen -t ed25519 -a 100 -C recovery -f ~/recovery-key` and paste the password
   twice. It stays hidden. Check that `ssh-keygen -y -P '' -f ~/recovery-key` reports an
   incorrect passphrase. Then prove that the saved password works: log out, log in again,
   copy the password afresh from the password manager and run `echo test > ~/test` and
   `ssh-keygen -Y sign -n git -f ~/recovery-key ~/test`. It must write `~/test.sig`.
   Remove both test files and log out.
   Put `~/recovery-key.pub`, the public half, in `~/.ssh/recovery.pub` on the publishing
   computer. Keep a second copy of `~/recovery-key`, the locked key file, on another
   computer. Never type the recovery password on the publishing computer, show the key
   unlocked on a screen or add it to an agent.
4. After regular course setup, give the device the two verified public files. As its
   desktop user run `~/sigint-101/device_updates/install.sh device-update.pub recovery.pub course`
   from the folder containing them. Record the first checkout's full commit with
   `git -C ~/sigint-101 rev-parse HEAD`. The device keeps using its packages and data.

### Release a course

1. Pick an unused increasing number N between 1 and 999999999. Add
   `device_updates/releases/course/N` with the actual number as filename. For example,
   replace the example hash below with the full first-folder commit. Separate multiple
   supported hashes with single spaces.

   ```text
   from: 0123456789abcdef0123456789abcdef01234567
   back: keeps
   says: The first lesson has clearer pictures.
   ```

2. Commit the candidate locally. From the checkout root run
   `.venv/bin/python device_updates/release.py check N` with the number substituted.
   This checks HEAD, including the installation files and dependencies. A system change
   needs manual deployment. Run trials only on trusted code in the course environment,
   away from signing keys. They start each old course, the candidate and the old course
   again with disposable logbooks. To build the logbooks separately, run
   `.venv/bin/python tools/update_logbook.py --fill DIRECTORY` with a fresh destination.
   Each numbered folder holds a different set of answers for slots that can hold only one.
3. Read every reported loss. If going back would hide answers, change `back: keeps` to
   `back: loses` and put one to four lines like `missing: Your card choices in lesson 4.`
   before the one to four `says:` lines. Each message can have up to 160 characters.
   Commit corrections and repeat the check. Review the release file with the code and
   squash them together onto main. Leave published files unchanged.
4. With just one untagged release on main, run `release-update` in your own terminal.
   It clones the public repository afresh and checks the system files again. Compare
   the number, complete commit that added the file, supported commits and every message
   with the reviewed release. Cancel with Ctrl-C on any difference. Enter the release
   passphrase only after checking. The command verifies the signed tag, pushes that tag
   alone and checks its object ID back over HTTPS. If confirmation fails, check the
   public tag before retrying.

### Lost or exposed release key

1. If an untrusted version might have run, take the affected devices offline and rebuild
   them from trusted media. Replacing a key cannot undo code that has already run.
2. Rename any remaining `~/.ssh/device-update` and `~/.ssh/device-update.pub` by hand.
   Run `make-update-key` and write down the new fingerprint. In a private working folder
   run `release-update --replace-key ~/.ssh/device-update.pub`. It writes a file named
   `device-key-N`. Keep main and the release tags unchanged until you finish.
3. Take that file and the new public key to a separate trusted computer. Read the entire
   file, including the key order, commit and last good course number. Compare the
   `release-key` value with the public file and check `ssh-keygen -lf device-update.pub`
   against your written fingerprint. Stop on any difference.
4. On that computer, use `~/recovery-key`. If you need its second copy, put it there
   under that name and run `chmod 600 ~/recovery-key`. Copy the file you just read into
   your home folder, read it once more there and run
   `ssh-keygen -Y sign -n git -f ~/recovery-key ~/device-key-N` with the actual number.
   Paste the recovery password at the hidden prompt. Bring only the signature back and
   log out.
5. Run `release-update --replace-key ~/.ssh/device-update.pub --signature FILE.sig`.
   Check the verified text again and type `yes` to publish. Devices check recovery tags
   first, discard waiting releases and use the replacement for future downloads.
   If the recovery key itself is lost, arrange a trusted manual replacement on devices.
