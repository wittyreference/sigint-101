#!/usr/bin/env bash
# ABOUTME: Turns a stock SpecFive Nomad 2 Recon into a SIGINT 101 course box: apt tools, pinned
# ABOUTME: source builds, the course + venv, tcpdump caps, wlan1 monitor mode, kiosk. --check only reports.
#
# Run it as the user the desktop logs in as (the panel's user), never as root; it asks sudo for
# the system steps. Idempotent: every step checks first, then acts or says why it skipped.
#
#   deploy/provision.sh                  provision (or re-run to update)
#   deploy/provision.sh --check          report what would change; changes nothing
#   deploy/provision.sh --configure-lora apply the bench LoRa defaults and power settings
#   deploy/provision.sh --with-optional  also build dsd-fme, satdump and sstv (slow; see below)
#   deploy/provision.sh --with-flock-adapter
#                                        monitor mode at boot for the RTL8821CU Wi-Fi adapter;
#                                        only behind a self-powered USB hub (see step_monitor_mode)
#   deploy/provision.sh --with-boot-theme
#                                        apply the boot splash (engineering manager approval required)
#   deploy/provision.sh --branch NAME    follow a course branch other than main
#
# Nothing personal goes on the box: the course comes from the public repo over HTTPS, with no
# keys, no git identity and no tailnet.
# sigint101-provision-reexec-v1
set -euo pipefail

# Non-login SSH sessions leave the sbin directories off PATH; iw, getcap and setcap live there.
PATH="$PATH:/usr/local/sbin:/usr/sbin:/sbin"
USER="${USER:-$(id -un)}"

COURSE_REPO="https://github.com/wittyreference/sigint-101"
COURSE_DIR="$HOME/sigint-101"
COURSE_BRANCH="main"
SRC_DIR="$HOME/.cache/sigint101-src"
STAMP_DIR="/usr/local/share/sigint101/builds"
PROVISION_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHECK=0
CONFIGURE_LORA=0
OPTIONAL=0
FLOCK_ADAPTER=0
BOOT_THEME=0

# --- Source builds, pinned --------------------------------------------------------------------
# Core decoders. Each pin is the commit the reference Recon runs, read from its build
# checkouts on 2026-11-02.
DUMP1090_REPO="https://github.com/flightaware/dump1090"
DUMP1090_PIN="465e06330372ab0586a6a5063c66b60a8750f2b6"  # master just after v11.1 (M13 ADS-B)
ACARSDEC_REPO="https://github.com/TLeconte/acarsdec"
ACARSDEC_PIN="339f63eb91a890cfe5b199ad70814cfe86702d1e"  # 3.7, the archived repo's last commit (M16)
REDSEA_REPO="https://github.com/windytan/redsea"
REDSEA_PIN="7555c9f6259d50718697ee8c9f218ea012c6892c"    # 1.3.1 plus CI-only commits (M12 RDS)
# The reference Recon's rtl-ais checkout is gone. Its binary has the -U option (added
# 2026-08-05) and was built 2026-10-29; master's head (the -U merge) is the only commit that
# fits.
RTL_AIS_REPO="https://github.com/dgiardini/rtl-ais"
RTL_AIS_PIN="d84764bd20d93de68d3275e4914f897adfb353cc"   # master, 2026-08-05 (M26 AIS)

# Optional decoders (--with-optional). The reference Recon has none of them, so its lessons
# answer with an honest 503. These pins are current upstream releases, not anything proven
# on it.
MBELIB_REPO="https://github.com/lwvmobile/mbelib"
MBELIB_PIN="30dc79074ca022366a27d705b8023011d9600339"    # ambe_tones branch, as dsd-fme requires
DSD_FME_REPO="https://github.com/lwvmobile/dsd-fme"
DSD_FME_PIN="69d31151dd2d634cdc02aac4bff0e2a12c756ddb"   # release 20260715 (M27 DMR/P25)
SATDUMP_REPO="https://github.com/SatDump/SatDump"
SATDUMP_PIN="7aef0fe8441bc3eb440b1b6ba053556da5e40991"   # release 1.2.2 (M24 NOAA APT)
SSTV_REPO="https://github.com/colaclanth/sstv"
SSTV_PIN="3e556eee8ad4c4425799cb652bac26ee58f8e113"      # master, its last commit (M25 SSTV)
SSTV_VENV="/opt/sigint101/sstv"

# --- Apt packages -----------------------------------------------------------------------------
# What the course runs: the RTL-SDR tools (rtl_power, rtl_fm, rtl_test), rtl_433, multimon-ng
# (APRS + POCSAG), tcpdump + setcap (Flock), iw (monitor mode), lsusb (the radio probe), a system
# font that carries U+262D (the bundled fonts don't), and the kiosk's browser and compositor.
APT_RUNTIME=(rtl-sdr rtl-433 multimon-ng tcpdump libcap2-bin iw usbutils fonts-dejavu-core
             git curl python3-venv chromium labwc python3-smbus polkitd)
# What the pinned core builds need (the set the reference Recon built them with).
APT_BUILD=(build-essential cmake pkg-config meson ninja-build librtlsdr-dev libncurses-dev
           libsndfile1-dev libliquid-dev)
# What the optional builds need: sox (SSTV), dsd-fme's list, SatDump's headless list.
APT_OPTIONAL=(sox libpulse-dev libfftw3-dev liblapack-dev libcodec2-dev libpng-dev libtiff-dev
              libjemalloc-dev libcurl4-openssl-dev libvolk2-dev libnng-dev libzstd-dev)

# --- Output -----------------------------------------------------------------------------------
CHANGES=0
WARNINGS=0
step()  { printf '\n==> %s\n' "$*"; }
ok()    { printf '  ok     %s\n' "$*"; }
did()   { printf '  did    %s\n' "$*"; CHANGES=$((CHANGES + 1)); }
would() { printf '  would  %s\n' "$*"; CHANGES=$((CHANGES + 1)); }
skip()  { printf '  skip   %s\n' "$*"; }
warn()  { printf '  WARN   %s\n' "$*"; WARNINGS=$((WARNINGS + 1)); }
die()   { printf 'provision: %s\n' "$*" >&2; exit 1; }

# apply "what" command... — in --check say what would happen; otherwise do it and say so.
# Closes fd 7 on spawned commands so no child inherits the shared admission lock. Foreground
# probes and build steps outside apply() (git, make, meson, systemctl --user) normally finish
# before provision.sh exits, though a raw child that survives an interrupted provision.sh can keep
# the flock held until that child exits. sudo closes non-stdio fds. The explicit handoffs are
# the restart after a course fast-forward and step_kiosk's deploy/install.sh (which closes
# fd 7 in its lasting watchdog).
apply() {
  local what="$1"
  shift
  if [ "$CHECK" = 1 ]; then
    would "$what"
    return 0
  fi
  "$@" 7>&-
  did "$what"
}

# Classify the canonical learner updater root (<realpath($HOME)>/.local/state/sigint101-updater)
# without following symlinks, without blocking opens (safe on FIFOs), and ignoring env overrides.
# Mode "selector" checks current.json; mode "power" checks current.json and control.json.
# Exit codes: 0 = unenrolled, 1 = enrolled/managed marker present, 2 = untrusted/nonregular/error.
classify_canonical_updater_root() {
  local mode="${1:-selector}"
  if [ ! -x /usr/bin/python3 ]; then
    echo "provision: /usr/bin/python3 is missing to verify enrollment state" >&2
    return 2
  fi
  /usr/bin/python3 -I -S -B - "$HOME" "$mode" 7>&- <<'PY'
import os, stat, sys

home_raw = sys.argv[1] if len(sys.argv) > 1 else ""
mode = sys.argv[2] if len(sys.argv) > 2 else "selector"
if not home_raw:
    print("HOME is unset", file=sys.stderr)
    sys.exit(2)
try:
    home_real = os.path.realpath(home_raw)
    cur_fd = os.open(home_real, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
except OSError as exc:
    print(f"cannot open home directory: {exc}", file=sys.stderr)
    sys.exit(2)
euid = os.geteuid()
markers = ("current.json", "control.json") if mode == "power" else ("current.json",)
try:
    for part in (".local", "state", "sigint101-updater"):
        try:
            nxt = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                dir_fd=cur_fd,
            )
        except FileNotFoundError:
            sys.exit(0)
        except OSError as exc:
            print(f"cannot verify updater root ({part}): {exc}", file=sys.stderr)
            sys.exit(2)
        os.close(cur_fd)
        cur_fd = nxt
        st = os.fstat(cur_fd)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != euid:
            print(f"untrusted updater path ({part})", file=sys.stderr)
            sys.exit(2)
        if part == "sigint101-updater" and (st.st_mode & 0o002):
            print("untrusted updater root permissions", file=sys.stderr)
            sys.exit(2)
    found_marker = None
    for marker in markers:
        try:
            st = os.stat(marker, dir_fd=cur_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        except OSError as exc:
            print(f"cannot verify updater marker ({marker}): {exc}", file=sys.stderr)
            sys.exit(2)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != euid:
            print(f"untrusted or nonregular updater marker ({marker})", file=sys.stderr)
            sys.exit(2)
        found_marker = marker
    if found_marker is not None:
        print(f"root is enrolled ({found_marker} present)", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
finally:
    os.close(cur_fd)
PY
}

# Reviewed SHA-256 of deploy/install.sh at main 513f615 (Slice A, PR 197): the only merged
# revision that supports the fd 7 lock handoff without the --handoff-version probe.
SLICE_A_INSTALL_SHA256="2405e513a853757366b08b3a6510619e38e44e008e291f5c99bd6d307e6307d6"

# Verify the on-disk deploy/install.sh is an executable plain file that either matches Slice A's
# reviewed digest (513f615) or carries the anchored --handoff-version handler line and answers the
# read-only probe with exactly "sigint101-install-handoff-v1\n" and exit 0 into a private temp
# file, so provision.sh cannot deadlock waiting on its own held install.lock.
# Documented residual: a file that carries the handler line but does not honour it can run for at
# most the probe's bound with fd 7 closed; provision runs that same file at the handoff anyway.
check_local_installer_handoff_support() {
  local phase="${1:-early}"
  local install="$COURSE_DIR/deploy/install.sh"
  local handoff_ok=0
  if [ ! -L "$install" ] && [ -f "$install" ] && [ -x "$install" ]; then
    local actual_sha=""
    actual_sha="$(sha256sum "$install" 7>&- 2>/dev/null | awk '{print $1}')" || actual_sha=""
    if [ "$actual_sha" = "$SLICE_A_INSTALL_SHA256" ]; then
      handoff_ok=1
    elif grep -qxF 'if [ "${1:-}" = "--handoff-version" ] && [ "$#" -eq 1 ]; then' "$install" 2>/dev/null; then
      local probe_wait=5
      if [ "${SIGINT101_TESTING:-}" = 1 ] && [[ "${SIGINT101_TEST_PROBE_TIMEOUT_S:-}" =~ ^[1-9][0-9]*$ ]]; then
        probe_wait="$SIGINT101_TEST_PROBE_TIMEOUT_S"
      fi
      if [ -x /usr/bin/python3 ] && /usr/bin/python3 -I -S -B - "$install" "$probe_wait" 7>&- <<'PY'
import os, signal, subprocess, sys, tempfile

install_path = sys.argv[1]
timeout_s = float(sys.argv[2])
expected = b"sigint101-install-handoff-v1\n"

fd, tmp_path = tempfile.mkstemp(prefix="sigint101-handoff-")
try:
    os.unlink(tmp_path)
    proc = subprocess.Popen(
        [install_path, "--handoff-version"],
        stdin=subprocess.DEVNULL,
        stdout=fd,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )
    try:
        rc = proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            pass
        sys.exit(1)
    if rc != 0:
        sys.exit(1)
    os.lseek(fd, 0, os.SEEK_SET)
    data = os.read(fd, len(expected) + 16)
    sys.exit(0 if data == expected else 1)
finally:
    os.close(fd)
PY
      then
        handoff_ok=1
      fi
    fi
  fi
  if [ "$handoff_ok" != 1 ]; then
    { exec 7>&-; } 2>/dev/null || true
    if [ "$phase" = "final" ]; then
      die "stopped: $install is missing or does not support the fd 7 lock handoff; update the checkout ($COURSE_DIR) first and re-run provision.sh"
    fi
    die "stopped: $install is missing or does not support the fd 7 lock handoff; update the checkout ($COURSE_DIR) first; nothing was changed"
  fi
}

# Before any mutation on an existing checkout, verify its on-disk deploy/install.sh supports the
# fd 7 lock handoff. Fresh kits (no checkout yet) proceed so step_apt can install git and clone.
check_installer_handoff_support() {
  local install="$COURSE_DIR/deploy/install.sh"
  if [ ! -d "$COURSE_DIR/.git" ] && [ ! -e "$install" ] && [ ! -L "$install" ]; then
    return 0
  fi
  check_local_installer_handoff_support early
}

# Shared legacy admission gate (~/.cache/sigint101/install.lock on fd 7) matching deploy/install.sh.
# Taken before any mutating step in standalone provision.sh; once held, refuses if enrolled.
acquire_legacy_admission_lock() {
  local inherited="$1"
  local lock_dir="$HOME/.cache/sigint101"
  local lock_file="$lock_dir/install.lock"
  local cache_dir="${lock_dir%/*}"
  local wait_s=300
  local lock_dir_p start_dir lock_dir_mode
  if [ "${SIGINT101_TESTING:-}" = 1 ] && [[ "${SIGINT101_TEST_INSTALL_WAIT_S:-}" =~ ^[1-9][0-9]*$ ]]
  then
    wait_s="$SIGINT101_TEST_INSTALL_WAIT_S"
  fi
  if [ -L "$cache_dir" ] || { [ -e "$cache_dir" ] && [ ! -d "$cache_dir" ]; }; then
    die "stopped: $cache_dir (~/.cache) cannot be a symlink or non-directory; replace it with a real directory; nothing was changed"
  fi
  mkdir -p "$cache_dir"
  mkdir -m 0700 "$lock_dir" 2>/dev/null || true
  if [ -L "$cache_dir" ] || [ -L "$lock_dir" ] || [ ! -d "$lock_dir" ] || [ ! -O "$lock_dir" ]; then
    die "stopped: $lock_dir is a symlink, not a directory, or not yours; nothing was changed"
  fi
  if ! command -v flock >/dev/null 2>&1; then
    die "stopped: flock (from util-linux) is missing; nothing was changed"
  fi
  lock_dir_p="$(cd -P -- "$HOME" 2>/dev/null && pwd -P)/.cache/sigint101" ||
    die "stopped: cannot read where your home directory is; nothing was changed"
  start_dir="$PWD"
  cd -P -- "$lock_dir" 2>/dev/null || die "stopped: cannot enter $lock_dir; nothing was changed"
  if [ "$(pwd -P)" != "$lock_dir_p" ] || [ ! -O . ]; then
    die "stopped: $lock_dir changed while it was being checked; nothing was changed"
  fi
  chmod 00700 . 2>/dev/null || die "stopped: cannot set $lock_dir to 0700; nothing was changed"
  lock_dir_mode="$(ls -ld . 2>/dev/null)" || die "stopped: cannot read mode of $lock_dir; nothing was changed"
  case "${lock_dir_mode%% *}" in
    drwx------ | drwx------.) ;;
    *) die "stopped: $lock_dir is not 0700 (${lock_dir_mode%% *}); nothing was changed" ;;
  esac
  if [ -L ./install.lock ] || { [ -e ./install.lock ] && { [ ! -f ./install.lock ] ||
    [ ! -O ./install.lock ]; }; }; then
    die "stopped: $lock_file is a symlink, not a plain file, or not yours; nothing was changed"
  fi
  if [ "$inherited" != 1 ]; then
    exec 7>>./install.lock
  fi
  if [ "$(pwd -P)" != "$lock_dir_p" ] || [ ! /dev/fd/7 -ef "$lock_file" ]; then
    exec 7>&-
    die "stopped: $lock_dir was replaced while the lock was being opened; nothing was changed"
  fi
  cd -- "$start_dir" 2>/dev/null || cd /
  if ! flock -n 7; then
    [ "$inherited" != 1 ] || die "stopped: cannot reuse the course update's admission lock"
    echo "provision: another installer or provision run holds $lock_file; waiting (up to ${wait_s} s)" >&2
    if ! flock -w "$wait_s" 7; then
      exec 7>&-
      die "stopped: $lock_file is still held after ${wait_s} s; nothing was changed"
    fi
  fi
  if ! classify_canonical_updater_root selector; then
    exec 7>&-
    die "stopped: this kit is enrolled in the managed updater (or selector unreadable); nothing was changed"
  fi
}

