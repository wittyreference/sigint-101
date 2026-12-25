# Security

## Report a problem
Please don't open a public issue for a security problem. On GitHub, open this repository's **Security** tab and choose
**Report a vulnerability**. Only the maintainers see the report.

Helpful: what you did, what happened, the commit you used, and what somebody could do with it. Leave out other people's data,
keys and locations. No answer time is promised.

Fixes go into the `main` branch. There are no other maintained versions.

## Before you install
- **Put an antenna on the LoRa jack before the device gets power, and leave it on.** That radio can transmit by itself, also for
  a moment while it is set up. An open jack can damage it.
- **The device logs in by itself.** After the installation it starts into the desktop without a password. Whoever holds it can use it.
- **The desktop user may capture network traffic.** The installation gives that right to a system tool (`tcpdump`) for one group
  and puts the user in it.
- The installation asks for `sudo`. The course itself runs as the desktop user, the power-off helper as a user of its own that
  may do little else. If the optional Wi-Fi monitor mode is installed, its start-up step runs as root.

## The running course
- **It listens on the device only:** `make run` and the installed course answer on `127.0.0.1`.
- **It has no login.** Whoever can use the device can use the course, and see and change what it has stored. Don't make it
  reachable from a network.
- **What the learner does stays on the device.** Progress, answers, event logs and recordings are in the course's `data` folder.
  The browser's own profile and the system's log hold traces too, so emptying `data` doesn't remove everything. The course reports
  nothing to anyone, and its pages load nothing from the internet.
- **LoRa:** the course's Send button asks the radio to send one short test text, to everyone in range unless another
  destination is chosen. If transmitting is switched off, the course refuses and doesn't switch it on. The radio's own
  program, Meshtastic, can transmit without the course.

## What it relies on
- The decoders that are built from source come from named commits. One that is there already, built by hand, is left as it is.
  Other tools come from Debian and Python's package index, almost all without a fixed version.
- An update comes over HTTPS from this repository's `main`. It is taken only if it follows on what is installed and no file
  of the course was edited. Commits are not checked for a signature.

## How the repository is kept safe
These lower the risk. None of them finds everything, so look at what you are about to publish.
- GitHub's push protection is on: it stops pushes with kinds of keys it knows.
- Tests look through the files for certain private addresses, home folders, hardware addresses and names of private machines. The
  limits are described in `tests/test_public_repo.py`.
- Hooks refuse commits and pushes under a wrong identity. They run only in a copy set up with `bootstrap.sh`, and a push can be
  told to skip them.
- The working rule for a change: for code a test that fails first, then the whole test suite, and a review before the merge.

## Not a security problem
The course can receive, scan and, where the learner switches it on, transmit. That is its purpose. How it may be used is the
subject of the [legal notice](LEGAL-NOTICE.md).
