# Security

## Report a problem
Please don't open a public issue for a security problem. On GitHub, open this repository's **Security** tab and choose
**Report a vulnerability**. Only the maintainers see the report.

Helpful: what you did, what happened, the commit you used, and what somebody could do with it. Leave out other people's data,
keys and locations. No answer time is promised.

Fixes go into the `main` branch. There are no other maintained versions.

## What the course does and doesn't do
- **It listens on the device only.** `make run` and the installed course answer on `127.0.0.1`.
- **It has no login.** Whoever can use the device can use the course, and see and change what it has stored. Don't make it
  reachable from a network.
- **It runs as the ordinary desktop user.** Installing asks for `sudo`. The power-off helper runs as a user of its own that may do
  little else. If the optional Wi-Fi monitor mode is installed, its start-up step runs as root.
- **What the learner does stays on the device,** in the course's `data` folder: progress, answers, logs, recordings. Nothing is
  reported to anyone, and pages load nothing from the internet.
- **Sending over LoRa needs a tap on Send** and sends one short test text. The course never switches transmitting on. The LoRa
  radio itself runs Meshtastic, which can transmit without the course.

## What it relies on
- The radio decoders are built from named commits. Python packages and Debian packages are taken in the version that is current
  when the course is installed.
- An update comes over HTTPS from this repository's `main`, and only if it follows directly on what is installed and nothing was
  changed by hand. Commits are not checked for a signature.

## How the repository is kept safe
- GitHub looks for known kinds of keys in what is pushed and stops the push if it finds one.
- Tests refuse private network addresses, home folders, hardware addresses and the names of private machines in any file.
- Hooks refuse commits and pushes under a wrong identity. They run only in a copy set up with `bootstrap.sh`, and a push can be
  told to skip them.
- Before a change is merged, all tests run and a reviewer who didn't write it reads it.

## Not a security problem
The course can receive, scan and, where the learner switches it on, transmit. That is its purpose. How it may be used is the
subject of the [legal notice](LEGAL-NOTICE.md).