# put_file PATH MODE CONTENT — a root-owned config file, rewritten only when its content differs.
# Sets FILE_CHANGED=1 when it wrote (or, under --check, would write) the file.
FILE_CHANGED=0
put_file() {
  local path="$1" mode="$2" content="$3"
  if [ -f "$path" ] && printf '%s\n' "$content" | cmp -s - "$path"; then
    ok "$path"
    return 0
  fi
  FILE_CHANGED=1
  apply "write $path" write_root_file "$path" "$mode" "$content"
}

write_root_file() {
  sudo mkdir -p "$(dirname "$1")"
  printf '%s\n' "$3" | sudo tee "$1" >/dev/null
  sudo chmod "$2" "$1"
}

pkg_installed() {
  local status
  status="$(dpkg-query -W -f='${db:Status-Abbrev}' "$1" 2>/dev/null)" || return 1
  [ "${status:0:2}" = "ii" ]
}

# --- Steps ------------------------------------------------------------------------------------
step_preflight() {
  step "Preflight"
  local codename="unknown" arch
  if [ -r /etc/os-release ]; then
    codename="$(. /etc/os-release && echo "${VERSION_CODENAME:-unknown}")"
  fi
  arch="$(uname -m)"
  if [ "$codename" = bookworm ] && [ "$arch" = aarch64 ]; then
    ok "Debian $codename on $arch, user $USER"
  else
    warn "built for Bookworm on aarch64; this is $codename on $arch — continuing"
  fi
  if [ "$CHECK" = 1 ]; then
    ok "check mode: nothing will be changed"
  else
    # `sudo true`, not `sudo -v`: -v demands a password unless every sudoers entry for the user
    # is NOPASSWD (verifypw=all), so it refuses on boxes where real commands run password-free.
    sudo true || die "sudo is needed for the system steps"
  fi
}

# The panel JavaScript tests use mock.timers.enable({ apis: ... }), which landed in Node 21.2 and
# was backported to 20.11. The kiosk itself never runs Node, and Debian Bookworm's apt nodejs is
# 18.x, so step_node warns and carries on (or reports pending under --check) rather than stopping.
NODE_FLOOR_TEXT="Node.js 20.11+ (21.2+ on the 21 line)"

node_version_ok() {
  local major="$1" minor="$2"
  if [ "$major" -gt 21 ]; then
    return 0
  elif [ "$major" -eq 21 ]; then
    [ "$minor" -ge 2 ]
  elif [ "$major" -eq 20 ]; then
    [ "$minor" -ge 11 ]
  else
    return 1
  fi
}

node_report_gap() {
  local detail="$1"
  if [ "$CHECK" = 1 ]; then
    would "need $NODE_FLOOR_TEXT ($detail; only the JS panel tests need it)"
  else
    warn "$detail; only the JS panel tests need $NODE_FLOOR_TEXT (kiosk runs without it) — continuing"
  fi
}

