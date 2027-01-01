# SIGINT 101

A touch-screen, learn-by-doing course that takes a newcomer to radio to competent
signals-intelligence fundamentals, running on the Nomad and its kit, with your own Flipper Zero
(not shipped).

The console *is* the curriculum: lessons use the Nomad's radios, recordings and worked examples to
read the spectrum, tell modulations apart, tune an antenna, and decode real signals. Later units
hand you the kit's other radios. The course never turns transmit on; the lessons that send show
you how.

Status: in active development (see STATUS.md). See [Legal notice](LEGAL-NOTICE.md).

## Setup

### Development, on any Linux machine
You need Python 3.10 or later with its `venv` module (on Debian, the `python3-venv` package), git,
make, jq, Chromium, and Node.js 20.11+ (21.2+ on the 21 line; 22 and later work). `make selftest`
needs Node for the panels' JavaScript tests, jq for the credential-check tests, and `chromium` or
`chromium-browser` on the PATH for the screen-layout tests. The course's program uses none of them;
the Nomad shows it in Chromium.
`./bootstrap.sh` downloads the Python packages, so it needs a network connection.

```
./bootstrap.sh   # makes .venv, installs requirements.txt, arms the git hooks
make selftest    # the whole test suite in parallel, with the 80% coverage gate
make run         # the console at http://127.0.0.1:8008
```

Use `make selftest-serial` to run the same coverage gate in one process.
The native AIS tests need `cc` and GitHub access to fetch the pinned `rtl-ais` source.
To run them offline, set `SIGINT101_RTL_AIS_SOURCE` to an already patched checkout of that pin.

With Chromium installed, run `make render-check` for the 800×480 layout checks. It starts its own scratch console on a free loopback port with a throwaway data folder, and stops it afterwards, so the console on 8008 (its learner state and its radio) is never touched.
Use `make render-check RENDER_URL=http://127.0.0.1:8009` to measure a console that is already running instead.

### A fresh Nomad
On the Nomad's stock Debian Bookworm, with a network connection, as the user the desktop logs in
as (not root):

```
git clone https://github.com/wittyreference/sigint-101 ~/sigint-101
~/sigint-101/deploy/provision.sh   # asks for sudo; add --check first to see what it would change
sudo reboot
```

`deploy/provision.sh` installs the radio tools, builds the pinned decoders, runs `bootstrap.sh`
and makes the course open full-screen at boot. If the LoRa region is unset, it warns you to use
`--configure-lora` for bench setup. The [quick start](docs/quickstart.md) covers using the course,
setting up the radio and updating the kiosk. [Device updates](docs/device-updates.md)
covers optional signed releases and going back offline.

## Layout
- `sigint101/` — FastAPI console, lesson engine, hardware probe
- `lesson_packs/` — one file per lesson
- `tests/` — unit, integration, end-to-end
- `ff.config.json` — feature-factory project config

What the course is for: [PRODUCT.md](PRODUCT.md). How it looks and feels: [DESIGN.md](DESIGN.md).
How it is kept safe, and how to report a problem: [SECURITY.md](SECURITY.md).
