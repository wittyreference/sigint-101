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
- **It has no login,** so it belongs on the device only. As installed, and with `make run`, it answers on `127.0.0.1`. Don't change
  that: whoever reaches the course can use it, and see and change what it has stored.
- **It looks at where a request comes from.** The request has to name the device by address or as `localhost`. A web page from
  elsewhere may link to the course, and nothing more. This rests on what the browser says; programs on the device can ask freely.
- **What the learner does stays on the device.** Progress, answers, event logs and recordings are in the course's `data` folder.
  The browser's own profile and the system's log hold traces too. The course reports nothing to anyone, and the lesson pages load
  nothing from the internet.
- **The event logs can hold what others sent,** such as mesh messages with their sender. Treat them as private, and don't attach them
  to a report.
- **LoRa:** the course's Send button hands the radio one short test text. The course never switches transmitting on. The
  radio's own program, Meshtastic, can transmit without the course.

## What it relies on
- The decoders that are built from source come from named commits. One that is there already, built by hand, is left as it is.
  Other tools come from Debian and Python's package index, almost all without a fixed version.
- Manual provisioning normally fast-forwards the checkout from `main` over HTTPS without
  checking commit signatures. Review the installer and checkout before running them.
- Optional [device updates](docs/device-updates.md) trust the installed program, the first
  checkout, its packages and two separately supplied public keys. A signed release tag
  binds a commit to its number, compatible first checkouts and messages. Devices check
  the signature and files again before switching. A repository takeover can suppress
  updates. Publishing arbitrary code also requires the release key.
- Software running as the publisher can wait for the passphrase. The separate recovery
  key can replace a stolen key while devices remain trustworthy. Once a malicious course
  runs it has the desktop user's rights, including access to progress and updater files.
  Repair the updater itself manually over a trusted login.

## How the repository is kept safe
- Release notes and code go through review together. The installed publisher reads a
  fresh public clone without running its code. The owner checks the signed text before
  entering the passphrase. The recovery key stays off that account.

These lower the risk. None of them finds everything, so look at what you are about to publish.
- GitHub's push protection is on: it stops pushes with kinds of keys it knows.
- Tests look through the files for certain private addresses, home folders, hardware addresses and names of private machines. The
  limits are described in `tests/test_public_repo.py`.
- Hooks look at the identity on commits and pushes. They run only in a copy set up with `bootstrap.sh`, some Git commands
  pass them by, and a push can be told to skip them.
- The working rule for a change: for code a test that fails first, then the whole test suite, and a review before the merge.

## Not a security problem
The course can receive, scan and, where the learner switches it on, transmit. That is its purpose. How it may be used is the
subject of the [legal notice](LEGAL-NOTICE.md).