step_node() {
  step "Node.js (only the JS panel tests need $NODE_FLOOR_TEXT)"
  local node_bin ver major minor
  node_bin="$(command -v node || true)"
  if [ -z "$node_bin" ]; then
    node_report_gap "node is not on PATH"
    return 0
  fi
  if ! ver="$("$node_bin" --version 2>&1)"; then
    ver="${ver//$'\r'/}"
    ver="${ver%%$'\n'*}"
    node_report_gap "could not read node version from $node_bin (${ver:-no output})"
    return 0
  fi
  ver="${ver//$'\r'/}"
  if [[ ! "$ver" =~ ^v?([0-9]+)\.([0-9]+)\.[0-9]+([-+].*)?$ ]]; then
    ver="${ver%%$'\n'*}"
    node_report_gap "unreadable node version '$ver' from $node_bin"
    return 0
  fi
  major=$((10#${BASH_REMATCH[1]}))
  minor=$((10#${BASH_REMATCH[2]}))
  if ! node_version_ok "$major" "$minor"; then
    node_report_gap "node $ver at $node_bin is too old"
    return 0
  fi
  ok "node $ver at $node_bin (meets $NODE_FLOOR_TEXT)"
}

step_desktop_autologin() {
  step "Boot to the desktop with autologin (the course opens full-screen on top of it)"
  local target conf="/etc/lightdm/lightdm.conf"
  target="$(systemctl get-default)"
  if [ "$target" = graphical.target ] && grep -qx "autologin-user=$USER" "$conf" 2>/dev/null; then
    ok "boots to $target; the desktop logs in as $USER"
    return 0
  fi
  command -v raspi-config >/dev/null || die "raspi-config is missing; it sets the boot behaviour"
  # B4 is raspi-config's "desktop, autologin" (MC's call, 2026-11-03: desktop + course on top).
  # It also logs tty1 in, so install.sh removes the old console kiosk's ~/.profile hook.
  apply "set desktop autologin as $USER (was $target)" \
    sudo raspi-config nonint do_boot_behaviour B4
}

step_user_groups() {
  step "Device access for $USER (dialout: Flipper and serial; plugdev: the RTL-SDR)"
  local groups missing=()
  groups=" $(id -nG "$USER") "
  for g in dialout plugdev; do
    [[ "$groups" == *" $g "* ]] || missing+=("$g")
  done
  if [ ${#missing[@]} -eq 0 ]; then
    ok "$USER is in dialout and plugdev"
    return 0
  fi
  local list
  list="$(IFS=,; echo "${missing[*]}")"
  apply "add $USER to $list (takes effect at the next login)" sudo usermod -aG "$list" "$USER"
}

# ensure_packages LABEL PACKAGE... — install whichever of the packages are missing, in one go.
ensure_packages() {
  local label="$1" p missing=()
  shift
  for p in "$@"; do
    pkg_installed "$p" || missing+=("$p")
  done
  if [ ${#missing[@]} -eq 0 ]; then
    ok "$label: all $# present"
    return 0
  fi
  apply "apt install ($label): ${missing[*]}" apt_install "${missing[@]}"
}

apt_install() {
  sudo apt-get update -q
  sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "$@"
}

step_apt() {
  step "Apt packages"
  ensure_packages "runtime" "${APT_RUNTIME[@]}"
  ensure_packages "build" "${APT_BUILD[@]}"
  if [ "$OPTIONAL" = 1 ]; then
    ensure_packages "optional" "${APT_OPTIONAL[@]}"
  fi
}

step_course() {
  step "Course checkout at $COURSE_DIR (public HTTPS, no keys)"
  if [ ! -d "$COURSE_DIR/.git" ]; then
    apply "clone $COURSE_REPO ($COURSE_BRANCH) into $COURSE_DIR" \
      git clone --branch "$COURSE_BRANCH" "$COURSE_REPO" "$COURSE_DIR"
    return 0
  fi
  local url branch head remote updated
  url="$(git -C "$COURSE_DIR" remote get-url origin 2>/dev/null)" || url="(none)"
  case "$url" in
    "$COURSE_REPO" | "$COURSE_REPO.git") ok "origin is $url" ;;
    *) warn "origin is $url, not $COURSE_REPO; leaving the checkout alone"; return 0 ;;
  esac
  branch="$(git -C "$COURSE_DIR" rev-parse --abbrev-ref HEAD)"
  head="$(git -C "$COURSE_DIR" rev-parse HEAD)"
  if [ "$branch" != "$COURSE_BRANCH" ]; then
    warn "checkout is on '$branch' @ ${head:0:7}, not '$COURSE_BRANCH'; leaving it alone"
    return 0
  fi
  # --no-optional-locks: a status check must not rewrite the index, even under --check.
  local checkout_status status_rc=0
  checkout_status="$(git --no-optional-locks -C "$COURSE_DIR" status --porcelain --untracked-files=no)" ||
    status_rc=$?
  if [ "$status_rc" -ne 0 ]; then
    warn "checkout status could not be read (git status exited $status_rc); not updating it"
    return 0
  fi
  if [ -n "$checkout_status" ]; then
    warn "checkout has local edits; not updating it"
    return 0
  fi
  remote="$(git ls-remote "$COURSE_REPO" "refs/heads/$COURSE_BRANCH" 7>&- 2>/dev/null | cut -f1)" || remote=""
  if [ -z "$remote" ]; then
    warn "cannot reach $COURSE_REPO; staying on ${head:0:7}"
  elif [ "$remote" = "$head" ]; then
    ok "$COURSE_BRANCH @ ${head:0:7}, up to date"
  else
    local description="update $COURSE_BRANCH ${head:0:7} -> ${remote:0:7} (fast-forward only)"
    if [ "$CHECK" = 1 ]; then
      would "$description"
      return 0
    fi
    git -C "$COURSE_DIR" pull --ff-only origin "$COURSE_BRANCH" 7>&- ||
      die "course fast-forward failed; resolve the Git error and rerun provisioning"
    updated="$(git -C "$COURSE_DIR" rev-parse HEAD)"
    if [ "$head" = "$updated" ]; then
      ok "$COURSE_BRANCH @ ${head:0:7}, unchanged (fast-forward only)"
      return 0
    fi
    did "$description"
    local provision="$COURSE_DIR/deploy/provision.sh"
    # Older branches could try to acquire the lock again and wait on their own inherited fd 7.
    grep -qxF '# sigint101-provision-reexec-v1' "$provision" 7>&- 2>/dev/null ||
      die "updated provision.sh cannot take the admission lock handoff; use an up-to-date course branch"
    SIGINT101_PROVISION_REEXEC=1 exec "$BASH" "$provision" "$@"
  fi
}

step_venv() {
  step "Python venv (bootstrap.sh installs requirements.txt, meshtastic included)"
  local req="$COURSE_DIR/requirements.txt" py="$COURSE_DIR/.venv/bin/python"
  if [ ! -f "$req" ]; then
    [ "$CHECK" = 1 ] || die "no $req; the course checkout is incomplete"
    would "run bootstrap.sh once the course is cloned"
    return 0
  fi
  # pip's dry run against installed packages only: offline, and it changes nothing.
  if [ -x "$py" ] && PYTHONDONTWRITEBYTECODE=1 "$py" -m pip install --dry-run --no-index \
       --disable-pip-version-check -q -r "$req" >/dev/null 2>&1; then
    ok "$COURSE_DIR/.venv satisfies requirements.txt"
    return 0
  fi
  apply "run bootstrap.sh (create or refresh .venv)" "$COURSE_DIR/bootstrap.sh"
}

# ensure_build NAME PROBE REPO PIN RECIPE — build a pinned upstream commit into /usr/local.
# PROBE is a command name, or a path for a library. A stamp records what provisioning built, so
# a changed pin rebuilds; a tool that is present with no stamp was built by hand and is left be.
ensure_build() {
  local name="$1" probe="$2" repo="$3" pin="$4" recipe="$5"
  local stamp="$STAMP_DIR/$name" have=""
  if [[ "$probe" == */* ]]; then
    [ -e "$probe" ] && have="$probe"
  else
    have="$(command -v "$probe" || true)"
  fi
  if [ -n "$have" ]; then
    if [ ! -f "$stamp" ]; then
      ok "$name: $have (built before provisioning, no pin stamp; left as is)"
      return 0
    fi
    if [ "$(cat "$stamp")" = "$repo@$pin" ]; then
      ok "$name: $have @ ${pin:0:10}"
      return 0
    fi
  fi
  if [ "$CHECK" = 1 ]; then
    would "build $name from $repo @ ${pin:0:10} into /usr/local"
    return 0
  fi
  fetch_source "$name" "$repo" "$pin"
  (cd "$SRC_DIR/$name" && "$recipe")
  sudo mkdir -p "$STAMP_DIR"
  echo "$repo@$pin" | sudo tee "$stamp" >/dev/null
  did "built $name @ ${pin:0:10}"
}

# Exactly one commit, shallow: GitHub serves a pinned SHA directly.
fetch_source() {
  local dir="$SRC_DIR/$1"
  rm -rf "$dir"
  mkdir -p "$dir"
  git -C "$dir" init -q
  git -C "$dir" fetch -q --depth 1 "$2" "$3"
  git -C "$dir" checkout -q FETCH_HEAD
}

recipe_dump1090() {
  make -j"$(nproc)" BLADERF=no DUMP1090_VERSION="git-${DUMP1090_PIN:0:7}"
  sudo install -m 0755 dump1090 /usr/local/bin/dump1090-fa
}

recipe_acarsdec() {
  cmake -B build -Drtl=ON
  make -C build -j"$(nproc)"
  sudo make -C build install
}

recipe_redsea() {
  meson setup build --prefix=/usr/local --buildtype=release
  meson compile -C build
  sudo meson install -C build
}

recipe_rtl_ais() {
  make -j"$(nproc)"
  sudo make install PREFIX=/usr/local
}

ais_companion_capable() {
  local reply
  reply="$(timeout -k 1 2 "$1" --sigint101-capability </dev/null 2>/dev/null)" &&
    [ "$reply" = "sigint101-ais-udp-v1" ]
}

ensure_ais_companion() {
  local name="rtl_ais-sigint101" target="/usr/local/bin/rtl_ais-sigint101"
  local patch_file="$PROVISION_DIR/patches/rtl-ais-companion.patch"
  local stamp="$STAMP_DIR/$name" have digest revision
  local pending="$stamp.pending"
  have="$(command -v "$name" || true)"
  if [ -z "$have" ] && { [ -e "$target" ] || [ -L "$target" ]; }; then
    have="$target"
  fi
  if [ -n "$have" ] && { [ "$have" != "$target" ] || [ -L "$target" ] ||
      { [ ! -f "$stamp" ] && [ ! -f "$pending" ]; }; }; then
    if ais_companion_capable "$have"; then
      ok "$name: $have (unmanaged, compatible; left as is)"
      return 0
    fi
    local reason="$name: incompatible unmanaged executable at $have; move it aside and rerun deploy/provision.sh"
    if [ "$CHECK" = 1 ]; then
      warn "$reason"
      return 0
    fi
    die "$reason"
  fi
  digest="$(sha256sum "$patch_file")"
  revision="$RTL_AIS_REPO@$RTL_AIS_PIN+${digest%% *}"
  if [ -n "$have" ] && [ ! -f "$pending" ] && [ "$(cat "$stamp")" = "$revision" ] &&
      ais_companion_capable "$have"; then
    ok "$name: $have @ ${RTL_AIS_PIN:0:10}, patch ${digest:0:12}"
    return 0
  fi
  if [ "$CHECK" = 1 ]; then
    would "build $name @ ${RTL_AIS_PIN:0:10}, patch ${digest:0:12} (missing, outdated or incompatible)"
    return 0
  fi
  fetch_source "$name" "$RTL_AIS_REPO" "$RTL_AIS_PIN"
  (
    cd "$SRC_DIR/$name"
    patch --batch --forward -p1 -i "$patch_file"
    SIGINT101_RTL_AIS_SOURCE="$PWD" "$COURSE_DIR/.venv/bin/python" -m pytest -q \
      -o cache_dir="$SRC_DIR/$name/.pytest_cache" "$PROVISION_DIR/../tests/test_rtl_ais_native.py"
    make -j"$(nproc)"
    ais_companion_capable ./rtl_ais || die "$name build failed its capability query"
    # Keep an interrupted install managed until a verified binary has its stamp.
    sudo mkdir -p "$STAMP_DIR"
    sudo touch "$pending"
    sudo install -m 0755 rtl_ais "$target"
  )
  ais_companion_capable "$target" || die "$name installation failed its capability query"
  printf '%s\n' "$revision" | sudo tee "$stamp" >/dev/null
  sudo rm -f "$pending"
  did "built $name @ ${RTL_AIS_PIN:0:10}, patch ${digest:0:12}"
}

recipe_mbelib() {
  cmake -B build
  make -C build -j"$(nproc)"
  sudo make -C build install
  sudo ldconfig
}

recipe_dsd_fme() {
  cmake -B build
  make -C build -j"$(nproc)"
  sudo make -C build install
  sudo ldconfig
}

recipe_satdump() {
  cmake -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local \
    -DBUILD_GUI=OFF -DBUILD_OPENCL=OFF
  # Two jobs: SatDump's C++ units are memory-hungry, and a 4 GB Pi swaps to a halt at four.
  make -C build -j2
  sudo make -C build install
  sudo ldconfig
}

# colaclanth/sstv is a Python CLI; it gets its own venv so its numpy/scipy stay out of the course's.
# pip installs the pinned archive, not the checkout: building in-tree as root would leave
# root-owned build files in the user's source cache.
recipe_sstv() {
  sudo python3 -m venv "$SSTV_VENV"
  sudo "$SSTV_VENV/bin/pip" install -q --disable-pip-version-check \
    "$SSTV_REPO/archive/$SSTV_PIN.tar.gz"
  sudo ln -sf "$SSTV_VENV/bin/sstv" /usr/local/bin/sstv
}

step_builds() {
  step "Decoders built from pinned source"
  ensure_build dump1090-fa dump1090-fa "$DUMP1090_REPO" "$DUMP1090_PIN" recipe_dump1090
  ensure_build acarsdec acarsdec "$ACARSDEC_REPO" "$ACARSDEC_PIN" recipe_acarsdec
  ensure_build redsea redsea "$REDSEA_REPO" "$REDSEA_PIN" recipe_redsea
  ensure_build rtl_ais rtl_ais "$RTL_AIS_REPO" "$RTL_AIS_PIN" recipe_rtl_ais
  ensure_ais_companion
}

step_optional_builds() {
  step "Optional decoders (dsd-fme M27, satdump M24, sstv M25)"
  if [ "$OPTIONAL" != 1 ]; then
    local tool
    for tool in dsd-fme satdump sstv; do
      if command -v "$tool" >/dev/null; then
        ok "$tool: $(command -v "$tool")"
      else
        skip "$tool: not installed; its lesson shows an honest 503 (--with-optional builds it)"
      fi
    done
    return 0
  fi
  ensure_build mbelib /usr/local/lib/libmbe.so "$MBELIB_REPO" "$MBELIB_PIN" recipe_mbelib
  ensure_build dsd-fme dsd-fme "$DSD_FME_REPO" "$DSD_FME_PIN" recipe_dsd_fme
  # Expect one to three hours on a Pi 4.
  ensure_build satdump satdump "$SATDUMP_REPO" "$SATDUMP_PIN" recipe_satdump
  ensure_build sstv sstv "$SSTV_REPO" "$SSTV_PIN" recipe_sstv
}

APT_CAPS_HOOK='// Written by SIGINT 101 deploy/provision.sh. An upgrade replaces /usr/bin/tcpdump and drops
// its file capabilities; put them back so the Flock lesson keeps capturing without root.
DPkg::Post-Invoke { "if [ -x /usr/bin/tcpdump ] && [ -x /usr/sbin/setcap ]; then /usr/sbin/setcap cap_net_raw,cap_net_admin+eip /usr/bin/tcpdump || true; fi"; };'

step_tcpdump_caps() {
  step "tcpdump capture rights (the Flock detector runs it as $USER, not root)"
  local group="sigint101-capture" bin="/usr/bin/tcpdump" groups=""
  local override_changed=0 out="" ov_owner="" ov_group="" ov_mode="" ov_path="" caps=""
  # Keep /usr/bin/tcpdump executable only by root and the capture group (as Debian does for
  # wireshark's capture helper). Set caps after any override change, since changing ownership
  # clears file capabilities.
  if getent group "$group" >/dev/null 2>&1; then
    ok "group $group exists"
  else
    apply "create system group $group" sudo groupadd --system "$group"
  fi
  groups=" $(id -nG "$USER") "
  if [[ "$groups" == *" $group "* ]]; then
    ok "$USER is in $group"
  else
    apply "add $USER to $group (takes effect at the next login)" sudo usermod -aG "$group" "$USER"
  fi
  out="$(dpkg-statoverride --list "$bin" 2>/dev/null)" || out=""
  if [ -z "$out" ]; then
    apply "make $bin root:$group 0750 (dpkg-statoverride)" \
      sudo dpkg-statoverride --update --add root "$group" 0750 "$bin"
    override_changed=1
  else
    read -r ov_owner ov_group ov_mode ov_path <<< "$out" || true
    if [[ "$out" != *$'\n'* ]] && [ "$ov_owner" = root ] && [ "$ov_group" = "$group" ] &&
       [[ "$ov_mode" =~ ^[0-7]{1,5}$ ]] && (( 8#$ov_mode == 8#0750 )) && [ "$ov_path" = "$bin" ]; then
      ok "$bin is root:$group 0750 (dpkg-statoverride)"
    else
      warn "$bin already has a dpkg-statoverride ($out); leaving it as is"
    fi
  fi
  if [ "$override_changed" = 0 ] && [ -f "$bin" ] && command -v getcap >/dev/null; then
    caps="$(getcap "$bin" 2>/dev/null)" || caps=""
  fi
  if [ "$override_changed" = 0 ] && [[ "$caps" == *"cap_net_admin,cap_net_raw=eip"* ]]; then
    ok "$bin has cap_net_raw,cap_net_admin+eip"
  else
    apply "setcap cap_net_raw,cap_net_admin+eip $bin" \
      sudo setcap cap_net_raw,cap_net_admin+eip "$bin"
  fi
  put_file /etc/apt/apt.conf.d/80-sigint101-tcpdump-caps 0644 "$APT_CAPS_HOOK"
}

# The RTL8821CU USB adapter is the Flock lesson's listening radio (wlan1). NetworkManager leaves
# it alone; a udev rule starts a oneshot unit that flips it to monitor mode whenever it appears,
# at boot or when plugged in later. No adapter, no event: boot never waits for it.
MONITOR_DRIVERS="rtw_8821cu|rtl8821cu"
MONITOR_NM_CONF='# Written by SIGINT 101 deploy/provision.sh. The RTL8821CU USB adapter is the listening
# radio for the Flock lesson; NetworkManager leaves it alone so it can stay in monitor mode.
[keyfile]
unmanaged-devices=driver:rtw_8821cu;driver:rtl8821cu'
MONITOR_UDEV_RULE='# Written by SIGINT 101 deploy/provision.sh. When the RTL8821CU USB Wi-Fi adapter appears,
# start the unit that puts it in monitor mode. No adapter, no event: boot never waits on it.
ACTION=="add", SUBSYSTEM=="net", KERNEL=="wlan*", DRIVERS=="'"$MONITOR_DRIVERS"'", TAG+="systemd", ENV{SYSTEMD_WANTS}+="sigint101-monitor@%k.service"'
MONITOR_UNIT='# Written by SIGINT 101 deploy/provision.sh. Puts one Wi-Fi interface in monitor mode for the
# Flock lesson; the udev rule starts it when the RTL8821CU adapter appears.
[Unit]
Description=SIGINT 101 monitor mode on %i
BindsTo=sys-subsystem-net-devices-%i.device
After=sys-subsystem-net-devices-%i.device NetworkManager.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=ip link set %i down
ExecStart=iw dev %i set type monitor
ExecStart=ip link set %i up'

# The interfaces whose driver is the monitor adapter's, by name.
monitor_adapters() {
  local dev drv
  for dev in /sys/class/net/*; do
    [ -e "$dev/device/driver" ] || continue
    drv="$(basename "$(readlink -f "$dev/device/driver")")"
    if [[ "$drv" =~ ^($MONITOR_DRIVERS)$ ]]; then
      basename "$dev"
    fi
  done
}

step_monitor_mode() {
  step "Monitor mode for the RTL8821CU adapter at boot (Flock, M18)"
  # Opt-in, because of power. On the reference Recon, bringing the adapter up in monitor mode on
  # the Nomad's own USB port drew more than the port supplies: 192 over-current events in two
  # minutes, each resetting the adapter and the touch panel that shares the hub. It needs a
  # self-powered USB hub, so only a box that has one asks for it with --with-flock-adapter.
  if [ "$FLOCK_ADAPTER" != 1 ]; then
    skip "not enabled: the adapter needs a powered USB hub (--with-flock-adapter turns it on)"
    return 0
  fi
  FILE_CHANGED=0
  put_file /etc/NetworkManager/conf.d/50-sigint101-monitor.conf 0644 "$MONITOR_NM_CONF"
  put_file /etc/udev/rules.d/70-sigint101-monitor.rules 0644 "$MONITOR_UDEV_RULE"
  put_file /etc/systemd/system/sigint101-monitor@.service 0644 "$MONITOR_UNIT"
  if [ "$FILE_CHANGED" = 1 ]; then
    apply "reload systemd, udev and NetworkManager config" reload_monitor_config
  fi
  local adapters iface type
  adapters="$(monitor_adapters)"
  if [ -z "$adapters" ]; then
    skip "no RTL8821CU adapter plugged in; the rule acts when one appears"
    return 0
  fi
  for iface in $adapters; do
    [ "$iface" = wlan1 ] || warn "the adapter is $iface, but the course listens on wlan1"
    type="$(iw dev "$iface" info 2>/dev/null | awk '$1 == "type" { print $2 }')" || type=""
    if [ "$type" = monitor ]; then
      ok "$iface is in monitor mode"
    else
      apply "start sigint101-monitor@$iface ($iface is ${type:-unknown} now)" \
        sudo systemctl restart "sigint101-monitor@$iface.service"
    fi
  done
}

reload_monitor_config() {
  sudo systemctl daemon-reload
  sudo udevadm control --reload-rules
  if command -v nmcli >/dev/null; then
    sudo nmcli general reload conf
  fi
}

step_glyph_font() {
  step "A system font for the hammer and sickle (U+262D; the bundled fonts don't carry it)"
  local fonts=""
  if command -v fc-list >/dev/null; then
    fonts="$(fc-list ':charset=262d' family 2>/dev/null | sort -u | paste -sd ';' -)" || fonts=""
  fi
  if [[ "$fonts" == *"DejaVu Sans Mono"* ]]; then
    ok "U+262D renders from DejaVu Sans Mono (also: $fonts)"
  elif [ "$CHECK" = 1 ] && ! pkg_installed fonts-dejavu-core; then
    would "get it from fonts-dejavu-core (the apt step above)"
  else
    warn "no DejaVu Sans Mono with U+262D; the glyph may show as a box (found: ${fonts:-none})"
  fi
}

# install.sh owns the boot service, the course on the desktop and the journal; this only decides
# whether to call it, by comparing what it installs with the checkout's copies.
step_kiosk() {
  step "Boot service, the course on the desktop and persistent journal (deploy/install.sh)"
  local d="$COURSE_DIR/deploy"
  if [ ! -f "$d/install.sh" ]; then
    if [ "$CHECK" = 1 ] && [ ! -d "$COURSE_DIR/.git" ]; then
      would "run deploy/install.sh once the course is cloned"
      return 0
    fi
    [ "$CHECK" = 1 ] || die "$d/install.sh is missing; is $COURSE_DIR on $COURSE_BRANCH?"
    warn "$d/install.sh is missing in this checkout, so the kiosk can't be compared"
    return 0
  fi
  local stale=()
  cmp -s "$d/kiosk/sigint101.service" "$HOME/.config/systemd/user/sigint101.service" ||
    stale+=("server unit")
  cmp -s "$d/kiosk/start-kiosk.sh" /usr/local/bin/sigint101-course || stale+=("course launcher")
  cmp -s "$d/kiosk/sigint101.desktop" /usr/local/share/applications/sigint101.desktop ||
    stale+=("menu entry")
  cmp -s "$d/kiosk/sigint101.svg" /usr/local/share/icons/hicolor/scalable/apps/sigint101.svg ||
    stale+=("icon")
  cmp -s "$d/kiosk/sigint101-autostart.desktop" "$HOME/.config/autostart/sigint101.desktop" ||
    stale+=("autostart entry")
  cmp -s "$d/kiosk/sigint101-link.desktop" "$HOME/Desktop/sigint101.desktop" ||
    stale+=("desktop icon")
  cmp -s "$d/system/journald-sigint101.conf" /etc/systemd/journald.conf.d/50-sigint101.conf ||
    stale+=("journald drop-in")
  # The console kiosk's pieces must be gone, or desktop autologin's tty1 login starts a second
  # compositor.
  if grep -qF "# >>> sigint101 kiosk >>>" "$HOME/.profile" 2>/dev/null; then
    stale+=("old tty1 hook")
  fi
  [ ! -e "$HOME/.local/bin/sigint101-kiosk" ] || stale+=("old tty1 launcher")
  [ -e "/var/lib/systemd/linger/$USER" ] || stale+=("linger")
  systemctl --user --quiet is-enabled sigint101.service 2>/dev/null || stale+=("service enabled")
  if [ ${#stale[@]} -eq 0 ]; then
    ok "server unit, course launcher, desktop entries, linger and journal match the checkout"
    return 0
  fi
  if [ "$CHECK" = 1 ]; then
    would "run deploy/install.sh (differs: ${stale[*]})"
    return 0
  fi
  # Final check right before handing locked fd 7 to deploy/install.sh: refuses a missing or
  # incompatible installer cleanly with no wait on the parent's lock. Documented residual: a fresh
  # --branch run onto a revision from before the fd 7 handoff refuses here after earlier steps have
  # run; a re-run after updating the checkout completes it.
  check_local_installer_handoff_support final
  SIGINT101_INSTALL_LOCK_INHERITED=7 "$d/install.sh"
  did "run deploy/install.sh (differs: ${stale[*]})"
}

# Request the vc4 KMS display driver in the staged initramfs so Plymouth can open a DRM device
# before its timeout expires on a cold boot (GK-1 section 2 option 4; Raspberry Pi Linux #4667).
BOOT_EARLY_DISPLAY_MODULE="vc4"
BOOT_EARLY_DISPLAY_MARKER="conf/conf.d/sigint101-early-vc4"
BOOT_EARLY_DISPLAY_MARKER_LINE="# SIGINT 101 staged early vc4"
BOOT_THEME_DIR="/usr/share/plymouth/themes/sigint"
BOOT_THEME_FILES=(sigint.plymouth sigint.script splash.png)

cmdline_has_token() {
  local line="$1" token="$2"
  line="${line//$'\t'/ }"
  case " $line " in
    *" $token "*) return 0 ;;
    *) return 1 ;;
  esac
}

archive_has_member() {
  local listing="$1" member="$2"
  [ -n "$listing" ] && [ -n "$member" ] && grep -qxF -- "$member" <<< "$listing"
}

archive_has_early_display() {
  local listing="$1" kver="$2" module="$3" marker="$4"
  [ -n "$listing" ] && [ -n "$kver" ] && [ -n "$module" ] && [ -n "$marker" ] || return 1
  archive_has_member "$listing" "conf/modules" || return 1
  archive_has_member "$listing" "$marker" || return 1
  KVER="$kver" MOD="$module" awk '
    BEGIN {
      kver = ENVIRON["KVER"]
      mod = ENVIRON["MOD"]
      p1 = "lib/modules/" kver "/"
      p2 = "usr/lib/modules/" kver "/"
      b0 = "/" mod ".ko"
      b1 = "/" mod ".ko.gz"
      b2 = "/" mod ".ko.xz"
      b3 = "/" mod ".ko.zst"
    }
    index($0, p1) == 1 || index($0, p2) == 1 {
      len = length($0)
      if ((len >= length(b0) && substr($0, len - length(b0) + 1) == b0) ||
          (len >= length(b1) && substr($0, len - length(b1) + 1) == b1) ||
          (len >= length(b2) && substr($0, len - length(b2) + 1) == b2) ||
          (len >= length(b3) && substr($0, len - length(b3) + 1) == b3)) {
        found = 1
      }
    }
    END { exit(found ? 0 : 1) }
  ' <<< "$listing"
}

module_list_has_entry() {
  local file="$1" module="$2"
  [ -f "$file" ] || return 1
  MOD="$module" awk '
    BEGIN { mod = ENVIRON["MOD"] }
    $1 == mod { found = 1; exit 0 }
    END { exit(found ? 0 : 1) }
  ' "$file"
}

file_ends_with_newline() {
  local file="$1" line=""
  [ -s "$file" ] || return 0
  while IFS= read -r line; do
    :
  done < "$file"
  [ -z "$line" ]
}

stage_boot_initramfs_conf() {
  local src_dir="$1" dst_dir="$2" module="$3" marker="$4" marker_line="$5"
  [ -d "$src_dir" ] && [ ! -e "$dst_dir" ] || return 1
  cp -aL --no-preserve=ownership -- "$src_dir" "$dst_dir" || return 1
  local staged_modules="$dst_dir/modules"
  if ! module_list_has_entry "$staged_modules" "$module"; then
    if [ -s "$staged_modules" ] && ! file_ends_with_newline "$staged_modules"; then
      printf '\n%s\n' "$module" >> "$staged_modules" || return 1
    else
      printf '%s\n' "$module" >> "$staged_modules" || return 1
    fi
  fi
  local staged_marker="$dst_dir/${marker#conf/}"
  mkdir -p -- "${staged_marker%/*}" || return 1
  printf '%s\n' "$marker_line" > "$staged_marker" || return 1
}

plymouth_theme_is_sigint() {
  local conf="$1"
  [ -r "$conf" ] || return 1
  awk '
    /^\[/ { in_daemon = ($0 == "[Daemon]"); next }
    in_daemon && $0 == "Theme=sigint" { found = 1 }
    END { exit(found ? 0 : 1) }
  ' "$conf"
}

read_single_cmdline() {
  local path="$1" line="" count=0
  [ -r "$path" ] || return 1
  BOOT_CMDLINE_RAW=""
  while IFS= read -r line || [ -n "$line" ]; do
    count=$((count + 1))
    if [ "$count" -eq 1 ]; then
      BOOT_CMDLINE_RAW="$line"
    fi
  done < "$path"
  [ "$count" -eq 1 ] && [ -n "$BOOT_CMDLINE_RAW" ]
}

boot_config_splash_state() {
  local conf="$1"
  [ -f "$conf" ] && [ -r "$conf" ] || return 3
  awk '
    BEGIN { section = ""; effective = 0; conflict = 0 }
    {
      line = $0
      sub(/\r$/, "", line)
      sub(/#.*/, "", line)
      gsub(/^[ \t]+|[ \t]+$/, "", line)
      if (line == "") next
      if (line ~ /^\[.*\]$/) {
        section = tolower(line)
        if (section != "[all]") {
          effective = 0
        }
        next
      }
      if (line ~ /^disable_splash[ \t]*=/) {
        val = line
        sub(/^disable_splash[ \t]*=[ \t]*/, "", val)
        if (val == "1") {
          if (section == "" || section == "[all]") {
            effective = 1
          }
        } else {
          conflict = 1
        }
      }
    }
    END {
      if (conflict) exit 2
      if (effective) exit 0
      exit 1
    }
  ' "$conf"
}

boot_theme_preview_would() {
  would "verify and back up the panel EDID in the boot image"
  would "install Plymouth theme sigint"
  would "set the default Plymouth theme, stage and verify the initramfs"
  would "add splash and quiet to the kernel command line"
  would "disable the firmware rainbow splash (disable_splash=1)"
  would "hide the console cursor (vt.global_cursor_default=0)"
}

boot_theme_is_applied() {
  local theme_src="$1" theme_dst="$2" plymouth_conf="$3" boot_live="$4" boot_cmdline="$5"
  local boot_config="$6" edid_member="$7" script_member="$8" splash_member="$9"
  local panel_video="${10}" panel_edid="${11}"
  local tf
  for tf in "${BOOT_THEME_FILES[@]}"; do
    cmp -s "$theme_src/$tf" "$theme_dst/$tf" 2>/dev/null || return 1
  done
  plymouth_theme_is_sigint "$plymouth_conf" || return 1
  read_single_cmdline "$boot_cmdline" || return 1
  cmdline_has_token "$BOOT_CMDLINE_RAW" "$panel_video" || return 1
  cmdline_has_token "$BOOT_CMDLINE_RAW" "$panel_edid" || return 1
  cmdline_has_token "$BOOT_CMDLINE_RAW" "splash" || return 1
  cmdline_has_token "$BOOT_CMDLINE_RAW" "quiet" || return 1
  cmdline_has_token "$BOOT_CMDLINE_RAW" "vt.global_cursor_default=0" || return 1
  boot_config_splash_state "$boot_config" || return 1
  local listing="" kver=""
  listing="$(lsinitramfs "$boot_live" 2>/dev/null)" || return 1
  archive_has_member "$listing" "$edid_member" || return 1
  archive_has_member "$listing" "$script_member" || return 1
  archive_has_member "$listing" "$splash_member" || return 1
  kver="$(uname -r 2>/dev/null)" || return 1
  archive_has_early_display "$listing" "$kver" "$BOOT_EARLY_DISPLAY_MODULE" "$BOOT_EARLY_DISPLAY_MARKER" || return 1
  return 0
}

restore_plymouth_selection() {
  local existed="$1" backup_dir="$2" plymouth_conf="$3"
  if [ "$existed" = 1 ]; then
    if [ -f "$plymouth_conf" ] && cmp -s "$backup_dir/plymouthd.conf" "$plymouth_conf" 2>/dev/null; then
      return 0
    fi
    sudo cp -p "$backup_dir/plymouthd.conf" "$plymouth_conf" 7>&- &&
      sudo sync "$plymouth_conf" 7>&- &&
      cmp -s "$backup_dir/plymouthd.conf" "$plymouth_conf" 2>/dev/null
  else
    if [ ! -e "$plymouth_conf" ] && [ ! -L "$plymouth_conf" ]; then
      return 0
    fi
    sudo rm -f "$plymouth_conf" 7>&- &&
      sudo sync "${plymouth_conf%/*}" 7>&- &&
      [ ! -e "$plymouth_conf" ] && [ ! -L "$plymouth_conf" ]
  fi
}

restore_plymouth_state() {
  local existed="$1" backup_dir="$2" plymouth_conf="$3"
  local theme_backup="$backup_dir/plymouth-theme"
  # Older pending records have no theme snapshot. In a snapshot, omitted files were absent.
  if [ -d "$theme_backup" ]; then
    local tf dst
    for tf in "${BOOT_THEME_FILES[@]}"; do
      dst="$BOOT_THEME_DIR/$tf"
      if [ -f "$theme_backup/$tf" ]; then
        sudo cp -p "$theme_backup/$tf" "$dst" 7>&- &&
          cmp -s "$theme_backup/$tf" "$dst" 2>/dev/null || return 1
      elif [ -e "$dst" ] || [ -L "$dst" ]; then
        sudo rm -f "$dst" 7>&- || return 1
      fi
    done
    if [ -d "$BOOT_THEME_DIR" ]; then
      sudo sync -f "$BOOT_THEME_DIR" 7>&- || return 1
    fi
  fi
  restore_plymouth_selection "$existed" "$backup_dir" "$plymouth_conf"
}

write_boot_pending_record() {
  local backup_root="$1" pending_record="$2" backup_name="$3" selection_existed="$4"
  local config_backed_up="${5:-1}"
  local pending_tmp="${pending_record}.tmp.$$"
  if ! printf 'backup=%s\nselection_existed=%s\nconfig_backed_up=%s\n' \
         "$backup_name" "$selection_existed" "$config_backed_up" |
         sudo tee "$pending_tmp" >/dev/null 7>&- ||
     ! sudo chmod 0644 "$pending_tmp" 7>&- ||
     ! sudo sync "$pending_tmp" 7>&- ||
     ! sudo mv -f "$pending_tmp" "$pending_record" 7>&- ||
     ! sudo sync -f "$backup_root" 7>&-; then
    sudo rm -f "$pending_tmp" 7>&- || true
    return 1
  fi
  return 0
}

retire_boot_pending_record() {
  local backup_root="$1" pending_record="$2"
  sudo rm -f "$pending_record" 7>&- &&
    [ ! -e "$pending_record" ] && [ ! -L "$pending_record" ] &&
    sudo sync -f "$backup_root" 7>&-
}

# Publish a boot firmware file via a synced same-directory sibling while pinning the replaced
# canonical inode open across mv until a checked filesystem-wide sync on the firmware directory
# completes. Returns 1 before mv, 2 if mv fails, 3 if the post-rename sync fails.
publish_boot_file() {
  local src="$1" dst="$2" sibling="$3"
  local boot_dir="${dst%/*}"
  if ! sudo cp "$src" "$sibling" 7>&- ||
     ! sudo sync "$sibling" 7>&-; then
    sudo rm -f "$sibling" 7>&- || true
    return 1
  fi
  local pin_fd=""
  if [ -f "$dst" ]; then
    if [ ! -r "$dst" ] || ! exec {pin_fd}<"$dst"; then
      sudo rm -f "$sibling" 7>&- || true
      return 1
    fi
  fi
  if ! sudo mv -f "$sibling" "$dst" 7>&-; then
    if [ -n "$pin_fd" ]; then
      exec {pin_fd}<&-
    fi
    sudo rm -f "$sibling" 7>&- || true
    return 2
  fi
  local sync_rc=0
  sudo sync -f "$boot_dir" 7>&- || sync_rc=$?
  if [ -n "$pin_fd" ]; then
    exec {pin_fd}<&-
  fi
  if [ "$sync_rc" -ne 0 ]; then
    return 3
  fi
  return 0
}

restore_boot_from_backup() {
  local backup_dir="$1" boot_live="$2" boot_cmdline="$3" boot_config="$4"
  local plymouth_conf="$5" selection_existed="$6" restore_config="${7:-1}"
  local config_ok=1 cmdline_ok=1 live_ok=0 plymouth_ok=1
  local boot_dir="${boot_live%/*}"
  local config_sibling="${boot_config}.sigint101-restore.$$"
  local cmdline_sibling="${boot_cmdline}.sigint101-restore.$$"
  local live_sibling="${boot_live}.sigint101-restore.$$"

  if [ "$restore_config" = 1 ]; then
    if [ ! -f "$boot_config" ] || ! cmp -s "$backup_dir/config.txt" "$boot_config" 2>/dev/null; then
      if publish_boot_file "$backup_dir/config.txt" "$boot_config" "$config_sibling" &&
         cmp -s "$backup_dir/config.txt" "$boot_config" 2>/dev/null; then
        config_ok=1
      else
        config_ok=0
      fi
    fi
  fi

  # Restore cmdline.txt before initramfs8 so a cut mid-restore never pairs old initramfs8 with
  # a themed cmdline.txt.
  if [ ! -f "$boot_cmdline" ] || ! cmp -s "$backup_dir/cmdline.txt" "$boot_cmdline" 2>/dev/null; then
    if publish_boot_file "$backup_dir/cmdline.txt" "$boot_cmdline" "$cmdline_sibling" &&
       cmp -s "$backup_dir/cmdline.txt" "$boot_cmdline" 2>/dev/null; then
      cmdline_ok=1
    else
      cmdline_ok=0
    fi
  fi

  if [ "$cmdline_ok" = 1 ]; then
    if [ -f "$boot_live" ] && cmp -s "$backup_dir/initramfs8" "$boot_live" 2>/dev/null; then
      live_ok=1
    elif publish_boot_file "$backup_dir/initramfs8" "$boot_live" "$live_sibling" &&
         cmp -s "$backup_dir/initramfs8" "$boot_live" 2>/dev/null; then
      live_ok=1
    fi
  fi

  if ! restore_plymouth_state "$selection_existed" "$backup_dir" "$plymouth_conf"; then
    plymouth_ok=0
  fi

  if [ "$config_ok" = 1 ] && [ "$cmdline_ok" = 1 ] && [ "$live_ok" = 1 ] && [ "$plymouth_ok" = 1 ] &&
     { [ "$restore_config" != 1 ] || cmp -s "$backup_dir/config.txt" "$boot_config" 2>/dev/null; } &&
     cmp -s "$backup_dir/cmdline.txt" "$boot_cmdline" 2>/dev/null &&
     cmp -s "$backup_dir/initramfs8" "$boot_live" 2>/dev/null &&
     sudo sync -f "$boot_dir" 7>&-; then
    return 0
  fi
  return 1
}

abort_boot_theme_before_swap() {
  local stage_dir="$1" backup_root="$2" pending_record="$3" selection_existed="$4"
  local backup_dir="$5" plymouth_conf="$6"
  local refusal_msg="${7:-boot theme refused — staged initramfs lacks the panel EDID or the sigint theme; boot files unchanged}"
  if [ -n "$stage_dir" ]; then
    rm -rf "$stage_dir" || true
  fi
  if ! restore_plymouth_state "$selection_existed" "$backup_dir" "$plymouth_conf" ||
     ! retire_boot_pending_record "$backup_root" "$pending_record"; then
    die "boot theme rollback incomplete — do not reboot; use the retained backup"
  fi
  die "$refusal_msg"
}

rollback_boot_theme() {
  local backup_root="$1" pending_record="$2" backup_dir="$3" boot_live="$4" boot_cmdline="$5"
  local boot_config="$6" plymouth_conf="$7" selection_existed="$8" refusal_msg="$9"
  if restore_boot_from_backup "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" 1 &&
     retire_boot_pending_record "$backup_root" "$pending_record"; then
    die "$refusal_msg"
  fi
  die "boot theme rollback incomplete — do not reboot; use the retained backup"
}

recover_pending_boot_transaction() {
  local backup_root="$1" pending_record="$2" boot_live="$3" boot_cmdline="$4"
  local boot_config="$5" plymouth_conf="$6"
  local backup_name="" selection_existed="" config_backed_up="" key="" val=""
  if [ ! -f "$pending_record" ] || [ ! -r "$pending_record" ]; then
    die "boot theme rollback incomplete — do not reboot; use the retained backup"
  fi
  while IFS='=' read -r key val || [ -n "$key" ]; do
    case "$key" in
      backup) backup_name="$val" ;;
      selection_existed) selection_existed="$val" ;;
      config_backed_up) config_backed_up="$val" ;;
    esac
  done < "$pending_record"
  if [[ ! "$backup_name" =~ ^[A-Za-z0-9._-]+$ ]] ||
     [ "$backup_name" = "." ] || [ "$backup_name" = ".." ] ||
     { [ "$selection_existed" != 0 ] && [ "$selection_existed" != 1 ]; } ||
     { [ -n "$config_backed_up" ] && [ "$config_backed_up" != 0 ] && [ "$config_backed_up" != 1 ]; }; then
    die "boot theme rollback incomplete — do not reboot; use the retained backup"
  fi
  local restore_config=0
  if [ "$config_backed_up" = 1 ]; then
    restore_config=1
  fi
  local backup_dir="${backup_root}/${backup_name}"
  if [ ! -d "$backup_dir" ] ||
     [ ! -f "$backup_dir/initramfs8" ] || [ ! -r "$backup_dir/initramfs8" ] ||
     [ ! -f "$backup_dir/cmdline.txt" ] || [ ! -r "$backup_dir/cmdline.txt" ]; then
    die "boot theme rollback incomplete — do not reboot; use the retained backup"
  fi
  if [ "$restore_config" = 1 ]; then
    if [ ! -f "$backup_dir/config.txt" ] || [ ! -r "$backup_dir/config.txt" ]; then
      die "boot theme rollback incomplete — do not reboot; use the retained backup"
    fi
  fi
  if [ "$selection_existed" = 1 ]; then
    if [ ! -f "$backup_dir/plymouthd.conf" ] || [ ! -r "$backup_dir/plymouthd.conf" ]; then
      die "boot theme rollback incomplete — do not reboot; use the retained backup"
    fi
  elif [ ! -f "$backup_dir/plymouthd.conf.absent" ]; then
    die "boot theme rollback incomplete — do not reboot; use the retained backup"
  fi
  if ! restore_boot_from_backup "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" "$restore_config" ||
     ! retire_boot_pending_record "$backup_root" "$pending_record"; then
    die "boot theme rollback incomplete — do not reboot; use the retained backup"
  fi
}

apply_boot_theme() {
  local d="$1"
  local theme_src="$d/plymouth/sigint"
  local theme_dst="$BOOT_THEME_DIR"
  local plymouth_conf="/etc/plymouth/plymouthd.conf"
  local boot_live="/boot/firmware/initramfs8"
  local boot_cmdline="/boot/firmware/cmdline.txt"
  local boot_config="/boot/firmware/config.txt"
  local backup_root="/var/backups/sigint101-boot-theme"
  local pending_record="${backup_root}/pending-transaction"
  local edid_member="usr/lib/firmware/edid/nomad-mpi5001.bin"
  local script_member="usr/share/plymouth/themes/sigint/sigint.script"
  local splash_member="usr/share/plymouth/themes/sigint/splash.png"
  local panel_video="video=HDMI-A-1:e"
  local panel_edid="drm.edid_firmware=HDMI-A-1:edid/nomad-mpi5001.bin"
  local current_refusal="boot theme refused — panel EDID missing or unreadable in the current boot image; boot files unchanged"
  local cmdline_refusal="boot theme refused — kernel command line lacks the panel EDID pin; boot files unchanged"
  local config_conflict_refusal="boot theme refused — config.txt sets disable_splash to another value; boot files unchanged"
  local staged_refusal="boot theme refused — staged initramfs lacks the panel EDID or the sigint theme; boot files unchanged"
  local staged_early_refusal="boot theme refused — staged initramfs lacks the early vc4 configuration or module; boot files unchanged"
  local swap_refusal="boot theme refused — the swapped boot image did not keep the panel EDID; previous boot image, command line and theme selection restored"
  local swap_early_refusal="boot theme refused — the swapped boot image lacks the early vc4 configuration or module; previous boot image, command line and theme selection restored"

  local tf
  for tf in "${BOOT_THEME_FILES[@]}"; do
    if [ ! -f "$theme_src/$tf" ]; then
      if [ "$CHECK" = 1 ]; then
        boot_theme_preview_would
        return 0
      fi
      die "boot theme source $theme_src/$tf is missing"
    fi
  done

  if [ -e "$pending_record" ] || [ -L "$pending_record" ]; then
    if [ "$CHECK" = 1 ]; then
      warn "pending boot theme recovery detected; rerun with --with-boot-theme to restore before applying"
      boot_theme_preview_would
      return 0
    fi
    recover_pending_boot_transaction "$backup_root" "$pending_record" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf"
  fi

  if boot_theme_is_applied "$theme_src" "$theme_dst" "$plymouth_conf" "$boot_live" "$boot_cmdline" "$boot_config" \
      "$edid_member" "$script_member" "$splash_member" "$panel_video" "$panel_edid"; then
    ok "Plymouth theme sigint, verified initramfs, kernel command line and firmware config match"
    return 0
  fi

  if [ "$CHECK" = 1 ]; then
    boot_theme_preview_would
    return 0
  fi

  local tool
  for tool in lsinitramfs mkinitramfs plymouth-set-default-theme; do
    command -v "$tool" >/dev/null 2>&1 || die "boot theme refused — $tool is not installed; boot files unchanged"
  done

  if ! read_single_cmdline "$boot_cmdline" ||
     ! cmdline_has_token "$BOOT_CMDLINE_RAW" "$panel_video" ||
     ! cmdline_has_token "$BOOT_CMDLINE_RAW" "$panel_edid"; then
    die "$cmdline_refusal"
  fi
  local cmdline_raw="$BOOT_CMDLINE_RAW"

  local config_splash_rc=0
  boot_config_splash_state "$boot_config" || config_splash_rc=$?
  if [ "$config_splash_rc" -eq 2 ]; then
    die "$config_conflict_refusal"
  elif [ "$config_splash_rc" -ne 0 ] && [ "$config_splash_rc" -ne 1 ]; then
    die "boot theme refused — firmware config.txt is missing or unreadable; boot files unchanged"
  fi

  local live_listing=""
  if ! live_listing="$(lsinitramfs "$boot_live" 2>/dev/null)" ||
     ! archive_has_member "$live_listing" "$edid_member"; then
    die "$current_refusal"
  fi

  local backup_base=""
  backup_base="$(date -u +%Y%m%dT%H%M%SZ)-$$"
  local backup_name="$backup_base"
  local backup_seq=1
  while [ -e "${backup_root}/${backup_name}" ]; do
    backup_name="${backup_base}-${backup_seq}"
    backup_seq=$((backup_seq + 1))
  done
  local backup_dir="${backup_root}/${backup_name}"
  if ! sudo mkdir -p "$backup_dir" 7>&- ||
     ! sudo cp -p "$boot_live" "$backup_dir/initramfs8" 7>&- ||
     ! sudo cp -p "$boot_cmdline" "$backup_dir/cmdline.txt" 7>&- ||
     ! sudo cp -p "$boot_config" "$backup_dir/config.txt" 7>&- ||
     ! cmp -s "$boot_live" "$backup_dir/initramfs8" 2>/dev/null ||
     ! cmp -s "$boot_cmdline" "$backup_dir/cmdline.txt" 2>/dev/null ||
     ! cmp -s "$boot_config" "$backup_dir/config.txt" 2>/dev/null; then
    die "$staged_refusal"
  fi
  local selection_existed=0
  if [ -f "$plymouth_conf" ]; then
    selection_existed=1
    if ! sudo cp -p "$plymouth_conf" "$backup_dir/plymouthd.conf" 7>&- ||
       ! cmp -s "$plymouth_conf" "$backup_dir/plymouthd.conf" 2>/dev/null; then
      die "$staged_refusal"
    fi
  else
    if ! sudo touch "$backup_dir/plymouthd.conf.absent" 7>&- ||
       [ ! -f "$backup_dir/plymouthd.conf.absent" ]; then
      die "$staged_refusal"
    fi
  fi
  local theme_backup="$backup_dir/plymouth-theme"
  if ! sudo mkdir "$theme_backup" 7>&-; then
    die "$staged_refusal"
  fi
  for tf in "${BOOT_THEME_FILES[@]}"; do
    if [ -f "$theme_dst/$tf" ] &&
       { ! sudo cp -p "$theme_dst/$tf" "$theme_backup/$tf" 7>&- ||
         ! cmp -s "$theme_dst/$tf" "$theme_backup/$tf" 2>/dev/null; }; then
      die "$staged_refusal"
    fi
  done
  if ! sudo sync -f "$backup_root" 7>&-; then
    die "$staged_refusal"
  fi

  # Record recovery before replacing the installed files used by the applied check.
  if ! write_boot_pending_record "$backup_root" "$pending_record" "$backup_name" "$selection_existed" 1; then
    die "$staged_refusal"
  fi

  for tf in "${BOOT_THEME_FILES[@]}"; do
    if ! sudo install -D -m 0644 "$theme_src/$tf" "$theme_dst/$tf" 7>&-; then
      abort_boot_theme_before_swap "" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
    fi
  done

  if ! sudo plymouth-set-default-theme sigint 7>&-; then
    abort_boot_theme_before_swap "" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  fi

  local kver="" stage_dir="" staged_img="" staged_conf=""
  local initramfs_src="/etc/initramfs-tools"
  kver="$(uname -r)" || abort_boot_theme_before_swap "" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  [ -n "$kver" ] || abort_boot_theme_before_swap "" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  stage_dir="$(mktemp -d /tmp/sigint101-boot-XXXXXX)" ||
    abort_boot_theme_before_swap "" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  staged_img="$stage_dir/initramfs8.staged"
  staged_conf="$stage_dir/initramfs-tools"

  if ! stage_boot_initramfs_conf "$initramfs_src" "$staged_conf" \
      "$BOOT_EARLY_DISPLAY_MODULE" "$BOOT_EARLY_DISPLAY_MARKER" "$BOOT_EARLY_DISPLAY_MARKER_LINE"; then
    abort_boot_theme_before_swap "$stage_dir" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  fi

  if ! sudo mkinitramfs -o "$staged_img" -d "$staged_conf" "$kver" 7>&-; then
    abort_boot_theme_before_swap "$stage_dir" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  fi

  local staged_listing=""
  if ! staged_listing="$(lsinitramfs "$staged_img" 2>/dev/null)" ||
     ! archive_has_member "$staged_listing" "$edid_member" ||
     ! archive_has_member "$staged_listing" "$script_member" ||
     ! archive_has_member "$staged_listing" "$splash_member"; then
    abort_boot_theme_before_swap "$stage_dir" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  fi
  if ! archive_has_early_display "$staged_listing" "$kver" "$BOOT_EARLY_DISPLAY_MODULE" "$BOOT_EARLY_DISPLAY_MARKER"; then
    abort_boot_theme_before_swap "$stage_dir" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf" "$staged_early_refusal"
  fi

  local live_sibling="${boot_live}.sigint101-tmp.$$"
  local publish_rc=0
  publish_boot_file "$staged_img" "$boot_live" "$live_sibling" || publish_rc=$?
  if [ "$publish_rc" -eq 1 ]; then
    abort_boot_theme_before_swap "$stage_dir" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
  elif [ "$publish_rc" -eq 3 ]; then
    rm -rf "$stage_dir" || true
    rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
      "boot theme refused — boot-filesystem sync failed after updating initramfs8; previous boot image, command line and theme selection restored"
  elif [ "$publish_rc" -ne 0 ]; then
    if cmp -s "$backup_dir/initramfs8" "$boot_live" 2>/dev/null; then
      abort_boot_theme_before_swap "$stage_dir" "$backup_root" "$pending_record" "$selection_existed" "$backup_dir" "$plymouth_conf"
    fi
    rm -rf "$stage_dir" || true
    rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
      "boot theme refused — failed to publish initramfs8; previous boot image, command line and theme selection restored"
  fi

  local post_listing=""
  if ! post_listing="$(lsinitramfs "$boot_live" 2>/dev/null)" ||
     ! archive_has_member "$post_listing" "$edid_member" ||
     ! archive_has_member "$post_listing" "$script_member" ||
     ! archive_has_member "$post_listing" "$splash_member"; then
    rm -rf "$stage_dir" || true
    rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" "$swap_refusal"
  fi
  if ! archive_has_early_display "$post_listing" "$kver" "$BOOT_EARLY_DISPLAY_MODULE" "$BOOT_EARLY_DISPLAY_MARKER"; then
    rm -rf "$stage_dir" || true
    rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" "$swap_early_refusal"
  fi

  local cmdline_new="$cmdline_raw"
  if ! cmdline_has_token "$cmdline_new" "splash"; then
    cmdline_new="${cmdline_new} splash"
  fi
  if ! cmdline_has_token "$cmdline_new" "quiet"; then
    cmdline_new="${cmdline_new} quiet"
  fi
  if ! cmdline_has_token "$cmdline_new" "vt.global_cursor_default=0"; then
    cmdline_new="${cmdline_new} vt.global_cursor_default=0"
  fi

  local cmdline_changed=0
  if [ "$cmdline_new" != "$cmdline_raw" ]; then
    local cmdline_staged="$stage_dir/cmdline.txt.staged"
    local cmdline_sibling="${boot_cmdline}.sigint101-tmp.$$"
    printf '%s\n' "$cmdline_new" > "$cmdline_staged"
    publish_rc=0
    publish_boot_file "$cmdline_staged" "$boot_cmdline" "$cmdline_sibling" || publish_rc=$?
    if [ "$publish_rc" -eq 3 ]; then
      rm -rf "$stage_dir" || true
      rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
        "boot theme refused — boot-filesystem sync failed after updating cmdline.txt; previous boot image, command line and theme selection restored"
    elif [ "$publish_rc" -ne 0 ] || ! cmp -s "$cmdline_staged" "$boot_cmdline" 2>/dev/null; then
      rm -rf "$stage_dir" || true
      rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
        "boot theme refused — failed to update kernel command line; previous boot image, command line and theme selection restored"
    fi
    cmdline_changed=1
  fi

  local config_changed=0
  if [ "$config_splash_rc" -eq 1 ]; then
    local config_staged="$stage_dir/config.txt.staged"
    local config_sibling="${boot_config}.sigint101-tmp.$$"
    local config_staged_ok=1
    if ! cp -- "$boot_config" "$config_staged"; then
      config_staged_ok=0
    elif [ -s "$config_staged" ] && ! file_ends_with_newline "$config_staged"; then
      printf '\n[all]\ndisable_splash=1\n' >> "$config_staged" || config_staged_ok=0
    else
      printf '[all]\ndisable_splash=1\n' >> "$config_staged" || config_staged_ok=0
    fi
    if [ "$config_staged_ok" -ne 1 ]; then
      rm -rf "$stage_dir" || true
      rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
        "boot theme refused — failed to stage firmware config.txt; previous boot image, command line, config and theme selection restored"
    fi
    publish_rc=0
    publish_boot_file "$config_staged" "$boot_config" "$config_sibling" || publish_rc=$?
    if [ "$publish_rc" -eq 3 ]; then
      rm -rf "$stage_dir" || true
      rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
        "boot theme refused — boot-filesystem sync failed after updating config.txt; previous boot image, command line, config and theme selection restored"
    elif [ "$publish_rc" -ne 0 ] || ! cmp -s "$config_staged" "$boot_config" 2>/dev/null; then
      rm -rf "$stage_dir" || true
      rollback_boot_theme "$backup_root" "$pending_record" "$backup_dir" "$boot_live" "$boot_cmdline" "$boot_config" "$plymouth_conf" "$selection_existed" \
        "boot theme refused — failed to update firmware config.txt; previous boot image, command line, config and theme selection restored"
    fi
    config_changed=1
  fi

  if ! plymouth_theme_is_sigint "$plymouth_conf" ||
     ! retire_boot_pending_record "$backup_root" "$pending_record"; then
    rm -rf "$stage_dir" || true
    die "boot theme failed to finalize recovery state; rerun with --with-boot-theme"
  fi

  rm -rf "$stage_dir" || true
  did "verify and back up the panel EDID in the boot image"
  did "install Plymouth theme sigint"
  did "set the default Plymouth theme, stage and verify the initramfs"
  if [ "$cmdline_changed" = 1 ]; then
    did "add splash, quiet and vt.global_cursor_default=0 to the kernel command line"
  else
    ok "kernel command line already has splash, quiet and vt.global_cursor_default=0"
  fi
  if [ "$config_changed" = 1 ]; then
    did "disable the firmware rainbow splash (disable_splash=1)"
  else
    ok "firmware config.txt already disables the rainbow splash (disable_splash=1)"
  fi
}

desktop_wallpaper_configured() {
  local wallpaper_dst="$1"
  local deskdir="$HOME/.config/pcmanfm/LXDE-pi"
  local found=0 f
  for f in "$deskdir"/desktop-items-*.conf; do
    [ -f "$f" ] || continue
    found=1
    grep -qxF "wallpaper=$wallpaper_dst" "$f" || return 1
  done
  [ "$found" = 1 ]
}

install_system_wallpaper() {
  local wallpaper_src="$1" wallpaper_dst="$2" apply_script="$3"
  if [ ! -f "$wallpaper_src" ]; then
    if [ "$CHECK" = 1 ] && [ ! -d "$COURSE_DIR/.git" ]; then
      would "install system desktop wallpaper ($wallpaper_dst)"
      return 0
    fi
    warn "system wallpaper source $wallpaper_src is missing; skipping"
    return 0
  fi

  local wallpaper_changed=0
  if cmp -s "$wallpaper_src" "$wallpaper_dst" 2>/dev/null; then
    ok "system desktop wallpaper ($wallpaper_dst)"
  elif [ "$CHECK" = 1 ]; then
    would "install system desktop wallpaper ($wallpaper_dst)"
    return 0
  else
    sudo install -D -m 0644 "$wallpaper_src" "$wallpaper_dst" 7>&-
    did "install system desktop wallpaper ($wallpaper_dst)"
    wallpaper_changed=1
  fi

  if [ "$CHECK" = 0 ] && [ -f "$apply_script" ]; then
    if [ "$wallpaper_changed" = 1 ] || ! desktop_wallpaper_configured "$wallpaper_dst"; then
      bash "$apply_script" 7>&-
    fi
  fi
}

step_boot_theme() {
  step "Boot splash and system desktop wallpaper"
  local d="$COURSE_DIR/deploy/desktop"
  local wallpaper_src="$d/boot-theme-wallpaper.png"
  local wallpaper_dst="/usr/local/share/sigint101/theme/wallpaper.png"

  if [ "$BOOT_THEME" = 1 ]; then
    apply_boot_theme "$d"
  else
    skip "not enabled (--with-boot-theme applies the boot splash)"
  fi

  install_system_wallpaper "$wallpaper_src" "$wallpaper_dst" "$d/apply-theme.sh"
}

ensure_power_user() {
  if command -v systemd-sysusers >/dev/null; then
    sudo systemd-sysusers /usr/local/lib/sysusers.d/sigint101-power.conf
  else
    sudo useradd --system --no-create-home --shell /usr/sbin/nologin --user-group sigint101-power
  fi
}

install_power_dropin() {
  local dst="$1" content="$2" tmp
  if command -v mktemp >/dev/null 2>&1; then
    tmp="$(mktemp)"
  elif [ -x /usr/bin/python3 ]; then
    tmp="$(/usr/bin/python3 -I -S -B -c 'import os, tempfile; fd, p = tempfile.mkstemp(prefix="sigint101-power-"); os.close(fd); print(p)')"
  else
    die "mktemp is missing; cannot stage $dst"
  fi
  printf '%s\n' "$content" > "$tmp"
  sudo install -D -m 0644 "$tmp" "$dst"
  rm -f "$tmp"
}

power_conf_exists() {
  local dst="$1" rc=0
  sudo test -e "$dst" 7>&- || rc=$?
  if [ "$rc" -eq 0 ]; then
    return 0
  elif [ "$rc" -ne 1 ]; then
    die "cannot check $dst (sudo test -e exited $rc)"
  fi
  rc=0
  sudo test -L "$dst" 7>&- || rc=$?
  if [ "$rc" -eq 0 ]; then
    return 0
  elif [ "$rc" -ne 1 ]; then
    die "cannot check $dst (sudo test -L exited $rc)"
  fi
  return 1
}

power_pending_exists() {
  local marker="$1" rc=0
  sudo test -e "$marker" 7>&- || rc=$?
  if [ "$rc" -eq 0 ]; then
    return 0
  elif [ "$rc" -ne 1 ]; then
    die "cannot check $marker (sudo test -e exited $rc)"
  fi
  return 1
}

mark_power_restart_pending() {
  local marker="$1"
  sudo install -D -m 0644 /dev/null "$marker" 7>&-
}

clear_power_restart_pending() {
  local marker="$1"
  sudo rm -f "$marker" 7>&-
}

# Stages power.conf next to its target and publishes it without replacing an existing file.
# Sets power_conf_published=1 when published, 0 when the target already existed.
install_power_conf() {
  local dst="$1" content="$2" tmp dir staged rc=0
  power_conf_published=0
  dir="$(dirname "$dst")"
  staged="${dir}/.$(basename "$dst").tmp"
  if command -v mktemp >/dev/null 2>&1; then
    tmp="$(mktemp)" || return $?
  elif [ -x /usr/bin/python3 ]; then
    tmp="$(/usr/bin/python3 -I -S -B -c 'import os, tempfile; fd, p = tempfile.mkstemp(prefix="sigint101-power-"); os.close(fd); print(p)')" || return $?
  else
    die "mktemp is missing; cannot stage $dst"
  fi
  [ -n "$tmp" ] || return 1
  if printf '%s\n' "$content" > "$tmp"; then
    :
  else
    rc=$?
    rm -f "$tmp"
    return "$rc"
  fi
  # Replace any stale temporary file from an interrupted run before staging a fresh copy.
  if sudo rm -f "$staged"; then
    :
  else
    rc=$?
    rm -f "$tmp"
    return "$rc"
  fi
  if sudo install -D -m 0644 "$tmp" "$staged"; then
    rm -f "$tmp"
  else
    rc=$?
    rm -f "$tmp"
    sudo rm -f "$staged" || true
    return "$rc"
  fi
  if sudo ln "$staged" "$dst"; then
    sudo rm -f "$staged" || warn "could not remove temporary file $staged"
    power_conf_published=1
    return 0
  else
    rc=$?
    local same_rc=0
    sudo test "$dst" -ef "$staged" || same_rc=$?
    if [ "$same_rc" -eq 0 ]; then
      sudo rm -f "$staged" || warn "could not remove temporary file $staged"
      power_conf_published=1
      return 0
    fi
    sudo rm -f "$staged" || true
    if [ "$same_rc" -eq 1 ]; then
      local exists_rc=0 link_rc=0
      sudo test -e "$dst" || exists_rc=$?
      if [ "$exists_rc" -eq 0 ]; then
        return 0
      fi
      sudo test -L "$dst" || link_rc=$?
      if [ "$link_rc" -eq 0 ]; then
        return 0
      fi
    fi
    return "$rc"
  fi
}

# Installs the non-root low-battery power watcher on legacy (non-managed) boxes. Writes a default
# /etc/sigint101/power.conf (9.9 V) only when none exists and never overwrites it, installs the
# unit under /usr/local/lib/systemd/system so owner masks in /etc/systemd/system win, and respects
# any non-enabled owner unit state.
step_power() {
  step "Low-battery power watcher (sigint101-power.service; default 9.9 V)"
  local power_cls=0
  classify_canonical_updater_root power >/dev/null 2>&1 || power_cls=$?
  if [ "$power_cls" -eq 1 ]; then
    warn "skip: managed box, the updater owns the watcher"
    return 0
  elif [ "$power_cls" -ne 0 ]; then
    if [ "$CHECK" = 1 ]; then
      warn "skip: managed box, canonical updater root could not be verified"
      return 0
    fi
    die "stopped: canonical updater root could not be verified in step_power"
  fi

  local d="$COURSE_DIR/deploy/system" p="$COURSE_DIR/sigint101"
  local req_files=(
    "$p/__init__.py"
    "$p/battery.py"
    "$p/power.py"
    "$p/power_desktop.py"
    "$d/sigint101-power.service"
    "$d/sigint101-power"
    "$d/sigint101-power-notice.service"
    "$d/sigint101-power-notice"
    "$d/50-sigint101-power.rules"
    "$d/sigint101-power.sysusers.conf"
  )
  local f
  for f in "${req_files[@]}"; do
    if [ ! -f "$f" ]; then
      if [ "$CHECK" = 1 ] && [ ! -d "$COURSE_DIR/.git" ]; then
        would "install sigint101-power once the course is cloned"
        return 0
      fi
      warn "power watcher source $f is missing; skipping power watcher"
      return 0
    fi
  done

  # Check the unit state before installing anything so a masked unit is never overwritten.
  local pre_state=""
  pre_state="$(systemctl is-enabled sigint101-power.service 2>/dev/null || true)"
  if [ "$pre_state" = "masked" ] || [ "$pre_state" = "masked-runtime" ]; then
    skip "sigint101-power.service turned off by the owner ($pre_state)"
    return 0
  fi

  local unit_dst="/usr/local/lib/systemd/system/sigint101-power.service"
  local unit_existed=0 changed=0 unit_changed=0 notice_changed=0
  # Use cmp -s against itself as an existence check so sysroot cmp stubs redirect it cleanly.
  if cmp -s "$unit_dst" "$unit_dst" 2>/dev/null; then
    unit_existed=1
  fi

  local power_pending="/var/lib/sigint101/power.restart-pending"
  local power_restart_pending=0
  if [ "$CHECK" = 1 ]; then
    if cmp -s "$power_pending" "$power_pending" 2>/dev/null; then
      power_restart_pending=1
      changed=1
    fi
  elif power_pending_exists "$power_pending"; then
    power_restart_pending=1
    changed=1
  fi

  # Record first-start intent before installing any watcher file so a failed marker write stops
  # the apply before the unit is on disk and the next apply is a first install again.
  if [ "$CHECK" = 0 ] && [ "$unit_existed" = 0 ] && [ "$power_restart_pending" = 0 ]; then
    mark_power_restart_pending "$power_pending"
    power_restart_pending=1
  fi

  # Stage and publish power.conf before installing the unit file so an interrupted first apply
  # never leaves the unit on disk while power.conf is still absent.
  local power_conf_dst="/etc/sigint101/power.conf"
  if [ "$CHECK" = 1 ]; then
    if cmp -s "$power_conf_dst" "$power_conf_dst" 2>/dev/null; then
      ok "$power_conf_dst"
    else
      changed=1
      would "install power watcher threshold ($power_conf_dst, 9.9 V)"
    fi
  elif power_conf_exists "$power_conf_dst"; then
    ok "$power_conf_dst"
  else
    local had_power_pending="$power_restart_pending"
    if [ "$power_restart_pending" = 0 ]; then
      mark_power_restart_pending "$power_pending"
      power_restart_pending=1
    fi
    local power_conf_content power_conf_published=0 power_conf_rc=0
    power_conf_content="$(printf '%s\n%s\n%s' \
      '# Low-battery safe shutdown threshold, written by deploy/provision.sh because no power.conf existed.' \
      '# 3.3 V per cell on the 3S pack. Comment the line out to disarm; provision never overwrites this file.' \
      'SIGINT101_POWER_THRESHOLD_V=9.9')"
    install_power_conf "$power_conf_dst" "$power_conf_content" 7>&- || power_conf_rc=$?
    if [ "$power_conf_rc" -ne 0 ]; then
      exit "$power_conf_rc"
    elif [ "$power_conf_published" = 1 ]; then
      changed=1
      did "install power watcher threshold ($power_conf_dst, 9.9 V)"
    else
      if [ "$had_power_pending" = 0 ]; then
        clear_power_restart_pending "$power_pending" ||
          warn "could not remove pending restart marker $power_pending"
        power_restart_pending=0
      fi
      ok "$power_conf_dst"
    fi
  fi

  local pairs=(
    "0644|$d/sigint101-power.sysusers.conf|/usr/local/lib/sysusers.d/sigint101-power.conf|power watcher sysusers|watcher"
    "0644|$p/__init__.py|/usr/local/lib/sigint101-power/sigint101/__init__.py|power watcher package init|both"
    "0644|$p/battery.py|/usr/local/lib/sigint101-power/sigint101/battery.py|power watcher battery helper|watcher"
    "0644|$p/power.py|/usr/local/lib/sigint101-power/sigint101/power.py|power watcher module|both"
    "0644|$p/power_desktop.py|/usr/local/lib/sigint101-power/sigint101/power_desktop.py|power desktop notice module|notice"
    "0755|$d/sigint101-power|/usr/local/bin/sigint101-power|power watcher launcher|watcher"
    "0755|$d/sigint101-power-notice|/usr/local/bin/sigint101-power-notice|power desktop notice launcher|notice"
    "0644|$d/50-sigint101-power.rules|/etc/polkit-1/rules.d/50-sigint101-power.rules|power watcher polkit rule|watcher"
    "0644|$d/sigint101-power.service|$unit_dst|power watcher unit|watcher"
  )
  local entry mode src dst label owner
  for entry in "${pairs[@]}"; do
    IFS='|' read -r mode src dst label owner <<< "$entry"
    if cmp -s "$src" "$dst" 2>/dev/null; then
      ok "$dst"
    else
      if [ "$owner" = "watcher" ] || [ "$owner" = "both" ]; then
        changed=1
      fi
      if [ "$owner" = "notice" ] || [ "$owner" = "both" ]; then
        notice_changed=1
      fi
      [ "$dst" != "$unit_dst" ] || unit_changed=1
      apply "install $label ($dst)" sudo install -D -m "$mode" "$src" "$dst"
    fi
  done

  local have_user=0
  if command -v getent >/dev/null && getent passwd sigint101-power >/dev/null 2>&1; then
    have_user=1
  elif ! command -v getent >/dev/null && grep -q '^sigint101-power:' /etc/passwd 2>/dev/null; then
    have_user=1
  fi
  if [ "$have_user" = 1 ]; then
    ok "system user sigint101-power"
  else
    apply "create system user sigint101-power" ensure_power_user
  fi

  local grp="" gid="" have_i2c_group=0 dropin_content="" dropin_label=""
  local dropin_dst="/etc/systemd/system/sigint101-power.service.d/10-i2c-group.conf"
  if command -v getent >/dev/null && getent group i2c >/dev/null 2>&1; then
    have_i2c_group=1
  fi
  if command -v stat >/dev/null; then
    grp="$(stat -c %G /dev/i2c-1 2>/dev/null)" || grp=""
  fi
  if [ -z "$grp" ]; then
    warn "I2C not enabled; /dev/i2c-1 missing, the watcher cannot read"
    if [ "$have_i2c_group" = 0 ]; then
      dropin_content="$(printf '[Service]\nSupplementaryGroups=\n')"
      dropin_label="reset-only (no i2c group)"
    fi
  elif [ "$grp" = "i2c" ]; then
    ok "/dev/i2c-1 group is i2c"
  else
    if command -v getent >/dev/null; then
      gid="$(getent group "$grp" 2>/dev/null | cut -d: -f3)" || gid=""
    fi
    if [ "$grp" = "root" ] || [[ ! "$gid" =~ ^[0-9]+$ ]] || (( gid < 100 )); then
      warn "/dev/i2c-1 group '$grp' (gid ${gid:-unknown}) refused; leaving unit without a group drop-in"
      if [ "$have_i2c_group" = 0 ]; then
        dropin_content="$(printf '[Service]\nSupplementaryGroups=\n')"
        dropin_label="reset-only (no i2c group)"
      fi
    else
      dropin_content="$(printf '[Service]\nSupplementaryGroups=\nSupplementaryGroups=%s\n' "$grp")"
      dropin_label="for $grp"
    fi
  fi
  if [ -n "$dropin_content" ]; then
    if printf '%s\n' "$dropin_content" | cmp -s - "$dropin_dst" 2>/dev/null; then
      ok "$dropin_dst"
    else
      changed=1
      unit_changed=1
      apply "install I2C group drop-in ($dropin_dst $dropin_label)" \
        install_power_dropin "$dropin_dst" "$dropin_content"
    fi
  fi

  if [ "$unit_existed" = 0 ]; then
    if [ "$CHECK" = 1 ]; then
      would "enable and start sigint101-power.service"
    else
      if [ "$power_restart_pending" = 0 ]; then
        mark_power_restart_pending "$power_pending"
        power_restart_pending=1
      fi
      sudo systemctl daemon-reload || true
      if sudo systemctl enable --now sigint101-power.service; then
        clear_power_restart_pending "$power_pending" ||
          warn "could not remove pending restart marker $power_pending"
        did "enable and start sigint101-power.service"
      else
        warn "sigint101-power.service did not start; see systemctl status sigint101-power"
      fi
    fi
  else
    local state
    state="$(systemctl is-enabled sigint101-power.service 2>/dev/null || true)"
    if [ "$state" != "enabled" ]; then
      if [ "$unit_changed" = 1 ]; then
        if [ "$CHECK" = 1 ]; then
          would "reload systemd units"
        elif sudo systemctl daemon-reload; then
          did "reload systemd units"
        else
          warn "could not reload systemd units (systemctl daemon-reload failed)"
        fi
      fi
      skip "sigint101-power.service turned off by the owner (${state:-unknown})"
    elif [ "$changed" = 1 ]; then
      if [ "$CHECK" = 1 ]; then
        would "reload and restart sigint101-power.service"
      else
        if [ "$power_restart_pending" = 0 ]; then
          mark_power_restart_pending "$power_pending"
          power_restart_pending=1
        fi
        sudo systemctl daemon-reload || true
        if sudo systemctl restart sigint101-power.service; then
          clear_power_restart_pending "$power_pending" ||
            warn "could not remove pending restart marker $power_pending"
          did "reload and restart sigint101-power.service"
        else
          warn "sigint101-power.service did not start; see systemctl status sigint101-power"
        fi
      fi
    else
      ok "sigint101-power.service enabled and up to date"
    fi
  fi

  # Learner-session desktop notice: reads /run/sigint101-power/notice.json as the learner so a
  # user who left the course for the desktop or Terminal still sees the low-battery countdown.
  local notice_pre_state=""
  notice_pre_state="$(systemctl --user is-enabled sigint101-power-notice.service 2>/dev/null || true)"
  if [ "$notice_pre_state" = "masked" ] || [ "$notice_pre_state" = "masked-runtime" ]; then
    skip "sigint101-power-notice.service turned off by the owner ($notice_pre_state)"
    return 0
  fi

  local notice_unit_dst="$HOME/.config/systemd/user/sigint101-power-notice.service"
  local notice_pending="$HOME/.config/systemd/user/.sigint101-power-notice.enable-pending"
  local notice_existed=0 notice_unit_changed=0
  if [ -f "$notice_unit_dst" ]; then
    notice_existed=1
  elif [ "$CHECK" = 0 ]; then
    # Record first-start intent before installing the unit so an interruption mid-install
    # or mid-enable cannot later look like an owner-disabled unit (F5).
    mkdir -p "$(dirname "$notice_pending")"
    touch "$notice_pending"
  fi
  if cmp -s "$d/sigint101-power-notice.service" "$notice_unit_dst" 2>/dev/null; then
    ok "$notice_unit_dst"
  else
    notice_changed=1
    notice_unit_changed=1
    apply "install power desktop notice unit ($notice_unit_dst)" \
      install -D -m 0644 "$d/sigint101-power-notice.service" "$notice_unit_dst"
  fi

  local notice_needs_enable=0
  local notice_needs_start=0
  local notice_state=""
  if [ "$notice_existed" = 0 ]; then
    notice_needs_enable=1
  else
    notice_state="$(systemctl --user is-enabled sigint101-power-notice.service 2>/dev/null || true)"
    if [ -f "$notice_pending" ]; then
      if [ "$notice_state" = "enabled" ]; then
        if systemctl --user is-active --quiet sigint101-power-notice.service 2>/dev/null; then
          if [ "$CHECK" = 0 ]; then
            rm -f "$notice_pending"
          fi
        else
          notice_needs_start=1
        fi
      else
        notice_needs_enable=1
      fi
    fi
  fi

  if [ "$notice_needs_enable" = 1 ]; then
    if [ "$CHECK" = 1 ]; then
      would "enable and start sigint101-power-notice.service"
    else
      if systemctl --user daemon-reload; then
        did "reload user systemd units"
      else
        warn "could not reload user systemd units (systemctl --user daemon-reload failed)"
      fi
      if systemctl --user enable --now sigint101-power-notice.service; then
        rm -f "$notice_pending"
        did "enable and start sigint101-power-notice.service"
      else
        mkdir -p "$(dirname "$notice_pending")"
        touch "$notice_pending"
        warn "sigint101-power-notice.service did not start; will retry on the next run (see systemctl --user status sigint101-power-notice)"
      fi
    fi
  elif [ "$notice_needs_start" = 1 ]; then
    if [ "$CHECK" = 1 ]; then
      if [ "$notice_unit_changed" = 1 ]; then
        would "reload user systemd units"
      fi
      would "start sigint101-power-notice.service"
    else
      if [ "$notice_unit_changed" = 1 ]; then
        if systemctl --user daemon-reload; then
          did "reload user systemd units"
        else
          warn "could not reload user systemd units (systemctl --user daemon-reload failed)"
        fi
      fi
      if systemctl --user start sigint101-power-notice.service; then
        rm -f "$notice_pending"
        did "start sigint101-power-notice.service"
      else
        warn "sigint101-power-notice.service did not start; will retry on the next run (see systemctl --user status sigint101-power-notice)"
      fi
    fi
  else
    if [ "$notice_state" != "enabled" ]; then
      if [ "$notice_unit_changed" = 1 ]; then
        if [ "$CHECK" = 1 ]; then
          would "reload user systemd units"
        elif systemctl --user daemon-reload; then
          did "reload user systemd units"
        else
          warn "could not reload user systemd units (systemctl --user daemon-reload failed)"
        fi
      fi
      skip "sigint101-power-notice.service turned off by the owner (${notice_state:-unknown})"
    elif [ "$notice_changed" = 1 ]; then
      if [ "$CHECK" = 1 ]; then
        if [ "$notice_unit_changed" = 1 ]; then
          would "reload user systemd units"
        fi
        would "restart sigint101-power-notice.service"
      else
        if [ "$notice_unit_changed" = 1 ]; then
          if systemctl --user daemon-reload; then
            did "reload user systemd units"
          else
            warn "could not reload user systemd units (systemctl --user daemon-reload failed)"
          fi
        fi
        if systemctl --user restart sigint101-power-notice.service; then
          did "restart sigint101-power-notice.service"
        else
          warn "sigint101-power-notice.service did not restart; see systemctl --user status sigint101-power-notice"
        fi
      fi
    else
      ok "sigint101-power-notice.service enabled and up to date"
    fi
  fi
}

# FCC grant 2ALPH-E22900M22S (2021-10-29), Ebyte E22-900M22S: 0.0076 W conducted
# (about 8.8 dBm). Use 8 dBm as the provisioning ceiling for US Long Turbo.
readonly MESH_TX_POWER_CEILING_DBM=8
readonly MESH_TX_RESTORE_S=30

validate_mesh_tx_power() {
  local name="$1" value="$2"
  # Validate decimal syntax before arithmetic, then use the SX1262 range.
  if [[ "$value" =~ ^-?[1-9][0-9]?$ ]] &&
     (( value >= -9 && value <= 22 )); then
    return 0
  fi
  die "$name must be a nonzero whole number from -9 to 22 dBm (SX1262 range, 0 uses the radio default)"
}

read_mesh_lora() {
  local settings
  settings="$("$@" --get lora.region --get lora.modem_preset --get lora.use_preset \
                   --get lora.tx_power --get lora.tx_enabled)" || return 1
  # The CLI prints enum numbers and Python's True/False for individual preferences.
  awk '
    /^lora\.region: [0-9]+$/ { region = $2 }
    /^lora\.modem_preset: [0-9]+$/ { preset = $2 }
    /^lora\.use_preset: (True|False)$/ { use = $2 }
    /^lora\.tx_power: (0|-?[1-9][0-9]*)$/ && length($2) <= 11 { power = $2 }
    /^lora\.tx_enabled: (True|False)$/ { enabled = $2 }
    END {
      if (region == "" || preset == "" || use == "" || power == "" || enabled == "") exit 1
      print region, preset, use, power, enabled
    }
  ' <<< "$settings"
}

step_meshtastic_defaults() {
  step "Meshtastic LoRa defaults (M11 LoRa, M28 Meshtastic)"
  local ceiling="$1" requested="$2"
  local mesh="$COURSE_DIR/.venv/bin/meshtastic"
  local marker="$HOME/.local/state/sigint101/meshtastic-defaults"
  local tx_pending="$marker-tx-off-pending"
  local cli=("$mesh" --host 127.0.0.1 --timeout 5)
  local restore_hint="Transmit may be on now. Rerun provisioning to turn it back off."
  local settings region preset use power enabled region_name preset_name power_name read_error=""
  if ! systemctl --quiet is-active meshtasticd 2>/dev/null; then
    warn "meshtasticd is not running; the LoRa lessons read its API on port 4403"
    if [ -d "$tx_pending" ]; then
      warn "TX restoration pending. Transmit may be on when meshtasticd starts. Rerun provisioning then."
    fi
    return 0
  elif [ ! -x "$mesh" ]; then
    read_error="the course venv has no meshtastic CLI; LoRa settings not checked"
  elif ! settings="$(read_mesh_lora timeout 15 "${cli[@]}" 2>/dev/null)"; then
    read_error="could not read LoRa settings from local meshtasticd"
  fi
  if [ -n "$read_error" ]; then
    [ ! -d "$tx_pending" ] || die "$read_error. TX restoration pending. $restore_hint"
    warn "$read_error"
    return 0
  fi
  read -r region preset use power enabled <<< "$settings"
  # Values from Meshtastic's LoRaConfig.RegionCode and ModemPreset enums.
  region_name="$region"
  case "$region" in 0) region_name=UNSET ;; 1) region_name=US ;; esac
  local presets=(LONG_FAST LONG_SLOW VERY_LONG_SLOW MEDIUM_SLOW MEDIUM_FAST SHORT_SLOW SHORT_FAST
                 LONG_MODERATE SHORT_TURBO LONG_TURBO LITE_FAST LITE_SLOW NARROW_FAST NARROW_SLOW)
  preset_name="$preset"
  if [[ "$preset" =~ ^([0-9]|1[0-3])$ ]]; then
    preset_name="${presets[preset]}"
  fi
  power_name="$power dBm"
  [ "$power" != 0 ] || power_name="radio default (0)"
  ok "meshtasticd LoRa region $region_name, modem preset $preset_name (use preset: $use), configured tx_power $power_name, tx_enabled $enabled"

  if [ "$CONFIGURE_LORA" = 0 ] && [ "$region" = 0 ]; then
    if [ -d "$tx_pending" ]; then
      # An interrupted region write can still commit after this readback.
      warn "LoRa region is still UNSET; keeping TX restoration pending. Rerun after the region settles. If it stays UNSET, use --configure-lora at the bench."
    else
      warn "LoRa region is UNSET; use --configure-lora at the bench to set up the radio."
    fi
    return 0
  fi
  if [ "$CONFIGURE_LORA" = 0 ] && [ ! -d "$tx_pending" ]; then
    return 0
  fi
  local changes=() target_profile="$region $preset $use" target_power="$power"
  local goal="" action="" first_region_write=0
  if [ "$CONFIGURE_LORA" = 1 ]; then
    # Automatic power can exceed the ceiling. Otherwise preserve power unless explicitly requested.
    if [ -n "$requested" ]; then
      target_power="$requested"
    elif [ "$power" = 0 ] || (( power > ceiling )); then
      target_power="$ceiling"
    fi

    # Region and preset are one-time defaults.
    goal="tx_power $target_power dBm"
    action="tx_power to $target_power dBm"
    if [ ! -d "$marker" ]; then
      if [ "$target_profile" != "1 9 True" ]; then
        changes=(--set lora.region US --set lora.modem_preset LONG_TURBO --set lora.use_preset true)
        target_profile="1 9 True"
        [ "$region" != 0 ] || first_region_write=1
      fi
      goal="US / LONG_TURBO with $goal"
      action="defaults to US / LONG_TURBO"
      [ "$power" = "$target_power" ] || action="defaults to $goal"
    fi
    [ "$power" = "$target_power" ] || changes+=(--set lora.tx_power "$target_power")
  fi

  # On the first region write the firmware enables TX even if it was off. Keep the
  # original off state across a failed restoration or a restart between the writes.
  local target_enabled="$enabled" restore_tx=0
  [ ! -d "$tx_pending" ] || target_enabled=False
  if [ "$target_enabled" = False ] &&
     { [ "$enabled" = True ] || [ "$first_region_write" = 1 ]; }; then
    restore_tx=1
  fi
  if [ "$CHECK" = 1 ]; then
    [ "${#changes[@]}" -eq 0 ] || would "set local meshtasticd LoRa $action"
    if [ "$restore_tx" = 1 ]; then
      if [ "$enabled" = True ]; then
        would "turn transmit back off (transmit is on now)"
      else
        would "turn transmit back off (firmware may briefly enable transmit when setting the region)"
      fi
    elif [ -d "$tx_pending" ]; then
      would "clear pending LoRa transmit restoration (transmit is already off)"
    fi
    return 0
  fi

  if [ "$first_region_write" = 1 ] && [ "$restore_tx" = 1 ]; then
    mkdir -p "$tx_pending"
  fi
  if [ "${#changes[@]}" -ne 0 ]; then
    timeout 15 "${cli[@]}" "${changes[@]}" >/dev/null 2>&1 || true
  fi
  if [ "$restore_tx" = 1 ]; then
    local deadline=$(( SECONDS + MESH_TX_RESTORE_S )) remaining attempted_restore=0
    # The first region write can restart meshtasticd. Read a fresh, set region before each
    # restore because the CLI writes the whole LoRa config. Keep trying within one time budget.
    while (( (remaining = deadline - SECONDS) > 0 )); do
      settings="$(read_mesh_lora timeout -k 1 "$remaining" "${cli[@]}" 2>/dev/null)" ||
        settings=""
      case "$settings" in
        [1-9]*" False") break ;;
        [1-9]*" True")
          if (( (remaining = deadline - SECONDS) > 0 )) &&
             { [ "$CONFIGURE_LORA" = 1 ] || [ "$attempted_restore" = 0 ]; }; then
            attempted_restore=1
            timeout -k 1 "$remaining" "${cli[@]}" --set lora.tx_enabled false >/dev/null 2>&1 || true
          fi ;;
      esac
      if (( SECONDS < deadline )); then
        sleep 1
      fi
    done
    case "$settings" in
      "0 "*" False")
        die "LoRa region is still UNSET and transmit is off on readback. TX restoration pending. Retry --configure-lora at the bench if the region stays UNSET." ;;
      "0 "*" True")
        die "LoRa region is still UNSET and transmit is on. TX restoration pending. Retry --configure-lora at the bench if the region stays UNSET." ;;
    esac
    [[ "$settings" == [1-9]*" False" ]] ||
      die "could not confirm lora.tx_enabled False on meshtasticd. TX restoration pending. $restore_hint"
    [ "$attempted_restore" = 0 ] || did "restore local meshtasticd LoRa tx_enabled to false"
  elif [ "${#changes[@]}" -ne 0 ]; then
    settings="$(read_mesh_lora timeout 15 "${cli[@]}" 2>/dev/null)" || settings=""
  fi
  if [ -n "$settings" ] && [ "${settings##* }" != "$target_enabled" ]; then
    if [ "$target_enabled" = False ]; then
      die "could not confirm lora.tx_enabled False on meshtasticd. Transmit may be on now. Check the node before use."
    fi
    die "could not confirm lora.tx_enabled $target_enabled on meshtasticd. Check the node before use."
  fi

  if [ -d "$tx_pending" ]; then
    # A readback of the committed region and preset can finish an interrupted setup.
    if [ "$CONFIGURE_LORA" = 0 ] && [[ "$settings" == "1 9 True "* ]]; then
      mkdir -p "$marker"
    fi
    rm -d -- "$tx_pending"
    [ "$restore_tx" = 1 ] || did "clear pending LoRa transmit restoration (transmit is off)"
  fi
  [ "$CONFIGURE_LORA" = 1 ] || return 0
  if [ "$settings" != "$target_profile $target_power $target_enabled" ]; then
    warn "could not confirm $goal on meshtasticd (retry on the next run)"
    return 0
  fi
  [ "${#changes[@]}" -eq 0 ] || did "set local meshtasticd LoRa $action"
  if [ ! -d "$marker" ]; then
    mkdir -p "$marker"
  fi
}

step_stock_report() {
  step "Stock Recon pieces the course relies on (reported, never changed)"
  if command -v vcgencmd >/dev/null; then
    ok "vcgencmd (power/throttle provenance)"
  else
    warn "no vcgencmd; the throttle readout will say it can't read"
  fi
  local usb=""
  if command -v lsusb >/dev/null; then
    usb="$(lsusb 2>/dev/null)" || usb=""
  fi
  if [[ "$usb" == *"0bda:2838"* ]]; then
    ok "RTL2832U radio on the USB bus"
  else
    warn "no RTL2832U (0bda:2838) on the USB bus"
  fi
}

# Hand-over hygiene: the box must carry nothing of the person who provisioned it.
step_handover_report() {
  step "Hand-over hygiene (reported, never changed)"
  if [ -n "$(git config --global user.email 2>/dev/null || true)" ]; then
    warn "a global git identity is set (git config --global --unset user.email / user.name)"
  else
    ok "no global git identity"
  fi
  local keys=0
  if [ -f "$HOME/.ssh/authorized_keys" ]; then
    keys="$(grep -c -v -e '^#' -e '^$' "$HOME/.ssh/authorized_keys" || true)"
  fi
  if [ "$keys" -gt 0 ]; then
    warn "$keys authorized SSH key(s) in ~/.ssh/authorized_keys; keep only the owner's"
  else
    ok "no authorized SSH keys"
  fi
  if command -v tailscale >/dev/null; then
    warn "tailscale is installed; log it out and remove it unless the owner wants it"
  else
    ok "no tailscale"
  fi
  if command -v nmcli >/dev/null; then
    local wifi
    wifi="$(nmcli -t -f TYPE connection show 2>/dev/null | grep -c '^802-11-wireless$' || true)"
    if [ "$wifi" -gt 0 ]; then
      warn "$wifi saved Wi-Fi network(s); delete any that aren't the owner's"
    else
      ok "no saved Wi-Fi networks"
    fi
  fi
}

usage() {
  cat <<'U'
usage: provision.sh [--check] [--configure-lora] [--with-optional] [--with-flock-adapter] [--with-boot-theme] [--branch NAME]
  --check               report what would change; change nothing
  --configure-lora      apply bench LoRa defaults and power settings (preview with --check)
  --with-optional       also build dsd-fme, satdump and sstv (hours on a Pi 4)
  --with-flock-adapter  monitor mode at boot for the RTL8821CU adapter (needs a powered USB hub)
  --with-boot-theme      apply the boot splash (engineering manager approval required)
  --branch NAME         follow a course branch other than main

  Apply restarts provision.sh after a guarded checkout update.

  With --configure-lora:
  SIGINT101_MESHTASTIC_TX_POWER_DBM      request an exact power at or below the ceiling
  SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM  use the module's documented conducted power

  The default ceiling is 8 dBm for the 500 kHz Long Turbo setup (Ebyte E22-900M22S,
  0.0076 W conducted). With no exact request, only automatic power (0) and values
  above the ceiling are changed. Both variables take nonzero whole numbers from -9
  to 22 dBm, the SX1262 range.
U
}

main() {
  local original_args=("$@")
  local reexec="${SIGINT101_PROVISION_REEXEC:-0}"
  unset SIGINT101_PROVISION_REEXEC
  while [ $# -gt 0 ]; do
    case "$1" in
      --check) CHECK=1 ;;
      --configure-lora) CONFIGURE_LORA=1 ;;
      --with-optional) OPTIONAL=1 ;;
      --with-flock-adapter) FLOCK_ADAPTER=1 ;;
      --with-boot-theme) BOOT_THEME=1 ;;
      --branch)
        [ $# -ge 2 ] || die "--branch needs a name"
        COURSE_BRANCH="$2"
        shift
        ;;
      -h | --help) usage; exit 0 ;;
      *) usage >&2; die "unknown option: $1" ;;
    esac
    shift
  done

  local mesh_ceiling="${SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM-$MESH_TX_POWER_CEILING_DBM}"
  local mesh_target="${SIGINT101_MESHTASTIC_TX_POWER_DBM-}"
  if [ "$CONFIGURE_LORA" = 1 ]; then
    validate_mesh_tx_power SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM "$mesh_ceiling"
    if [ "${SIGINT101_MESHTASTIC_TX_POWER_DBM+x}" = x ]; then
      validate_mesh_tx_power SIGINT101_MESHTASTIC_TX_POWER_DBM "$mesh_target"
      if (( mesh_target > mesh_ceiling )); then
        die "requested Meshtastic tx_power $mesh_target dBm exceeds the $mesh_ceiling dBm ceiling"
      fi
    fi
  fi

  [ "$(id -u)" -ne 0 ] || die "run this as the panel's login user, not root (it uses sudo itself)"
  if [ "$CHECK" != 1 ]; then
    acquire_legacy_admission_lock "$reexec"
    check_installer_handoff_support
  fi

  # Update an existing checkout before running any recipes. A bare kit may need apt for Git.
  local fresh=0
  if [ ! -d "$COURSE_DIR/.git" ]; then
    fresh=1
  elif [ "$reexec" = 1 ]; then
    CHANGES=1
  else
    step_course "${original_args[@]}"
  fi
  if [ "$CONFIGURE_LORA" = 0 ]; then
    local power_var
    for power_var in SIGINT101_MESHTASTIC_TX_POWER_DBM SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM; do
      if [[ -v "$power_var" ]]; then
        warn "$power_var is ignored without --configure-lora."
      fi
    done
  fi

  step_preflight
  step_node
  step_desktop_autologin
  step_user_groups
  step_apt
  if [ "$fresh" = 1 ]; then
    step_course
  fi
  step_venv
  step_builds
  step_optional_builds
  step_tcpdump_caps
  step_monitor_mode
  step_glyph_font
  step_kiosk
  step_boot_theme
  step_power
  step_meshtastic_defaults "$mesh_ceiling" "$mesh_target"
  step_stock_report
  step_handover_report

  printf '\n'
  if [ "$CHECK" = 1 ]; then
    echo "check: $CHANGES change(s) pending, $WARNINGS warning(s); nothing was changed"
  else
    echo "provision: $CHANGES change(s) made, $WARNINGS warning(s)"
    [ "$CHANGES" -eq 0 ] || echo "provision: reboot to bring the course up on the panel"
  fi
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
